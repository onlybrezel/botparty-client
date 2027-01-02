package live.botparty.robot.board

import kotlinx.coroutines.flow.StateFlow
import kotlinx.serialization.json.JsonElement
import live.botparty.robot.control.Permit

/** Something that turns commands into movement. */
interface Board {
    val state: StateFlow<BoardState>

    /** From now on [maintain] connects to the board. */
    fun open()

    /** Look for the board and connect to it. Called every second while the robot runs. */
    suspend fun maintain()

    /**
     * Send one command. Blocks, and throws [BoardException] if it did not get through or
     * RobotStopped if a stop came first.
     */
    fun run(permit: Permit, command: String, value: JsonElement?)

    /** Stop everything that moves. Blocks, and throws [BoardException] if it did not get through. */
    fun stop()

    /** Stop and let go of the board. */
    fun close()
}

class BoardException(message: String, cause: Throwable? = null) : Exception(message, cause)

sealed interface BoardState {
    data object None : BoardState

    /** Plugged in or chosen, but the robot is not running. */
    data class Found(val name: String, val wireless: Boolean = false) : BoardState

    data class NeedsPermission(val name: String) : BoardState

    data class Starting(val name: String) : BoardState

    data class Ready(val name: String) : BoardState

    data class Failed(val name: String, val reason: String) : BoardState
}
