package vn.lch.findertag

import android.app.Application
import androidx.work.WorkManager

class App : Application() {
    override fun onCreate() {
        super.onCreate()
        Notifier.ensureChannels(this)

        // Bản thử trước đây đặt lịch cho HeartbeatWorker, lớp đó không còn.
        // Không huỷ thì WorkManager cứ thử dựng lại rồi báo lỗi mỗi 15 phút.
        try {
            WorkManager.getInstance(this).cancelUniqueWork("heartbeat")
        } catch (_: Throwable) {}

        // Nạp lõi Python ở luồng nền: lần đầu mất vài giây giải nén thư viện.
        Thread({ Py.boot(this) }, "py-boot").apply { isDaemon = true }.start()
    }
}
