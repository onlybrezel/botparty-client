package live.botparty.robot.board

import java.io.IOException
import java.util.concurrent.locks.ReentrantLock
import kotlin.concurrent.withLock
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.runInterruptible
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import live.botparty.robot.Texts
import live.botparty.robot.control.Permit
import live.botparty.robot.net.RobotLog

/** An open serial connection. Answers of the board are read and thrown away by the implementation. */
interface SerialPort {
    @Throws(IOException::class)
    fun write(data: ByteArray)

    fun close()
}

/** A board that is plugged in, or the chosen one on Bluetooth. Open or not. */
interface SerialDevice {
    /** The same for as long as it stays plugged in. */
    val id: String
    val name: String
    val allowed: Boolean
    val wireless: Boolean get() = false

    /** How long the board needs after opening. An Arduino restarts when its USB port is opened. */
    val bootMillis: Long get() = 2_000

    /** Ask the person for permission to use the board. The answer shows up in [allowed]. */
    fun requestPermission()

    /**
     * Blocks and can be interrupted. [onLost] is called once if the board goes away by itself.
     * A [BoardException] says what the person can do.
     */
    @Throws(IOException::class, BoardException::class)
    fun open(baudRate: Int, onLost: () -> Unit): SerialPort
}

fun interface SerialDevices {
    fun first(): SerialDevice?
}

/** One command as one line of text, for example "forward", "speed 75" or "arm 10 -20" (x and y). */
fun serialLine(command: String, value: JsonElement?): String =
    if (value == null) asText(JsonPrimitive(command)) else "${asText(JsonPrimitive(command))} ${asText(value)}"

private val SPACES = Regex("\\s+")

private fun asText(value: JsonElement): String {
    if (value is JsonObject && value.keys == setOf("x", "y")) {
        return "${asText(value.getValue("x"))} ${asText(value.getValue("y"))}"
    }
    val text = if (value is JsonPrimitive && value.isString) value.content else value.toString()
    val number = if (value is JsonPrimitive && !value.isString) text.toDoubleOrNull() else null
    if (number != null && number % 1.0 == 0.0 && number in -1e15..1e15) return number.toLong().toString()
    return text.trim().replace(SPACES, " ") // one command is always one line
}

/** Arduino or another board that reads lines, compatible with hardware/serial.py. */
class SerialBoard(
    private val devices: SerialDevices,
    private val baudRate: () -> Int,
    private val retryMillis: Long = 5_000,
    private val io: CoroutineDispatcher = Dispatchers.IO,
    private val now: () -> Long = { System.nanoTime() / 1_000_000 },
) : Board {
    override val state = MutableStateFlow<BoardState>(BoardState.None)

    // Held while writing. A stop first ends the permits and then takes the lock, so nothing
    // can be written after it that was sent before it.
    private val lock = ReentrantLock()
    private val maintaining = Mutex()
    private var port: SerialPort? = null
    private var ready = false
    private var closed = true
    private var connected: String? = null
    private var wireless = false
    private var mayAsk = false
    private var failed: String? = null
    private var nextTry = 0L

    /** Show what is plugged in while the robot does not run. */
    fun look() {
        if (lock.withLock { port } != null) return
        val device = devices.first()
        state.value = if (device == null) BoardState.None else BoardState.Found(device.name, device.wireless)
    }

    override fun open() = lock.withLock {
        closed = false
        mayAsk = true
        failed = null
    }

    override suspend fun maintain() {
        // Also called when something is plugged in. Two at a time would open the board twice.
        if (!maintaining.tryLock()) return
        try {
            check()
        } finally {
            maintaining.unlock()
        }
    }

    private suspend fun check() {
        val device = devices.first()
        if (lock.withLock { port != null && connected != device?.let(::key) }) {
            // Another board takes over, or this one was unplugged.
            withContext(io) { runCatching { stop() } }
            lost("The board was unplugged")
        }
        if (lock.withLock { port != null || closed }) return
        // Android itself asks when a board is plugged in later, and two questions are one too many.
        val ask = mayAsk
        mayAsk = false
        when {
            device == null -> {
                failed = null
                state.value = BoardState.None
            }
            !device.allowed -> {
                state.value = BoardState.NeedsPermission(device.name)
                if (ask) device.requestPermission()
            }
            failed == device.id && now() < nextTry -> Unit
            else -> connect(device)
        }
    }

    /** Changes with the speed too, so that a new setting is used at once. */
    private fun key(device: SerialDevice) = if (device.wireless) device.id else "${device.id}@${baudRate()}"

    private suspend fun connect(device: SerialDevice) {
        if (state.value !is BoardState.Failed) state.value = BoardState.Starting(device.name)
        try {
            if (!openPort(device)) return
            state.value = BoardState.Starting(device.name)
            delay(device.bootMillis)
            withContext(io) {
                lock.withLock {
                    if (port == null) return@withLock
                    write("stop") // whatever the sketch did while it started
                    ready = true
                    failed = null
                    state.value = BoardState.Ready(device.name)
                    RobotLog.info("Connected to ${device.name}")
                }
            }
        } catch (error: CancellationException) {
            throw error
        } catch (error: Exception) { // also a SecurityException when the permission is gone
            if (failed != device.id) RobotLog.warn("Cannot open ${device.name}: ${error.message}")
            failed = device.id
            nextTry = now() + retryMillis
            lock.withLock { drop() }
            val reason = (error as? BoardException)?.message ?: Texts.BOARD_CANNOT_OPEN
            state.value = BoardState.Failed(device.name, reason)
        }
    }

    /** False if the robot was switched off in the meantime. Opening can take seconds, so a stop must not wait for it. */
    private suspend fun openPort(device: SerialDevice): Boolean {
        var opened: SerialPort? = null
        var gone = false
        try {
            return runInterruptible(io) {
                val new = device.open(baudRate()) {
                    lock.withLock {
                        gone = true
                        if (port != null && port === opened) lost("The connection to the board was lost")
                    }
                }
                lock.withLock {
                    opened = new
                    if (gone) throw IOException("the connection was lost")
                    if (closed) return@withLock false
                    port = new
                    connected = key(device)
                    wireless = device.wireless
                    true
                }
            }
        } finally {
            // Nobody else knows this port if it was not taken.
            lock.withLock { opened?.takeIf { it !== port }?.close() }
        }
    }

    override fun run(permit: Permit, command: String, value: JsonElement?) = lock.withLock {
        permit.ensureActive() // the button may have been released in the meantime
        if (!ready) throw BoardException("The board is not connected.")
        write(serialLine(command, value))
    }

    /** Without a board there is nothing to stop, and a new connection starts with a stop. */
    override fun stop() = lock.withLock { if (ready) write("stop") }

    override fun close() = lock.withLock {
        closed = true
        try {
            stop()
        } catch (error: BoardException) {
            RobotLog.warn("The board did not get the last stop: ${error.message}")
        }
        drop()
        look()
    }

    private fun write(line: String) {
        val port = port ?: throw BoardException("The board is not connected.")
        try {
            port.write("$line\n".toByteArray())
        } catch (error: IOException) {
            lost("The connection to the board was lost")
            throw BoardException("The connection to the board was lost.", error)
        }
    }

    private fun lost(reason: String) = lock.withLock {
        if (port == null) return@withLock
        val name = (state.value as? BoardState.Ready)?.name
        val wireless = this.wireless
        drop()
        // A board on Bluetooth is still there as far as anyone knows.
        state.value = if (wireless && name != null) BoardState.Starting(name) else BoardState.None
        RobotLog.warn(reason)
    }

    private fun drop() {
        val old = port
        port = null
        ready = false
        connected = null
        old?.close()
    }
}
