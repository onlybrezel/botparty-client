package live.botparty.robot

import android.Manifest
import android.annotation.SuppressLint
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.net.wifi.WifiManager
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.drop
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.launch
import live.botparty.robot.net.RobotLog
import live.botparty.robot.ui.statusLine

/** Keeps the robot running while the screen is off or another app is open. */
class RobotService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private val awake by lazy {
        getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "botparty:robot")
    }
    private val wifi by lazy {
        @Suppress("DEPRECATION") // the newer mode only works while the screen is on
        applicationContext.getSystemService(WifiManager::class.java)
            .createWifiLock(WifiManager.WIFI_MODE_FULL_HIGH_PERF, "botparty:robot")
    }
    private var work: Job? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            START -> start()
            STOP -> scope.launch {
                robot.stop()
                work?.cancel()
                work = null
                stopSelf(startId)
            }
            // Android has ended the app and started the service again. It may not use the camera now.
            null -> {
                tellEnded(this)
                stopSelf()
            }
        }
        return START_STICKY
    }

    private fun start() {
        try {
            goForeground()
        } catch (error: RuntimeException) { // not allowed in the background
            RobotLog.warn("Android does not allow the camera now: ${error.javaClass.simpleName}")
            tellEnded(this)
            return stopSelf()
        }
        if (work != null) {
            scope.launch { robot.start() } // with a new connection code
            return
        }
        getSystemService(NotificationManager::class.java).cancel(ENDED_ID)
        hold()
        work = scope.launch {
            if (!robot.start()) return@launch stopSelf()
            launch {
                robot.view.map(::statusLine).distinctUntilChanged().collect {
                    getSystemService(NotificationManager::class.java).notify(RUNNING_ID, notification())
                }
            }
            launch {
                // Without viewers nothing big is sent, so the Wi-Fi may save power.
                robot.view.map { it.media.resting }.distinctUntilChanged().collect { resting ->
                    if (resting) letGoOfWifi() else if (!wifi.isHeld) wifi.acquire()
                }
            }
            // The microphone was switched on or off.
            launch {
                robot.view.map { it.settings.microphone }.distinctUntilChanged().drop(1).collect {
                    runCatching { goForeground() }.onFailure { RobotLog.warn("The microphone may not be used now") }
                }
            }
        }
    }

    private fun goForeground() {
        createChannel(this)
        ServiceCompat.startForeground(this, RUNNING_ID, notification(), types())
    }

    private fun types(): Int {
        if (Build.VERSION.SDK_INT < 30) return 0
        val microphone = robot.settings.value.microphone && allowed(Manifest.permission.RECORD_AUDIO)
        return ServiceInfo.FOREGROUND_SERVICE_TYPE_CAMERA or
            if (microphone) ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE else 0
    }

    private fun notification(): Notification {
        val stop = PendingIntent.getService(
            this, 1, Intent(this, RobotService::class.java).setAction(STOP), PendingIntent.FLAG_IMMUTABLE,
        )
        return NotificationCompat.Builder(this, CHANNEL)
            .setSmallIcon(R.drawable.ic_robot)
            .setContentTitle(robot.settings.value.robotName.ifEmpty { getString(R.string.app_name) })
            .setContentText(statusLine(robot.view.value))
            .setContentIntent(openApp(this))
            .setOngoing(true)
            .setSilent(true)
            .setShowWhen(false)
            .setForegroundServiceBehavior(NotificationCompat.FOREGROUND_SERVICE_IMMEDIATE)
            .setCategory(NotificationCompat.CATEGORY_SERVICE)
            .addAction(0, Texts.STOP, stop)
            .build()
    }

    @SuppressLint("WakelockTimeout") // the robot runs for hours; let go in onDestroy
    private fun hold() {
        if (!awake.isHeld) awake.acquire()
        if (!wifi.isHeld) wifi.acquire()
    }

    private fun letGoOfWifi() {
        if (wifi.isHeld) wifi.release()
    }

    override fun onDestroy() {
        robot.switchOff() // when Android ends the service; otherwise it is off already
        letGoOfWifi()
        if (awake.isHeld) awake.release()
        scope.cancel()
        super.onDestroy()
    }

    companion object {
        private const val START = "start"
        private const val STOP = "stop"
        private const val CHANNEL = "running"
        private const val ENDED_CHANNEL = "ended"
        private const val RUNNING_ID = 1
        private const val ENDED_ID = 2

        fun start(context: Context) =
            ContextCompat.startForegroundService(context, Intent(context, RobotService::class.java).setAction(START))

        fun stop(context: Context) {
            context.startService(Intent(context, RobotService::class.java).setAction(STOP))
        }

        private fun createChannel(context: Context) {
            val manager = context.getSystemService(NotificationManager::class.java)
            manager.createNotificationChannel(
                NotificationChannel(CHANNEL, Texts.CHANNEL_RUNNING, NotificationManager.IMPORTANCE_LOW),
            )
            manager.createNotificationChannel(
                NotificationChannel(ENDED_CHANNEL, Texts.CHANNEL_ENDED, NotificationManager.IMPORTANCE_HIGH),
            )
        }

        private fun openApp(context: Context) = PendingIntent.getActivity(
            context, 0, Intent(context, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE,
        )

        /** Android starts no camera without the person, so the robot can only ask for help. */
        fun tellEnded(context: Context) {
            if (!context.allowed(Manifest.permission.POST_NOTIFICATIONS) && Build.VERSION.SDK_INT >= 33) return
            createChannel(context)
            val note = NotificationCompat.Builder(context, ENDED_CHANNEL)
                .setSmallIcon(R.drawable.ic_robot)
                .setContentTitle(Texts.ENDED)
                .setContentText(Texts.ENDED_TEXT)
                .setContentIntent(openApp(context))
                .setAutoCancel(true)
                .build()
            context.getSystemService(NotificationManager::class.java).notify(ENDED_ID, note)
        }
    }
}

fun Context.allowed(permission: String) =
    ContextCompat.checkSelfPermission(this, permission) == PackageManager.PERMISSION_GRANTED

/** The phone has restarted while the robot was on. */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Intent.ACTION_BOOT_COMPLETED) return
        if (context.robot.settings.value.running) RobotService.tellEnded(context)
    }
}
