package vn.lch.findertag

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import org.json.JSONObject

/** Bốn loại thông báo: ra khỏi vùng, về lại vùng, mất tin, cần đăng nhập lại. */
object Notifier {

    const val CH_OUT = "zone_out"
    const val CH_IN = "zone_in"
    const val CH_WARN = "tracker_warn"
    const val CH_AUTH = "tracker_auth"

    fun ensureChannels(ctx: Context) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
        val nm = ctx.getSystemService(NotificationManager::class.java)
        listOf(
            Triple(CH_OUT, "Thẻ ra khỏi vùng", NotificationManager.IMPORTANCE_HIGH),
            Triple(CH_IN, "Thẻ về lại vùng", NotificationManager.IMPORTANCE_DEFAULT),
            Triple(CH_WARN, "Mất tin, lỗi đọc", NotificationManager.IMPORTANCE_DEFAULT),
            Triple(CH_AUTH, "Cần đăng nhập lại", NotificationManager.IMPORTANCE_HIGH)
        ).forEach { (id, name, imp) ->
            if (nm.getNotificationChannel(id) == null) {
                nm.createNotificationChannel(NotificationChannel(id, name, imp).apply {
                    description = when (id) {
                        CH_OUT -> "Cảnh báo khi thẻ rời khỏi vùng an toàn đã đặt."
                        CH_IN -> "Báo khi thẻ quay lại vùng an toàn."
                        CH_WARN -> "Lâu không có vị trí mới, hoặc không đọc được."
                        else -> "App cần bạn đăng nhập Google lại."
                    }
                    enableVibration(imp == NotificationManager.IMPORTANCE_HIGH)
                })
            }
        }
    }

    private fun channelFor(kind: String) = when (kind) {
        "outside", "outside_remind" -> CH_OUT
        "inside" -> CH_IN
        "auth" -> CH_AUTH
        else -> CH_WARN
    }

    private fun iconFor(@Suppress("UNUSED_PARAMETER") kind: String) = R.drawable.ic_notify

    /** Bắn một cảnh báo do lõi Python trả về. */
    fun fire(ctx: Context, alert: JSONObject) {
        ensureChannels(ctx)
        val kind = alert.optString("kind", "warn")
        val title = alert.optString("title", "Finder Tag")
        val body = alert.optString("body", "")
        val url = alert.optString("url", "")
        val tagId = alert.optString("tag_id", "")

        val open = PendingIntent.getActivity(
            ctx, (tagId + kind).hashCode(),
            Intent(ctx, MainActivity::class.java)
                .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )

        val b = NotificationCompat.Builder(ctx, channelFor(kind))
            .setSmallIcon(iconFor(kind))
            .setContentTitle(title)
            .setContentText(body)
            .setStyle(NotificationCompat.BigTextStyle().bigText(body))
            .setContentIntent(open)
            .setAutoCancel(true)
            .setCategory(
                if (kind.startsWith("outside")) NotificationCompat.CATEGORY_ALARM
                else NotificationCompat.CATEGORY_STATUS
            )
            .setPriority(
                if (kind.startsWith("outside") || kind == "auth")
                    NotificationCompat.PRIORITY_HIGH else NotificationCompat.PRIORITY_DEFAULT
            )

        if (url.isNotEmpty() && url != "null") {
            val maps = PendingIntent.getActivity(
                ctx, url.hashCode(),
                Intent(Intent.ACTION_VIEW, Uri.parse(url)),
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
            )
            b.addAction(android.R.drawable.ic_dialog_map, "Mở bản đồ", maps)
        }

        try {
            NotificationManagerCompat.from(ctx)
                .notify((tagId + kind).hashCode() and 0xffffff, b.build())
        } catch (_: SecurityException) {
            // Người dùng chưa cho quyền thông báo. Giao diện đã có cảnh báo riêng về việc này.
        }
    }

    fun test(ctx: Context) {
        fire(ctx, JSONObject()
            .put("kind", "outside")
            .put("title", "⚠️ Thông báo thử")
            .put("body", "Cảnh báo thật sẽ trông như thế này: thẻ ra khỏi vùng, " +
                    "kèm khoảng cách tới tâm vùng và nút mở bản đồ.")
            .put("url", "https://www.google.com/maps/search/?api=1&query=10.7769,106.7009")
            .put("tag_id", "test"))
    }
}
