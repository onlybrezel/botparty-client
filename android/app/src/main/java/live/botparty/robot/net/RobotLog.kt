package live.botparty.robot.net

import java.time.LocalTime
import java.time.format.DateTimeFormatter
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/** The robot's own log. It goes to the dashboard while the owner is looking at it, without secrets. */
object RobotLog {
    private const val LINES = 400
    private const val BATCH = 50
    private const val MAX_LINE = 1_000
    private val TIME = DateTimeFormatter.ofPattern("HH:mm:ss")

    private val lines = ArrayDeque<String>()
    private var batch = emptyList<String>()
    private var enabledUntil = Long.MIN_VALUE

    /** Also prints to the phone's log in debug builds. */
    var print: ((String) -> Unit)? = null

    fun info(message: String) = add("INFO", message)

    fun warn(message: String) = add("WARNING", message)

    private fun add(level: String, message: String) {
        val line = "${LocalTime.now().format(TIME)} [$level] ${redact(message)}".take(MAX_LINE)
        synchronized(lines) {
            if (lines.size == LINES) lines.removeFirst()
            lines.addLast(line)
        }
        print?.invoke(line)
    }

    fun enable(seconds: Double) {
        enabledUntil = System.nanoTime() + (seconds * 1e9).toLong()
    }

    /** Send the next lines. A batch that did not arrive is sent again. */
    suspend fun upload(post: suspend (JsonObject) -> Boolean) {
        if (enabledUntil == Long.MIN_VALUE || System.nanoTime() - enabledUntil >= 0) return
        if (batch.isEmpty()) {
            batch = synchronized(lines) { List(minOf(BATCH, lines.size)) { lines.removeFirst() } }
        }
        if (batch.isEmpty()) return
        if (post(JsonObject(mapOf("lines" to JsonArray(batch.map(::JsonPrimitive)))))) batch = emptyList()
    }
}
