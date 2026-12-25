"""Lõi của app Finder Tag: đăng nhập, đọc vị trí, xét vùng, trả JSON cho Kotlin.

Kotlin chỉ gọi các hàm ở cuối file và nhận lại chuỗi JSON. Mọi lỗi được bắt và
trả về dạng {"ok": false, "error": ...} để giao diện hiển thị, không làm sập app.

Không bao giờ nạp main.py của thư viện: hàm mở Chrome của nó chạy pkill.
"""
import binascii
import hashlib
import json
import os
import queue
import sys
import threading
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (HERE, os.path.join(HERE, "gfmt")):
    if _p not in sys.path:
        sys.path.insert(0, _p)
os.environ.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION", "python")

import store            # noqa: E402
import zones            # noqa: E402

_LOG = []
_LOG_LOCK = threading.RLock()
_READY = False
_INIT_LOCK = threading.RLock()

# Chữ ký của app Find My Device chính hãng — thư viện dùng để xin token.
CLIENT_SIG = "38918a453d07199354f8b19af05ec6562ced5788"
ADM_APP = "com.google.android.apps.adm"
GMS_APP = "com.google.android.gms"
TOKEN_TTL = 50 * 60          # xin lại token sau 50 phút, đừng xin mỗi lượt


# ================================================================== tiện ích

def log(msg, level="info"):
    line = {"at": time.time(), "level": level, "msg": str(msg)}
    with _LOG_LOCK:
        _LOG.append(line)
        if len(_LOG) > 400:
            del _LOG[:200]
    return line


def _ok(**kw):
    out = {"ok": True}
    out.update(kw)
    return json.dumps(out, ensure_ascii=False, default=str)


def _err(e, code="error"):
    if isinstance(e, Exception):
        log(f"{type(e).__name__}: {e}", "error")
        log(traceback.format_exc(), "trace")
        msg = f"{type(e).__name__}: {e}"
        code = getattr(e, "code", code)
    else:
        msg = str(e)
        log(msg, "error")
    return json.dumps({"ok": False, "error": msg, "code": code}, ensure_ascii=False)


def api(fn):
    """Bọc một hàm thành điểm gọi an toàn từ Kotlin."""
    def wrapper(*a, **kw):
        try:
            _ensure_ready()
            return fn(*a, **kw)
        except Exception as e:                      # noqa: BLE001
            return _err(e)
    wrapper.__name__ = fn.__name__
    return wrapper


class AuthNeeded(Exception):
    code = "auth"


class RateLimited(Exception):
    code = "rate"


# ================================================================== khởi động

def init(data_dir):
    """Kotlin gọi một lần. Trả về JSON trạng thái."""
    try:
        store.set_dir(data_dir)
        _ensure_ready()
        return _ok(dir=data_dir, python=sys.version.split()[0])
    except Exception as e:                          # noqa: BLE001
        return _err(e)


def _ensure_ready():
    global _READY
    if _READY:
        return
    with _INIT_LOCK:
        if _READY:
            return
        if store._DIR is None:
            raise RuntimeError("Chưa gọi core.init(data_dir)")

        # Thư viện cất token cạnh module Auth/ của chính nó. Trong APK chỗ đó chỉ đọc,
        # nên trỏ sang thư mục riêng của app.
        import Auth.token_cache as token_cache
        token_cache._get_secrets_file = lambda: store.path("secrets.json")

        # Chặn mọi đường gọi Chrome còn sót lại.
        import chrome_driver

        def _no_chrome(*_a, **_k):
            raise RuntimeError("Trên Android không có Chrome. Đăng nhập bằng màn hình trong app.")

        chrome_driver.create_driver = _no_chrome
        try:
            import Auth.auth_flow as auth_flow
            auth_flow.create_driver = _no_chrome
        except Exception:
            pass
        try:
            import KeyBackup.shared_key_flow as skf
            skf.create_driver = _no_chrome
        except Exception:
            pass

        # Thư viện xin token Spot lại từ đầu mỗi lượt gọi. Trỏ sang bộ nhớ đệm
        # của app để không gọi gpsoauth thừa.
        try:
            import SpotApi.spot_request as spot_request
            spot_request.get_spot_token = lambda _username=None: _spot_token()
            spot_request.get_username = lambda: _secrets().get("username") or ""
        except Exception as e:                      # noqa: BLE001
            log(f"Không gắn được bộ nhớ đệm token Spot: {e}", "warn")

        _READY = True
        log("Lõi Python sẵn sàng")


# ================================================================== secrets

def _secrets():
    p = store.path("secrets.json")
    if not os.path.exists(p):
        return {}
    try:
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _secret_set(name, value):
    import Auth.token_cache as token_cache
    token_cache.set_cached_value(name, value)
    try:
        os.chmod(store.path("secrets.json"), 0o600)
    except Exception:
        pass


def _auth_state():
    s = _secrets()
    return {
        "android_id": bool(s.get("fcm_credentials")),
        "aas_token": bool(s.get("aas_token")),
        "username": s.get("username") or "",
        "shared_key": bool(s.get("shared_key")),
        "owner_key": bool(s.get("owner_key")),
    }


def _require_auth():
    st = _auth_state()
    if not st["aas_token"] or not st["username"]:
        raise AuthNeeded("Chưa đăng nhập Google (bước 1).")
    if not st["shared_key"]:
        raise AuthNeeded("Chưa mở kho khoá mã hoá đầu cuối (bước 2).")
    return st


# ================================================================== FCM

class _Fcm:
    """Một kênh FCM dùng chung cho cả tiến trình, định tuyến theo requestUuid."""

    _lock = threading.RLock()
    _started = False
    _waiters = {}
    _token = None

    @classmethod
    def receiver(cls):
        from Auth.fcm_receiver import FcmReceiver
        return FcmReceiver()

    @classmethod
    def android_id(cls):
        """Đăng ký với Google để có android_id. Không cần tài khoản người dùng."""
        return cls.receiver().get_android_id()

    @classmethod
    def alive(cls):
        try:
            from Auth.firebase_messaging.fcmpushclient import FcmPushClientRunState
            return cls.receiver().pc.run_state == FcmPushClientRunState.STARTED
        except Exception:
            return False

    @classmethod
    def ensure(cls):
        """Bảo đảm đang nghe. Trả về FCM registration token."""
        with cls._lock:
            if not cls._started:
                cls._token = cls.receiver().register_for_location_updates(cls._dispatch)
                cls._started = True
                log("Đã mở kênh FCM")
            return cls._token

    @classmethod
    def restart(cls):
        with cls._lock:
            try:
                rec = cls.receiver()
                rec.stop_listening()
                # Thư viện cộng dồn callback mỗi lần đăng ký lại; dọn cho khỏi gọi trùng.
                rec.location_update_callbacks.clear()
            except Exception:
                pass
            cls._started = False
            log("Đã yêu cầu mở lại kênh FCM", "warn")

    @classmethod
    def _dispatch(cls, hex_string):
        try:
            from ProtoDecoders.decoder import parse_device_update_protobuf
            update = parse_device_update_protobuf(hex_string)
        except Exception as e:                      # noqa: BLE001
            log(f"Gói FCM không đọc được: {e}", "warn")
            return
        uuid = update.fcmMetadata.requestUuid
        with cls._lock:
            q = cls._waiters.get(uuid)
        if q is not None:
            q.put(update)
        else:
            log(f"Gói FCM không khớp yêu cầu nào ({uuid[:8]}…)", "warn")

    @classmethod
    def waiter(cls, uuid):
        q = queue.Queue()
        with cls._lock:
            cls._waiters[uuid] = q
        return q

    @classmethod
    def drop(cls, uuid):
        with cls._lock:
            cls._waiters.pop(uuid, None)


# ================================================================== token

_tokens = {}
_token_lock = threading.RLock()


def _scoped_token(scope, app):
    key = (scope, app)
    with _token_lock:
        hit = _tokens.get(key)
        if hit and hit["exp"] > time.time():
            return hit["token"]

    import gpsoauth
    s = _secrets()
    username = s.get("username") or ""
    aas = s.get("aas_token")
    if not aas or not username:
        raise AuthNeeded("Chưa đăng nhập Google.")
    android_id = _Fcm.android_id()

    resp = gpsoauth.perform_oauth(
        username, aas, android_id,
        service="oauth2:https://www.googleapis.com/auth/" + scope,
        app=app, client_sig=CLIENT_SIG)
    token = resp.get("Auth")
    if not token:
        raise AuthNeeded(f"Google từ chối cấp token ({scope}): "
                         f"{resp.get('Error') or resp.get('ErrorDetail') or resp}")
    with _token_lock:
        _tokens[key] = {"token": token, "exp": time.time() + TOKEN_TTL}
    log(f"Đã lấy token {scope}")
    return token


def _adm_token():
    return _scoped_token("android_device_manager", ADM_APP)


def _spot_token():
    return _scoped_token("spot", GMS_APP)


def _forget_tokens():
    with _token_lock:
        _tokens.clear()


# ================================================================== nhịp gọi

class _Throttle:
    """Giữ nhịp gọi API: không quá N lượt mỗi phút, và lùi dần khi bị 429."""

    _lock = threading.RLock()
    _stamps = []
    _blocked_until = 0.0

    @classmethod
    def wait(cls, limit):
        while True:
            with cls._lock:
                now = time.time()
                if now < cls._blocked_until:
                    sleep_for = cls._blocked_until - now
                else:
                    cls._stamps[:] = [t for t in cls._stamps if now - t < 60]
                    if len(cls._stamps) < max(1, int(limit)):
                        cls._stamps.append(now)
                        return
                    sleep_for = 60 - (now - cls._stamps[0]) + 0.1
            time.sleep(min(sleep_for, 30))

    @classmethod
    def back_off(cls, seconds):
        with cls._lock:
            cls._blocked_until = max(cls._blocked_until, time.time() + seconds)
        log(f"Bị giới hạn, nghỉ {seconds:.0f} giây", "warn")

    @classmethod
    def blocked_for(cls):
        return max(0.0, cls._blocked_until - time.time())


# ================================================================== gọi Nova

def _nova(api_scope, payload_bytes, limit=20):
    """Gọi https://android.googleapis.com/nova/<scope>. Trả về bytes."""
    import requests
    _Throttle.wait(limit)
    url = "https://android.googleapis.com/nova/" + api_scope
    headers = {
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        "Authorization": "Bearer " + _adm_token(),
        "Accept-Language": "en-US",
        "User-Agent": "fmd/20006320; gzip",
    }
    r = requests.post(url, headers=headers, data=payload_bytes, timeout=40)
    if r.status_code == 200:
        return r.content
    if r.status_code in (401, 403):
        _forget_tokens()
        raise AuthNeeded(f"Google từ chối ({r.status_code}). Cần đăng nhập lại.")
    if r.status_code == 429:
        retry = float(r.headers.get("Retry-After") or 120)
        _Throttle.back_off(retry)
        raise RateLimited(f"Google giới hạn tần suất, thử lại sau {retry:.0f} giây.")
    if r.status_code >= 500:
        _Throttle.back_off(60)
        raise RuntimeError(f"Google lỗi máy chủ ({r.status_code}).")
    raise RuntimeError(f"Nova trả mã {r.status_code}: {_text_of(r)}")


def _text_of(r):
    try:
        from bs4 import BeautifulSoup
        return BeautifulSoup(r.text, "html.parser").get_text()[:300].strip()
    except Exception:
        return (r.text or "")[:300]


# ================================================================== danh sách thẻ

def _fetch_tags():
    """Trả về [(tên, canonic_id, loại)]. Loại: 'tag' (thẻ) hoặc 'phone' (điện thoại).

    Google liệt kê cả điện thoại trong tài khoản chung với thẻ, nên phải tách ra
    để giao diện không bắt người dùng đoán cái nào là thẻ.
    """
    from NovaApi.util import generate_random_uuid
    from ProtoDecoders import DeviceUpdate_pb2
    from ProtoDecoders.decoder import parse_device_list_protobuf

    req = DeviceUpdate_pb2.DevicesListRequest()
    req.deviceListRequestPayload.type = DeviceUpdate_pb2.DeviceType.SPOT_DEVICE
    req.deviceListRequestPayload.id = generate_random_uuid()
    raw = _nova("nbe_list_devices", req.SerializeToString())
    device_list = parse_device_list_protobuf(raw.hex())

    out = []
    for dev in device_list.deviceMetadata:
        info = dev.identifierInformation
        if info.type == DeviceUpdate_pb2.IDENTIFIER_ANDROID:
            ids, kind = info.phoneInformation.canonicIds.canonicId, "phone"
        else:
            ids, kind = info.canonicIds.canonicId, "tag"
        for cid in ids:
            out.append((dev.userDefinedDeviceName, cid.id, kind))
    return out


# ================================================================== định vị

_LOCATE_GRACE_S = 12       # nghe TỐI ĐA ngần này sau gói đầu để nhận gói đẩy tiếp của cùng yêu cầu
_FRESH_WINDOW_S = 180      # đã có fix mới hơn ngần này thì dừng nghe sớm (khỏi chờ vô ích)
_FUTURE_SLACK_S = 900      # báo cáo có ts vượt now quá mức này là hỏng, bỏ


def _locate(canonic_id, timeout, as_android=True, limit=20):
    """Gửi yêu cầu định vị rồi chờ Google đẩy kết quả về qua FCM."""
    from NovaApi.ExecuteAction.nbe_execute_action import create_action_request, serialize_action_request
    from NovaApi.util import generate_random_uuid
    from ProtoDecoders import DeviceUpdate_pb2

    if not _Fcm.alive() and _Fcm._started:
        _Fcm.restart()
    fcm_token = _Fcm.ensure()

    request_uuid = generate_random_uuid()
    q = _Fcm.waiter(request_uuid)
    try:
        req = create_action_request(canonic_id, fcm_token, request_uuid=request_uuid)
        req.action.locateTracker.lastHighTrafficEnablingTime.seconds = 1732120060
        req.action.locateTracker.contributorType = DeviceUpdate_pb2.SpotContributorType.FMDN_ALL_LOCATIONS
        if as_android:
            # Từ 01/12/2026 Google chỉ trả báo cáo của mạng Find Hub cho yêu cầu
            # tự nhận là thiết bị Android. Phạm vi vẫn là SPOT_DEVICE.
            req.requestMetadata.type = DeviceUpdate_pb2.DeviceType.ANDROID_DEVICE
        payload = binascii.unhexlify(serialize_action_request(req))
        _nova("nbe_execute_action", payload, limit=limit)

        try:
            first = q.get(timeout=timeout)
        except queue.Empty:
            raise TimeoutError(f"Không nhận được phản hồi sau {timeout:.0f} giây. "
                               f"Có thể thẻ chưa được điện thoại nào nhìn thấy.")

        merged, seen = [], set()

        def _absorb(update, idx):
            try:
                got = _decode(update)
            except Exception as e:                  # noqa: BLE001
                if idx == 0:
                    raise                           # gói đầu hỏng thì báo như cũ
                log(f"Bỏ gói đẩy thêm không giải mã được: {e}", "warn")
                return
            for r in got:
                k = (r["ts"], r["lat"], r["lon"], r["semantic"])
                if k not in seen:
                    seen.add(k)
                    merged.append(r)

        _absorb(first, 0)
        # Gói đầu thường về sau ~2 giây và có thể chỉ là dữ liệu Google đã cache sẵn. Nghe thêm
        # các gói đẩy tiếp của CÙNG yêu cầu thay vì vứt đi — nhưng dừng sớm ngay khi đã có một
        # fix đủ mới, để ca khoẻ mạnh không phải chờ vô ích.
        n = 1
        fresh_cut = int(time.time()) - _FRESH_WINDOW_S
        end = time.time() + _LOCATE_GRACE_S
        while not any(r["lat"] is not None and r["ts"] >= fresh_cut for r in merged):
            left = end - time.time()
            if left <= 0:
                break
            try:
                nxt = q.get(timeout=left)
            except queue.Empty:
                break
            n += 1
            _absorb(nxt, n - 1)
        log(f"Google đẩy {n} gói cho một yêu cầu định vị")
        merged.sort(key=lambda r: r["ts"])
        return merged
    finally:
        _Fcm.drop(request_uuid)


def _decode(update):
    """Giải mã các báo cáo vị trí trong một gói DeviceUpdate."""
    from NovaApi.ExecuteAction.LocateTracker import decrypt_locations as dl
    from ProtoDecoders import Common_pb2, DeviceUpdate_pb2

    reg = update.deviceMetadata.information.deviceRegistration
    try:
        identity_key = dl.retrieve_identity_key(reg)
    except SystemExit:
        raise AuthNeeded("Không mở được khoá của thẻ. Kho khoá đã đổi, cần đăng nhập lại bước 2.")
    is_mcu = dl.is_mcu_tracker(reg)
    proto = update.deviceMetadata.information.locationInformation.reports.recentLocationAndNetworkLocations

    # Ghép mạng theo chỉ số TRƯỚC, rồi mới thêm recentLocation thành một cặp riêng:
    # mảng lệch độ dài thì recent không bị ghép nhầm hay cắt mất.
    nl, nt = list(proto.networkLocations), list(proto.networkLocationTimestamps)
    if len(nl) != len(nt):
        log(f"Lệch mảng: {len(nl)} vị trí / {len(nt)} mốc thời gian", "warn")
    pairs = list(zip(nl, nt))
    has_recent = proto.HasField("recentLocation")
    if has_recent:
        if proto.HasField("recentLocationTimestamp") and proto.recentLocationTimestamp.seconds:
            pairs.append((proto.recentLocation, proto.recentLocationTimestamp))
        else:
            log("recentLocation thiếu mốc thời gian, bỏ qua", "warn")
    now_s = int(time.time())

    out = []
    for loc, t in pairs:
        if t.seconds == 0 or t.seconds > now_s + _FUTURE_SLACK_S:
            log(f"Bỏ báo cáo có mốc thời gian vô lý (ts={t.seconds})", "warn")
            continue
        base = {"ts": int(t.seconds), "status": Common_pb2.Status.Name(loc.status),
                "lat": None, "lon": None, "accuracy": None, "alt": None,
                "own": None, "semantic": ""}
        if loc.status == Common_pb2.Status.SEMANTIC:
            base["semantic"] = loc.semanticLocation.locationName or "(vị trí mô tả)"
            out.append(base)
            continue
        report = loc.geoLocation.encryptedReport
        try:
            if report.publicKeyRandom == b"":
                plain = dl.decrypt_aes_gcm(hashlib.sha256(identity_key).digest(),
                                           report.encryptedLocation)
            else:
                offset = 0 if is_mcu else loc.geoLocation.deviceTimeOffset
                plain = dl.decrypt(identity_key, report.encryptedLocation,
                                   report.publicKeyRandom, offset)
        except Exception as e:                      # noqa: BLE001
            log(f"Bỏ qua một báo cáo không giải mã được: {e}", "warn")
            continue
        p = DeviceUpdate_pb2.Location()
        p.ParseFromString(plain)
        base.update(lat=p.latitude / 1e7, lon=p.longitude / 1e7, alt=p.altitude,
                    accuracy=float(loc.geoLocation.accuracy),
                    own=bool(report.isOwnReport))
        out.append(base)
    out.sort(key=lambda r: r["ts"])
    # Một dòng chẩn đoán mỗi gói, để lần chạy thật cho biết Google trả gì.
    st = {}
    for r in out:
        st[r["status"]] = st.get(r["status"], 0) + 1
    log(f"Gói: {len(nl)} mạng, recent={'có' if has_recent else 'không'}, "
        f"{len(out)} giải mã được {st}, own={sum(1 for r in out if r['own'])}, "
        f"ts {out[0]['ts'] if out else '-'}..{out[-1]['ts'] if out else '-'}")
    return out


# ================================================================== đăng nhập

@api
def auth_status():
    st = _auth_state()
    st["ready"] = bool(st["aas_token"] and st["username"] and st["shared_key"])
    st["fcm_alive"] = _Fcm.alive()
    return _ok(**st)


@api
def vault_url():
    """URL trang mở kho khoá, để WebView nạp ở bước 2."""
    from KeyBackup.shared_key_request import get_security_domain_request_url
    return _ok(url=get_security_domain_request_url().strip())


@api
def register_device():
    """Đăng ký với Google để lấy android_id. Không cần tài khoản, dùng để tự kiểm."""
    t0 = time.time()
    aid = _Fcm.android_id()
    return _ok(android_id=str(aid), took_ms=int((time.time() - t0) * 1000))


@api
def save_oauth_token(oauth_token):
    """Bước 1: đổi cookie oauth_token lấy AAS token dài hạn."""
    import gpsoauth
    oauth_token = (oauth_token or "").strip()
    if not oauth_token:
        raise ValueError("Cookie oauth_token rỗng.")
    android_id = _Fcm.android_id()
    s = _secrets()
    resp = gpsoauth.exchange_token(s.get("username") or "", oauth_token, android_id)
    token = resp.get("Token")
    if not token:
        raise RuntimeError("Google không trả AAS token: "
                           f"{resp.get('Error') or resp.get('ErrorDetail') or resp}")
    _secret_set("aas_token", token)
    email = resp.get("Email") or s.get("username") or ""
    if email:
        _secret_set("username", email)
    _forget_tokens()
    log(f"Đăng nhập xong, tài khoản {email or '(không rõ)'}")
    return _ok(email=email)


@api
def save_vault_keys(vault_keys_json):
    """Bước 2: rút khoá chia sẻ finder_hw từ dữ liệu trang kho khoá trả về."""
    from KeyBackup.response_parser import get_fmdn_shared_key
    key = get_fmdn_shared_key(vault_keys_json)
    if not key:
        raise RuntimeError("Không tìm thấy khoá finder_hw trong dữ liệu kho khoá.")
    _secret_set("shared_key", bytes(key).hex())
    log("Đã lấy khoá mã hoá đầu cuối")
    return _ok(bytes=len(key))


@api
def import_secrets(text):
    """Đường lui: dán nội dung secrets.json lấy từ máy tính."""
    data = json.loads(text)
    keep = {}
    for k in ("aas_token", "username", "shared_key", "owner_key", "fcm_credentials"):
        if data.get(k):
            keep[k] = data[k]
    if "aas_token" not in keep or "username" not in keep:
        raise ValueError("Thiếu aas_token hoặc username trong dữ liệu dán vào.")
    for k, v in keep.items():
        _secret_set(k, v)
    _forget_tokens()
    log(f"Đã nhập {len(keep)} mục từ secrets.json")
    return _ok(imported=sorted(keep))


@api
def sign_out(wipe_history=False):
    for name in ("secrets.json",):
        p = store.path(name)
        if os.path.exists(p):
            os.remove(p)
    _forget_tokens()
    if wipe_history:
        p = store.path("tracker.db")
        if os.path.exists(p):
            os.remove(p)
    cfg = store.load_config()
    for t in cfg.get("tags", []):
        t.update(state="unknown", last_eval_ts=0, fail_streak=0, stale_alerted=0)
    store.save_config(cfg)
    log("Đã đăng xuất, xoá token")
    return _ok()


# ================================================================== thẻ và vùng

@api
def refresh_tags():
    """Đọc danh sách thẻ từ Google, ghép với cấu hình đang có."""
    _require_auth()
    found = _fetch_tags()
    cfg = store.load_config()
    known = {t["id"]: t for t in cfg.get("tags", [])}
    seen = []
    for name, cid, kind in found:
        seen.append(cid)
        if cid in known:
            known[cid]["name"] = name or known[cid].get("name") or cid[:8]
            known[cid]["kind"] = kind
            known[cid]["missing"] = False
        else:
            cfg.setdefault("tags", []).append(store._fill_tag({
                "id": cid, "name": name or cid[:8], "kind": kind,
                "enabled": False, "missing": False,
            }))
    for t in cfg.get("tags", []):
        t["missing"] = t["id"] not in seen
    store.save_config(cfg)
    n_tag = sum(1 for _, _, k in found if k == "tag")
    log(f"Google trả về {len(found)} thiết bị ({n_tag} thẻ)")
    return _ok(count=len(found), tags_count=n_tag, tags=cfg["tags"])


@api
def set_tag(tag_id, patch_json):
    patch = json.loads(patch_json) if isinstance(patch_json, str) else dict(patch_json)
    cfg = store.load_config()
    t = store.find_tag(cfg, tag_id)
    if t is None:
        raise ValueError("Không có thẻ này trong danh sách.")
    allowed = {"name", "enabled", "zone", "state"}
    for k, v in patch.items():
        if k in allowed:
            t[k] = v
    if "zone" in patch:
        # Đổi vùng thì trạng thái cũ không còn nghĩa.
        t["state"] = "unknown"
        t["last_eval_ts"] = 0
        t["last_alert_at"] = 0
        if t.get("last_lat") is not None and t.get("zone"):
            t["last_distance_m"] = zones.haversine_m(
                t["last_lat"], t["last_lon"], t["zone"]["lat"], t["zone"]["lon"])
    store.save_config(cfg)
    return _ok(tag=t)


@api
def set_settings(patch_json):
    patch = json.loads(patch_json) if isinstance(patch_json, str) else dict(patch_json)
    cfg = store.load_config()
    for k, v in patch.items():
        if k in store.DEFAULTS and k != "tags":
            cfg[k] = v
    store.save_config(cfg)
    return _ok(settings={k: cfg[k] for k in store.DEFAULTS if k != "tags"})


@api
def remove_tag(tag_id):
    cfg = store.load_config()
    cfg["tags"] = [t for t in cfg.get("tags", []) if t.get("id") != tag_id]
    store.save_config(cfg)
    con = store.db()
    with con:
        con.execute("DELETE FROM locations WHERE tag_id=?", (tag_id,))
        con.execute("DELETE FROM events WHERE tag_id=?", (tag_id,))
    con.close()
    return _ok()


# ================================================================== một lượt đọc

def _run_one(cfg, con, tag, now):
    """Đọc vị trí một thẻ rồi xét vùng. Trả về (kết quả, danh sách cảnh báo)."""
    t0 = time.time()
    try:
        reports = _locate(tag["id"],
                          timeout=float(cfg.get("locate_timeout") or 75),
                          as_android=bool(cfg.get("locate_as_android", True)),
                          limit=int(cfg.get("max_requests_per_minute") or 20))
    except AuthNeeded:
        raise
    except Exception as e:                          # noqa: BLE001
        tag["fail_streak"] = int(tag.get("fail_streak") or 0) + 1
        msg = f"{type(e).__name__}: {e}"
        store.add_event(con, tag["id"], "fail", f"Không đọc được {tag['name']}", msg)
        con.execute("INSERT INTO checks(fetched_at, tag_id, ok, n_reports, newest_ts, state,"
                    " message, took_ms) VALUES(?,?,?,?,?,?,?,?)",
                    (now, tag["id"], 0, 0, 0, tag.get("state", "unknown"), msg,
                     int((time.time() - t0) * 1000)))
        alerts = []
        need = int(cfg.get("alert_after_failures") or 0)
        if need and tag["fail_streak"] == need:
            alerts.append({
                "kind": "fail",
                "title": f"Không đọc được {tag['name']}",
                "body": f"{tag['fail_streak']} lượt liên tiếp thất bại. Lý do gần nhất: {msg}",
                "url": None,
            })
        return {"ok": False, "message": msg, "state": tag.get("state", "unknown")}, alerts

    tag["fail_streak"] = 0
    res = zones.evaluate(cfg, con, tag, reports, now=now)
    alerts = list(res["alerts"])
    stale = zones.check_stale(cfg, tag, now=now)
    if stale:
        alerts.append(stale)
    con.execute("INSERT INTO checks(fetched_at, tag_id, ok, n_reports, newest_ts, state,"
                " message, took_ms) VALUES(?,?,?,?,?,?,?,?)",
                (now, tag["id"], 1, len(reports), res["newest_ts"], res["state"],
                 res["message"], int((time.time() - t0) * 1000)))
    return {"ok": True, "message": res["message"], "state": res["state"],
            "reports": len(reports)}, alerts


@api
def run_cycle(only_tag=None, outside_only=False):
    """Một lượt đọc đầy đủ. Kotlin gọi từ việc chạy nền hoặc khi bấm nút.

    outside_only=True là lượt đọc nhanh: chỉ đọc lại những thẻ đang ngoài vùng.
    Trả về JSON, trong đó "alerts" là các thông báo Kotlin cần bắn lên, còn
    "any_outside"/"outside_interval_minutes" để Kotlin quyết định lịch đọc nhanh.
    """
    cfg = store.load_config()
    try:
        out_iv = int(cfg.get("outside_interval_minutes") or 5)
    except (TypeError, ValueError):
        out_iv = 5
    out_iv = max(2, out_iv)   # sàn 2 phút: dưới nữa gần như gọi API Google liên tục
    enabled = [t for t in cfg.get("tags", []) if t.get("enabled")]
    tags = enabled
    if only_tag:
        tags = [t for t in cfg.get("tags", []) if t.get("id") == only_tag]
    elif outside_only:
        tags = [t for t in enabled if t.get("state") == "outside"]
    if not tags:
        note = "Không còn thẻ nào ngoài vùng." if outside_only else "Chưa bật theo dõi thẻ nào."
        return _ok(results=[], alerts=[], note=note,
                   any_outside=any(t.get("state") == "outside" for t in enabled),
                   outside_interval_minutes=out_iv)

    try:
        _require_auth()
    except AuthNeeded as e:
        con = store.db()
        with con:
            store.add_event(con, "", "auth", "Cần đăng nhập lại", str(e))
        con.close()
        return json.dumps({"ok": False, "code": "auth", "error": str(e), "alerts": [{
            "kind": "auth", "title": "Cần đăng nhập lại",
            "body": str(e), "url": None,
        }]}, ensure_ascii=False)

    now = int(time.time())
    con = store.db()
    results, alerts = [], []
    auth_failed = False
    gap = float(cfg.get("gap_seconds") or 15)

    # Android dừng việc chạy nền sau khoảng 10 phút. Nhiều thẻ thì một lượt
    # không đọc hết được, nên đọc xoay vòng: lượt sau bắt đầu từ chỗ còn dở.
    budget = float(cfg.get("cycle_budget_seconds") or 420)
    deadline = time.time() + budget
    skipped = []
    if not only_tag and len(tags) > 1:
        cursor = store.kv_get(con, "cycle_cursor", 0) or 0
        start = next((i for i, t in enumerate(tags) if t["id"] == cursor), 0) \
            if isinstance(cursor, str) else 0
        tags = tags[start:] + tags[:start]

    try:
        for i, tag in enumerate(tags):
            if i and time.time() > deadline:
                skipped = [t["id"] for t in tags[i:]]
                store.kv_set(con, "cycle_cursor", tag["id"])
                log(f"Hết giờ cho một lượt, còn {len(skipped)} thẻ để lượt sau", "warn")
                break
            if i:
                time.sleep(gap)             # giãn cách, đừng gọi dồn
            try:
                res, al = _run_one(cfg, con, tag, now)
            except AuthNeeded as e:
                # Lỗi đăng nhập thì dừng hẳn lượt này, không thử thẻ còn lại.
                store.add_event(con, tag["id"], "auth", "Cần đăng nhập lại", str(e))
                alerts.append({"kind": "auth", "title": "Cần đăng nhập lại",
                               "body": str(e), "url": None})
                results.append({"id": tag["id"], "name": tag["name"], "ok": False,
                                "message": str(e), "state": tag.get("state", "unknown")})
                auth_failed = True
                break
            res.update(id=tag["id"], name=tag["name"])
            results.append(res)
            for a in al:
                a["tag_id"] = tag["id"]
                a["tag_name"] = tag["name"]
                store.add_event(con, tag["id"], a["kind"], a["title"], a["body"],
                                lat=a.get("lat"), lon=a.get("lon"),
                                distance_m=a.get("distance_m"))
            alerts.extend(al)
        else:
            if not only_tag:
                store.kv_set(con, "cycle_cursor", 0)
        store.kv_set(con, "last_cycle", now)
        store.trim(con, max_age_days=cfg.get("history_days"))
    finally:
        # Chốt sổ kể cả khi vòng lặp hỏng giữa chừng, để không mất dữ liệu đã đọc.
        try:
            con.commit()
        except Exception:                           # noqa: BLE001
            pass
        con.close()
    store.save_config(cfg)
    # Chỉ bật vòng đọc nhanh cho thẻ đang ngoài vùng VÀ còn báo tin gần đây. Thẻ im
    # lâu hơn ngưỡng mất tin (hết pin/mất sóng) thì lùi về nhịp thường, khỏi gọi
    # Google vô tận. Lỗi đăng nhập giữa lượt cũng dừng vòng nhanh (để khỏi bắn
    # thông báo "đăng nhập lại" mỗi vài phút); nhịp thường vẫn thử lại.
    stale_s = float(cfg.get("stale_hours") or 0) * 3600
    any_outside = (not auth_failed) and any(
        t.get("state") == "outside"
        and (stale_s <= 0 or (now - (t.get("last_seen_ts") or 0)) < stale_s)
        for t in cfg.get("tags", []) if t.get("enabled"))
    log(f"Xong một lượt: {len(results)} thẻ, {len(alerts)} cảnh báo"
        + (f", hoãn {len(skipped)} thẻ sang lượt sau" if skipped else "")
        + (", còn thẻ ngoài vùng" if any_outside else ""))
    return _ok(results=results, alerts=alerts, at=now, skipped=skipped,
               any_outside=any_outside, outside_interval_minutes=out_iv)


# ================================================================== dữ liệu cho giao diện

@api
def snapshot():
    """Mọi thứ giao diện cần để vẽ màn hình chính."""
    cfg = store.load_config()
    con = store.db()
    try:
        last_cycle = store.kv_get(con, "last_cycle", 0)
        events = [dict(zip(("at", "tag_id", "kind", "ts", "lat", "lon", "distance_m",
                            "title", "message"), r))
                  for r in con.execute(
                      "SELECT at, tag_id, kind, ts, lat, lon, distance_m, title, message"
                      " FROM events ORDER BY at DESC LIMIT 60")]
        checks = [dict(zip(("fetched_at", "tag_id", "ok", "n_reports", "state",
                            "message", "took_ms"), r))
                  for r in con.execute(
                      "SELECT fetched_at, tag_id, ok, n_reports, state, message, took_ms"
                      " FROM checks ORDER BY fetched_at DESC LIMIT 40")]
    finally:
        con.close()
    st = _auth_state()
    st["ready"] = bool(st["aas_token"] and st["username"] and st["shared_key"])
    st["fcm_alive"] = _Fcm.alive()
    return _ok(tags=cfg.get("tags", []),
               settings={k: cfg.get(k) for k in store.DEFAULTS if k != "tags"},
               auth=st, last_cycle=last_cycle, events=events, checks=checks,
               throttle_wait=round(_Throttle.blocked_for()),
               now=int(time.time()))


@api
def history(tag_id, limit=200):
    con = store.db()
    try:
        rows = con.execute(
            "SELECT ts, lat, lon, accuracy, own, status, semantic, distance_m, zone_state"
            " FROM locations WHERE tag_id=? ORDER BY ts DESC LIMIT ?",
            (tag_id, int(limit))).fetchall()
    finally:
        con.close()
    cols = ("ts", "lat", "lon", "accuracy", "own", "status", "semantic",
            "distance_m", "zone_state")
    return _ok(points=[dict(zip(cols, r)) for r in rows])


@api
def track(tag_id, hours=72):
    """Các điểm CÓ toạ độ trong N giờ gần nhất, xếp cũ→mới để vẽ hành trình.

    Khác `history` (danh sách mới→cũ, có cả điểm chỉ-có-tên): ở đây chỉ lấy điểm vẽ
    được lên bản đồ và theo chiều thời gian để nối thành đường đi.
    """
    hours = float(hours or 72)
    since = int(time.time() - hours * 3600)
    con = store.db()
    try:
        rows = con.execute(
            "SELECT ts, lat, lon, accuracy, own, status, zone_state, semantic, distance_m"
            " FROM locations WHERE tag_id=? AND ts>=? AND lat IS NOT NULL AND lon IS NOT NULL"
            " ORDER BY ts ASC",
            (tag_id, since)).fetchall()
    finally:
        con.close()
    cols = ("ts", "lat", "lon", "accuracy", "own", "status", "zone_state", "semantic", "distance_m")
    return _ok(points=[dict(zip(cols, r)) for r in rows], hours=hours, since=since)


@api
def diagnostics():
    with _LOG_LOCK:
        lines = list(_LOG[-150:])
    s = _secrets()
    return _ok(log=lines,
               python=sys.version.split()[0],
               fcm_alive=_Fcm.alive(),
               fcm_started=_Fcm._started,
               has_fcm_creds=bool(s.get("fcm_credentials")),
               throttle_wait=round(_Throttle.blocked_for()),
               data_dir=store._DIR)


@api
def self_test():
    """Tự kiểm phần không cần tài khoản: gói, giải mã, đăng ký thiết bị."""
    out = []

    def step(name, fn):
        t0 = time.time()
        try:
            detail = fn() or ""
            out.append({"name": name, "ok": True, "detail": str(detail),
                        "ms": int((time.time() - t0) * 1000)})
        except Exception as e:                      # noqa: BLE001
            out.append({"name": name, "ok": False,
                        "detail": f"{type(e).__name__}: {e}",
                        "ms": int((time.time() - t0) * 1000)})

    def packages():
        import cryptography, ecdsa, google.protobuf, gpsoauth  # noqa: F401
        from Cryptodome.Cipher import AES  # noqa: F401
        return f"cryptography {cryptography.__version__}, protobuf {google.protobuf.__version__}"

    def crypto():
        import secrets as pysecrets
        from FMDNCrypto.eid_generator import generate_eid
        from FMDNCrypto.foreign_tracker_cryptor import encrypt, decrypt
        ik = pysecrets.token_bytes(32)
        payload = bytes.fromhex("0d41b0c6ff158d4d5a3f1800")
        ts = int(time.time()) // 1024 * 1024
        blob, sx = encrypt(payload, pysecrets.token_bytes(32), generate_eid(ik, ts))
        assert decrypt(ik, blob, sx, ts) == payload
        return "giải mã khớp"

    def zone_math():
        cfg = dict(store.DEFAULTS)
        tag = store._fill_tag({"id": "t", "name": "Thẻ thử",
                               "zone": {"name": "Nhà", "lat": 10.7769,
                                        "lon": 106.7009, "radius_m": 150}})
        con = store.db()
        try:
            r = zones.evaluate(cfg, con, tag,
                               [{"ts": int(time.time()), "lat": 10.79, "lon": 106.7009,
                                 "accuracy": 20.0, "own": False, "status": "OK",
                                 "semantic": ""}])
            con.execute("DELETE FROM locations WHERE tag_id='t'")
            con.commit()
        finally:
            con.close()
        assert r["state"] == "outside" and r["alerts"], r
        return r["message"]

    def device():
        return f"android_id {_Fcm.android_id()}"

    step("Nạp các gói phụ thuộc", packages)
    step("Mật mã FMDN (SECP160r1, AES-EAX)", crypto)
    step("Xét vùng an toàn và phát cảnh báo", zone_math)
    step("Đăng ký thiết bị với Google (lấy android_id)", device)
    return _ok(steps=out, passed=sum(1 for s in out if s["ok"]), total=len(out))
