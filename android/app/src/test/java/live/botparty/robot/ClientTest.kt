package live.botparty.robot

import java.util.UUID
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import live.botparty.robot.board.SerialBoard
import live.botparty.robot.net.ClaimResult
import live.botparty.robot.net.Connection
import live.botparty.robot.net.Link
import live.botparty.robot.net.Message
import live.botparty.robot.net.RobotClient
import live.botparty.robot.net.RobotLog
import live.botparty.robot.net.Server
import live.botparty.robot.net.StreamPolicy
import live.botparty.robot.net.Timing
import live.botparty.robot.net.flag
import live.botparty.robot.net.httpClient
import live.botparty.robot.net.obj
import live.botparty.robot.net.parseObject
import live.botparty.robot.net.readMessage
import live.botparty.robot.net.text
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** A small BotParty server that sends the payloads of the real one, as tests/fake_backend.py. */
private class FakeBackend : Dispatcher() {
    val server = MockWebServer().also { it.dispatcher = this }
    val url get() = server.url("/").toString().trimEnd('/')
    val claims = CopyOnWriteArrayList<JsonObject>()
    val received = CopyOnWriteArrayList<Message>()
    val http = CopyOnWriteArrayList<Pair<String, JsonObject>>()

    @Volatile var claimStatus = 201
    @Volatile var claimMessage = "Invalid claim token"
    @Volatile var validLogin = ""
    @Volatile var connections = 0
    @Volatile var socket: WebSocket? = null
    @Volatile var queued = """{"robotId":"r","stream":null,"actions":[]}"""

    override fun dispatch(request: RecordedRequest): MockResponse {
        val path = request.path.orEmpty()
        if (path == "/ws") return MockResponse().withWebSocketUpgrade(Listener())
        val body = parseObject(request.body.readUtf8())!!
        if (path == "/api/v1/robots/claim") {
            claims += body
            if (claimStatus != 201) {
                return MockResponse().setResponseCode(claimStatus).setBody("""{"message":"$claimMessage"}""")
            }
            validLogin = "robot-login-${claims.size}"
            return MockResponse().setResponseCode(201).setBody(
                """{"robotId":"r","token":"livekit-token","robotAuthToken":"$validLogin","livekitUrl":"ws://127.0.0.1:7880",
                    "ingress":null,"stream":{"targetBitrateKbps":null,"activeCameraId":null,"cameras":[]}}""",
            )
        }
        if (request.getHeader("Authorization") != "Bearer $validLogin") {
            return MockResponse().setResponseCode(401).setBody("""{"message":"Invalid robot authorization"}""")
        }
        val name = path.removePrefix("/api/v1/robots/")
        http += name to body
        return MockResponse().setResponseCode(201).setBody(if (name == "actions/poll") queued else """{"ok":true}""")
    }

    private inner class Listener : WebSocketListener() {
        override fun onMessage(webSocket: WebSocket, text: String) {
            val message = readMessage(text)
            if (message.event != "robot:claim") {
                received += message
                return
            }
            if (message.data.text("robotAuthToken") != validLogin) {
                webSocket.send("""{"event":"error","data":{"message":"Invalid robot authorization"}}""")
                webSocket.close(1008, "Invalid robot authorization")
                return
            }
            webSocket.send("""{"event":"robot:claim","data":{"success":true,"robotId":"r","protocolVersion":1}}""")
            socket = webSocket
            connections++
        }

        override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
            webSocket.close(1000, null)
        }

        override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) = Unit
    }

    fun send(text: String) = check(socket!!.send(text))

    fun actions(vararg types: String, stream: String = "null"): String {
        val actions = types.joinToString(",") { """{"id":"${UUID.randomUUID()}","type":"$it","durationSec":30,"alreadyQueued":false}""" }
        return """{"event":"robot:actions","data":{"robotId":"r","stream":$stream,"actions":[$actions]}}"""
    }

    /** Send a command and return the robot's answer. */
    suspend fun command(name: String, value: String = "null"): String {
        val id = UUID.randomUUID().toString()
        send("""{"event":"control:command","data":{"commandId":"$id","command":"$name","value":$value,"timestamp":1000,"metadata":{}}}""")
        fun answers() = received.filter { it.event == "control:ack" && it.data.text("commandId") == id }
        until { answers().isNotEmpty() }
        return answers().single().data.let { it.text("message") ?: it.text("status")!! }
    }

    fun telemetry() = received.lastOrNull { it.event == "robot:telemetry" }?.data ?: JsonObject(emptyMap())

    fun drop() = socket!!.close(1012, "Server restarting")
}

class ClientTest {
    private val arduino = FakeArduino()
    private val media = FakeMedia()
    private val owed = CopyOnWriteArrayList<Boolean>()
    private lateinit var client: RobotClient

    private fun create(server: FakeBackend) = RobotClient(
        connection = Connection(server.url, "connection-code"),
        deviceKey = "device-key",
        board = SerialBoard(arduino, { 115_200 }),
        media = media,
        device = { emptyMap() },
        boardProblem = { Texts.BOARD_MISSING.takeIf { !arduino.pluggedIn } },
        keepEmergency = { owed += it },
        allowInsecure = true,
        timing = Timing(
            reportMillis = 100, telemetryMillis = 100, logMillis = 50, minRetryMillis = 50,
            rejectedRetryMillis = 50, renewalPauseMillis = 60_000, jitterMillis = { 0 },
        ),
    )

    private fun scenario(
        prepare: FakeBackend.() -> Unit = {},
        connected: Boolean = true,
        test: suspend FakeBackend.() -> Unit,
    ) = runBlocking {
        val server = FakeBackend().apply(prepare)
        server.server.start()
        client = create(server).start()
        try {
            if (connected) until { server.connections == 1 && client.state.value.link == Link.ONLINE && arduino.lines.isNotEmpty() }
            server.test()
        } finally {
            withTimeout(5_000) { client.shutdown() }
            server.server.shutdown()
        }
    }

    private val stopped get() = client.control.safety.emergency

    @Test
    fun `drive, stop, emergency stop and release`() = scenario {
        assertEquals("connection-code", claims.single().text("claimToken"))
        assertEquals("device-key", claims.single().text("deviceKey"))
        assertEquals("ACK", command("forward"))
        assertEquals("ACK", command("stop", """{"reason":"Turn ended"}"""))
        assertEquals("ACK", command("forward", "120"))
        assertEquals(listOf("stop", "forward", "stop", "forward 120"), arduino.lines)

        send("""{"event":"control:emergency-stop","data":{"robotId":"r"}}""")
        assertEquals("emergency_stopped", command("forward"))
        assertEquals("stop", arduino.lines.last())
        until { telemetry().flag("emergencyStopped") == true }

        send(actions("reset_safety"))
        until { telemetry().flag("emergencyStopped") == false }
        assertEquals("ACK", command("forward"))
    }

    @Test
    fun `a release that still waits does not release a later emergency stop`() = scenario {
        client.emergencyStop()
        until { arduino.lines.size == 2 }
        arduino.hold = CountDownLatch(1)
        arduino.arriving = null
        send(actions("reset_safety", "reset_safety"))
        until { arduino.arriving == "stop" }
        client.emergencyStop()
        arduino.hold!!.countDown()
        until { arduino.lines.size >= 4 } // the stops of both releases
        delay(100)
        assertEquals("emergency_stopped", command("forward"))

        send(actions("reset_safety"))
        until { !stopped }
        assertEquals("ACK", command("forward"))
    }

    @Test
    fun `the motors stop when the connection is lost`() = scenario {
        command("forward")
        drop()
        until { arduino.lines.last() == "stop" }
        until { connections == 2 }
        assertEquals("ACK", command("forward"))
        assertEquals(1, claims.size)
    }

    @Test
    fun `an emergency stop survives a lost connection`() = scenario {
        send("""{"event":"control:emergency-stop","data":{}}""")
        until { stopped }
        drop()
        until { connections == 2 }
        assertEquals("emergency_stopped", command("forward"))
    }

    @Test
    fun `the red button on the phone reaches the server and only the website releases it`() = scenario {
        command("forward")
        client.emergencyStop()
        assertTrue(client.state.value.emergency)
        assertEquals("emergency_stopped", command("forward"))
        until { telemetry().flag("emergencyStopped") == true }
        assertEquals(listOf(true), owed)
        send("""{"event":"control:emergency-stop","data":{}}""") // the server keeps it from now on
        until { owed.lastOrNull() == false }
        assertTrue(stopped)
        send(actions("reset_safety"))
        until { !client.state.value.emergency }
        assertEquals("ACK", command("forward"))
    }

    @Test
    fun `signs in again when the login has expired`() = scenario {
        validLogin = "another-login"
        drop()
        until { connections == 2 }
        assertEquals(2, claims.size)
        assertEquals("ACK", command("forward"))
    }

    @Test
    fun `a rejected code ends the video and is tried again`() = scenario {
        until { "run" in media.events }
        claimStatus = 401
        validLogin = "another-login"
        drop()
        until { client.state.value.link == Link.CODE_REJECTED }
        until { media.events.last() == "end" }
        assertNull(client.state.value.message)
        claimStatus = 201
        until { connections == 2 }
        until { media.events.last() == "run" }
    }

    @Test
    fun `says when a moderator took the robot offline`() = scenario(
        prepare = {
            claimStatus = 403
            claimMessage = "A moderator took this robot offline"
        },
        connected = false,
    ) {
        until { client.state.value.message == "A moderator took this robot offline" }
        val result = Server(httpClient(), true).claim(Connection(url, "connection-code"), "device-key")
        assertEquals("A moderator took this robot offline", (result as ClaimResult.Rejected).message)
    }

    @Test
    fun `a server restart uses the announced pause and keeps the video`() = scenario {
        send("""{"event":"server:shutdown","data":{"message":"BotParty is restarting","retryAfterMs":1000}}""")
        val closed = System.nanoTime()
        drop()
        until { connections == 2 }
        assertTrue(TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - closed) >= 950)
        assertTrue(media.state.value.connected)
    }

    @Test
    fun `waits when another device took over`() = scenario {
        socket!!.close(1012, "Replaced by newer robot claim")
        until { client.state.value.link == Link.TAKEN_OVER }
        client.networkReturned() // not a reason to fight for the connection
        delay(1_300)
        assertEquals(1, connections)
    }

    @Test
    fun `tries again at once when the network is back`() = scenario {
        send("""{"event":"error","data":{"message":"test"}}""")
        repeat(3) { round ->
            drop()
            until { client.state.value.link != Link.ONLINE || connections > round + 1 }
            until {
                client.networkReturned()
                connections == round + 2 && client.state.value.link == Link.ONLINE
            }
        }
    }

    @Test
    fun `broken messages do not end the connection`() = scenario {
        for (raw in listOf("{", "[]", "null", """{"event":5}""", """{"event":"new:event","data":{}}""")) send(raw)
        send("""{"event":"control:command","data":{"value":1}}""")
        send("""{"event":"robot:actions","data":{"actions":"none"}}""")
        send("""{"event":"control:command","data":{"command":"stop"}}""")
        assertEquals("ACK", command("horn"))
        assertEquals(1, connections)
    }

    @Test
    fun `actions from the dashboard run once`() = scenario {
        RobotLog.info("claim_token: hunter2")
        val message = actions("update_client", "restart_video", "restart_control", "something_new", "set_log_stream")
        send(message)
        send(message)
        until { http.any { it.first == "logs" } }
        until { arduino.opened == 2 }
        assertEquals(1, media.events.count { it == "restart" })
        val lines = http.filter { it.first == "logs" }.flatMap { it.second["lines"] as JsonArray }.joinToString()
        assertTrue("The robot is online" in lines)
        assertFalse("hunter2" in lines)
    }

    @Test
    fun `the choice of the website reaches the camera`() = scenario {
        send(actions(stream = """{"targetBitrateKbps":500,"pictures":{"front":"SMOOTH"},"efficiencyMode":false}"""))
        until { media.events.lastOrNull() is StreamPolicy && (media.events.last() as StreamPolicy).bitrateLimit == 500 }
        val cameras = telemetry()["cameras"] as JsonArray
        assertEquals("front", (cameras.single() as JsonObject).text("id"))
        assertTrue(telemetry().flag("livekitConnected") == true)
    }

    @Test
    fun `the owner is told that the board is gone`() = scenario {
        arduino.unplug()
        until { telemetry().text("motorProblem") == Texts.BOARD_MISSING }
        assertEquals("unsupported_command", command("forward"))
        arduino.pluggedIn = true
        until { "motorProblem" !in telemetry() }
    }

    @Test
    fun `switching off stops the motors and does not look like an emergency stop`() {
        lateinit var server: FakeBackend
        scenario {
            server = this
            command("forward")
        }
        assertEquals("stop", arduino.lines.last())
        assertFalse(server.received.any { it.data.flag("emergencyStopped") == true })
        assertFalse(client.state.value.emergency)
    }

    @Test
    fun `reports over HTTP while the control connection does not work`() = scenario(connected = false) {
        until { connections == 1 }
        // The server hangs up before it has read anything more.
        validLogin = "x"
        claimStatus = 500
        queued = parseObject(actions("reset_safety"))!!.obj("data").toString()
        client.emergencyStop()
        drop()
        until { client.state.value.link != Link.ONLINE }
        claimStatus = 201
        until { http.any { it.first == "heartbeat" } || connections == 2 }
        assertTrue(owed.contains(true))
    }
}
