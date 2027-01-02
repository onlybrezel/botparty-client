package live.botparty.robot

import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import live.botparty.robot.board.boardName
import live.botparty.robot.board.serialLine
import live.botparty.robot.control.canonicalCommand
import live.botparty.robot.control.isMovement
import live.botparty.robot.control.isSpeech
import live.botparty.robot.net.Claim
import live.botparty.robot.net.ControlCommand
import live.botparty.robot.net.StreamPolicy
import live.botparty.robot.net.cleanCode
import live.botparty.robot.net.cleanServer
import live.botparty.robot.net.cleanVideoUrl
import live.botparty.robot.net.parseObject
import live.botparty.robot.net.readActions
import live.botparty.robot.net.readConnectLink
import live.botparty.robot.net.readMessage
import live.botparty.robot.net.redact
import live.botparty.robot.net.robotNameFrom
import live.botparty.robot.net.websocketUrl
import live.botparty.robot.net.writeMessage
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ProtocolTest {
    private fun json(text: String) = parseObject(text)!!

    @Test
    fun `unknown fields are ignored and null means missing`() {
        val command = ControlCommand.from(json("""{"command":"speed","commandId":"a","value":{"level":3},"buttonId":null}"""))!!
        assertEquals("speed", command.command)
        assertEquals("a", command.id)
        assertEquals(json("""{"level":3}"""), command.value)
        assertNull(ControlCommand.from(json("""{"command":"forward","value":null}"""))!!.value)
        for (broken in listOf("""{"value":1}""", """{"command":5}""", """{"command":""}""", """{"command":"${"x".repeat(65)}"}""")) {
            assertNull(broken, ControlCommand.from(json(broken)))
        }
    }

    @Test
    fun `broken messages have no event`() {
        for (raw in listOf("{", "[]", "null", "", """{"event":5}""", "[".repeat(50_000), "x".repeat(70_000))) {
            assertEquals("", readMessage(raw).event)
        }
        val message = readMessage(writeMessage("robot:telemetry", buildJsonObject { put("a", 1) }))
        assertEquals("robot:telemetry", message.event)
        assertEquals(JsonPrimitive(1), message.data["a"])
    }

    @Test
    fun `stream settings`() {
        val policy = StreamPolicy.from(
            json("""{"targetBitrateKbps":800,"pictures":{"front":"SMOOTH","rear":null},"efficiencyMode":false,"new":1}"""),
        )
        assertEquals(StreamPolicy(800, mapOf("front" to "SMOOTH"), false), policy)
        assertEquals(StreamPolicy(), StreamPolicy.from(json("""{"targetBitrateKbps":null}""")))
    }

    @Test
    fun `unreadable actions are left out`() {
        val actions = readActions(json("""{"actions":[{"type":5},7,{"id":"1","type":"restart_video"},{"id":"2","type":"set_log_stream","durationSec":30}]}"""))
        assertEquals(listOf("restart_video", "set_log_stream"), actions.map { it.type })
        assertEquals(30.0, actions[1].durationSec)
        assertTrue(readActions(json("""{"actions":"none"}""")).isEmpty())
    }

    @Test
    fun `a claim needs all logins`() {
        val full = """{"robotId":"r","token":"t","livekitUrl":"wss://v","robotAuthToken":"a","stream":null}"""
        assertNotNull(Claim.from(json(full)))
        assertNull(Claim.from(json(full.replace("\"a\"", "\"\""))))
    }

    @Test
    fun `movement names are recognised`() {
        for (name in listOf("forward", "F", "turn-left", "Arm Up", "strafe_right", "drive")) assertTrue(name, isMovement(name))
        for (name in listOf("horn", "speed", "stop", "lights_on", "startup")) assertFalse(name, isMovement(name))
        assertEquals("backward", canonicalCommand(" Reverse "))
        for (name in listOf("say", "TTS", "say:Welcome", "hello_tts")) assertTrue(name, isSpeech(name))
        assertFalse(isSpeech("essay"))
    }

    @Test
    fun `lines are the same as from the Raspberry Pi`() {
        assertEquals("forward", serialLine("forward", null))
        assertEquals("speed 75", serialLine("speed", JsonPrimitive(75.0)))
        assertEquals("speed 0.5", serialLine("speed", JsonPrimitive(0.5)))
        assertEquals("light true", serialLine("light", JsonPrimitive(true)))
        assertEquals("arm 10 -20.5", serialLine("arm", json("""{"x":10,"y":-20.5}""")))
        assertEquals("text two lines", serialLine("text", JsonPrimitive("two\nlines")))
        assertEquals("a b", serialLine("a\nb", null))
    }

    @Test
    fun `boards have names that people know`() {
        assertEquals("Arduino Uno", boardName(0x2341, 0x0043, null))
        assertEquals("Arduino Uno R4", boardName(0x2341, 0x1002, "Arduino Uno R4"))
        assertEquals("Board with CH340 chip", boardName(0x1A86, 0x7523, "USB2.0-Serial"))
        assertEquals("USB board", boardName(1, 1, " "))
    }

    @Test
    fun `the link of the QR code`() {
        val link = "botparty-robot://connect?server=https%3A%2F%2Fbotparty.live&code=abc%2Bdef%3D12"
        val connection = readConnectLink(link, false)!!
        assertEquals("https://botparty.live", connection.server)
        assertEquals("abc+def=12", connection.code)
        for (bad in listOf(
            "https://botparty.live",
            "botparty-robot://connect?code=abcdefgh",
            "botparty-robot://connect?server=https%3A%2F%2Fbotparty.live",
            "botparty-robot://connect?server=http%3A%2F%2Fbotparty.live&code=abcdefgh",
            "botparty-robot://other?server=https%3A%2F%2Fbotparty.live&code=abcdefgh",
            "botparty-robot://connect?server=%ZZ&code=abcdefgh",
            "not a link",
        )) assertNull(bad, readConnectLink(bad, false))
    }

    @Test
    fun `servers and codes that people type`() {
        assertEquals("https://botparty.live", cleanServer(" BotParty.live/ ", false))
        assertEquals("https://robots.example.com:8443", cleanServer("https://robots.example.com:8443", false))
        for (bad in listOf("", "http://a.b", "https://u:p@a.b", "https://a.b/x", "https://a.b?x=1", "ftp://a.b")) {
            assertNull(bad, cleanServer(bad, false))
        }
        assertEquals("http://10.0.2.2:4000", cleanServer("http://10.0.2.2:4000", true))
        assertEquals("abcdefgh1234", cleanCode(" abcd efgh\n1234 "))
        for (bad in listOf("", "short", "äöüäöüäöü", "x".repeat(600))) assertNull(bad, cleanCode(bad))
    }

    @Test
    fun `addresses of the connections`() {
        assertEquals("wss://botparty.live/ws", websocketUrl("https://botparty.live"))
        assertEquals("ws://127.0.0.1:4000/ws", websocketUrl("http://127.0.0.1:4000"))
        assertEquals("wss://video.botparty.live", cleanVideoUrl("wss://video.botparty.live/rtc/", false))
        assertNull(cleanVideoUrl("ws://video.botparty.live", false))
    }

    @Test
    fun `the name of the robot comes from the video login`() {
        val middle = java.util.Base64.getUrlEncoder().withoutPadding().encodeToString("""{"name":"Käfer"}""".toByteArray())
        assertEquals("Käfer", robotNameFrom("a.$middle.b"))
        for (bad in listOf("", "a", "a.%%.b", "a.e30.b")) assertEquals("", robotNameFrom(bad))
    }

    @Test
    fun `secrets are hidden`() {
        for (line in listOf(
            "claim_token: hunter2",
            """{"robotAuthToken":"hunter2"}""",
            "wifi_password: my dog hunter2",
            "Authorization: Bearer hunter2",
            "rtsp://user:hunter2@camera.local/stream",
            "signed in with eyJhbGciOi.hunter2hunter2.abc",
        )) assertFalse(line, "hunter2" in redact(line))
        assertEquals("key (hidden)", redact("key ${"ab".repeat(32)}"))
        assertEquals("The robot is online", redact("The robot is online"))
    }
}
