"""Xét vùng an toàn: khoảng cách, phân loại, quyết định có cảnh báo không."""
import math
import time

import store

EARTH_R = 6371008.8


def haversine_m(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_R * math.asin(math.sqrt(a))


def fmt_dist(m):
    if m is None:
        return "—"
    return f"{m / 1000:.2f} km" if m >= 1000 else f"{m:.0f} m"


def maps_link(lat, lon):
    return f"https://www.google.com/maps/search/?api=1&query={lat:.7f},{lon:.7f}"


def classify(distance, accuracy, radius, use_accuracy):
    """inside: chắc chắn trong vùng. outside: chắc chắn ngoài. uncertain: sai số phủ lên mép vùng."""
    if distance <= radius:
        return "inside"
    if use_accuracy and distance - (accuracy or 0) <= radius:
        return "uncertain"
    return "outside"


FUTURE_SLACK_S = 900     # ts vượt now quá mức này coi là hỏng (đồng hồ lệch / báo cáo rác)


def valid_fix(lat, lon):
    """Toạ độ có thể có thật: trong miền, không NaN, không phải (0, 0)."""
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError):
        return False
    if lat != lat or lon != lon:
        return False
    return -90 <= lat <= 90 and -180 <= lon <= 180 and not (lat == 0 and lon == 0)


def evaluate(cfg, con, tag, reports, now=None):
    """Ghi báo cáo mới vào CSDL, cập nhật trạng thái vùng của một thẻ.

    Trả về dict:
      state    : inside | outside | uncertain | unknown
      message  : câu mô tả ngắn cho giao diện
      alerts   : danh sách thông báo cần bắn [{kind,title,body,url}]
      newest_ts: mốc thời gian báo cáo mới nhất
    """
    now = int(now or time.time())
    zone = tag.get("zone") or {}
    radius = float(zone.get("radius_m") or 0)
    has_zone = bool(zone) and radius > 0 and zone.get("lat") is not None
    use_accuracy = bool(cfg.get("use_accuracy", True))
    alerts = []

    # Mốc ts của điểm có toạ độ mới nhất ĐÃ LƯU (bỏ ts tương lai), lấy trước khi ghi lượt này.
    prev_fix_ts = con.execute(
        "SELECT MAX(ts) FROM locations WHERE tag_id=? AND lat IS NOT NULL AND ts<=?",
        (tag["id"], now + FUTURE_SLACK_S)).fetchone()[0] or 0

    # ---- ghi mọi báo cáo, tính khoảng cách
    rows = []
    for r in reports:
        dist = None
        zstate = ""
        if has_zone and r.get("lat") is not None:
            dist = haversine_m(r["lat"], r["lon"], zone["lat"], zone["lon"])
            zstate = classify(dist, r.get("accuracy"), radius, use_accuracy)
        rows.append((tag["id"], r["ts"], r.get("lat"), r.get("lon"), r.get("accuracy"),
                     r.get("alt"), 1 if r.get("own") else 0, r.get("status", ""),
                     r.get("semantic", ""), dist, zstate, now))
    if rows:
        con.executemany(
            "INSERT OR IGNORE INTO locations(tag_id, ts, lat, lon, accuracy, alt, own, status,"
            " semantic, distance_m, zone_state, fetched_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", rows)

    # ---- chọn báo cáo có toạ độ mới nhất
    fixes = [r for r in reports
             if r.get("lat") is not None and valid_fix(r["lat"], r["lon"])]
    fixes.sort(key=lambda r: (r["ts"], 1 if r.get("own") else 0))
    newest_ts = max((r["ts"] for r in reports), default=0)

    if not fixes:
        semantic = ""
        for r in sorted(reports, key=lambda x: x["ts"]):
            if r.get("semantic"):
                semantic = r["semantic"]
        if semantic:
            tag["last_semantic"] = semantic
            tag["last_seen_ts"] = max(tag.get("last_seen_ts") or 0, newest_ts)
            return {"state": tag.get("state", "unknown"),
                    "message": f"Chỉ có vị trí mô tả: {semantic}. Trạng thái vùng giữ nguyên.",
                    "alerts": alerts, "newest_ts": newest_ts}
        return {"state": tag.get("state", "unknown"),
                "message": "Không có báo cáo nào có toạ độ.",
                "alerts": alerts, "newest_ts": newest_ts}

    latest = fixes[-1]
    # Mốc đã bị ts tương lai đầu độc thì bỏ, nếu không sẽ chặn mọi báo cáo thật về sau.
    if (tag.get("last_seen_ts") or 0) > now + FUTURE_SLACK_S:
        tag["last_seen_ts"] = 0
    if (tag.get("last_eval_ts") or 0) > now + FUTURE_SLACK_S:
        tag["last_eval_ts"] = 0
    if latest["ts"] < prev_fix_ts and tag.get("last_lat") is not None:
        # Gói này chỉ có báo cáo CŨ hơn điểm đã lưu: không kéo ghim lùi về chỗ cũ.
        return {"state": tag.get("state", "unknown"),
                "message": "Không có vị trí mới. Giữ vị trí đang hiện.",
                "alerts": alerts, "newest_ts": newest_ts}
    tag["last_seen_ts"] = max(tag.get("last_seen_ts") or 0, latest["ts"])
    tag["last_lat"] = latest["lat"]
    tag["last_lon"] = latest["lon"]
    tag["last_accuracy"] = latest.get("accuracy")
    tag["last_own"] = bool(latest.get("own"))
    tag["last_status"] = latest.get("status") or ""

    if not has_zone:
        tag["last_distance_m"] = None
        return {"state": "unknown",
                "message": "Thẻ chưa đặt vùng an toàn.",
                "alerts": alerts, "newest_ts": newest_ts}

    dist = haversine_m(latest["lat"], latest["lon"], zone["lat"], zone["lon"])
    tag["last_distance_m"] = dist
    new_state = classify(dist, latest.get("accuracy"), radius, use_accuracy)
    zone_name = zone.get("name") or "vùng"
    url = maps_link(latest["lat"], latest["lon"])

    # Báo cáo không mới hơn lần xét trước thì không kết luận lại.
    if latest["ts"] <= (tag.get("last_eval_ts") or 0):
        return {"state": tag.get("state", "unknown"),
                "message": f"Không có vị trí mới. Lần gần nhất cách tâm {fmt_dist(dist)}, "
                           f"trạng thái giữ nguyên.",
                "alerts": alerts, "newest_ts": newest_ts}

    tag["last_eval_ts"] = latest["ts"]
    old_state = tag.get("state", "unknown")

    if new_state == "uncertain":
        msg = (f"Chưa chắc: cách tâm {fmt_dist(dist)}, sai số ±{fmt_dist(latest.get('accuracy') or 0)}, "
               f"bán kính {fmt_dist(radius)}. Trạng thái giữ nguyên.")
        return {"state": old_state, "message": msg, "alerts": alerts, "newest_ts": newest_ts}

    if new_state == "outside":
        reminded = (now - (tag.get("last_alert_at") or 0)) / 60
        remind_every = float(cfg.get("remind_every_minutes") or 0)
        if old_state != "outside":
            alerts.append({
                "kind": "outside",
                "title": f"{tag['name']} RA KHỎI {zone_name}",
                "body": f"Cách tâm {fmt_dist(dist)} (bán kính {fmt_dist(radius)}), "
                        f"sai số ±{fmt_dist(latest.get('accuracy') or 0)}.",
                "url": url, "lat": latest["lat"], "lon": latest["lon"], "distance_m": dist,
            })
            tag["last_alert_at"] = now
        elif remind_every > 0 and reminded >= remind_every:
            alerts.append({
                "kind": "outside_remind",
                "title": f"{tag['name']} vẫn ngoài {zone_name}",
                "body": f"Cách tâm {fmt_dist(dist)}.",
                "url": url, "lat": latest["lat"], "lon": latest["lon"], "distance_m": dist,
            })
            tag["last_alert_at"] = now
        tag["state"] = "outside"
        return {"state": "outside",
                "message": f"NGOÀI VÙNG — cách tâm {fmt_dist(dist)}.",
                "alerts": alerts, "newest_ts": newest_ts}

    # inside
    if old_state == "outside" and cfg.get("notify_back_inside", True):
        alerts.append({
            "kind": "inside",
            "title": f"{tag['name']} đã về {zone_name}",
            "body": f"Cách tâm {fmt_dist(dist)}.",
            "url": url, "lat": latest["lat"], "lon": latest["lon"], "distance_m": dist,
        })
    tag["state"] = "inside"
    tag["last_alert_at"] = 0
    return {"state": "inside",
            "message": f"Trong vùng — cách tâm {fmt_dist(dist)}.",
            "alerts": alerts, "newest_ts": newest_ts}


def check_stale(cfg, tag, now=None):
    """Cảnh báo mất tin: lâu rồi không có báo cáo nào mới."""
    now = int(now or time.time())
    stale_hours = float(cfg.get("stale_hours") or 0)
    if stale_hours <= 0 or not tag.get("last_seen_ts"):
        return None
    age_h = (now - tag["last_seen_ts"]) / 3600
    if age_h < stale_hours:
        if tag.get("stale_alerted"):
            tag["stale_alerted"] = 0
        return None
    if tag.get("stale_alerted"):
        return None
    tag["stale_alerted"] = now
    return {
        "kind": "stale",
        "title": f"Mất tin {tag['name']}",
        "body": f"Đã {age_h:.1f} giờ không có vị trí mới. Có thể thẻ hết pin, "
                f"hoặc không có điện thoại Android nào đi ngang.",
        "url": None,
    }
