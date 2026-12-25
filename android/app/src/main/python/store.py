"""Cấu hình và cơ sở dữ liệu của app Finder Tag.

Mọi thứ ghi được đều nằm trong thư mục riêng của app (getFilesDir), do Kotlin
truyền vào bằng set_dir(). Thư mục mã Python trong APK chỉ đọc, không ghi vào đó.
"""
import json
import os
import sqlite3
import threading
import time

_DIR = None
_LOCK = threading.RLock()

DEFAULTS = {
    "interval_minutes": 30,      # chu kỳ đọc vị trí
    "outside_interval_minutes": 5,  # đọc dày hơn khi có thẻ đang ngoài vùng (phút)
    "use_accuracy": True,        # trừ sai số trước khi kết luận ra khỏi vùng
    "remind_every_minutes": 120, # nhắc lại khi vẫn đang ngoài vùng
    "notify_back_inside": True,  # báo cả khi về lại vùng
    "alert_after_failures": 3,   # mấy lượt liên tiếp hỏng thì báo "mất tin"
    "stale_hours": 6,            # báo cáo cũ hơn ngần này coi như mất tin
    "locate_as_android": True,   # bản vá 01/12/2026
    "gap_seconds": 15,           # giãn cách giữa hai thẻ trong cùng một lượt
    "locate_timeout": 75,        # chờ phản hồi FCM mỗi thẻ
    "max_requests_per_minute": 20,
    "cycle_budget_seconds": 420,  # Android dừng việc nền sau ~10 phút
    "history_days": 30,           # giữ lịch sử vị trí bao nhiêu ngày (0 = không giới hạn)
    "track_hours": 72,            # cửa sổ mặc định khi vẽ hành trình trên bản đồ
    "tags": [],
}

TAG_DEFAULTS = {
    "id": "",
    "name": "",
    "kind": "tag",      # tag (thẻ) hoặc phone (điện thoại)
    "enabled": True,
    "zone": None,       # {"name":..., "lat":..., "lon":..., "radius_m":...}
    "state": "unknown", # inside | outside | unknown
    "last_alert_at": 0,
    "fail_streak": 0,
    "stale_alerted": 0,
    "last_eval_ts": 0,
    "last_seen_ts": 0,
    "last_lat": None,
    "last_lon": None,
    "last_accuracy": None,
    "last_distance_m": None,
    "last_semantic": "",
    "last_own": None,
    "last_status": None,
    "missing": False,
}


# ------------------------------------------------------------------ thư mục

def set_dir(path):
    """Kotlin gọi một lần lúc khởi động."""
    global _DIR
    _DIR = path
    os.makedirs(_DIR, exist_ok=True)
    return _DIR


def data_dir():
    if _DIR is None:
        raise RuntimeError("Chưa gọi store.set_dir()")
    return _DIR


def path(name):
    return os.path.join(data_dir(), name)


# ------------------------------------------------------------------ cấu hình

def load_config():
    with _LOCK:
        cfg = dict(DEFAULTS)
        p = path("config.json")
        if os.path.exists(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    cfg.update(json.load(f))
            except Exception:
                pass
        cfg["tags"] = [_fill_tag(t) for t in cfg.get("tags") or []]
        return cfg


def _fill_tag(t):
    out = dict(TAG_DEFAULTS)
    out.update(t or {})
    return out


def save_config(cfg):
    with _LOCK:
        p = path("config.json")
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        os.replace(tmp, p)
        try:
            os.chmod(p, 0o600)
        except Exception:
            pass
        return cfg


def find_tag(cfg, tag_id):
    for t in cfg.get("tags", []):
        if t.get("id") == tag_id:
            return t
    return None


def upsert_tag(cfg, tag):
    existing = find_tag(cfg, tag.get("id"))
    if existing is None:
        cfg.setdefault("tags", []).append(_fill_tag(tag))
    else:
        existing.update(tag)
    return cfg


# ------------------------------------------------------------------ CSDL

def db():
    con = sqlite3.connect(path("tracker.db"), timeout=20)
    con.executescript("""
        CREATE TABLE IF NOT EXISTS locations(
            tag_id TEXT, ts INTEGER, lat REAL, lon REAL, accuracy REAL, alt REAL,
            own INTEGER, status TEXT, semantic TEXT,
            distance_m REAL, zone_state TEXT, fetched_at INTEGER);
        CREATE UNIQUE INDEX IF NOT EXISTS ux_loc
            ON locations(tag_id, ts, IFNULL(lat, 0), IFNULL(lon, 0), IFNULL(semantic, ''));
        CREATE INDEX IF NOT EXISTS ix_loc_tag ON locations(tag_id, ts DESC);

        CREATE TABLE IF NOT EXISTS checks(
            fetched_at INTEGER, tag_id TEXT, ok INTEGER, n_reports INTEGER,
            newest_ts INTEGER, state TEXT, message TEXT, took_ms INTEGER);
        CREATE INDEX IF NOT EXISTS ix_checks ON checks(fetched_at DESC);

        CREATE TABLE IF NOT EXISTS events(
            at INTEGER, tag_id TEXT, kind TEXT, ts INTEGER,
            lat REAL, lon REAL, distance_m REAL, title TEXT, message TEXT, seen INTEGER DEFAULT 0);
        CREATE INDEX IF NOT EXISTS ix_events ON events(at DESC);

        CREATE TABLE IF NOT EXISTS kv(key TEXT PRIMARY KEY, value TEXT);
    """)
    return con


def kv_get(con, key, default=None):
    row = con.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
    if not row:
        return default
    try:
        return json.loads(row[0])
    except Exception:
        return default


def kv_set(con, key, value):
    con.execute("INSERT OR REPLACE INTO kv(key, value) VALUES(?, ?)",
                (key, json.dumps(value, ensure_ascii=False)))


def add_event(con, tag_id, kind, title, message, ts=0, lat=None, lon=None, distance_m=None):
    con.execute(
        "INSERT INTO events(at, tag_id, kind, ts, lat, lon, distance_m, title, message)"
        " VALUES(?,?,?,?,?,?,?,?,?)",
        (int(time.time()), tag_id, kind, int(ts or 0), lat, lon, distance_m, title, message))


def trim(con, keep_locations=20000, keep_checks=1500, keep_events=600, max_age_days=None):
    """Giữ CSDL nhỏ: điện thoại không cần lịch sử vô hạn.

    Hai lớp cắt:
    - theo thời gian: xoá điểm cũ hơn `max_age_days` (0/None = không cắt theo thời gian),
      đây là thiết lập người dùng chọn (`history_days`);
    - theo số lượng: một trần an toàn để file không phình vô hạn ngay cả khi chọn
      "không giới hạn".
    """
    if max_age_days and int(max_age_days) > 0:
        cutoff = int(time.time()) - int(max_age_days) * 86400
        con.execute("DELETE FROM locations WHERE ts < ?", (cutoff,))
    con.execute("DELETE FROM locations WHERE rowid NOT IN "
                "(SELECT rowid FROM locations ORDER BY ts DESC LIMIT ?)", (keep_locations,))
    con.execute("DELETE FROM checks WHERE rowid NOT IN "
                "(SELECT rowid FROM checks ORDER BY fetched_at DESC LIMIT ?)", (keep_checks,))
    con.execute("DELETE FROM events WHERE rowid NOT IN "
                "(SELECT rowid FROM events ORDER BY at DESC LIMIT ?)", (keep_events,))
