package live.botparty.robot.control

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Deferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.async
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import live.botparty.robot.board.Board
import live.botparty.robot.board.BoardState
import live.botparty.robot.net.ControlCommand
import live.botparty.robot.net.Protocol
import live.botparty.robot.net.RobotLog

/**
 * Runs commands on the board and makes sure it always stops, as control.py does.
 *
 * Everything runs on the one thread of [scope], except [emergencyStop], which may be called
 * from anywhere. Only the board itself is used on other threads, so nothing here ever waits for it.
 */
class RobotControl(
    private val scope: CoroutineScope,
    private val board: Board,
    private val answer: suspend (event: String, data: JsonObject) -> Unit,
    private val onEmergencyChange: (active: Boolean) -> Unit,
    private val maxRunMillis: Long = 1_000,
    private val maxWaitMillis: Long = 1_000,
    private val stopTimeoutMillis: Long = 1_000,
    private val io: CoroutineDispatcher = Dispatchers.IO,
    private val now: () -> Long = { System.nanoTime() / 1_000_000 },
) {
    val safety = Safety()

    var commandsReceived = 0
        private set

    /** The board did not confirm a stop. Commands stay blocked until one has worked. */
    var stopFailed = false
        private set

    private val queue = CommandQueue(MAX_WAITING)
    private var motion = 0L
    private var deadline: Job? = null
    private var stopWorker: Deferred<Boolean>? = null

    // --- Incoming messages ---

    fun onCommand(command: ControlCommand) {
        commandsReceived++
        val name = canonicalCommand(command.command)
        when {
            name == "stop" -> {
                halt()
                scope.launch { if (applyStop()) ack(command) else nack(command, "stop_unconfirmed") }
            }
            name == "chat" -> ack(command)
            isSpeech(command.command) -> nack(command, "tts_disabled")
            else -> enqueue(command)
        }
    }

    /** Takes effect before it returns, on whatever thread it is called. */
    fun emergencyStop() {
        safety.stop(emergency = true)
        RobotLog.warn("Emergency stop")
        scope.launch {
            halt()
            applyStop()
        }
        onEmergencyChange(true)
    }

    // --- Commands ---

    private fun enqueue(command: ControlCommand) {
        if (safety.emergency) return nack(command, "emergency_stopped")
        if (board.state.value !is BoardState.Ready) return nack(command, "unsupported_command")

        val item = Waiting(command, now(), if (isMovement(command.command)) ++motion else null)
        val offer = queue.offer(item)
        offer.replaced.forEach { nack(it.command, "replaced") }
        if (!offer.accepted) nack(command, "queue_full")
        else if (item.motion != null) setDeadline()
    }

    suspend fun commandLoop(): Nothing {
        while (true) run(queue.take())
    }

    private suspend fun run(item: Waiting) {
        val command = item.command
        stopWorker?.join()
        if (item.motion != null) {
            if (item.motion != motion) return nack(command, "replaced")
            if (now() - item.receivedAt > maxWaitMillis) return nack(command, "too_late")
        }
        try {
            val permit = safety.issuePermit()
            withContext(io) { board.run(permit, command.command, command.value) }
            if (permit.active) return ack(command)
            // The stop came while the command was on its way. The board may have got it last.
            nack(command, "stopped")
            stopWorker?.join()
            applyStop()
        } catch (_: RobotStopped) {
            nack(command, "stopped")
        } catch (error: Exception) {
            if (error is CancellationException) throw error
            RobotLog.warn("Command ${command.command} failed: ${error.message}")
            nack(command, "hardware_error")
        }
    }

    // --- Stopping ---

    private fun setDeadline() {
        deadline?.cancel()
        deadline = scope.launch {
            delay(maxRunMillis)
            RobotLog.info("No new drive command arrived, stopping")
            deadline = null
            halt()
            applyStop()
        }
    }

    /** Cancel everything that moves. Runs at once, before any later command is read. */
    private fun halt() {
        safety.stop()
        motion++
        deadline?.cancel()
        deadline = null
        queue.cancelMotion().forEach { nack(it.command, "stopped") }
    }

    /** Stop the motors. True once the board has taken it. */
    suspend fun stop(): Boolean {
        halt()
        return applyStop()
    }

    private suspend fun applyStop(): Boolean {
        val worker = stopWorker?.takeIf { it.isActive } ?: scope.async { stopBoard() }.also { stopWorker = it }
        return withTimeoutOrNull(stopTimeoutMillis) { worker.await() } ?: run {
            RobotLog.warn("The motors did not confirm the stop in time")
            false
        }
    }

    private suspend fun stopBoard(): Boolean {
        try {
            withContext(io) { board.stop() }
        } catch (error: Exception) {
            if (error is CancellationException) throw error
            if (!stopFailed) RobotLog.warn("The motors could not be stopped, trying again: ${error.message}")
            stopFailed = true
            return false
        }
        stopFailed = false
        safety.rearm()
        return true
    }

    /** Called every second: repeats a failed stop and looks for a board that is not connected. */
    suspend fun maintain() {
        if (stopFailed) stop()
        board.maintain()
    }

    /** Only for the owner, by the website. Releases nothing that was pressed after [seen] stops. */
    suspend fun releaseEmergencyStop(seen: Int) {
        check(stop()) { "the motors did not confirm the stop" }
        check(safety.release(seen)) { "the emergency stop was pressed again" }
        RobotLog.info("Emergency stop released")
        onEmergencyChange(false)
    }

    suspend fun restartBoard() {
        stop()
        withContext(io) {
            board.close()
            board.open()
        }
        board.maintain()
    }

    /** Stop for good: nothing may move once the robot is switched off. */
    suspend fun close() {
        safety.stop(emergency = true)
        halt()
        applyStop()
        withContext(io) { board.close() }
    }

    // --- Answers to the server ---

    private fun ack(command: ControlCommand) = reply(command, "ACK", null)

    private fun nack(command: ControlCommand, message: String) = reply(command, "NACK", message)

    private fun reply(command: ControlCommand, status: String, message: String?) {
        val id = command.id ?: return
        scope.launch {
            answer(
                Protocol.CONTROL_ACK,
                buildJsonObject {
                    put("commandId", id)
                    put("status", status)
                    if (message != null) put("message", message)
                },
            )
        }
    }

    private companion object {
        const val MAX_WAITING = 64
    }
}
