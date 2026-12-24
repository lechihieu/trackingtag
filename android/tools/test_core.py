#!/usr/bin/env python3
"""Kiểm lõi app mà không cần mạng: giả phần gọi Google, chạy thật phần còn lại."""
import json
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(ROOT, "..", "app", "src", "main", "python")))

import core    # noqa: E402
import store   # noqa: E402
import zones   # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'ĐẠT ' if cond else 'HỎNG'} {name}" + (f"  — {detail}" if detail else ""))


def jj(s):
    return json.loads(s)


# ------------------------------------------------------------------ chuẩn bị
DIR = tempfile.mkdtemp(prefix="ft_test_")
core.init(DIR)
print(f"Thư mục thử: {DIR}\n")

NOW = int(time.time())
HOME = (10.7769, 106.7009)


def seed(zone_radius=150, state="unknown", **extra):
    cfg = store.load_config()
    t = store._fill_tag({
        "id": "TAG1", "name": "Chìa khoá", "enabled": True, "state": state,
        "zone": {"name": "Nhà", "lat": HOME[0], "lon": HOME[1], "radius_m": zone_radius},
    })
    t.update(extra)
    cfg["tags"] = [t]
    store.save_config(cfg)
    return cfg


def report(lat, lon, acc=20.0, ts=None, own=False, semantic=""):
    return {"ts": ts or NOW, "lat": lat, "lon": lon, "accuracy": acc, "alt": 0.0,
            "own": own, "status": "OK", "semantic": semantic}


def fresh_db():
    p = store.path("tracker.db")
    if os.path.exists(p):
        os.remove(p)


# ================================================================== 1. chưa đăng nhập
print("1. Khi chưa đăng nhập")
seed()
r = jj(core.run_cycle())
check("run_cycle báo cần đăng nhập", r.get("ok") is False and r.get("code") == "auth", r.get("error", "")[:60])
check("có cảnh báo đăng nhập kèm theo",
      bool(r.get("alerts")) and r["alerts"][0]["kind"] == "auth")
check("cảnh báo đủ trường cho Kotlin",
      all(k in r["alerts"][0] for k in ("kind", "title", "body", "url")))
r = jj(core.refresh_tags())
check("refresh_tags báo cần đăng nhập", r.get("ok") is False and r.get("code") == "auth")
r = jj(core.snapshot())
check("snapshot vẫn chạy khi chưa đăng nhập", r.get("ok") and not r["auth"]["ready"])
r = jj(core.import_secrets(json.dumps({"username": "x@y.z"})))
check("import_secrets chặn dữ liệu thiếu", r.get("ok") is False)

# ================================================================== 2. xét vùng
print("\n2. Xét vùng an toàn")
fresh_db()
cfg = seed(150, state="inside")
con = store.db()
tag = cfg["tags"][0]

r = zones.evaluate(cfg, con, tag, [report(*HOME, acc=15, ts=NOW)])
check("ở tâm vùng → trong vùng", r["state"] == "inside" and not r["alerts"], r["message"])

r = zones.evaluate(cfg, con, tag, [report(10.79, 106.7009, acc=20, ts=NOW + 60)])
check("ra xa 1,4 km → ngoài vùng + cảnh báo",
      r["state"] == "outside" and len(r["alerts"]) == 1, r["message"])
check("cảnh báo đúng loại và có link bản đồ",
      r["alerts"][0]["kind"] == "outside" and "maps" in (r["alerts"][0]["url"] or ""))

r = zones.evaluate(cfg, con, tag, [report(10.7783, 106.7009, acc=120, ts=NOW + 120)])
check("sai số lớn phủ mép vùng → chưa chắc, giữ trạng thái",
      r["state"] == "outside" and not r["alerts"], r["message"])

r = zones.evaluate(cfg, con, tag, [report(*HOME, acc=15, ts=NOW + 180)])
check("về lại vùng → báo đã về",
      r["state"] == "inside" and r["alerts"] and r["alerts"][0]["kind"] == "inside")

r = zones.evaluate(cfg, con, tag, [report(*HOME, acc=15, ts=NOW + 100)])
check("báo cáo cũ hơn lần xét trước → không kết luận lại",
      not r["alerts"] and "Không có vị trí mới" in r["message"])

tag["state"] = "outside"
tag["last_alert_at"] = NOW
tag["last_eval_ts"] = 0
cfg["remind_every_minutes"] = 60
r = zones.evaluate(cfg, con, tag, [report(10.79, 106.7009, acc=20, ts=NOW + 300)])
check("vẫn ngoài vùng, chưa tới giờ nhắc → không nhắc", not r["alerts"], r["message"])

tag["last_alert_at"] = NOW - 3600 * 2
tag["last_eval_ts"] = 0
r = zones.evaluate(cfg, con, tag, [report(10.79, 106.7009, acc=20, ts=NOW + 400)])
check("quá giờ nhắc → nhắc lại",
      r["alerts"] and r["alerts"][0]["kind"] == "outside_remind")

tag["zone"] = None
r = zones.evaluate(cfg, con, tag, [report(*HOME, ts=NOW + 500)])
check("thẻ chưa đặt vùng → không cảnh báo", r["state"] == "unknown" and not r["alerts"])

tag["zone"] = {"name": "Nhà", "lat": HOME[0], "lon": HOME[1], "radius_m": 150}
r = zones.evaluate(cfg, con, tag, [{"ts": NOW + 600, "lat": None, "lon": None,
                                    "accuracy": None, "own": None, "status": "SEMANTIC",
                                    "semantic": "Gần nhà"}])
check("chỉ có vị trí mô tả → giữ trạng thái, không cảnh báo",
      not r["alerts"] and "Gần nhà" in r["message"], r["message"])

tag["last_seen_ts"] = NOW - 3600 * 10
tag["stale_alerted"] = 0
s = zones.check_stale(cfg, tag, now=NOW)
check("10 giờ không tin → cảnh báo mất tin", s and s["kind"] == "stale")
check("không nhắc mất tin hai lần", zones.check_stale(cfg, tag, now=NOW) is None)

con.commit()
con.close()

# ================================================================== 3. giả Google
print("\n3. Một lượt đọc đầy đủ (giả phần gọi Google)")
fresh_db()

core._secret_set("aas_token", "x" * 40)
core._secret_set("username", "thu@example.com")
core._secret_set("shared_key", "ab" * 16)

FAKE = {"reports": None, "raise": None, "calls": 0}


def fake_locate(canonic_id, timeout, as_android=True, limit=20):
    FAKE["calls"] += 1
    if FAKE["raise"]:
        raise FAKE["raise"]
    return FAKE["reports"]


core._locate = fake_locate
cfg = seed(150, state="inside")
cfg["gap_seconds"] = 0
store.save_config(cfg)

FAKE["reports"] = [report(*HOME, acc=12, ts=NOW)]
r = jj(core.run_cycle())
check("lượt đọc chạy xong", r.get("ok") and len(r["results"]) == 1, r.get("results", [{}])[0].get("message", ""))
check("trong vùng thì không cảnh báo", not r["alerts"])

FAKE["reports"] = [report(10.80, 106.7009, acc=25, ts=NOW + 60)]
r = jj(core.run_cycle())
check("ra khỏi vùng → có cảnh báo", len(r["alerts"]) == 1 and r["alerts"][0]["kind"] == "outside")
check("cảnh báo có tên thẻ cho Kotlin",
      r["alerts"][0].get("tag_name") == "Chìa khoá" and r["alerts"][0].get("tag_id") == "TAG1")

r = jj(core.snapshot())
check("trạng thái lưu lại được", r["tags"][0]["state"] == "outside")
check("khoảng cách lưu lại được", r["tags"][0]["last_distance_m"] > 2000)
check("ghi nhật ký cảnh báo", any(e["kind"] == "outside" for e in r["events"]))
check("ghi nhật ký lượt đọc", len(r["checks"]) >= 2)

h = jj(core.history("TAG1", 50))
check("lịch sử có điểm", len(h["points"]) >= 2, f"{len(h['points'])} điểm")
check("lịch sử có khoảng cách và trạng thái",
      h["points"][0]["distance_m"] is not None and h["points"][0]["zone_state"] in ("inside", "outside"))

# lỗi đọc liên tiếp
FAKE["raise"] = TimeoutError("thẻ không trả lời")
jj(core.run_cycle()); jj(core.run_cycle())
r = jj(core.run_cycle())
check("3 lượt hỏng liên tiếp → cảnh báo không đọc được",
      any(a["kind"] == "fail" for a in r["alerts"]))
check("đếm số lượt hỏng", jj(core.snapshot())["tags"][0]["fail_streak"] == 3)

FAKE["raise"] = None
FAKE["reports"] = [report(*HOME, acc=12, ts=NOW + 1000)]
r = jj(core.run_cycle())
check("đọc lại được → xoá bộ đếm hỏng", jj(core.snapshot())["tags"][0]["fail_streak"] == 0)
check("về vùng → báo đã về", any(a["kind"] == "inside" for a in r["alerts"]))

# lỗi đăng nhập giữa chừng thì dừng hẳn
FAKE["raise"] = core.AuthNeeded("token hết hạn")
r = jj(core.run_cycle())
check("gặp lỗi đăng nhập thì dừng và báo",
      any(a["kind"] == "auth" for a in r["alerts"]))
FAKE["raise"] = None

# ================================================================== 4. sửa thẻ, vùng
print("\n4. Sửa thẻ và vùng")
r = jj(core.set_tag("TAG1", json.dumps({"zone": {"name": "Cơ quan", "lat": 10.80,
                                                 "lon": 106.71, "radius_m": 300}})))
check("đổi vùng xong", r["ok"] and r["tag"]["zone"]["name"] == "Cơ quan")
check("đổi vùng thì bỏ trạng thái cũ", r["tag"]["state"] == "unknown" and r["tag"]["last_eval_ts"] == 0)
check("tính lại khoảng cách theo vùng mới", r["tag"]["last_distance_m"] > 1000)

r = jj(core.set_tag("TAG1", json.dumps({"enabled": False})))
check("tắt theo dõi một thẻ", r["tag"]["enabled"] is False)
r = jj(core.run_cycle())
check("thẻ đã tắt thì bỏ qua", r.get("note", "").startswith("Chưa bật"))
r = jj(core.run_cycle("TAG1"))
check("vẫn đọc được thẻ đã tắt khi bấm tay", len(r.get("results", [])) == 1)

r = jj(core.set_tag("KHONG-CO", json.dumps({"enabled": True})))
check("sửa thẻ không tồn tại → báo lỗi, không sập", r.get("ok") is False)

r = jj(core.set_settings(json.dumps({"interval_minutes": 45, "linh_tinh": 9})))
check("đổi cài đặt hợp lệ", r["settings"]["interval_minutes"] == 45)
check("bỏ qua cài đặt lạ", "linh_tinh" not in r["settings"])

r = jj(core.remove_tag("TAG1"))
check("xoá thẻ", r["ok"] and not jj(core.snapshot())["tags"])
check("xoá luôn lịch sử của thẻ", not jj(core.history("TAG1"))["points"])

# ================================================================== 4b. nhiều thẻ, hết giờ
print("\n4b. Nhiều thẻ và hạn mức thời gian một lượt")
fresh_db()
cfg = store.load_config()
cfg["tags"] = [store._fill_tag({
    "id": f"T{i}", "name": f"Thẻ {i}", "enabled": True,
    "zone": {"name": "Nhà", "lat": HOME[0], "lon": HOME[1], "radius_m": 150},
}) for i in range(5)]
cfg["gap_seconds"] = 0
cfg["cycle_budget_seconds"] = 420
store.save_config(cfg)

ORDER = []


def slow_locate(canonic_id, timeout, as_android=True, limit=20):
    ORDER.append(canonic_id)
    return [report(*HOME, acc=10, ts=NOW + len(ORDER))]


core._locate = slow_locate
r = jj(core.run_cycle())
check("đủ giờ thì đọc hết 5 thẻ", len(r["results"]) == 5 and not r["skipped"])

# Ép hết giờ ngay sau thẻ đầu
cfg = store.load_config(); cfg["cycle_budget_seconds"] = -1; store.save_config(cfg)
ORDER.clear()
r = jj(core.run_cycle())
check("hết giờ thì dừng sớm", len(r["results"]) == 1 and len(r["skipped"]) == 4,
      f"đọc {len(r['results'])}, hoãn {len(r['skipped'])}")
first_round = list(ORDER)
ORDER.clear()
r2 = jj(core.run_cycle())
check("lượt sau bắt đầu từ thẻ còn dở",
      ORDER and ORDER[0] != first_round[0] and ORDER[0] == first_round[0].replace(
          first_round[0][1:], str(int(first_round[0][1:]) + 1)),
      f"lượt trước {first_round}, lượt này {ORDER}")

cfg = store.load_config(); cfg["cycle_budget_seconds"] = 420; store.save_config(cfg)
for t in cfg["tags"]:
    core.remove_tag(t["id"])
core._locate = fake_locate
FAKE["raise"] = None

# ================================================================== 5. nhịp gọi
print("\n5. Giữ nhịp gọi")
core._Throttle._stamps = []
core._Throttle._blocked_until = 0
t0 = time.time()
for _ in range(5):
    core._Throttle.wait(100)
check("dưới trần thì không chờ", time.time() - t0 < 0.3)
core._Throttle.back_off(2)
check("bị 429 thì có nghỉ", core._Throttle.blocked_for() > 1)
core._Throttle._blocked_until = 0

# ================================================================== 6. đăng xuất
print("\n6. Đăng xuất")
r = jj(core.sign_out(False))
check("đăng xuất xong", r["ok"])
check("đã xoá token", not jj(core.auth_status())["aas_token"])
check("lõi vẫn chạy sau khi đăng xuất", jj(core.snapshot())["ok"])

# ================================================================== 7. chống báo cáo rác (lỗi 1000km)
print("\n7. Chống báo cáo rác và không kéo lùi vị trí")

# (a) toạ độ (0,0) rác không được chọn làm vị trí
fresh_db()
cfg = seed(150, state="inside")
con = store.db()
tag = cfg["tags"][0]
zones.evaluate(cfg, con, tag, [report(*HOME, ts=NOW)])
zones.evaluate(cfg, con, tag, [report(0.0, 0.0, ts=NOW + 60)])
check("bỏ toạ độ (0,0) rác → giữ vị trí cũ",
      abs((tag["last_lat"] or 0) - HOME[0]) < 1e-6)

# (b) toạ độ ngoài miền (lat > 90) bị loại
zones.evaluate(cfg, con, tag, [report(999.0, 106.7, ts=NOW + 70)])
check("bỏ toạ độ ngoài miền → giữ vị trí cũ",
      abs((tag["last_lat"] or 0) - HOME[0]) < 1e-6)

# (c) gói chỉ có điểm CŨ hơn điểm đã lưu → không kéo ghim về chỗ cũ ở xa
fresh_db()
cfg = seed(150, state="inside")
con = store.db()
tag = cfg["tags"][0]
zones.evaluate(cfg, con, tag, [report(*HOME, ts=NOW + 200)])
before = tag["last_lat"]
r = zones.evaluate(cfg, con, tag, [report(21.028, 105.834, ts=NOW + 100)])  # Hà Nội, ts cũ hơn
check("gói chỉ có điểm cũ hơn → không kéo ghim lùi về điểm xa",
      abs(tag["last_lat"] - before) < 1e-6 and "Giữ vị trí đang hiện" in r["message"])

# (d) thẻ thật sự đi xa (điểm MỚI hợp lệ) vẫn được nhận — không lọc nhầm
r = zones.evaluate(cfg, con, tag, [report(16.047, 108.206, ts=NOW + 7200)])  # Đà Nẵng, ts mới
check("thẻ đi xa thật (điểm mới hợp lệ) → vẫn cập nhật, không coi là rác",
      abs(tag["last_lat"] - 16.047) < 1e-6 and tag["state"] == "outside")

# (e) mốc ts bị đầu độc bởi giá trị tương lai → tự chữa, báo cáo thật lại nhận được
fresh_db()
cfg = seed(150, state="inside")
con = store.db()
tag = cfg["tags"][0]
tag["last_seen_ts"] = NOW + 10 ** 9
tag["last_eval_ts"] = NOW + 10 ** 9
zones.evaluate(cfg, con, tag, [report(*HOME, ts=NOW + 300)])
check("mốc ts tương lai bị đầu độc → tự chữa",
      tag["last_seen_ts"] < NOW + 10 ** 8 and abs(tag["last_lat"] - HOME[0]) < 1e-6)

# (f) hoà mốc thời gian → báo cáo own (máy mình) thắng
fresh_db()
cfg = seed(150, state="inside")
con = store.db()
tag = cfg["tags"][0]
zones.evaluate(cfg, con, tag, [
    report(21.028, 105.834, ts=NOW, own=False),   # xa, không own
    report(*HOME, ts=NOW, own=True),              # nhà, own
])
check("hoà mốc thời gian → báo cáo own thắng",
      abs(tag["last_lat"] - HOME[0]) < 1e-6)

# ================================================================== 8. vòng đọc nhanh khi ngoài vùng
print("\n8. Đọc nhanh khi có thẻ ngoài vùng")
fresh_db()
core._secret_set("aas_token", "x" * 40)
core._secret_set("username", "thu@example.com")
core._secret_set("shared_key", "ab" * 16)

cfg = store.load_config()
cfg["tags"] = [
    store._fill_tag({"id": "A", "name": "Thẻ A", "enabled": True, "state": "inside",
                     "zone": {"name": "Nhà", "lat": HOME[0], "lon": HOME[1], "radius_m": 150}}),
    store._fill_tag({"id": "B", "name": "Thẻ B", "enabled": True, "state": "inside",
                     "zone": {"name": "Nhà", "lat": HOME[0], "lon": HOME[1], "radius_m": 150}}),
]
cfg["gap_seconds"] = 0.01   # 0 bị coi là "dùng mặc định 15s"; đặt số nhỏ cho test chạy nhanh
store.save_config(cfg)

POS = {"A": [report(*HOME, acc=10, ts=NOW + 1)],
       "B": [report(*HOME, acc=10, ts=NOW + 1)]}
CALLED = []


def pos_locate(canonic_id, timeout, as_android=True, limit=20):
    CALLED.append(canonic_id)
    return POS.get(canonic_id, [])


core._locate = pos_locate

r = jj(core.run_cycle())
check("mặc định chu kỳ đọc nhanh là 5 phút", r.get("outside_interval_minutes") == 5)
check("ai cũng trong vùng → any_outside False", r.get("any_outside") is False)

POS["A"] = [report(10.80, 106.7009, acc=20, ts=NOW + 120)]   # ~2,6 km, ra ngoài
r = jj(core.run_cycle())
check("A ra ngoài → any_outside True", r.get("any_outside") is True)

CALLED.clear()
r = jj(core.run_cycle(outside_only=True))
check("vòng nhanh chỉ đọc lại thẻ đang ngoài vùng", CALLED == ["A"], f"đã gọi {CALLED}")
check("vòng nhanh vẫn giữ any_outside True", r.get("any_outside") is True)

POS["A"] = [report(*HOME, acc=10, ts=NOW + 240)]             # A về vùng
r = jj(core.run_cycle(outside_only=True))
check("A về vùng → any_outside False", r.get("any_outside") is False)
check("A về vùng → báo đã về", any(a["kind"] == "inside" for a in r["alerts"]))

CALLED.clear()
r = jj(core.run_cycle(outside_only=True))
check("vòng nhanh khi không còn thẻ ngoài vùng → rỗng, báo đúng",
      r.get("any_outside") is False and not r.get("results") and "Không còn thẻ" in r.get("note", ""))
check("vòng nhanh rỗng thì không gọi Google", CALLED == [])

jj(core.set_settings(json.dumps({"outside_interval_minutes": 3})))
check("đổi chu kỳ đọc nhanh được", jj(core.run_cycle()).get("outside_interval_minutes") == 3)
jj(core.set_settings(json.dumps({"outside_interval_minutes": -9})))
check("số âm → kẹp còn tối thiểu 2", jj(core.run_cycle()).get("outside_interval_minutes") == 2)

# config bị sửa tay thành chuỗi → không được làm sập mọi lượt đọc, về mặc định 5
jj(core.set_settings(json.dumps({"outside_interval_minutes": "abc"})))
r = jj(core.run_cycle())
check("config hỏng (chuỗi) → không sập, về mặc định 5",
      r.get("ok") and r.get("outside_interval_minutes") == 5)
jj(core.set_settings(json.dumps({"outside_interval_minutes": 5})))

# thẻ ngoài vùng nhưng MẤT TIN lâu (hết pin/mất sóng) → lùi về nhịp thường (any_outside False)
cfg = store.load_config()
cfg["stale_hours"] = 6
for t in cfg["tags"]:
    if t["id"] == "A":
        t["state"] = "outside"; t["last_seen_ts"] = NOW - 7 * 3600   # 7h > 6h
store.save_config(cfg)
POS["A"] = []
r = jj(core.run_cycle(outside_only=True))
check("thẻ ngoài vùng nhưng mất tin lâu → lùi nhịp (any_outside False)",
      r.get("any_outside") is False)

# thẻ ngoài vùng CÒN tin gần đây → vẫn bám nhịp nhanh (any_outside True)
cfg = store.load_config()
for t in cfg["tags"]:
    if t["id"] == "A":
        t["state"] = "outside"; t["last_seen_ts"] = NOW - 60
store.save_config(cfg)
POS["A"] = [report(10.80, 106.7009, acc=20, ts=NOW + 500)]
r = jj(core.run_cycle(outside_only=True))
check("thẻ ngoài vùng còn tin mới → vẫn bám nhịp nhanh (any_outside True)",
      r.get("any_outside") is True)

# lỗi đăng nhập giữa lượt → dừng vòng nhanh (khỏi bắn thông báo mỗi vài phút)
_saved_locate = core._locate


def auth_locate(canonic_id, timeout, as_android=True, limit=20):
    raise core.AuthNeeded("token hết hạn giữa lượt")


core._locate = auth_locate
r = jj(core.run_cycle())
check("lỗi đăng nhập giữa lượt → any_outside False + có cảnh báo auth",
      r.get("any_outside") is False and any(a["kind"] == "auth" for a in r.get("alerts", [])))
core._locate = _saved_locate

for t in list(jj(core.snapshot())["tags"]):
    core.remove_tag(t["id"])

# ================================================================== tổng kết
print(f"\n{'=' * 52}\n{len(PASS)}/{len(PASS) + len(FAIL)} đạt")
if FAIL:
    print("HỎNG:")
    for f in FAIL:
        print("  -", f)
shutil.rmtree(DIR, ignore_errors=True)
sys.exit(1 if FAIL else 0)
