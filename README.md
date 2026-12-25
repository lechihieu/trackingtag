# trackingtag — Finder Tag

An Android app that tracks several Bluetooth location tags (e.g. UGREEN FineTrack)
through **Google Find Hub**, and — unlike Find Hub itself — raises an alert when a
specific tag **leaves a fixed safe zone** (a per-tag geofence), not only when it
gets separated from your phone.

> **TL;DR (tiếng Việt):** Ứng dụng Android theo dõi thẻ định vị Bluetooth qua mạng
> Google Find Hub và **cảnh báo khi một thẻ rời khỏi vùng an toàn cố định**. Đây là
> công cụ cá nhân, dựa trên thư viện **không chính thức**, **không có trên Play
> Store**, và **có thể ngừng chạy bất cứ lúc nào** khi Google đổi giao thức. Đọc kỹ
> phần cảnh báo bên dưới trước khi dùng. Không bảo hành.

---

## ⚠️ Read this before you use it

This is a personal, experimental tool shared as-is. It is **not a product**, has **no
warranty**, and carries real risks. Do not install it unless you understand them.

1. **Unofficial and fragile.** Google Find Hub has **no official API**. This app works
   by reverse-engineering Google's private protocol, through the unofficial
   [GoogleFindMyTools](https://github.com/leonboe1/GoogleFindMyTools) library. Google
   can change the protocol and break it **at any time, without notice** — it already
   broke several times during development. Expect it to stop working someday.

2. **It handles your Google account's master token. Use a SEPARATE / throwaway Google
   account.** To read tag locations the app signs into *your* Google account and stores
   that account's **master token** on the device. **Anyone who obtains that token can
   access the whole Google account (mail, Drive, Photos, …) without the password or
   2FA.** Never use your main Google account. Treat the device as holding a credential.

3. **Not on the Play Store.** Google Play will not accept an app that uses its private
   APIs this way, and it will not be published to any app store. You install it either by
   downloading the signed APK from [Releases](../../releases) and sideloading it, or by
   building from source. Either way, that is your decision and your risk.

4. **Reliability is best-effort only — do NOT rely on it for anything that matters.**
   A tag only gets a fresh position when *some* Android phone running Find Hub happens
   to pass near it. Updates can be delayed hours, or never arrive if the area is sparse.
   **Do not use it to track vehicles, people, pets, or anything safety-critical.** For
   that, use a dedicated GPS device with a SIM.

5. **Silent staleness — now surfaced, but stay skeptical.** A location read can return
   *nothing* without an error (e.g. when Google changes the protocol, or simply when no
   phone has passed the tag). The app now makes this **loud**: a stale fix greys its map
   pin and labels it "DỮ LIỆU CŨ" (old data), the tag list shows a warning pill, a banner
   and the health dot turn amber, and "read now" says plainly when a read brought **no new
   position** — using the configurable `stale_hours` threshold. Still: if the whole app or
   its background worker is dead, nothing updates at all, so **treat a totally quiet app as
   possibly broken, not as "all safe."**

6. **It likely violates Google's Terms of Service**, and automated sign-ins may get the
   Google account you use flagged or locked. That risk is yours. This project does **not**
   include, and will not add, any technique to evade Google's protections (no IP
   rotation, no device spoofing, no faked User-Agent). If Google blocks it, it stays
   blocked.

If any of that is not acceptable to you, do not use this app. That is a reasonable
choice.

---

## What it does

- Tracks **multiple** tags, each with its **own** circular safe zone (centre + radius).
- Alerts when a tag's reported position leaves its zone (with an "uncertain" state when
  the report's accuracy straddles the edge, to avoid false alarms).
- Keeps a local history (SQLite) and draws tags + routes on a Leaflet map.
- Runs periodic background reads via WorkManager, and switches to a faster,
  configurable interval (default 5 minutes) while a tag is outside its zone.

The single thing it adds over Google's own Find Hub app is the **per-tag geofence
alert**. Find Hub's built-in "Notify when left behind" only fires when a tag separates
from your phone, not when it leaves a fixed place. Everything else — the tag hardware,
the crowd network, the map data — belongs to other parties.

## Screenshots

A few demo tags around Ho Chi Minh City, on a throwaway account. Left to right: the splash
screen, the tag list with each tag's zone state (in zone / out of zone / stale), the map
with all tags and a safe zone, the zone editor, and settings.

![Finder Tag — splash, tag list, map, zone editor and settings](docs/screenshots/overview.png)

<a id="donate"></a>

## ☕ Buy me a coffee · Mời mình ly cà phê

This is free and open source (GPL-3.0): reuse it, fork it, even ship a commercial version
— as long as you keep it open and credit the sources. If it saved you some time and you'd
like to say thanks, a coffee is always welcome (totally optional):

<img src="docs/donate-qr.svg" alt="VietQR — TPBank — LE CHI HIEU — 0350 9540 701" width="280">

- **Bank:** TPBank (VietQR / napas247)
- **Account name:** LE CHI HIEU
- **Account number:** `0350 9540 701`

Scan with any Vietnamese banking app. Thank you! 🙏

## How it is built

- UI is a web page (HTML/CSS/JS + Leaflet) running in a `WebView`, served from
  `https://appassets.androidplatform.net`.
- A thin Kotlin layer (`MainActivity`, `LoginActivity`, `TrackerWorker`, `Notifier`)
  bridges the WebView to Python.
- The core logic is **Python, run on-device via [Chaquopy](https://chaquo.com/chaquopy/)**:
  `core.py` (login, Nova API calls, FCM decrypt, one read cycle), `zones.py` (distance,
  zone classification, alert decision), `store.py` (config + SQLite), and a vendored,
  **modified** copy of GoogleFindMyTools under `python/gfmt/`.

Locations are decrypted **on the device**; Google and the strangers' phones only relay
encrypted reports.

A fuller architecture write-up (layers, the locate cycle, login, zones, background work,
library patches) is in [`docs/kien-truc-android.md`](docs/kien-truc-android.md) — the
diagrams render on GitHub. An interactive version is
[`docs/kien-truc-android.html`](docs/kien-truc-android.html).

## Install (prebuilt APK)

A signed APK is attached to each [GitHub Release](../../releases). Download
`app-release.apk` from the latest release and install it on Android — you must allow
"install unknown apps" for your browser or file manager. To get update notifications, add
this repo to [Obtainium](https://github.com/ImranR98/Obtainium), which watches the
Releases page.

The APK is signed with the author's **own** key (not Google Play):
`CN=Finder Tag`, SHA-256
`2fbb567d9531d0796c3e8de1f3db8547045ee8004fe4d2c90e4c51278a17490f`. It is **not** on any
app store. Read the warnings above first — above all, sign in with a **separate Google
account**.

Prefer to build it yourself? See **Build** below.

## Build

There is no Gradle wrapper committed; use the exact toolchain below (older/newer major
versions are known to fail):

- **Gradle 9.9.3**, **Android Gradle Plugin 9.2.0** (AGP 8.x breaks with Gradle ≥ 9.6).
- A JDK that Gradle accepts (developed with Temurin JDK 25). Do **not** set a
  `jvmToolchain(17)` unless you actually have JDK 17.
- **Chaquopy 17.2.0** with `buildPython` = a local **Python 3.11**.
- `minSdk 26`, `compileSdk 36`, ABI **arm64-v8a** only.
- `pyscrypt` and `http_ece` are provided as prebuilt wheels in `android/localwheels/`
  (Chaquopy refuses their source-only PyPI builds). `http_ece` is pinned to **1.2.1**.

```bash
cd android
export ANDROID_HOME="$HOME/Library/Android/sdk"   # adjust for your OS
export JAVA_HOME="$(/usr/libexec/java_home)"       # macOS; adjust for your OS
gradle :app:assembleDebug --no-daemon --console=plain
# APK: app/build/outputs/apk/debug/app-debug.apk  — install with: adb install -r <apk>
```

First run: sign in (two-step), press "list tags", set a zone for a tag, press "read
now". If no position comes back, check the in-app technical log — the most common cause
is the Android-device-request patch (see `gfmt/MODIFICATIONS.md`, item 1).

## Known limitations

- Silent staleness **is now surfaced** in the UI — stale or empty reads grey the map pin,
  flag the tag, raise a banner + health dot, and "read now" reports when no new position
  came back (threshold: `stale_hours`). Residual caveat: if the app process or its
  WorkManager job never runs, there is nothing to raise the flag, so do not treat a
  completely silent app as proof a tag is in place.
- Find Hub network density varies by region and is untested in many places; latency may
  be large.
- A tag is only locatable when a nearby Android phone reports it; there is no on-device
  Bluetooth scanning yet.

## Credits & license

This project **embeds and modifies** [GoogleFindMyTools](https://github.com/leonboe1/GoogleFindMyTools)
(see `android/app/src/main/python/gfmt/` and `android/app/src/main/python/gfmt/MODIFICATIONS.md`).
GoogleFindMyTools is licensed **GPL-3.0**.

Because this app is a derivative work of GPL-3.0 code, **the whole project is licensed
under the GNU General Public License v3.0** (see [LICENSE](LICENSE)). You may use, share
and even sell it, but any distributed version must remain open source under GPL-3.0 and
must credit the sources. See [THIRD_PARTY.md](THIRD_PARTY.md) for all components and
their licenses.

**No warranty.** This program is distributed in the hope that it will be useful, but
WITHOUT ANY WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
FOR A PARTICULAR PURPOSE. See the GPL-3.0 for details.

Not affiliated with, endorsed by, or connected to Google or UGREEN. "Google Find Hub"
and other names are trademarks of their respective owners.
