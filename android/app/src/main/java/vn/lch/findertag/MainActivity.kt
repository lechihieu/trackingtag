package vn.lch.findertag

import android.annotation.SuppressLint
import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.PowerManager
import android.provider.Settings
import android.util.Log
import android.webkit.GeolocationPermissions
import android.webkit.JavascriptInterface
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.core.app.NotificationManagerCompat
import androidx.webkit.WebViewAssetLoader
import org.json.JSONArray
import org.json.JSONObject

/**
 * Màn hình chính. Giao diện là một trang web nằm trong app (assets/ui), gọi sang
 * Kotlin qua đối tượng "Native"; Kotlin gọi tiếp sang lõi Python.
 *
 * Trang được phục vụ ở https://appassets.androidplatform.net để có nguồn an toàn,
 * nhờ đó dùng được API vị trí của trình duyệt khi đặt tâm vùng.
 */
class MainActivity : Activity() {

    private lateinit var web: WebView
    private var pendingGeo: GeolocationPermissions.Callback? = null
    private var pendingGeoOrigin: String? = null

    private val RQ_LOGIN = 1001
    private val RQ_NOTIF = 1002
    private val RQ_GEO = 1003

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(saved: Bundle?) {
        super.onCreate(saved)
        Notifier.ensureChannels(this)

        // Phải gắn ở "/" chứ không phải "/ui/": AssetsPathHandler cắt bỏ đúng tiền tố
        // đã đăng ký rồi mới tra trong assets. Gắn ở "/ui/" thì nó đi tìm
        // assets/index.html, trong khi file nằm ở assets/ui/index.html.
        val loader = WebViewAssetLoader.Builder()
            .addPathHandler("/", WebViewAssetLoader.AssetsPathHandler(this))
            .build()

        web = WebView(this).apply { setBackgroundColor(Color.parseColor("#0f1115")) }
        setContentView(web)

        web.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            setGeolocationEnabled(true)
            useWideViewPort = true
            loadWithOverviewMode = true
            textZoom = 100
        }
        WebView.setWebContentsDebuggingEnabled(true)

        web.webViewClient = object : WebViewClient() {
            override fun shouldInterceptRequest(v: WebView, req: WebResourceRequest): WebResourceResponse? =
                loader.shouldInterceptRequest(req.url)

            override fun shouldOverrideUrlLoading(v: WebView, req: WebResourceRequest): Boolean {
                val u = req.url.toString()
                if (u.startsWith("https://appassets.androidplatform.net/")) return false
                openUrl(u)       // link ra ngoài thì mở bằng trình duyệt
                return true
            }

            override fun onReceivedError(
                v: WebView, req: WebResourceRequest, err: android.webkit.WebResourceError
            ) {
                Log.w("FinderTag", "WebView lỗi ${err.errorCode} ở ${req.url}")
            }
        }

        web.webChromeClient = object : WebChromeClient() {
            override fun onGeolocationPermissionsShowPrompt(
                origin: String, callback: GeolocationPermissions.Callback
            ) {
                val has = checkSelfPermission(android.Manifest.permission.ACCESS_FINE_LOCATION) ==
                        PackageManager.PERMISSION_GRANTED
                if (has) {
                    callback.invoke(origin, true, false)
                } else {
                    pendingGeo = callback
                    pendingGeoOrigin = origin
                    requestPermissions(
                        arrayOf(android.Manifest.permission.ACCESS_FINE_LOCATION), RQ_GEO)
                }
            }

            override fun onConsoleMessage(m: android.webkit.ConsoleMessage): Boolean {
                Log.i("FinderTagUI", "${m.message()} (${m.sourceId()}:${m.lineNumber()})")
                return true
            }
        }

        web.addJavascriptInterface(Bridge(), "Native")
        web.loadUrl("https://appassets.androidplatform.net/ui/index.html")

        // Lần đầu mở app thì đặt luôn lịch chạy nền.
        val p = Prefs.of(this)
        if (!p.getBoolean(Prefs.SCHEDULED, false)) {
            TrackerWorker.schedule(this, p.getInt(Prefs.SCHEDULE_MINUTES, 30))
        }
        askNotifPermission()
    }

    override fun onResume() {
        super.onResume()
        if (::web.isInitialized) web.evaluateJavascript("window.__refresh && window.__refresh()", null)
    }

    // ------------------------------------------------------------ cầu nối cho JS
    inner class Bridge {

        /** Gọi một hàm của core.py. Trả kết quả về JS bằng window.__reply(id, json). */
        @JavascriptInterface
        fun call(id: String, fn: String, argsJson: String) {
            val args = mutableListOf<Any?>()
            try {
                val arr = JSONArray(argsJson)
                for (i in 0 until arr.length()) {
                    val v = arr.get(i)
                    args.add(if (v == JSONObject.NULL) null else v)
                }
            } catch (e: Throwable) {
                reply(id, Py.errJson("Tham số hỏng: ${e.message}"))
                return
            }
            Py.callAsync(this@MainActivity, fn, args) { out -> reply(id, out) }
        }

        @JavascriptInterface
        fun sysInfo(): String {
            val pm = getSystemService(PowerManager::class.java)
            val p = Prefs.of(this@MainActivity)
            return JSONObject()
                .put("notifications", NotificationManagerCompat.from(this@MainActivity).areNotificationsEnabled())
                .put("batteryExempt", pm.isIgnoringBatteryOptimizations(packageName))
                .put("scheduled", p.getBoolean(Prefs.SCHEDULED, false))
                .put("scheduleMinutes", p.getInt(Prefs.SCHEDULE_MINUTES, 30))
                .put("lastWorkerAt", p.getLong(Prefs.LAST_WORKER_AT, 0L))
                .put("version", BuildConfig.VERSION_NAME)
                .put("python", "3.11")
                .put("sdk", Build.VERSION.SDK_INT)
                .put("model", Build.MODEL)
                .toString()
        }

        // JavascriptInterface chạy ở luồng riêng của WebView, nên mọi việc đụng tới
        // màn hình phải đẩy về luồng giao diện.

        @JavascriptInterface
        fun login(step: String) = runOnUiThread {
            startActivityForResult(
                Intent(this@MainActivity, LoginActivity::class.java)
                    .putExtra(LoginActivity.EXTRA_STEP, step), RQ_LOGIN)
        }

        @JavascriptInterface
        fun loginVault(url: String) = runOnUiThread {
            startActivityForResult(
                Intent(this@MainActivity, LoginActivity::class.java)
                    .putExtra(LoginActivity.EXTRA_STEP, "vault")
                    .putExtra(LoginActivity.EXTRA_URL, url), RQ_LOGIN)
        }

        @JavascriptInterface
        fun setSchedule(minutes: Int) = TrackerWorker.schedule(this@MainActivity, minutes)

        @JavascriptInterface
        fun requestBattery() = runOnUiThread {
            val pm = getSystemService(PowerManager::class.java)
            if (pm.isIgnoringBatteryOptimizations(packageName)) {
                toastJs("App đã được miễn tối ưu pin.")
            } else try {
                startActivity(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
                    Uri.parse("package:$packageName")))
            } catch (_: ActivityNotFoundException) {
                startActivity(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS))
            }
        }

        @JavascriptInterface
        fun requestNotif() = runOnUiThread {
            if (NotificationManagerCompat.from(this@MainActivity).areNotificationsEnabled()) {
                toastJs("Thông báo đã được bật.")
            } else if (Build.VERSION.SDK_INT >= 33 &&
                checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS) !=
                PackageManager.PERMISSION_GRANTED
            ) {
                requestPermissions(arrayOf(android.Manifest.permission.POST_NOTIFICATIONS), RQ_NOTIF)
            } else {
                openAppNotifSettings()
            }
        }

        @JavascriptInterface
        fun openBgSettings() = runOnUiThread {
            try {
                startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                    Uri.parse("package:$packageName")))
                toastJs("Vào mục Pin, chọn \"Không giới hạn\", và tắt \"Đưa ứng dụng " +
                        "không dùng vào chế độ ngủ\".")
            } catch (_: Throwable) {
                startActivity(Intent(Settings.ACTION_SETTINGS))
            }
        }

        @JavascriptInterface
        fun testNotification() = Notifier.test(this@MainActivity)

        @JavascriptInterface
        fun openUrl(url: String) = runOnUiThread { this@MainActivity.openUrl(url) }

        @JavascriptInterface
        fun log(msg: String) { Log.i("FinderTagUI", msg) }
    }

    // ------------------------------------------------------------ hỗ trợ
    private fun openUrl(url: String) {
        try {
            startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url))
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        } catch (_: Throwable) {
            toastJs("Không mở được: $url")
        }
    }

    private fun openAppNotifSettings() {
        try {
            startActivity(Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                .putExtra(Settings.EXTRA_APP_PACKAGE, packageName))
        } catch (_: Throwable) {
            startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                Uri.parse("package:$packageName")))
        }
    }

    private fun askNotifPermission() {
        if (Build.VERSION.SDK_INT >= 33 &&
            checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS) !=
            PackageManager.PERMISSION_GRANTED
        ) {
            requestPermissions(arrayOf(android.Manifest.permission.POST_NOTIFICATIONS), RQ_NOTIF)
        }
    }

    private fun reply(id: String, json: String) = runOnUiThread {
        web.evaluateJavascript(
            "window.__reply(${jsStr(id)}, ${jsStr(json)})", null)
    }

    private fun event(name: String, json: String) = runOnUiThread {
        web.evaluateJavascript("window.__event(${jsStr(name)}, ${jsStr(json)})", null)
    }

    private fun toastJs(msg: String) = event("toast", JSONObject().put("msg", msg).toString())

    /** Đưa một chuỗi Kotlin vào mã JS cho an toàn. */
    private fun jsStr(s: String): String = JSONObject.quote(s)

    // ------------------------------------------------------------ kết quả
    @Deprecated("Deprecated in Java")
    override fun onActivityResult(rq: Int, rs: Int, data: Intent?) {
        super.onActivityResult(rq, rs, data)
        if (rq != RQ_LOGIN) return
        val o = JSONObject()
            .put("step", data?.getStringExtra(LoginActivity.RESULT_STEP) ?: "")
            .put("token", data?.getStringExtra(LoginActivity.RESULT_TOKEN) ?: "")
            .put("keys", data?.getStringExtra(LoginActivity.RESULT_KEYS) ?: "")
            .put("error", data?.getStringExtra(LoginActivity.RESULT_ERROR) ?: "")
        event("login-done", o.toString())
    }

    override fun onRequestPermissionsResult(
        rq: Int, perms: Array<out String>, grants: IntArray
    ) {
        super.onRequestPermissionsResult(rq, perms, grants)
        val granted = grants.isNotEmpty() && grants[0] == PackageManager.PERMISSION_GRANTED
        when (rq) {
            RQ_GEO -> {
                pendingGeo?.invoke(pendingGeoOrigin ?: "", granted, false)
                pendingGeo = null
                pendingGeoOrigin = null
            }
            RQ_NOTIF -> if (::web.isInitialized)
                web.evaluateJavascript("window.__refresh && window.__refresh()", null)
        }
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        if (::web.isInitialized) {
            // Để JS đóng hộp thoại trước, nếu không có hộp thoại nào thì thoát app.
            web.evaluateJavascript(
                """(function(){
                     var s=document.querySelector('.sheet:not(.hidden)');
                     if(s){s.classList.add('hidden');return 'sheet';}
                     return 'exit';
                   })()"""
            ) { r -> if (r?.contains("exit") == true) finish() }
        } else finish()
    }
}
