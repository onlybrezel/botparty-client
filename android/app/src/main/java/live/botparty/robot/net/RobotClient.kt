package live.botparty.robot.net

import java.io.IOException
import java.util.concurrent.Executors
import kotlin.math.roundToLong
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.asCoroutineDispatcher
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.joinAll
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import live.botparty.robot.Texts
import live.botparty.robot.board.Board
import live.botparty.robot.control.RobotControl
import live.botparty.robot.media.Media
import okhttp3.OkHttpClient

enum class Link { CONNECTING, ONLINE, UNREACHABLE, CODE_REJECTED, TAKEN_OVER }

data class ClientState(
    val link: Link = Link.CONNECTING,
    /** What the server said, for example that a moderator took the robot offline. */
    val message: String? = null,
    val emergency: Boolean = false,
)

/** What only the phone knows about itself. Values it cannot measure are missing. */
fun interface DeviceReport {
    fun values(): Map<String, JsonElement>
}

class Timing(
    val reportMillis: Long = 10_000,
    val telemetryMillis: Long = 30_000,
    val logMillis: Long = 2_000,
    val minRetryMillis: Long = 5_000,
    val maxRetryMillis: Long = 30_000,
    val rejectedRetryMillis: Long = 60_000,
    val renewalPauseMillis: Long = 60_000,
    val jitterMillis: () -> Long = { kotlin.random.Random.nextLong(500) },
)

/** Signs in, keeps the connections and starts everything else, as client.py and server_api.py do. */
class RobotClient(
    private val connection: Connection,
    private val deviceKey: String,
    private val board: Board,
    private val media: Media,
    private val device: DeviceReport,
    /** Why the motors do not work, for the owner. */
    private val boardProblem: () -> String?,
    /** Remembers an emergency stop on the phone until the server knows about it. */
    private val keepEmergency: (Boolean) -> Unit = {},
    http: OkHttpClient = httpClient(),
    allowInsecure: Boolean = false,
    private val timing: Timing = Timing(),
) : Gateway.Handler {
    private val thread = Executors.newSingleThreadExecutor { Thread(it, "robot") }.asCoroutineDispatcher()
    private val scope = CoroutineScope(SupervisorJob() + thread)
    private val server = Server(http, allowInsecure)
    private val gateway = Gateway(http, websocketUrl(connection.server), { robotToken }, this, timing.jitterMillis)
    private val status = MutableStateFlow(ClientState())
    private val actions = Mutex()
    private val seenActions = ArrayDeque<String>()
    private val loops = mutableListOf<Job>()

    @Volatile private var stopping = false
    private var robotToken = ""
    private var claim: Claim? = null
    private var claimRetry = 0L
    private var nextRenewal = Long.MIN_VALUE
    private var telemetryAt = Long.MIN_VALUE
    private var mediaJob: Job? = null

    val state: StateFlow<ClientState> = status

    val control = RobotControl(
        scope = scope,
        board = board,
        answer = { event, data -> gateway.send(event, data) },
        onEmergencyChange = { active ->
            status.update { it.copy(emergency = active) }
            scope.launch { sendTelemetry() }
        },
    )

    // --- Start and stop ---

    fun start(): RobotClient {
        board.open()
        loops += scope.launch { keepRunning("Commands") { control.commandLoop() } }
        loops += scope.launch { keepRunning("Board") { every(1_000) { control.maintain() } } }
        loops += scope.launch { keepRunning("Reports") { every(timing.reportMillis) { report() } } }
        loops += scope.launch { keepRunning("Logs") { every(timing.logMillis) { RobotLog.upload(::postLogs) } } }
        loops += scope.launch { publish() }
        return this
    }

    /** Nothing may move from now on. Does not wait; [shutdown] does the rest. */
    fun lock() {
        stopping = true // so that this does not look like an emergency stop to the server
        control.safety.stop(emergency = true)
    }

    /** Stops the motors first and waits until the board has taken it. */
    suspend fun shutdown() = withContext(NonCancellable) {
        lock()
        withContext(thread) {
            control.close()
            (loops + listOfNotNull(mediaJob)).forEach { it.cancel() }
            (loops + listOfNotNull(mediaJob)).joinAll()
        }
        scope.coroutineContext[Job]?.cancelAndJoin()
        thread.close()
    }

    /** The network is back: try again at once. */
    fun networkReturned() = gateway.retryNow()

    private suspend fun every(millis: Long, work: suspend () -> Unit): Nothing {
        while (true) {
            work()
            delay(millis)
        }
    }

    /** Start a loop again if it ever fails. */
    private suspend fun keepRunning(name: String, work: suspend () -> Unit) {
        while (true) {
            try {
                return work()
            } catch (error: CancellationException) {
                throw error
            } catch (error: Exception) {
                RobotLog.warn("$name failed, starting again: $error")
            }
            delay(1_000)
        }
    }

    private suspend fun publish() {
        var gatewayRuns = false
        var retry = 2_000L
        while (true) {
            if (!signIn()) {
                delay(claimRetry)
                continue
            }
            if (!gatewayRuns) {
                gatewayRuns = true
                loops += scope.launch { keepRunning("Control connection") { gateway.run() } }
            }
            val claim = claim ?: continue
            val started = System.nanoTime()
            val job = scope.launch {
                try {
                    media.run(claim.videoUrl, claim.videoToken)
                } catch (error: CancellationException) {
                    throw error
                } catch (error: Exception) {
                    RobotLog.warn("Video failed, starting again: $error")
                }
            }
            mediaJob = job
            job.join()
            val stable = System.nanoTime() - started > timing.maxRetryMillis * 1_000_000
            retry = if (stable) 2_000 else minOf(retry * 2, timing.maxRetryMillis)
            delay(retry)
        }
    }

    // --- Signing in ---

    /** Also used when the robot login has expired. */
    private suspend fun signIn(): Boolean {
        when (val result = server.claim(connection, deviceKey)) {
            is ClaimResult.Success -> {
                claimRetry = 0
                claim = result.claim
                robotToken = result.claim.robotToken
                result.claim.stream?.let(media::setPolicy)
                return true
            }
            is ClaimResult.Rejected -> {
                mediaJob?.cancel() // nothing of this robot may stay online with a withdrawn code
                claimRetry = timing.rejectedRetryMillis
                show(Link.CODE_REJECTED, result.message, "BotParty rejected the connection code")
            }
            is ClaimResult.Unreachable -> {
                claimRetry = (claimRetry * 2).coerceIn(timing.minRetryMillis, timing.maxRetryMillis)
                show(Link.UNREACHABLE, null, result.reason)
            }
        }
        return false
    }

    /** Says the same problem only once. */
    private fun show(link: Link, message: String?, log: String) {
        val old = status.value
        if (old.link != link || old.message != message) RobotLog.warn(message ?: log)
        status.update { it.copy(link = link, message = message) }
    }

    /** Replace a login that the server no longer takes. At most once a minute. */
    private suspend fun renewLogin(expired: String): Boolean {
        if (robotToken != expired) return true
        val now = System.nanoTime() / 1_000_000
        if (stopping || (nextRenewal != Long.MIN_VALUE && now < nextRenewal)) return false
        nextRenewal = now + timing.renewalPauseMillis
        return signIn()
    }

    override suspend fun refreshLogin(): Long? = if (signIn()) null else claimRetry

    // --- Control connection ---

    override fun onCommand(command: ControlCommand) = control.onCommand(command)

    /** The server keeps the stop from now on and sends it again after every connection. */
    override fun onEmergencyStop() {
        control.emergencyStop()
        keepEmergency(false)
    }

    /** The red button on the phone. From any thread, works without a connection. */
    fun emergencyStop() {
        control.emergencyStop()
        keepEmergency(true)
    }

    override suspend fun onConnected() {
        status.update { it.copy(link = Link.ONLINE, message = null) }
        scope.launch {
            report()
            sendTelemetry()
        }
    }

    override suspend fun onDisconnected() {
        if (status.value.link == Link.ONLINE) status.update { it.copy(link = Link.CONNECTING) }
        control.stop()
    }

    override fun onReplaced() {
        status.update { it.copy(link = Link.TAKEN_OVER) }
    }

    // --- Actions from the dashboard ---

    /** Runs in the background so that a stop is never kept waiting. */
    override fun onActions(data: JsonObject) {
        // The same action can arrive by WebSocket and by HTTP.
        val new = readActions(data).filter { it.id !in seenActions }.distinctBy { it.id }
        seenActions += new.map { it.id }
        while (seenActions.size > 256) seenActions.removeFirst()
        val stream = data.obj("stream")?.let(StreamPolicy::from)
        if (stream == null && new.isEmpty()) return
        val emergencies = control.safety.emergencies // a release that waits must not release a later stop
        scope.launch {
            actions.withLock {
                for (action in new) {
                    RobotLog.info("Dashboard action: ${action.type}")
                    try {
                        run(action, emergencies)
                    } catch (error: CancellationException) {
                        throw error
                    } catch (error: Exception) {
                        RobotLog.warn("Dashboard action ${action.type} failed: ${error.message}")
                    }
                }
                stream?.let(media::setPolicy)
            }
        }
    }

    private suspend fun run(action: RemoteAction, emergencies: Int) {
        when (action.type) {
            "restart_video" -> media.restart()
            "restart_control" -> control.restartBoard()
            "reset_safety" -> {
                control.releaseEmergencyStop(emergencies)
                keepEmergency(false)
            }
            "set_log_stream" -> RobotLog.enable(action.durationSec ?: 120.0)
            else -> RobotLog.info("This version does not know the action ${action.type}")
        }
    }

    // --- Reports ---

    private suspend fun report() {
        if (gateway.connected) {
            gateway.send(Protocol.ROBOT_HEARTBEAT, NOTHING)
            gateway.send(Protocol.ROBOT_ACTIONS_PULL, NOTHING)
        } else {
            post("robots/heartbeat", NOTHING)
            post("robots/actions/poll", NOTHING)?.let(::onActions)
        }
        val now = System.nanoTime() / 1_000_000
        if (telemetryAt == Long.MIN_VALUE || now - telemetryAt >= timing.telemetryMillis) sendTelemetry()
    }

    private suspend fun sendTelemetry() {
        if (stopping) return // the motors are locked now, but nobody pressed the emergency stop
        telemetryAt = System.nanoTime() / 1_000_000
        val telemetry = telemetry()
        if (!gateway.send(Protocol.ROBOT_TELEMETRY, telemetry)) post("robots/telemetry", telemetry)
    }

    private fun telemetry(): JsonObject {
        val values = device.values() + mapOf(
            "controlConnected" to JsonPrimitive(gateway.connected),
            "livekitConnected" to JsonPrimitive(media.state.value.connected),
            "commandsReceived" to JsonPrimitive(control.commandsReceived),
            "cameraFrames" to JsonPrimitive(media.frames),
            "cameras" to JsonArray(listOf(media.report().toJson())),
            "emergencyStopped" to JsonPrimitive(control.safety.emergency),
        )
        val problem = if (control.stopFailed) Texts.STOP_UNCONFIRMED else boardProblem()
        return JsonObject(if (problem == null) values else values + ("motorProblem" to JsonPrimitive(problem)))
    }

    /** The answer, or null if it was refused or did not arrive. */
    private suspend fun post(path: String, body: JsonObject): JsonObject? {
        repeat(2) {
            val token = robotToken.ifEmpty { return null }
            val (status, text) = try {
                server.post("${connection.server}/api/v1/$path", body, token, 5)
            } catch (_: IOException) {
                return null
            }
            if (status == 401 && renewLogin(token)) return@repeat
            return if (status in listOf(200, 201, 204)) parseObject(text) ?: NOTHING else null
        }
        return null
    }

    private suspend fun postLogs(body: JsonObject) = post("robots/logs", body) != null

    private companion object {
        val NOTHING = JsonObject(emptyMap())
    }
}

fun oneDecimal(value: Double): Double = (value * 10).roundToLong() / 10.0
