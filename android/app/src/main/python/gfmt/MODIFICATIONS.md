# Modifications to GoogleFindMyTools

This directory is a vendored copy of **GoogleFindMyTools**
(https://github.com/leonboe1/GoogleFindMyTools), licensed **GPL-3.0**. As required by
GPL-3.0 §5(a), this notice states that the copy has been **modified** and when.

**Based on:** upstream commit `660be53` (23 Oct 2026), cloned 21 Dec 2026.
**Modified by:** the trackingtag project, **December 2026**.

## Changes made to files in this directory

### `Auth/firebase_messaging/fcmpushclient.py` — three FCM decryption fixes
Location results from Find Hub arrive over FCM (not an HTTP response), so a broken FCM
channel means "request sent, location never received" (a 75-second timeout). Three bugs
were fixed:

1. **Base64 padding** in `_decrypt_raw_data`: `crypto_key` and `salt` taken from the FCM
   message headers often lack `=` padding, so `urlsafe_b64decode` raised "Incorrect
   padding" and tore down the channel. They are now re-padded to a multiple of 4.
2. **One bad message no longer kills the channel** in `_handle_data_message`: any
   decryption exception previously propagated to `_listen`, which called `_terminate()`,
   so a stray control/notification message arriving first closed the channel before the
   real location message. Decryption is now wrapped in try/except: the bad packet is
   logged and skipped.
3. **Correct `crypto-key` header parsing** in `_handle_data_message`: the header has the
   form `dh=<ECDH key>; p256ecdsa=<VAPID key>`. The upstream code sliced a fixed 3
   characters (`dh=`) but kept the `; p256ecdsa=...` tail, producing a 139-byte blob and
   an "Invalid EC key" error. A `_header_part()` helper now extracts the `dh=` (and
   `salt=`) component correctly.

## Related behaviour implemented outside this directory (not edits to upstream files)

For completeness (these live in the parent app, `android/app/src/main/python/`, and do
**not** modify any file in `gfmt/`):

- **Android-device request type:** since ~Dec 2026, Find Hub only returns crowd reports
  when `requestMetadata.type = ANDROID_DEVICE`. This is handled in the app's `core.py`
  (`_locate`), toggled by `locate_as_android` in config.
- **Secrets file relocation:** `core._ensure_ready()` redirects
  `token_cache._get_secrets_file` to the app's private directory at runtime (the vendored
  path is read-only inside an APK). The `token_cache.py` source here is unchanged.
- **Chrome/Selenium removal for background use:** the app ships shim modules
  (`undetected_chromedriver.py`, a stub `selenium/` package) that shadow the imports; no
  file in `gfmt/` is edited for this.
