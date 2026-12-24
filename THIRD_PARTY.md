# Third-party components & licenses

This repository is licensed **GPL-3.0** (see [LICENSE](LICENSE)) because it embeds and
modifies GPL-3.0 code. The components below are included in the **source tree**:

| Component | License | Location | Notes |
|---|---|---|---|
| **GoogleFindMyTools** | **GPL-3.0** | `android/app/src/main/python/gfmt/` | **Modified** — see `android/app/src/main/python/gfmt/MODIFICATIONS.md`. Upstream: https://github.com/leonboe1/GoogleFindMyTools |
| **firebase-messaging** | MIT | `android/app/src/main/python/gfmt/Auth/firebase_messaging/` | © 2017 Matthieu Lemoine, © 2023 Steven Beth. Vendored via GoogleFindMyTools; the FCM-receive fix is listed in `.../gfmt/MODIFICATIONS.md`. Upstream: https://github.com/sdb9696/firebase-messaging |
| **Leaflet** | BSD-2-Clause | `android/app/src/main/assets/ui/vendor/` | © Volodymyr Agafonkin and Leaflet contributors — https://leafletjs.com |
| **pyscrypt** | MIT | `android/localwheels/pyscrypt-*.whl` | Prebuilt wheel (Chaquopy can't build the sdist) |
| **http_ece** | MPL-2.0 | `android/localwheels/http_ece-*.whl` | Prebuilt wheel, pinned to 1.2.1 |

## Bundled at build time (not stored in this source tree)

When the APK is built, Chaquopy/pip pulls the Python packages declared in
`android/app/build.gradle.kts` and bundles them into the APK. Each remains under its own
license, declared in its package metadata (`*.dist-info/` inside the built APK). These
include, among others: `pycryptodomex` (BSD-2), `cryptography` (Apache-2.0 / BSD-3),
`protobuf` (BSD-3), `gpsoauth`, `aiohttp` (Apache-2.0), `requests` (Apache-2.0),
`beautifulsoup4` (MIT), `ecdsa` (MIT), `six` (MIT), and their transitive dependencies.

All of the above are permissive (BSD/MIT/Apache/MPL) and compatible with distributing
the combined work under GPL-3.0. GoogleFindMyTools itself is the copyleft component that
makes the whole work GPL-3.0.

## Trademarks

"Google", "Google Find Hub", "Android", "UGREEN", "FineTrack" and other names are
trademarks of their respective owners. This project is independent and not affiliated
with, endorsed by, or sponsored by any of them.
