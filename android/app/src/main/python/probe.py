"""Phép thử giai đoạn 0, chạy ngay trên điện thoại.

Mục đích: xác nhận lõi Python của công cụ theo dõi thẻ chạy được bên trong app
Android, với đúng các phiên bản thư viện mà Chaquopy cung cấp.
Không gọi mạng, không cần đăng nhập Google.
"""
import hashlib
import os
import secrets
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
GFMT = os.path.join(HERE, "gfmt")
if GFMT not in sys.path:
    sys.path.insert(0, GFMT)

os.environ.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION", "python")

lines = []


def say(s=""):
    lines.append(s)


def check(name, fn):
    try:
        fn()
        say(f"ĐẠT   {name}")
        return True
    except Exception as e:
        say(f"HỎNG  {name}")
        say(f"      {type(e).__name__}: {e}")
        for ln in traceback.format_exc().splitlines()[-4:]:
            say(f"      {ln}")
        return False


def run():
    del lines[:]
    say("PHÉP THỬ LÕI PYTHON TRONG APP ANDROID")
    say("=" * 42)
    say(f"Python {sys.version.split()[0]}")

    passed = 0
    total = 0

    # --- 1. Các gói nền có nạp được không
    def t_imports():
        import cryptography
        import Cryptodome
        import ecdsa
        import google.protobuf
        import pyscrypt
        import requests
        import httpx
        import aiohttp
        import http_ece
        import gpsoauth
        from google.protobuf.internal import api_implementation
        say(f"      cryptography {cryptography.__version__}, "
            f"protobuf {google.protobuf.__version__} ({api_implementation.Type()})")
        say(f"      pycryptodomex {Cryptodome.__version__}, ecdsa {ecdsa.__version__}")

    total += 1
    passed += check("Nạp các gói phụ thuộc", t_imports)

    # --- 2. Nạp thư viện Find Hub mà không cần Chrome
    def t_lib_imports():
        from NovaApi.ListDevices.nbe_list_devices import request_device_list   # noqa
        from NovaApi.ExecuteAction.nbe_execute_action import create_action_request  # noqa
        from NovaApi.nova_request import nova_request                          # noqa
        from Auth.fcm_receiver import FcmReceiver                              # noqa
        from NovaApi.ExecuteAction.LocateTracker import decrypt_locations      # noqa
        from ProtoDecoders.decoder import get_canonic_ids                      # noqa
        from Auth.adm_token_retrieval import get_adm_token                     # noqa
        from SpotApi.GetEidInfoForE2eeDevices.get_owner_key import get_owner_key  # noqa
        from KeyBackup.shared_key_retrieval import get_shared_key              # noqa

    total += 1
    passed += check("Nạp thư viện Find Hub (không cần Chrome)", t_lib_imports)

    # --- 3. Dựng gói yêu cầu định vị, tự nhận là thiết bị Android
    def t_request():
        import binascii
        from NovaApi.ExecuteAction.nbe_execute_action import (
            create_action_request, serialize_action_request)
        from ProtoDecoders import DeviceUpdate_pb2 as D
        req = create_action_request("canonic-thu", "fcm-thu", request_uuid="uuid-thu")
        req.action.locateTracker.lastHighTrafficEnablingTime.seconds = 1732120060
        req.action.locateTracker.contributorType = D.SpotContributorType.FMDN_ALL_LOCATIONS
        req.requestMetadata.type = D.DeviceType.ANDROID_DEVICE
        back = D.ExecuteActionRequest()
        back.ParseFromString(binascii.unhexlify(serialize_action_request(req)))
        assert back.requestMetadata.type == D.DeviceType.ANDROID_DEVICE
        assert back.scope.type == D.DeviceType.SPOT_DEVICE
        assert back.action.HasField("locateTracker")

    total += 1
    passed += check("Dựng yêu cầu định vị (kiểu ANDROID_DEVICE)", t_request)

    # --- 4. Giải mã báo cáo của mạng Find Hub
    def t_fmdn():
        from FMDNCrypto.eid_generator import generate_eid, ROTATION_PERIOD
        from FMDNCrypto.foreign_tracker_cryptor import encrypt, decrypt
        ik = secrets.token_bytes(32)
        msg = bytes.fromhex("0d41b0c6ff158d4d5a3f1800")
        for i in (0, 7, 4096):
            ts = i * ROTATION_PERIOD
            blob, sx = encrypt(msg, secrets.token_bytes(32), generate_eid(ik, ts))
            assert decrypt(ik, blob, sx, ts) == msg

    total += 1
    passed += check("Giải mã báo cáo mạng Find Hub (SECP160r1, AES-EAX)", t_fmdn)

    # --- 5. Chuỗi khoá: khoá chủ, khoá thẻ, ECDH P-256
    def t_keys():
        from KeyBackup.cloud_key_decryptor import (
            encrypt_aes_gcm, decrypt_owner_key, decrypt_eik, derive_shared_secret,
            derive_key_using_hkdf_sha256, decrypt_aes_gcm_with_derived_key,
            VERSION, SECUREBOX, P256_HKDF_AES_GCM)
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec

        shared = secrets.token_bytes(16)
        owner = secrets.token_bytes(32)
        assert decrypt_owner_key(shared, encrypt_aes_gcm(shared, owner)) == owner

        eik = secrets.token_bytes(32)
        assert decrypt_eik(owner, encrypt_aes_gcm(owner, eik)) == eik

        priv = ec.generate_private_key(ec.SECP256R1())
        jwt_like = priv.private_numbers().private_value.to_bytes(32, "big") + b"\x00" * 32
        peer = ec.generate_private_key(ec.SECP256R1())
        peer_pub = peer.public_key().public_bytes(
            encoding=serialization.Encoding.X962,
            format=serialization.PublicFormat.UncompressedPoint)
        sec = derive_shared_secret(jwt_like, peer_pub)
        assert sec == peer.exchange(ec.ECDH(), priv.public_key())
        derived = derive_key_using_hkdf_sha256(sec, SECUREBOX + VERSION, P256_HKDF_AES_GCM)
        blob = VERSION + peer_pub + encrypt_aes_gcm(derived, b"khoa chia se", b"V1 shared_key")
        assert decrypt_aes_gcm_with_derived_key(blob, jwt_like, b"V1 shared_key", True) == b"khoa chia se"

    total += 1
    passed += check("Chuỗi khoá (AES-GCM, ECDH P-256, HKDF)", t_keys)

    # --- 6. Toàn tuyến: gói DeviceUpdate giả, giải mã, xét vùng, ra cảnh báo
    def t_e2e():
        from ProtoDecoders import Common_pb2, DeviceUpdate_pb2
        from FMDNCrypto.eid_generator import generate_eid
        from FMDNCrypto.foreign_tracker_cryptor import encrypt as fmdn_encrypt
        from KeyBackup.cloud_key_decryptor import encrypt_aes_gcm
        from NovaApi.ExecuteAction.LocateTracker import decrypt_locations as dl

        owner_key = secrets.token_bytes(32)
        identity_key = secrets.token_bytes(32)
        dl.get_owner_key = lambda: owner_key

        home = (10.776900, 106.700900)
        far = (10.790000, 106.700900)   # cách khoảng 1,45 km
        now = int(time.time())

        def loc_bytes(lat, lon):
            p = DeviceUpdate_pb2.Location()
            p.latitude, p.longitude, p.altitude = int(lat * 1e7), int(lon * 1e7), 11
            return p.SerializeToString()

        u = DeviceUpdate_pb2.DeviceUpdate()
        reg = u.deviceMetadata.information.deviceRegistration
        reg.fastPairModelId = "0e1234"
        reg.encryptedUserSecrets.encryptedIdentityKey = encrypt_aes_gcm(owner_key, identity_key)
        reg.encryptedUserSecrets.ownerKeyVersion = 1
        rep = u.deviceMetadata.information.locationInformation.reports.recentLocationAndNetworkLocations

        ts_far = now - 3600
        blob, sx = fmdn_encrypt(loc_bytes(*far), secrets.token_bytes(32),
                                generate_eid(identity_key, ts_far))
        net = rep.networkLocations.add()
        net.status = Common_pb2.Status.CROWDSOURCED
        net.geoLocation.accuracy = 42.0
        net.geoLocation.deviceTimeOffset = ts_far
        net.geoLocation.encryptedReport.publicKeyRandom = sx
        net.geoLocation.encryptedReport.encryptedLocation = blob
        rep.networkLocationTimestamps.add().seconds = ts_far

        own = rep.recentLocation
        own.status = Common_pb2.Status.LAST_KNOWN
        own.geoLocation.accuracy = 15.0
        own.geoLocation.encryptedReport.publicKeyRandom = b""
        own.geoLocation.encryptedReport.encryptedLocation = encrypt_aes_gcm(
            hashlib.sha256(identity_key).digest(), loc_bytes(*home))
        own.geoLocation.encryptedReport.isOwnReport = True
        rep.recentLocationTimestamp.seconds = now - 600

        # giải mã, dùng đúng logic của tracker.py
        identity = dl.retrieve_identity_key(reg)
        results = []
        locs = list(rep.networkLocations) + [rep.recentLocation]
        times = list(rep.networkLocationTimestamps) + [rep.recentLocationTimestamp]
        for lo, t in zip(locs, times):
            r = lo.geoLocation.encryptedReport
            if r.publicKeyRandom == b"":
                plain = dl.decrypt_aes_gcm(hashlib.sha256(identity).digest(), r.encryptedLocation)
            else:
                plain = dl.decrypt(identity, r.encryptedLocation, r.publicKeyRandom,
                                   lo.geoLocation.deviceTimeOffset)
            p = DeviceUpdate_pb2.Location()
            p.ParseFromString(plain)
            results.append((p.latitude / 1e7, p.longitude / 1e7, lo.geoLocation.accuracy))

        assert len(results) == 2, results
        assert abs(results[0][0] - far[0]) < 1e-6, results[0]
        assert abs(results[1][0] - home[0]) < 1e-6, results[1]

        # xét vùng: cùng công thức với tracker.py
        import math

        def dist(a, b, c, d):
            R = 6371008.8
            p1, p2 = math.radians(a), math.radians(c)
            dp, dl_ = p2 - p1, math.radians(d - b)
            x = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl_ / 2) ** 2
            return 2 * R * math.asin(math.sqrt(x))

        radius = 200.0
        d_home = dist(home[0], home[1], results[1][0], results[1][1])
        d_far = dist(home[0], home[1], results[0][0], results[0][1])
        assert d_home <= radius, d_home
        assert d_far - results[0][2] > radius, d_far
        say(f"      báo cáo máy chủ cách tâm {d_home:.0f} m → trong vùng")
        say(f"      báo cáo mạng cách tâm {d_far / 1000:.2f} km → ngoài vùng, phát cảnh báo")

    total += 1
    passed += check("Toàn tuyến: giải mã rồi xét vùng an toàn", t_e2e)

    say("=" * 42)
    say(f"{passed}/{total} đạt")
    say("KẾT LUẬN: lõi Python chạy được trong app Android."
        if passed == total else "KẾT LUẬN: còn điểm chưa chạy, xem phần HỎNG ở trên.")
    return "\n".join(lines)
