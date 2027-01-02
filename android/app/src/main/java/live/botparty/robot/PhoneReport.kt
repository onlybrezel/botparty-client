package live.botparty.robot

import android.app.ActivityManager
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.os.BatteryManager
import android.os.SystemClock
import androidx.core.content.ContextCompat
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonPrimitive
import live.botparty.robot.net.DeviceReport
import live.botparty.robot.net.oneDecimal

/** Android does not tell apps how busy the processor is, so there is no cpuPercent. */
class PhoneReport(private val context: Context) : DeviceReport {
    private val activities = context.getSystemService(ActivityManager::class.java)

    override fun values(): Map<String, JsonElement> = buildMap {
        put("clientVersion", JsonPrimitive("Android ${BuildConfig.VERSION_NAME}"))
        val memory = ActivityManager.MemoryInfo().also(activities::getMemoryInfo)
        put("memoryPercent", JsonPrimitive(oneDecimal(100.0 * (1 - memory.availMem.toDouble() / memory.totalMem))))
        put("uptimeSec", JsonPrimitive(SystemClock.elapsedRealtime() / 1000))
        batteryTemperature(context)?.let { put("temperatureC", JsonPrimitive(it)) }
    }
}

/** The only temperature that every phone gives to apps. */
fun batteryTemperature(context: Context): Double? {
    val battery = ContextCompat.registerReceiver(
        context, null, IntentFilter(Intent.ACTION_BATTERY_CHANGED), ContextCompat.RECEIVER_NOT_EXPORTED,
    )
    val tenths = battery?.getIntExtra(BatteryManager.EXTRA_TEMPERATURE, 0) ?: 0
    return (tenths / 10.0).takeIf { it > 0 }
}
