package vn.lch.findertag

import android.annotation.SuppressLint
import android.app.Activity
import android.content.Intent
import android.graphics.Color
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.util.Log
import android.view.Gravity
import android.view.ViewGroup
import android.webkit.CookieManager
import android.webkit.JavascriptInterface
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView

/**
 * Hai bước đăng nhập, cùng một kho cookie:
 *
 *  - bước "oauth": mở trang EmbeddedSetup rồi chờ Google đặt cookie oauth_token.
 *  - bước "vault": mở trang mở kho khoá, trang này gọi thẳng vào giao diện tên "mm"
 *    mà Android vốn cung cấp cho nó.
 *
 * Nếu Google từ chối đăng nhập trong khung này thì dùng đường lui: đăng nhập trên
 * máy tính rồi dán secrets.json vào app. App KHÔNG giả dạng trình duyệt khác.
 */
class LoginActivity : Activity() {

    companion object {
        const val EXTRA_STEP = "step"          // "oauth" | "vault"
        const val EXTRA_URL = "url"            // cho bước vault
        const val RESULT_STEP = "step"
        const val RESULT_TOKEN = "token"
        const val RESULT_KEYS = "keys"
        const val RESULT_ERROR = "error"
        private const val SETUP_URL = "https://accounts.google.com/EmbeddedSetup"
    }

    private lateinit var web: WebView
    private lateinit var status: TextView
    private lateinit var bar: ProgressBar
    private var step = "oauth"
    private var vaultUrl = ""
    private var finished = false
    private val handler = Handler(Looper.getMainLooper())
    private var poll: Runnable? = null
    private var navigatedToVault = false

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(saved: Bundle?) {
        super.onCreate(saved)
        step = intent.getStringExtra(EXTRA_STEP) ?: "oauth"
        vaultUrl = intent.getStringExtra(EXTRA_URL) ?: ""

        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.parseColor("#0f1115"))
        }

        // ---- thanh trên
        val top = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(12), dp(10), dp(12), dp(10))
            setBackgroundColor(Color.parseColor("#12151b"))
        }
        status = TextView(this).apply {
            text = if (step == "oauth") "Bước 1: đăng nhập Google"
                   else "Bước 2: mở kho khoá mã hoá"
            setTextColor(Color.parseColor("#e8eaf0"))
            textSize = 14f
            layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f)
        }
        val close = Button(this).apply {
            text = "Đóng"
            setOnClickListener { done(null, null, null) }
        }
        top.addView(status)
        if (step == "vault") {
            top.addView(Button(this).apply {
                text = "Tới trang khoá"
                setOnClickListener { gotoVault() }
            })
        }
        top.addView(close)

        bar = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply {
            isIndeterminate = true
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, dp(3))
        }

        web = WebView(this)
        val holder = FrameLayout(this).apply {
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f)
            addView(web)
        }

        root.addView(top, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT))
        root.addView(bar)
        root.addView(holder)
        setContentView(root)

        CookieManager.getInstance().setAcceptCookie(true)
        CookieManager.getInstance().setAcceptThirdPartyCookies(web, true)

        web.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            databaseEnabled = true
            useWideViewPort = true
            loadWithOverviewMode = true
            setSupportZoom(true)
            builtInZoomControls = true
            displayZoomControls = false
        }

        web.webViewClient = object : WebViewClient() {
            override fun onPageStarted(v: WebView?, url: String?, favicon: android.graphics.Bitmap?) {
                bar.visibility = ProgressBar.VISIBLE
            }

            override fun onPageFinished(v: WebView?, url: String?) {
                bar.visibility = ProgressBar.GONE
                Log.i("FinderTagLogin", "trang: $url")
                if (step == "oauth") {
                    checkCookie()
                } else if (step == "vault" && !navigatedToVault && url != null &&
                           url.startsWith("https://myaccount.google.com")) {
                    // Đã đăng nhập xong, chuyển sang trang kho khoá như bản máy tính làm.
                    gotoVault()
                }
            }

            override fun shouldOverrideUrlLoading(v: WebView?, req: WebResourceRequest?): Boolean = false
        }

        if (step == "vault") {
            web.addJavascriptInterface(VaultBridge(), "mm")
            web.loadUrl("https://accounts.google.com/")
            status.text = "Đăng nhập rồi chờ chuyển trang, hoặc bấm \"Tới trang khoá\""
        } else {
            web.loadUrl(SETUP_URL)
            startPolling()
        }
    }

    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()

    // ------------------------------------------------------------ bước 1
    private fun startPolling() {
        poll = object : Runnable {
            override fun run() {
                if (finished) return
                if (!checkCookie()) handler.postDelayed(this, 1200)
            }
        }
        handler.postDelayed(poll!!, 1500)
    }

    private fun checkCookie(): Boolean {
        if (finished) return true
        val raw = CookieManager.getInstance().getCookie("https://accounts.google.com") ?: return false
        val token = raw.split(";")
            .map { it.trim() }
            .firstOrNull { it.startsWith("oauth_token=") }
            ?.substringAfter("=")
        if (token.isNullOrBlank()) return false
        CookieManager.getInstance().flush()
        done("oauth", token, null)
        return true
    }

    // ------------------------------------------------------------ bước 2
    private fun gotoVault() {
        if (vaultUrl.isBlank()) {
            done(null, null, "Thiếu địa chỉ trang kho khoá.")
            return
        }
        navigatedToVault = true
        status.text = "Đang mở kho khoá…"
        web.loadUrl(vaultUrl)
    }

    /**
     * Giao diện "mm" khai ĐÚNG hai hàm mà bản desktop của thư viện khai, không hơn.
     *
     * Quan trọng: KHÔNG khai getDroidGuardResult (và không bọc bằng Proxy trả về hàm
     * cho mọi tên). Nếu trang kho khoá dò thấy có getDroidGuardResult, nó sẽ đi theo
     * đường chứng thực Google Play rồi treo. Thiếu hàm đó, trang tự chuyển sang đường
     * web thường: nhập khoá màn hình của thiết bị rồi trả khoá qua setVaultSharedKeys —
     * đúng như chạy trên Chrome máy tính.
     *
     * Các hàm phụ trang có thể gọi (log, showView, setNativeUiDimmed…) nếu không có thì
     * trang nuốt lỗi và chạy tiếp, giống hệt bản desktop; không cần khai.
     */
    inner class VaultBridge {
        /** Trang kho khoá gọi hàm này khi đã mở được khoá. */
        @JavascriptInterface
        fun setVaultSharedKeys(str: String?, vaultKeys: String?) {
            Log.i("FinderTagLogin", "setVaultSharedKeys, ${vaultKeys?.length ?: 0} ký tự")
            runOnUiThread { done("vault", null, null, vaultKeys) }
        }

        @JavascriptInterface
        fun closeView() {
            Log.i("FinderTagLogin", "closeView")
            runOnUiThread {
                if (!finished) done(null, null, "Trang kho khoá đã đóng mà chưa trả khoá.")
            }
        }
    }

    // ------------------------------------------------------------ kết thúc
    private fun done(stepName: String?, token: String?, error: String?, keys: String? = null) {
        if (finished) return
        finished = true
        poll?.let { handler.removeCallbacks(it) }
        val data = Intent()
            .putExtra(RESULT_STEP, stepName ?: step)
            .putExtra(RESULT_TOKEN, token)
            .putExtra(RESULT_KEYS, keys)
            .putExtra(RESULT_ERROR, error)
        setResult(RESULT_OK, data)
        finish()
    }

    override fun onDestroy() {
        poll?.let { handler.removeCallbacks(it) }
        try {
            web.stopLoading()
            (web.parent as? ViewGroup)?.removeView(web)
            web.destroy()
        } catch (_: Throwable) {}
        super.onDestroy()
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        if (web.canGoBack()) web.goBack() else done(null, null, null)
    }
}
