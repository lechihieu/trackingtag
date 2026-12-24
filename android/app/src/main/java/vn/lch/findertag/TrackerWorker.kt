package vn.lch.findertag

import android.content.Context
import android.os.PowerManager
import android.util.Log
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject

/** Lượt đọc vị trí chạy trong nền. */
class TrackerWorker(ctx: Context, params: WorkerParameters) : CoroutineWorker(ctx, params) {

    override suspend fun doWork(): Result = withContext(Dispatchers.IO) {
        val ctx = applicationContext
        val t0 = System.currentTimeMillis()
        val fast = inputData.getBoolean("fast", false)
        var note: String

        try {
            // Lượt nhanh chỉ đọc lại thẻ đang ngoài vùng: run_cycle(None, outside_only=True).
            val args: List<Any?> = if (fast) listOf(null, true) else emptyList()
            val raw = Py.callQueued(ctx, "run_cycle", args)
            val o = JSONObject(raw)
            val alerts = o.optJSONArray("alerts")
            if (alerts != null) {
                for (i in 0 until alerts.length()) {
                    Notifier.fire(ctx, alerts.getJSONObject(i))
                }
            }
            // Còn thẻ ngoài vùng thì hẹn lượt đọc nhanh kế tiếp; hết thì dừng vòng nhanh.
            if (o.optBoolean("any_outside", false)) {
                scheduleFast(ctx, o.optInt("outside_interval_minutes", 5))
            } else {
                cancelFast(ctx)
            }
            note = if (o.optBoolean("ok")) {
                val results = o.optJSONArray("results")
                val n = results?.length() ?: 0
                val bad = (0 until n).count { !results!!.getJSONObject(it).optBoolean("ok") }
                val a = alerts?.length() ?: 0
                val later = o.optJSONArray("skipped")?.length() ?: 0
                if (n == 0) o.optString("note", "không có thẻ nào được bật")
                else "$n thẻ, $bad hỏng, $a cảnh báo" +
                        (if (later > 0) ", hoãn $later thẻ sang lượt sau" else "")
            } else {
                "DỪNG: " + o.optString("error", "lỗi không rõ")
            }
        } catch (e: Throwable) {
            Log.e("FinderTag", "Lượt nền hỏng", e)
            note = "LỖI ${e.javaClass.simpleName}: ${e.message}"
        }

        Prefs.of(ctx).edit().putLong(Prefs.LAST_WORKER_AT, System.currentTimeMillis()).apply()
        logLine(ctx, (if (fast) "[nhanh] " else "") + note, System.currentTimeMillis() - t0)
        Result.success()
    }

    /** Ghi tiếp vào cùng nhật ký của phép thử chạy nền, để chuỗi nhịp không bị đứt. */
    private fun logLine(ctx: Context, note: String, ms: Long) {
        try {
            val pm = ctx.getSystemService(PowerManager::class.java)
            val exempt = pm.isIgnoringBatteryOptimizations(ctx.packageName)
            val idle = pm.isDeviceIdleMode
            val stamp = SimpleDateFormat("dd/MM HH:mm:ss", Locale.US).format(Date())
            val line = "$stamp  $note  (${ms} ms, ${if (exempt) "miễn" else "BỊ"} tối ưu pin" +
                    (if (idle) ", máy đang ngủ sâu" else "") + ")\n"
            val f = File(ctx.filesDir, "heartbeat.log")
            if (f.length() > 220_000L) f.delete()
            f.appendText(line)
        } catch (e: Throwable) {
            Log.w("FinderTag", "Không ghi được nhật ký nền", e)
        }
    }

    companion object {
        const val NAME = "finder-tag-cycle"
        const val FAST_NAME = "finder-tag-fast"

        /** Đặt hoặc đổi lịch chạy nền. Android không cho chu kỳ dưới 15 phút. */
        fun schedule(ctx: Context, minutes: Int) {
            val m = minutes.coerceAtLeast(15).toLong()
            val req = PeriodicWorkRequestBuilder<TrackerWorker>(m, TimeUnit.MINUTES)
                .setConstraints(
                    Constraints.Builder()
                        .setRequiredNetworkType(NetworkType.CONNECTED)
                        .build()
                )
                .setBackoffCriteria(androidx.work.BackoffPolicy.EXPONENTIAL, 10, TimeUnit.MINUTES)
                .addTag(NAME)
                .build()
            WorkManager.getInstance(ctx)
                .enqueueUniquePeriodicWork(NAME, ExistingPeriodicWorkPolicy.UPDATE, req)
            Prefs.of(ctx).edit()
                .putInt(Prefs.SCHEDULE_MINUTES, m.toInt())
                .putBoolean(Prefs.SCHEDULED, true)
                .apply()
            Log.i("FinderTag", "Đã đặt lịch nền mỗi $m phút")
        }

        fun cancel(ctx: Context) {
            WorkManager.getInstance(ctx).cancelUniqueWork(NAME)
            cancelFast(ctx)
            Prefs.of(ctx).edit().putBoolean(Prefs.SCHEDULED, false).apply()
        }

        /**
         * Hẹn một lượt đọc nhanh (chạy một lần) khi đang có thẻ ngoài vùng.
         * Dùng OneTimeWork nên không vướng trần 15 phút của lịch định kỳ. Lượt
         * này khi chạy xong sẽ tự hẹn lượt kế nếu thẻ vẫn còn ngoài vùng, và tự
         * dừng khi mọi thẻ đã về vùng. Lịch định kỳ vẫn chạy song song và sẽ
         * bật lại vòng nhanh nếu nó bị hệ thống cắt.
         */
        fun scheduleFast(ctx: Context, minutes: Int) {
            val m = minutes.coerceAtLeast(2).toLong()
            val req = OneTimeWorkRequestBuilder<TrackerWorker>()
                .setInitialDelay(m, TimeUnit.MINUTES)
                .setInputData(workDataOf("fast" to true))
                .setConstraints(
                    Constraints.Builder()
                        .setRequiredNetworkType(NetworkType.CONNECTED)
                        .build()
                )
                .addTag(FAST_NAME)
                .build()
            WorkManager.getInstance(ctx)
                .enqueueUniqueWork(FAST_NAME, ExistingWorkPolicy.REPLACE, req)
        }

        fun cancelFast(ctx: Context) {
            WorkManager.getInstance(ctx).cancelUniqueWork(FAST_NAME)
        }
    }
}

object Prefs {
    const val FILE = "findertag"
    const val SCHEDULE_MINUTES = "schedule_minutes"
    const val SCHEDULED = "scheduled"
    const val LAST_WORKER_AT = "last_worker_at"

    fun of(ctx: Context) = ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE)
}
