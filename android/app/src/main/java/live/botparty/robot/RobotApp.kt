package live.botparty.robot

import android.app.Application
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.hardware.usb.UsbManager
import androidx.core.content.ContextCompat
import live.botparty.robot.board.UsbBoards

class RobotApp : Application() {
    val robot by lazy { Robot(this) }

    override fun onCreate() {
        super.onCreate()
        val before = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { thread, error ->
            runCatching { robot.lastStop() }
            before?.uncaughtException(thread, error)
        }
        val plugs = object : BroadcastReceiver() {
            override fun onReceive(context: Context, intent: Intent) = robot.boardChanged()
        }
        val events = IntentFilter().apply {
            addAction(UsbManager.ACTION_USB_DEVICE_ATTACHED)
            addAction(UsbManager.ACTION_USB_DEVICE_DETACHED)
        }
        ContextCompat.registerReceiver(this, plugs, events, ContextCompat.RECEIVER_EXPORTED)
        ContextCompat.registerReceiver(this, plugs, IntentFilter(UsbBoards.PERMISSION), ContextCompat.RECEIVER_NOT_EXPORTED)
    }
}

val Context.robot get() = (applicationContext as RobotApp).robot
