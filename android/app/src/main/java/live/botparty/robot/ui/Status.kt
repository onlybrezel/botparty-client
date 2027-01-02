package live.botparty.robot.ui

import live.botparty.robot.RobotView
import live.botparty.robot.Texts
import live.botparty.robot.board.BoardState
import live.botparty.robot.net.ClaimResult
import live.botparty.robot.net.Link

/** The state in a few words, also for the notification. */
fun statusLine(view: RobotView): String = when {
    !view.running -> Texts.OFF
    view.client.emergency -> Texts.EMERGENCY_STOP
    view.client.link == Link.ONLINE ->
        if (view.media.viewers > 0) Texts.online(view.media.viewers) else Texts.ONLINE_ALONE
    view.client.link == Link.CONNECTING && view.online -> Texts.CONNECTING
    else -> Texts.NOT_CONNECTED
}

enum class Fix { NEW_CODE, ALLOW_BOARD, NONE }

data class Problem(val title: String, val next: String, val fix: Fix = Fix.NONE)

/** What is wrong and what helps, the most important first. */
fun problems(view: RobotView): List<Problem> = buildList {
    if (view.running) {
        val link = view.client.link
        when {
            link == Link.CODE_REJECTED && view.client.message != null -> add(Problem(Texts.BLOCKED, view.client.message))
            link == Link.CODE_REJECTED -> add(Problem(Texts.CODE_INVALID, Texts.CODE_INVALID_TEXT, Fix.NEW_CODE))
            link == Link.TAKEN_OVER -> add(Problem(Texts.TAKEN_OVER, Texts.TAKEN_OVER_TEXT, Fix.NEW_CODE))
            link != Link.ONLINE && !view.online -> add(Problem(Texts.OFFLINE, Texts.OFFLINE_TEXT))
            link == Link.UNREACHABLE -> add(Problem(Texts.SERVER_DOWN, Texts.SERVER_DOWN_TEXT))
            view.media.problem != null && view.media.problem != view.cameraProblem ->
                add(Problem(Texts.NO_VIDEO, view.media.problem))
        }
    }
    view.media.microphoneProblem?.let { add(Problem(Texts.NO_SOUND, it)) }
    when (val board = view.board) {
        is BoardState.NeedsPermission ->
            add(Problem(Texts.boardNeedsPermission(board.name), Texts.BOARD_NEEDS_PERMISSION_TEXT, Fix.ALLOW_BOARD))
        is BoardState.Failed -> add(Problem(Texts.boardSilent(board.name), board.reason))
        else -> if (view.boardLost) add(Problem(Texts.BOARD_GONE, Texts.BOARD_GONE_TEXT))
    }
    if (view.heatSteps > 0) add(Problem(Texts.HOT, Texts.HOT_TEXT))
}

/** Name and state of the board for its line on the main screen. */
fun boardLine(board: BoardState): Pair<String, String> = when (board) {
    BoardState.None -> Texts.NO_BOARD to Texts.NO_BOARD_TEXT
    is BoardState.Found -> board.name to if (board.wireless) Texts.BOARD_CHOSEN else Texts.BOARD_PLUGGED_IN
    is BoardState.NeedsPermission -> board.name to Texts.BOARD_WAITS
    is BoardState.Starting -> board.name to Texts.BOARD_STARTING
    is BoardState.Ready -> board.name to Texts.BOARD_READY
    is BoardState.Failed -> board.name to Texts.BOARD_SILENT
}

/** Why a connection code did not work. Null if it did. */
fun whyNotConnected(result: ClaimResult, online: Boolean): String? = when (result) {
    is ClaimResult.Success -> null
    is ClaimResult.Rejected -> result.message ?: Texts.CODE_REJECTED
    is ClaimResult.Unreachable -> if (online) Texts.SERVER_SILENT else Texts.NO_INTERNET
}
