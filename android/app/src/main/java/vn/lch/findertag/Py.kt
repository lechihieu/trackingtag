package vn.lch.findertag

import android.content.Context
import android.util.Log
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import java.util.concurrent.Executors
import org.json.JSONObject

/**
 * Cầu nối sang lõi Python.
 *
 * Mọi lệnh nặng (đọc vị trí, đăng nhập) chạy lần lượt trên MỘT luồng, để không
 * có hai lượt gọi Google chồng nhau. Lệnh nhẹ (đọc CSDL) chạy ở luồng khác để
 * giao diện không bị đứng trong lúc đang đọc vị trí.
 */
object Py {
    private const val TAG = "FinderTagPy"

    /** Lệnh phải chạy lần lượt, một lúc một cái. */
    private val HEAVY = setOf(
        "run_cycle", "refresh_tags", "self_test", "register_device",
        "save_oauth_token", "save_vault_keys", "import_secrets", "sign_out"
    )

    private val heavy = Executors.newSingleThreadExecutor { r ->
        Thread(r, "py-heavy").apply { isDaemon = true }
    }
    private val light = Executors.newFixedThreadPool(2) { r ->
        Thread(r, "py-light").apply { isDaemon = true }
    }

    @Volatile private var core: PyObject? = null
    @Volatile private var initError: String? = null

    /** Gọi một lần trong Application.onCreate. */
    @Synchronized
    fun boot(ctx: Context) {
        if (core != null || initError != null) return
        try {
            if (!Python.isStarted()) Python.start(AndroidPlatform(ctx.applicationContext))
            val py = Python.getInstance()
            val mod = py.getModule("core")
            val res = mod.callAttr("init", ctx.applicationContext.filesDir.absolutePath).toString()
            Log.i(TAG, "init: $res")
            core = mod
        } catch (e: Throwable) {
            initError = "${e.javaClass.simpleName}: ${e.message}"
            Log.e(TAG, "Không khởi động được lõi Python", e)
        }
    }

    private fun module(ctx: Context): PyObject {
        core?.let { return it }
        boot(ctx)
        return core ?: throw IllegalStateException(
            initError ?: "Lõi Python chưa khởi động"
        )
    }

    /**
     * Chạy và chờ kết quả, nhưng vẫn xếp hàng chung với các lệnh nặng khác.
     * Việc chạy nền dùng hàm này, để một lượt đọc trong nền không chạy chồng
     * lên lượt người dùng bấm tay.
     */
    fun callQueued(ctx: Context, fn: String, args: List<Any?>): String = try {
        val pool = if (fn in HEAVY) heavy else light
        pool.submit<String> { callSync(ctx, fn, args) }.get()
    } catch (e: Throwable) {
        val cause = e.cause ?: e
        Log.e(TAG, "Lỗi khi xếp hàng gọi $fn", cause)
        errJson("${cause.javaClass.simpleName}: ${cause.message ?: "lỗi không rõ"}")
    }

    /** Chạy đồng bộ, không xếp hàng. Chỉ gọi từ luồng nền. */
    fun callSync(ctx: Context, fn: String, args: List<Any?>): String = try {
        val mod = module(ctx)
        val out = if (args.isEmpty()) mod.callAttr(fn)
                  else mod.callAttr(fn, *args.toTypedArray())
        out?.toString() ?: errJson("Hàm $fn không trả về gì")
    } catch (e: Throwable) {
        Log.e(TAG, "Lỗi khi gọi $fn", e)
        errJson("${e.javaClass.simpleName}: ${e.message ?: "lỗi không rõ"}")
    }

    /** Chạy nền rồi gọi lại trên luồng gọi tiếp theo của bạn. */
    fun callAsync(ctx: Context, fn: String, args: List<Any?>, then: (String) -> Unit) {
        val pool = if (fn in HEAVY) heavy else light
        pool.execute { then(callSync(ctx, fn, args)) }
    }

    fun errJson(msg: String): String = JSONObject()
        .put("ok", false).put("error", msg).put("code", "native").toString()
}
