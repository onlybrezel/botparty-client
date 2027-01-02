package live.botparty.robot

import live.botparty.robot.board.BoardState
import live.botparty.robot.media.MediaState
import live.botparty.robot.net.ClientState
import live.botparty.robot.net.Link
import live.botparty.robot.ui.Fix
import live.botparty.robot.ui.boardLine
import live.botparty.robot.ui.problems
import live.botparty.robot.ui.statusLine
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class StatusTest {
    private val online = RobotView(running = true, client = ClientState(Link.ONLINE))

    @Test
    fun `the state in a few words`() {
        assertEquals("Off", statusLine(RobotView()))
        assertEquals("Connecting", statusLine(RobotView(running = true)))
        assertEquals("Online, no viewers", statusLine(online))
        assertEquals("Online, 1 viewer", statusLine(online.copy(media = MediaState(viewers = 1))))
        assertEquals("Online, 3 viewers", statusLine(online.copy(media = MediaState(viewers = 3))))
        assertEquals("Emergency stop", statusLine(online.copy(client = ClientState(Link.ONLINE, emergency = true))))
        assertEquals("Not connected", statusLine(RobotView(running = true, online = false)))
    }

    @Test
    fun `problems name what helps`() {
        assertTrue(problems(online).isEmpty())
        val rejected = problems(RobotView(running = true, client = ClientState(Link.CODE_REJECTED))).single()
        assertEquals(Fix.NEW_CODE, rejected.fix)
        val blocked = problems(RobotView(running = true, client = ClientState(Link.CODE_REJECTED, "Taken offline by a moderator"))).single()
        assertEquals("Taken offline by a moderator", blocked.next)
        val offline = problems(RobotView(running = true, client = ClientState(Link.UNREACHABLE), online = false)).single()
        assertEquals("No internet", offline.title)
        val board = problems(online.copy(board = BoardState.NeedsPermission("Arduino Uno"))).single()
        assertEquals(Fix.ALLOW_BOARD, board.fix)
        assertEquals("The board is gone", problems(online.copy(boardLost = true)).single().title)
    }

    @Test
    fun `a board on Bluetooth is not called plugged in`() {
        assertEquals("Plugged in", boardLine(BoardState.Found("Arduino Uno")).second)
        assertEquals("Connects when you press Start", boardLine(BoardState.Found("Robot car", wireless = true)).second)
    }
}
