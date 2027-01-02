package live.botparty.robot

import java.io.IOException
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.asCoroutineDispatcher
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonPrimitive
import live.botparty.robot.board.SerialBoard
import live.botparty.robot.control.RobotControl
import live.botparty.robot.net.ControlCommand
import live.botparty.robot.net.text
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

private class Rig(runMillis: Long = 5_000, waitMillis: Long = 1_000, stopMillis: Long = 1_000) {
    val arduino = FakeArduino()
    val answers = ConcurrentHashMap<String, String>()
    val changes = mutableListOf<Boolean>()
    private val thread = Executors.newSingleThreadExecutor().asCoroutineDispatcher()
    val scope = CoroutineScope(SupervisorJob() + thread)
    private val board = SerialBoard(arduino, { 115_200 })
    val control = RobotControl(
        scope, board,
        answer = { _, data ->
            val old = answers.put(data.text("commandId")!!, data.text("message") ?: data.text("status")!!)
            assertNull("answered twice", old)
        },
        onEmergencyChange = { changes += it },
        maxRunMillis = runMillis, maxWaitMillis = waitMillis, stopTimeoutMillis = stopMillis,
    )
    private var count = 0

    suspend fun <T> own(work: suspend () -> T): T = withContext(thread) { work() }

    suspend fun press(command: String, value: Any? = null): String {
        val id = "$command-${count++}"
        val json = when (value) {
            is Int -> JsonPrimitive(value)
            is String -> JsonPrimitive(value)
            else -> null
        }
        own { control.onCommand(ControlCommand(command, id, json)) }
        return id
    }

    suspend fun answer(id: String): String {
        until { answers.containsKey(id) }
        return answers.getValue(id)
    }

    suspend fun send(command: String, value: Any? = null) = answer(press(command, value))

    fun run(test: suspend Rig.() -> Unit) = runBlocking {
        board.open()
        board.maintain()
        arduino.lines.clear()
        scope.launch { control.commandLoop() }
        try {
            test()
        } finally {
            arduino.hold?.countDown()
            scope.coroutineContext[Job]!!.cancelAndJoin()
            thread.close()
        }
    }
}

/** The same cases as in tests/test_control.py, with the board behind it. */
class ControlTest {
    @Test
    fun `drives again after a normal stop`() = Rig().run {
        assertEquals("ACK", send("forward"))
        assertEquals("ACK", send("stop"))
        assertEquals("ACK", send("left"))
        assertEquals(listOf("forward", "stop", "left"), arduino.lines)
    }

    @Test
    fun `sliders and own buttons reach the board, chat and speech do not`() = Rig().run {
        send("speed", 75)
        send("horn")
        assertEquals("ACK", send("chat"))
        assertEquals("tts_disabled", send("say", "hello"))
        assertEquals(listOf("speed 75", "horn"), arduino.lines)
    }

    @Test
    fun `stops when no new drive command arrives`() = Rig(runMillis = 120).run {
        repeat(4) {
            send("forward")
            delay(40)
        }
        assertFalse("stop" in arduino.lines)
        until { arduino.lines.last() == "stop" }
        send("horn") // is not a movement and has no end
        delay(200)
        assertEquals("horn", arduino.lines.last())
    }

    @Test
    fun `a stop wins over waiting and running commands`() = Rig().run {
        arduino.hold = CountDownLatch(1)
        val running = press("forward")
        until { arduino.arriving == "forward" }
        val waiting = press("left")
        val stop = press("stop")
        val after = press("right") // pressed after the stop, so this one counts
        assertEquals("stopped", answer(waiting))
        arduino.hold!!.countDown()
        assertEquals("ACK", answer(stop))
        assertEquals("stopped", answer(running))
        assertEquals("ACK", answer(after))
        assertEquals("right", arduino.lines.last())
        assertEquals("stop", arduino.lines[arduino.lines.size - 2])
    }

    @Test
    fun `only the newest drive command waits and old ones are dropped`() = Rig(waitMillis = 50).run {
        arduino.hold = CountDownLatch(1)
        val horn = press("horn")
        until { arduino.arriving == "horn" }
        val first = press("forward")
        val second = press("left")
        assertEquals("replaced", answer(first))
        delay(100)
        arduino.hold!!.countDown()
        assertEquals("ACK", answer(horn))
        assertEquals("too_late", answer(second))
        assertEquals(listOf("horn"), arduino.lines)
    }

    @Test
    fun `an emergency stop stays until the owner releases it`() = Rig().run {
        send("forward")
        control.emergencyStop()
        for (command in listOf("forward", "horn")) assertEquals("emergency_stopped", send(command))
        assertEquals("ACK", send("stop"))
        assertEquals("emergency_stopped", send("forward"))
        own { control.restartBoard() }
        assertEquals("emergency_stopped", send("forward"))
        own { control.releaseEmergencyStop(control.safety.emergencies) }
        assertEquals("ACK", send("forward"))
        assertEquals(listOf(true, false), changes)
    }

    @Test
    fun `an emergency stop from another thread gets past a command that hangs`() = Rig(stopMillis = 50).run {
        arduino.hold = CountDownLatch(1)
        val running = press("forward")
        until { arduino.arriving == "forward" }
        control.emergencyStop() // returns at once
        assertTrue(control.safety.emergency)
        arduino.hold!!.countDown()
        assertEquals("stopped", answer(running))
        until { arduino.lines.lastOrNull() == "stop" }
        assertEquals("emergency_stopped", send("forward"))
    }

    @Test
    fun `releasing does not cancel a new emergency stop`() = Rig().run {
        control.emergencyStop()
        until { arduino.lines.lastOrNull() == "stop" }
        arduino.hold = CountDownLatch(1)
        arduino.arriving = null
        val release = scope.launch {
            try {
                control.releaseEmergencyStop(control.safety.emergencies)
                fail("released")
            } catch (_: IllegalStateException) {
                // pressed again
            }
        }
        until { arduino.arriving == "stop" }
        control.emergencyStop()
        arduino.hold!!.countDown()
        release.join()
        assertTrue(control.safety.emergency)
    }

    @Test
    fun `a failed stop blocks driving until a new one works`() = Rig().run {
        arduino.writeError = IOException("cable")
        assertEquals("stop_unconfirmed", send("stop"))
        assertTrue(control.stopFailed)
        assertEquals("unsupported_command", send("forward")) // the board is gone
        arduino.writeError = null
        own { control.maintain() }
        assertFalse(control.stopFailed)
        assertEquals("ACK", send("forward"))
    }

    @Test
    fun `a stop that hangs is reported and blocks commands until it is done`() = Rig(stopMillis = 50).run {
        arduino.hold = CountDownLatch(1)
        assertEquals("stop_unconfirmed", send("stop"))
        val horn = press("horn")
        delay(50)
        assertTrue(arduino.lines.isEmpty())
        arduino.hold!!.countDown()
        assertEquals("ACK", answer(horn))
        assertEquals(listOf("stop", "horn"), arduino.lines)
    }

    @Test
    fun `without a board commands are refused`() = Rig().run {
        arduino.unplug()
        assertEquals("unsupported_command", send("forward"))
        assertEquals("ACK", send("stop"))
    }

    @Test
    fun `nothing moves after the end`() = Rig().run {
        send("forward")
        own { control.close() }
        assertEquals("stop", arduino.lines.last())
        assertEquals("emergency_stopped", send("forward"))
        assertEquals("stop", arduino.lines.last())
    }
}
