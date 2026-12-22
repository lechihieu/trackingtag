# Finder Tag — app Android

Theo dõi thẻ định vị Bluetooth qua mạng Google Find Hub. Mỗi thẻ một vùng an toàn riêng.
Thẻ ra khỏi vùng thì điện thoại báo.

Chỉ cài cho máy của chính chủ tài khoản Google. Không đưa lên Play Store (dùng API riêng của Google).

---

## Mở app lần đầu

1. **Cài**: `adb install -r app/build/outputs/apk/debug/app-debug.apk`
   (hoặc chép file APK sang máy rồi bấm cài; cần tắt Auto Blocker của Samsung).
2. Mở app, cho phép **thông báo** khi được hỏi.
3. Vào **Cài đặt**:
   - Bấm **Miễn tối ưu pin** → chọn Cho phép.
   - Bấm **Cài đặt pin của máy** → mục Pin chọn **Không giới hạn**,
     và tắt **Đưa ứng dụng không dùng vào chế độ ngủ**.
   - Bấm **Chạy tự kiểm** — phải đủ 4/4 đạt. Bước cuối có gọi mạng, mất khoảng 10 giây.
4. Vẫn ở Cài đặt, bấm **Bước 1: Đăng nhập Google**, đăng nhập như bình thường.
   App chờ Google đặt cookie `oauth_token` rồi tự đóng.
5. Bấm **Bước 2: Mở khoá mã hoá**. Bước này lấy khoá để **giải mã vị trí thẻ**.
   Google giữ vị trí ở dạng mã hoá đầu cuối, không có khoá này thì không đọc được gì.
6. Về tab **Thẻ**, bấm **Lấy danh sách thẻ từ Google**.
7. Bật công tắc cho thẻ cần theo dõi, bấm **Đặt vùng**, chạm lên bản đồ để đặt tâm,
   kéo thanh bán kính, đặt tên rồi **Lưu**.
8. Bấm **Đọc ngay** để thử một lượt. Mất tới một phút: app gửi yêu cầu rồi chờ
   Google đẩy kết quả về qua kênh FCM.

### Nếu Google không cho đăng nhập trong app

Google đôi khi chặn đăng nhập trong khung trình duyệt nằm trong app
("This browser or app may not be secure"). **App không giả dạng trình duyệt khác.**
Đường lui: đăng nhập trên máy tính bằng `tracker.py setup`, rồi trong app bấm
**Dán secrets.json từ máy tính** và dán toàn bộ nội dung file
`GoogleFindMyTools/Auth/secrets.json`.

---

## Bốn loại thông báo

| Loại | Khi nào | Mức |
|---|---|---|
| Ra khỏi vùng | Vị trí mới nằm ngoài bán kính, đã trừ sai số | cao, có rung |
| Về lại vùng | Thẻ quay lại vùng (tắt được trong Cài đặt) | thường |
| Mất tin | Quá số giờ đã đặt mà không có vị trí mới | thường |
| Cần đăng nhập lại | Google từ chối token | cao |

Mỗi loại là một kênh thông báo riêng, tắt từng loại được trong Cài đặt của Android.

---

## Cách app giữ nhịp gọi Google

Không có cơ chế né. Nguyên tắc là **gọi ít, gọi đều, lỗi thì dừng**:

- Token dùng lại trong 50 phút, không xin lại mỗi lượt.
- Liệt kê thẻ chỉ khi bấm nút, không tự gọi.
- Giữa hai thẻ cách nhau 15 giây.
- Trần chung 20 yêu cầu mỗi phút.
- Gặp 429 thì nghỉ theo đúng `Retry-After` Google trả về.
- Gặp 401/403 thì **dừng hẳn lượt đó**, báo cần đăng nhập lại, không thử lại liên tục.
- Một lượt chạy nền tối đa 7 phút. Nhiều thẻ quá thì đọc xoay vòng, lượt sau tiếp chỗ còn dở.

---

## Hiểu đúng giới hạn

- Thẻ **chỉ có vị trí khi có điện thoại Android bật Bluetooth đi ngang**. Ở nơi vắng
  có thể cả ngày không có tin. Cảnh báo "ra khỏi vùng" vì thế **có thể tới muộn**.
- Hợp để tìm đồ để quên. **Không dùng cho xe hay cho người.** Cần chắc chắn thì phải
  dùng thiết bị GPS có SIM.
- Trạng thái `Chưa chắc` nghĩa là sai số đo phủ lên mép vùng — app giữ nguyên trạng
  thái cũ thay vì báo bừa. Tắt cách xử lý này được trong Cài đặt.
- Find Hub không có API chính thức. Google đổi giao thức là app ngừng chạy.

---

## Dữ liệu nằm ở đâu

Tất cả trong bộ nhớ riêng của app (`/data/data/vn.lch.findertag/files/`), không sao lưu
lên mây (`allowBackup=false`):

| File | Nội dung |
|---|---|
| `secrets.json` | **token chủ của tài khoản Google** + khoá giải mã. Ai lấy được là vào được nhiều dịch vụ Google khác mà không cần mật khẩu hay 2FA. |
| `config.json` | thẻ, vùng, cài đặt |
| `tracker.db` | lịch sử vị trí, lượt đọc, cảnh báo |
| `heartbeat.log` | một dòng mỗi lượt chạy nền |

Gỡ app là mất hết. Muốn thu hồi token sau khi gỡ: đổi mật khẩu Google.

---

## Khi cần soi lỗi

Trong app: **Cài đặt → Xem nhật ký kỹ thuật**.

Từ máy tính:
```bash
export PATH="$HOME/Library/Android/sdk/platform-tools:$PATH"
SVC=$(adb mdns services | grep _adb-tls-connect | awk '{print $NF}' | head -1)
adb connect "$SVC"
adb -s "$SVC" shell run-as vn.lch.findertag cat files/heartbeat.log
adb -s "$SVC" logcat -v brief | grep -a FinderTag
```

Mỗi dòng `heartbeat.log` có dạng:
```
22/12 06:14:03  2 thẻ, 0 hỏng, 1 cảnh báo  (48210 ms, miễn tối ưu pin)
```

---

## Dựng lại app

```bash
cd ~/finder-tracker/android
export ANDROID_HOME="$HOME/Library/Android/sdk"
export JAVA_HOME=$(/usr/libexec/java_home)
G=~/.gradle/wrapper/dists/gradle-9.9.3-bin/190gi9k6l4f1fob4sut7oct5/gradle-9.9.3/bin/gradle
"$G" :app:assembleDebug --no-daemon --console=plain
```

Công thức build và các bẫy đã gặp: xem `../BANGIAO.md` mục 5.

---

## Thử mà không cần điện thoại

```bash
# Kiểm lõi: xét vùng, cảnh báo, nhịp gọi, lỗi đăng nhập (52 phép thử)
.venv/bin/python android/tools/test_core.py

# Chạy giao diện thật trên máy tính, gắn với lõi Python thật
.venv/bin/python android/tools/uiharness.py 8746
# rồi mở http://localhost:8746/   (thêm ?drive=1 để nó tự bấm và báo lỗi JS)
```

`tools/watch-install.sh` canh điện thoại bật lại gỡ lỗi Wi-Fi rồi tự cài bản mới nhất.
