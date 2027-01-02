package live.botparty.robot

import java.io.IOException
import java.util.concurrent.CountDownLatch
import java.util.concurrent.CopyOnWriteArrayList
import kotlinx.coroutines.awaitCancellation
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.withTimeout
import live.botparty.robot.board.SerialDevice
import live.botparty.robot.board.SerialDevices
import live.botparty.robot.board.SerialPort
import live.botparty.robot.media.CameraReport
import live.botparty.robot.media.CameraState
import live.botparty.robot.media.Media
import live.botparty.robot.media.MediaState
import live.botparty.robot.net.StreamPolicy

suspend fun until(condition: () -> Boolean) = withTimeout(5_000) { while (!condition()) delay(5) }

/** An Arduino on a cable that can be pulled. Keeps every line it got. */
class FakeArduino(
    override val name: String = "Arduino Uno",
    override val id: String = "usb-1",
    override val wireless: Boolean = false,
) : SerialDevice, SerialDevices {
    val lines = CopyOnWriteArrayList<String>()
    override val bootMillis = 0L

    @Volatile override var allowed = true
    @Volatile var pluggedIn = true
    @Volatile var openError: Exception? = null
    @Volatile var writeError: IOException? = null
    @Volatile var asked = 0
    @Volatile var opened = 0
    @Volatile var closed = 0

    /** Holds back a line until it is counted down. */
    @Volatile var hold: CountDownLatch? = null
    @Volatile var arriving: String? = null
    private var onLost: (() -> Unit)? = null

    override fun first(): SerialDevice? = takeIf { pluggedIn }

    override fun requestPermission() {
        asked++
    }

    override fun open(baudRate: Int, onLost: () -> Unit): SerialPort {
        openError?.let { throw it }
        opened++
        this.onLost = onLost
        return object : SerialPort {
            override fun write(data: ByteArray) {
                val line = String(data)
                check(line.endsWith("\n") && line.count { it == '\n' } == 1)
                arriving = line.trim()
                hold?.await()
                writeError?.let { throw it }
                if (!pluggedIn) throw IOException("unplugged")
                lines += line.trim()
            }

            override fun close() {
                closed++
            }
        }
    }

    fun unplug() {
        pluggedIn = false
        onLost?.invoke()
    }
}

class FakeMedia : Media {
    val events = CopyOnWriteArrayList<Any>()
    override val state = MutableStateFlow(MediaState())
    override val frames = 7L

    override fun report() = CameraReport("Phone, rear camera", CameraState.LIVE, 720, 1280, 25)

    override fun setPolicy(policy: StreamPolicy) {
        events += policy
    }

    override fun restart() {
        events += "restart"
    }

    override suspend fun run(url: String, token: String) {
        check(url == "ws://127.0.0.1:7880" && token == "livekit-token")
        events += "run"
        state.value = MediaState(connected = true)
        try {
            awaitCancellation()
        } finally {
            state.value = MediaState()
            events += "end"
        }
    }
}
