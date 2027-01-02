package live.botparty.robot.net

import java.io.IOException
import kotlin.random.Random
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener

fun websocketUrl(server: String): String =
    (if (server.startsWith("http://")) "ws://" else "wss://") + server.substringAfter("://") + "/ws"

/** Keeps the control connection open and hands incoming messages to the robot, as gateway.py does. */
class Gateway(
    private val http: OkHttpClient,
    private val url: String,
    private val robotToken: () -> String,
    private val handler: Handler,
    private val jitterMillis: () -> Long = { Random.nextLong(500) },
    private val now: () -> Long = { System.nanoTime() / 1_000_000 },
) {
    interface Handler {
        fun onCommand(command: ControlCommand)
        fun onEmergencyStop()
        fun onActions(data: JsonObject)
        suspend fun onConnected()
        suspend fun onDisconnected()

        /** Another device with the same connection code has taken over. */
        fun onReplaced()

        /** Sign in again. Null if that worked, otherwise the milliseconds to wait. */
        suspend fun refreshLogin(): Long?
    }

    private sealed interface Event {
        class Text(val text: String) : Event
        class Closed(val reason: String) : Event
    }

    private class LoginRejected(message: String) : Exception(message)
    private class Replaced : Exception()

    @Volatile private var socket: WebSocket? = null
    private val wake = Channel<Unit>(Channel.CONFLATED)
    private var announcedPause: Long? = null
    private var justSignedIn = false
    private var wasStable = false

    val connected get() = socket != null

    /** False if there is no connection. */
    fun send(event: String, data: JsonObject): Boolean = socket?.send(writeMessage(event, data)) ?: false

    /** The network is back: do not wait for the next try. */
    fun retryNow() {
        wake.trySend(Unit)
    }

    suspend fun run(): Nothing {
        var failures = 0
        while (true) {
            announcedPause = null
            var pause: Long? = null
            var patient = false
            try {
                connectAndListen()
            } catch (error: LoginRejected) {
                RobotLog.info("The robot login is no longer valid (${error.message}), signing in again")
                pause = handler.refreshLogin()
                if (pause == null && !justSignedIn) {
                    justSignedIn = true
                    pause = 0
                }
            } catch (_: Replaced) {
                RobotLog.warn("Another device is using this connection code. Waiting before the next try.")
                handler.onReplaced()
                pause = MAX_RETRY
                patient = true
            } catch (error: IOException) {
                RobotLog.warn("Control connection failed: ${error.message ?: error.javaClass.simpleName}")
            }
            if (wasStable) {
                failures = 0
                wasStable = false
            }
            val wait = pause ?: ((announcedPause ?: minOf(1_000L shl minOf(failures, 5), MAX_RETRY)) + jitterMillis())
            failures++
            RobotLog.info("Reconnecting in ${(wait + 500) / 1000} s")
            wake.tryReceive()
            if (wait > 0) {
                withTimeoutOrNull(wait) {
                    do wake.receive() while (patient || announcedPause != null)
                }
            }
        }
    }

    private suspend fun connectAndListen() {
        val events = Channel<Event>(Channel.UNLIMITED)
        val ws = http.newWebSocket(Request.Builder().url(url).build(), Listener(events))
        try {
            withTimeoutOrNull(CLAIM_TIMEOUT) { claim(ws, events) } ?: throw IOException("the server does not answer")
            socket = ws
            justSignedIn = false
            val connectedAt = now()
            RobotLog.info("The robot is online")
            try {
                handler.onConnected()
                while (true) {
                    when (val event = events.receive()) {
                        is Event.Text -> handle(readMessage(event.text))
                        is Event.Closed -> {
                            if (event.reason.startsWith("Replaced")) throw Replaced()
                            throw IOException("closed ${event.reason}".trim())
                        }
                    }
                }
            } finally {
                wasStable = now() - connectedAt > STABLE_AFTER
                socket = null
                handler.onDisconnected()
            }
        } finally {
            ws.cancel()
        }
    }

    private suspend fun claim(ws: WebSocket, events: Channel<Event>) {
        ws.send(
            writeMessage(
                Protocol.ROBOT_CLAIM,
                buildJsonObject {
                    put("robotAuthToken", robotToken())
                    put("protocolVersion", Protocol.VERSION)
                },
            ),
        )
        while (true) {
            val event = events.receive()
            if (event is Event.Closed) throw IOException("the server closed the connection ${event.reason}".trim())
            val message = readMessage((event as Event.Text).text)
            when {
                message.event == Protocol.ROBOT_CLAIM && message.data.flag("success") == true -> return
                message.event == Protocol.ROBOT_CLAIM || message.event == Protocol.ERROR ->
                    throw LoginRejected(says(message, "no reason given"))
                else -> handle(message)
            }
        }
    }

    private fun handle(message: Message) {
        when (message.event) {
            Protocol.CONTROL_EMERGENCY_STOP -> handler.onEmergencyStop()
            Protocol.CONTROL_COMMAND -> {
                val command = ControlCommand.from(message.data)
                if (command != null) handler.onCommand(command) else RobotLog.warn("Ignored an unreadable command")
            }
            Protocol.ROBOT_ACTIONS -> handler.onActions(message.data)
            Protocol.ERROR -> RobotLog.warn("Message from the server: ${says(message, "unknown error")}")
            Protocol.SERVER_SHUTDOWN -> {
                val pause = message.data.number("retryAfterMs")?.toLong() ?: 12_000
                announcedPause = pause.coerceIn(1_000, MAX_ANNOUNCED_PAUSE)
                RobotLog.info(says(message, "The server restarts."))
            }
        }
    }

    private fun says(message: Message, default: String) = redact(message.data.text("message") ?: default).take(240)

    private class Listener(private val events: Channel<Event>) : WebSocketListener() {
        override fun onMessage(webSocket: WebSocket, text: String) {
            events.trySend(Event.Text(text))
        }

        override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
            webSocket.close(1000, null)
            events.trySend(Event.Closed(reason.ifEmpty { "(code $code)" }))
        }

        override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
            events.trySend(Event.Closed("(${t.javaClass.simpleName})"))
        }
    }

    private companion object {
        const val CLAIM_TIMEOUT = 10_000L
        const val MAX_RETRY = 30_000L
        const val MAX_ANNOUNCED_PAUSE = 60_000L
        const val STABLE_AFTER = 10_000L
    }
}
