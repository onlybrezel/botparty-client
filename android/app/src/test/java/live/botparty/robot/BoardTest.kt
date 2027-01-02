package live.botparty.robot

import java.io.IOException
import java.util.concurrent.CountDownLatch
import kotlin.concurrent.thread
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.joinAll
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import live.botparty.robot.board.BoardException
import live.botparty.robot.board.BoardState
import live.botparty.robot.board.SerialBoard
import live.botparty.robot.board.SerialDevice
import live.botparty.robot.control.RobotStopped
import live.botparty.robot.control.Safety
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class BoardTest {
    private val arduino = FakeArduino()
    private val safety = Safety()
    private var clock = 0L
    private var baudRate = 115_200
    private var device: () -> SerialDevice? = arduino::first
    private val board = SerialBoard({ device() }, { baudRate }, now = { clock })

    private fun send(command: String) = board.run(safety.issuePermit(), command, null)

    @Test
    fun `finds the board, stops it first and passes commands on`() = runBlocking {
        board.open()
        board.maintain()
        assertEquals(BoardState.Ready("Arduino Uno"), board.state.value)
        send("forward")
        board.close()
        assertEquals(listOf("stop", "forward", "stop"), arduino.lines)
        assertEquals(1, arduino.closed)
        assertEquals(BoardState.Found("Arduino Uno"), board.state.value)
    }

    @Test
    fun `opens the board only once when it is plugged in and looked for at the same time`() = runBlocking {
        board.open()
        List(5) { launch(Dispatchers.Default) { board.maintain() } }.joinAll()
        assertEquals(1, arduino.opened)
        assertEquals(listOf("stop"), arduino.lines)
    }

    @Test
    fun `nothing is opened while the robot is off`() = runBlocking {
        board.look()
        board.maintain()
        assertEquals(0, arduino.opened)
        assertEquals(BoardState.Found("Arduino Uno"), board.state.value)
        board.stop() // nothing to stop
        assertThrows(BoardException::class.java) { send("forward") }
        Unit
    }

    @Test
    fun `asks for permission only at the start because Android asks when a board is plugged in`() = runBlocking {
        arduino.allowed = false
        board.open()
        repeat(3) { board.maintain() }
        assertEquals(BoardState.NeedsPermission("Arduino Uno"), board.state.value)
        assertEquals(1, arduino.asked)
        arduino.pluggedIn = false
        board.maintain()
        arduino.pluggedIn = true
        board.maintain()
        assertEquals(1, arduino.asked)
        arduino.allowed = true
        board.maintain()
        assertEquals(BoardState.Ready("Arduino Uno"), board.state.value)
    }

    @Test
    fun `comes back after the cable was pulled`() = runBlocking {
        board.open()
        board.maintain()
        arduino.unplug()
        assertEquals(BoardState.None, board.state.value)
        assertThrows(BoardException::class.java) { send("forward") }
        board.maintain()
        arduino.pluggedIn = true
        board.maintain()
        assertEquals(BoardState.Ready("Arduino Uno"), board.state.value)
        assertEquals(listOf("stop", "stop"), arduino.lines)
    }

    @Test
    fun `a write that fails ends the connection`() = runBlocking {
        board.open()
        board.maintain()
        arduino.writeError = IOException("gone")
        assertThrows(BoardException::class.java) { send("forward") }
        assertEquals(BoardState.None, board.state.value)
        assertEquals(1, arduino.closed)
    }

    @Test
    fun `a board that cannot be opened is tried again after a while`() = runBlocking {
        arduino.openError = IOException("busy")
        board.open()
        board.maintain()
        assertEquals(BoardState.Failed("Arduino Uno", Texts.BOARD_CANNOT_OPEN), board.state.value)
        arduino.openError = null
        board.maintain()
        assertEquals(0, arduino.opened)
        clock = 5_000
        board.maintain()
        assertEquals(BoardState.Ready("Arduino Uno"), board.state.value)
    }

    @Test
    fun `a new speed opens the board again`() = runBlocking {
        board.open()
        board.maintain()
        baudRate = 9_600
        board.maintain()
        assertEquals(2, arduino.opened)
        assertEquals(1, arduino.closed)
    }

    @Test
    fun `a board on USB takes over from Bluetooth and the old one is stopped`() = runBlocking {
        val car = FakeArduino("Robot car", "AA:BB", wireless = true)
        device = { car.first() }
        board.open()
        board.maintain()
        assertEquals(BoardState.Ready("Robot car"), board.state.value)
        send("forward")
        device = { arduino.first() }
        board.maintain()
        assertEquals("stop", car.lines.last())
        assertEquals(1, car.closed)
        assertEquals(BoardState.Ready("Arduino Uno"), board.state.value)
    }

    @Test
    fun `a stop that came first wins against a command that is about to be written`() = runBlocking {
        board.open()
        board.maintain()
        val permit = safety.issuePermit()
        safety.stop()
        board.stop()
        assertThrows(RobotStopped::class.java) { board.run(permit, "forward", null) }
        assertEquals(listOf("stop", "stop"), arduino.lines)
    }

    /** The red button and a command at the same moment: the last line is always a stop. */
    @Test
    fun `no command gets behind a stop`() = runBlocking {
        board.open()
        board.maintain()
        repeat(500) {
            val safety = Safety()
            val start = CountDownLatch(1)
            val driver = thread {
                val permit = safety.issuePermit()
                start.await()
                runCatching { board.run(permit, "forward", null) }
            }
            val button = thread {
                start.await()
                Thread.yield()
                safety.stop(emergency = true)
                board.stop()
            }
            while (driver.state != Thread.State.WAITING) Thread.onSpinWait()
            start.countDown()
            driver.join()
            button.join()
            assertEquals("stop", arduino.lines.last())
        }
        assertTrue("forward" in arduino.lines)
    }
}
