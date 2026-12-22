# Kiến trúc bản Android — Finder Tag

> Một app Android hỏi Google vị trí nhiều thẻ, **tự giải mã trên máy** và cảnh báo khi thẻ ra khỏi vùng riêng.
>
> File [`kien-truc-android.html`](kien-truc-android.html) cạnh đây là bản **tương tác** (kéo thanh để xem lõi phân loại, mở bằng trình duyệt). GitHub không mở được HTML nên có thêm file `.md` này để xem thẳng trên repo.

Đây là bản Android của công cụ theo dõi thẻ UGREEN — một app tự chứa thay cho script trên Mac. Giao diện là một trang web chạy trong **WebView**, **Kotlin** làm cầu nối, phần lõi vẫn là **Python** chạy bằng **Chaquopy** nên dùng lại nguyên thư viện [GoogleFindMyTools](https://github.com/leonboe1/GoogleFindMyTools). Mỗi thẻ có một vùng an toàn riêng. Toạ độ **chỉ được giải mã trên chính điện thoại**; Google và máy người khác chỉ chuyển báo cáo đã mã hoá.

---

## 1. Ba khu vực; app gồm ba tầng xếp chồng

Thẻ không nối mạng: mọi vị trí đều do một điện thoại Android đi ngang gửi hộ. Khác bản Mac, toàn bộ nằm trong **một app**: WorkManager thay launchd, WebView thay cửa sổ Chrome, và lõi Python chạy ngay trong máy bằng Chaquopy nên không phải viết lại bằng Kotlin.

```mermaid
flowchart TB
    TAG["🔖 Thẻ UGREEN<br/>Bluetooth · không nối mạng"]
    OTHER["📱 Điện thoại Android đi ngang<br/>gửi báo cáo đã mã hoá"]
    FH["☁️ Google Find Hub<br/>Nova API + FCM"]

    subgraph PHONE["📱 Điện thoại của bạn — một app Finder Tag"]
        direction TB
        UI["Tầng giao diện · WebView<br/>index.html + app.js + Leaflet<br/>appassets.androidplatform.net"]
        KT["Tầng Kotlin<br/>MainActivity · LoginActivity · TrackerWorker · Notifier · Py"]
        PY["Tầng lõi Python · Chaquopy<br/>core.py · zones.py · store.py · gfmt/ (đã vá)"]
        UI <-->|"window.Native.call / __reply"| KT
        KT <-->|"Py.callQueued → hàm @api"| PY
    end

    TAG -. "Bluetooth" .-> OTHER
    OTHER -->|"báo cáo mã hoá"| FH
    PY <-->|"hỏi vị trí / nhận kết quả mã hoá"| FH
```

---

## 2. Một lượt đọc: hỏi qua Nova, nhận trả lời qua FCM

Nova API **không** trả vị trí ngay trong câu trả lời HTTP. App gửi kèm mã nhận tin FCM và một mã yêu cầu (`uuid`); Google đẩy kết quả về qua **FCM**, giống cách điện thoại nhận thông báo. App giữ một kết nối FCM trong lượt chạy và chỉ nhận gói có đúng `uuid` của mình. Nhiều thẻ thì lặp lại, mỗi thẻ cách nhau ít giây.

> AAS token là token lâu dài lưu lúc đăng nhập; ADM/Spot token chỉ dùng vài chục phút nên mỗi lượt xin lại. Bước "nội bộ Google" không nhìn thấy từ ngoài — sơ đồ chỉ vẽ theo kết quả quan sát được. Nút **"Đọc ngay"** trong WebView đi đúng đường này nhưng chỉ cho một thẻ.

```mermaid
sequenceDiagram
    autonumber
    participant UI as WebView · app.js
    participant KT as Kotlin · Py
    participant PY as Python · core.py
    participant NOVA as Google Nova API
    participant FCM as Google FCM
    UI->>KT: call('run_cycle', tag)
    KT->>PY: callQueued → _locate(tag)
    PY->>NOVA: yêu cầu định vị (kèm FCM token + uuid)
    NOVA-->>PY: 200 OK (chưa kèm vị trí)
    Note over NOVA,FCM: nội bộ Google — mạng Find Hub gom báo cáo
    FCM-->>PY: đẩy kết quả (gói đúng uuid, đã mã hoá)
    PY->>PY: giải mã toạ độ ngay trên máy
    PY-->>KT: JSON (vị trí + trạng thái vùng)
    KT-->>UI: __reply(id, json) → cập nhật bản đồ
```

---

## 3. Ba tầng gọi nhau: trang web → Kotlin → Python

Giao diện không gọi thẳng Python. Mỗi hành động đi qua một **cầu nối bất đồng bộ**: JavaScript gửi yêu cầu kèm một mã, Kotlin chuyển xuống Chaquopy, kết quả trả ngược lên đúng mã đó. Nhờ vậy lượt đọc vị trí (có thể mất một phút) không làm treo giao diện.

| Tầng | Vai trò |
|---|---|
| **Trang web** | `window.Native.call(id, 'run_cycle', args)` — trả về một `Promise`, chờ theo `id`. |
| **Kotlin** | Hàm `@JavascriptInterface` nhận lệnh; việc đụng màn hình phải `runOnUiThread`. |
| **Py (điều phối luồng)** | Lệnh nặng → `callQueued` (một luồng, không để hai lượt gọi Google chồng nhau); lệnh nhẹ → luồng khác để giao diện không đứng. |
| **Chaquopy** | Chạy Python: gọi đúng hàm `@api` trong `core.py`, trả về JSON. |
| **Trả ngược lên trang** | `window.__reply(id, json)` làm `Promise` hoàn tất; sự kiện đẩy dùng `window.__event`. |

**Vì sao giao diện là WebView chứ không phải Compose:** dùng lại được bản đồ Leaflet đã chứng minh ở bản Mac, tránh rủi ro trình biên dịch Compose với AGP 9, và soi lỗi được trên máy tính mà không cần điện thoại (xem `tools/uiharness.py`). Trang web phục vụ ở `https://appassets.androidplatform.net` để có "nguồn an toàn", dùng được các API trình duyệt cần HTTPS.

---

## 4. Đăng nhập hai bước ngay trong app, sau đó chạy một mình

Bước đăng nhập thứ nhất cho **quyền gọi API**. Bước thứ hai mở **kho khoá mã hoá đầu cuối (E2EE)** để giải mã toạ độ. Cả hai diễn ra trong một WebView riêng (`LoginActivity`) và lưu vào `secrets.json`, nên các lượt chạy theo lịch không cần mở lại trình duyệt.

```mermaid
flowchart TB
    subgraph S1["Bước 1 — quyền gọi API"]
        direction TB
        L1["Đăng nhập trong WebView<br/>→ cookie oauth_token"] --> L2["Đổi ra AAS token<br/>lâu dài, lưu secrets.json"]
        L2 --> L3["Mỗi lượt xin lại ADM / Spot token<br/>→ gọi Nova API (liệt kê thẻ, định vị)"]
    end
    subgraph S2["Bước 2 — khoá giải mã toạ độ (E2EE)"]
        direction TB
        K1["Mở kho khoá — window.mm<br/>có thể hỏi mã màn hình · app KHÔNG lưu"] --> K2["shared_key<br/>lấy từ kho khoá Google"]
        K2 --> K3["owner_key<br/>Google giữ bản mã hoá, giải bằng shared_key"]
        K3 --> K4["khoá định danh mỗi thẻ<br/>gửi kèm kết quả, giải bằng owner_key"]
        K4 --> K5["Toạ độ<br/>máy mình: AES-GCM · máy người khác: cặp khoá công khai"]
    end
    S1 --> S2
```

> **App không giả dạng trình duyệt khác để lách cơ chế chặn của Google.** Bị chặn thì dùng đường lui: lấy `secrets.json` trên máy tính rồi dán vào app. Đổi mật khẩu Google có thể làm AAS token mất hiệu lực; đặt lại dữ liệu mã hoá trong Find Hub làm `owner_key` đổi phiên bản — gặp một trong hai thì đăng nhập lại trong app.

---

## 5. Cách xét "ra khỏi vùng": trừ sai số trước khi kết luận

Mỗi thẻ có một vùng riêng. Mỗi lượt đọc chỉ lấy **báo cáo mới nhất** của thẻ và chỉ xét khi nó **mới hơn** báo cáo đã xét ở lượt trước. Quy tắc giống hệt hàm `classify` và `evaluate` trong `zones.py`.

```mermaid
flowchart TB
    R["Báo cáo mới nhất của thẻ<br/>(chỉ xét nếu mới hơn lượt trước)"] --> D{"khoảng cách ≤ bán kính?"}
    D -->|"có"| IN["🟢 TRONG VÙNG"]
    D -->|"không"| A{"khoảng cách − sai số ≤ bán kính?"}
    A -->|"có"| EDGE["🟠 SÁT MÉP<br/>giữ nguyên trạng thái cũ · không báo"]
    A -->|"không"| OUT["🔴 RA KHỎI VÙNG<br/>gửi cảnh báo đúng một lần"]
```

Tắt "trừ sai số" trong **Cài đặt** thì xét thẳng theo khoảng cách. Muốn được nhắc lại khi thẻ vẫn ở ngoài, đặt nhịp nhắc trong **Cài đặt**.

---

## 6. Chạy nền: WorkManager, có trần thời gian, né tối ưu pin

Android không cho một tác vụ nền chạy mãi. App dựa vào **WorkManager** để được đánh thức định kỳ, và tự giới hạn mỗi lượt để không bị hệ điều hành cắt ngang giữa chừng.

```mermaid
flowchart LR
    WM["WorkManager<br/>lịch định kỳ · sống qua reboot"] --> TW["TrackerWorker<br/>chạy run_cycle qua Py.callQueued<br/>+ ghi heartbeat.log"]
    TW --> BUD["Trần ~7 phút/lượt<br/>quá cycle_budget_seconds<br/>→ hoãn thẻ còn lại sang lượt sau"]
    TW --> BAT["Xin miễn tối ưu pin<br/>không có → Doze hay bỏ lượt"]
```

Thẻ chỉ có vị trí mới khi có điện thoại Android đi ngang báo về. Nơi vắng thì vị trí có thể cũ vài giờ. Muốn nhiều báo cáo hơn: bật **Find Hub → Cài đặt → Mạng tìm thiết bị → "Có mạng ở mọi khu vực"** trên tài khoản chính. Hạ chu kỳ xuống 15 phút chỉ lấy nhanh hơn cái mạng đã gom, **không** tạo thêm vị trí nếu quanh thẻ không có ai.

---

## 7. Các bản vá bắt buộc với thư viện

Thư viện GoogleFindMyTools viết cho máy tính để bàn. Để chạy trong app Android và lấy được vị trí, có vài chỗ phải vá. Thư mục `gfmt/` là bản sao thư viện; các bản vá nằm gọn ở đó và ở `core.py` (chi tiết trong [`gfmt/MODIFICATIONS.md`](../gfmt/MODIFICATIONS.md)).

| Bản vá | Vì sao cần | Ở đâu |
|---|---|---|
| Yêu cầu định vị tự nhận là thiết bị Android | Từ 01/12/2026 Google chỉ trả báo cáo của mạng Find Hub cho yêu cầu có `requestMetadata.type = ANDROID_DEVICE`. Quên là chỉ thấy vị trí của chính điện thoại chủ. | `core.py` hàm `_locate`, bật/tắt bằng `locate_as_android` |
| Bỏ Chrome/Selenium ở phần nền | Android không có Chrome; thư viện lại nạp `undetected_chromedriver` ngay từ đầu. | lớp đệm `undetected_chromedriver.py` và gói `selenium/` rỗng |
| Đổi chỗ cất token | Thư mục mã trong APK chỉ đọc; thư viện lại cất token cạnh module của nó. | `core._ensure_ready` trỏ sang thư mục riêng của app, kèm cache token Spot |
| Sửa giải mã FCM (ba lỗi) | Kết quả định vị về qua FCM nhưng bị vứt đi nên luôn timeout: (1) thiếu padding base64, (2) một gói lỗi làm sập cả kênh, (3) tách sai header crypto-key có đuôi `p256ecdsa` → "Invalid EC key". | `gfmt/Auth/firebase_messaging/fcmpushclient.py` |
| Tile bản đồ Google & hộp thoại trong app | Cho giao diện gọn hơn: nền bản đồ Google không cần khoá, và bỏ hộp thoại gốc của WebView (có dòng "Trang tại …androidplatform.net"). | `app.js` biến `TILES` và hàm `uiModal` |

> **Nguyên tắc: không viết cơ chế né** (không đổi IP, không giả nhiều thiết bị, không giả User-Agent). Giảm rủi ro bằng cách gọi ít, gọi đều (trần `max_requests_per_minute`), lỗi thì dừng. Đây là app chỉ cài cho máy của chính chủ, **không công bố lên Play Store**.

---

## 8. Mã nằm trong APK; dữ liệu nằm ở bộ nhớ riêng của app

Mã (giao diện và Python) được đóng gói trong APK và **chỉ đọc**. Mọi thứ ghi được — cấu hình, lịch sử, token — nằm trong bộ nhớ riêng của app, không thư mục nào khác vào được.

| Nơi | Chứa gì |
|---|---|
| `assets/ui/` (trong APK) | Giao diện: `index.html`, `app.js`, `app.css`, Leaflet. Chạy trong WebView ở `appassets.androidplatform.net`. |
| `python/` (trong APK) | `core.py` (lõi), `zones.py` (xét vùng), `store.py` (cấu hình + CSDL), và `gfmt/` (thư viện, đã vá). |
| Kotlin | `App` (nạp Python), `MainActivity` (WebView, cầu nối), `LoginActivity` (đăng nhập hai bước), `TrackerWorker` (lượt nền), `Notifier` (4 kênh), `Py` (điều phối luồng). |
| `config.json` | Các thẻ đang theo dõi, vùng riêng mỗi thẻ, chu kỳ đọc, số ngày lưu lịch sử (`history_days`), các ngưỡng cảnh báo. |
| `tracker.db` | SQLite 4 bảng: `locations` mỗi báo cáo một dòng (không ghi trùng); `checks` mỗi lượt đọc; `events` các lần ra/vào vùng; `kv` trạng thái. Cắt theo thời gian (`history_days`) và trần 20.000 điểm. |
| `secrets.json` | AAS token, `shared_key`, `owner_key`, thông tin FCM, email. Quyền **600**, trong bộ nhớ riêng app — không chép lên Drive, không gửi ai. |
| `heartbeat.log` | Nhịp các lượt nền, để kiểm WorkManager có chạy đều không. |

---

## 9. Khi có lỗi, lượt sau tự thử lại; lỗi kéo dài thì báo

| Tình huống | App làm gì | Bạn làm gì |
|---|---|---|
| **Không có vị trí mới** (lượt đọc rỗng hoặc dữ liệu cũ quá `stale_hours`) | Giữ vị trí cũ nhưng **đánh dấu rõ**: ghim bản đồ chuyển **xám + "DỮ LIỆU CŨ"**, danh sách có nhãn đỏ, thanh cảnh báo + chấm sức khoẻ bật; "Đọc ngay" báo thẳng *"KHÔNG có vị trí mới"* | Xem giờ điểm cuối; bật mạng Find Hub "mọi khu vực" |
| FCM không trả trong 75 giây/thẻ | Ghi lỗi, lượt sau thử lại | Không cần làm gì |
| Lượt nền quá 7 phút | Hoãn các thẻ còn lại sang lượt sau | Không cần làm gì |
| Một thẻ lỗi 3 lần liên tiếp | Gửi cảnh báo "lỗi liên tiếp" | Cài đặt → Xem nhật ký kỹ thuật |
| Token hết hiệu lực | Báo cần đăng nhập ở mọi lượt | Đăng nhập lại trong app (hai bước) |
| Khoá chủ đổi phiên bản | Báo không giải mã được khoá thẻ | Đăng xuất rồi đăng nhập lại |
| Android tối ưu pin / Doze | Lượt nền bị hoãn hoặc bỏ | Cài đặt → Miễn tối ưu pin |
| Điện thoại ngủ lâu | WorkManager dồn lượt, chạy khi có dịp | Không cần làm gì |
| Google đổi giao thức | Lỗi lặp lại ở mọi lượt | Cập nhật thư viện `gfmt` rồi dựng lại app |
