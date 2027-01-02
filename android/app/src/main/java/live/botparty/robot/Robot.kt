package live.botparty.robot

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.os.Build
import android.os.PowerManager
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.flatMapLatest
import kotlinx.coroutines.flow.flowOf
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import live.botparty.robot.board.BluetoothBoards
import live.botparty.robot.board.BoardState
import live.botparty.robot.board.SerialBoard
import live.botparty.robot.board.TestBoard
import live.botparty.robot.board.UsbBoards
import live.botparty.robot.media.Heat
import live.botparty.robot.media.LiveKitMedia
import live.botparty.robot.media.MediaState
import live.botparty.robot.media.PhoneCamera
import live.botparty.robot.net.ClaimResult
import live.botparty.robot.net.ClientState
import live.botparty.robot.net.Connection
import live.botparty.robot.net.Link
import live.botparty.robot.net.RobotClient
import live.botparty.robot.net.RobotLog
import live.botparty.robot.net.Server
import live.botparty.robot.net.httpClient
import live.botparty.robot.net.robotNameFrom

/** Everything the screens and the notification show. */
data class RobotView(
    val running: Boolean = false,
    val client: ClientState = ClientState(),
    val media: MediaState = MediaState(),
    val board: BoardState = BoardState.None,
    val boardLost: Boolean = false,
    val cameraProblem: String? = null,
    val heatSteps: Int = 0,
    val online: Boolean = true,
    val settings: Settings = Settings(),
)

/** The robot behind the app. Lives as long as the process; the service only keeps it awake. */
@OptIn(ExperimentalCoroutinesApi::class)
class Robot(private val context: Context) {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    private val store = Store(context)
    private val http by lazy { httpClient() }
    private val switching = Mutex()

    /** Null until the stored connection has been read, which takes a moment. */
    val connected = MutableStateFlow<Boolean?>(null)
    val settings = MutableStateFlow(store.settings())
    val camera = PhoneCamera(context)

    private val usb = UsbBoards(context)
    private val bluetooth = BluetoothBoards(context) { settings.value.bluetooth }
    private val board = SerialBoard({ TestBoard.first() ?: usb.first() ?: bluetooth.first() }, { settings.value.baudRate })
    private val heat = Heat { System.nanoTime() / 1_000_000 }
    private val heatSteps = MutableStateFlow(0)
    private val boardSeen = MutableStateFlow(false)
    private val online = MutableStateFlow(true)
    private val media = LiveKitMedia(context, camera, ::cameraLabel) { heatSteps.value }
    private val client = MutableStateFlow<RobotClient?>(null)
    private val running = MutableStateFlow(false)
    private var watchers = listOf<Job>()

    private val clientState: Flow<ClientState> = client.flatMapLatest { it?.state ?: flowOf(ClientState()) }

    val view: StateFlow<RobotView> = combine(
        combine(running, clientState, media.state, board.state, ::listOf),
        combine(boardSeen, camera.problem, heatSteps, online, settings, ::listOf),
    ) { (running, client, media, board), (seen, cameraProblem, heat, online, settings) ->
        RobotView(
            running as Boolean,
            client as ClientState,
            media as MediaState,
            board as BoardState,
            seen as Boolean && board !is BoardState.Ready && board !is BoardState.Starting,
            cameraProblem as String?,
            heat as Int,
            online as Boolean,
            settings as Settings,
        )
    }.stateIn(scope, SharingStarted.Eagerly, RobotView(settings = settings.value))

    init {
        if (BuildConfig.DEBUG) RobotLog.print = { android.util.Log.i("botparty", it) }
        useSettings(settings.value)
        scope.launch(Dispatchers.IO) {
            connected.value = store.connection() != null
            board.look()
        }
        context.getSystemService(ConnectivityManager::class.java)
            .registerDefaultNetworkCallback(object : ConnectivityManager.NetworkCallback() {
                override fun onAvailable(network: Network) {
                    online.value = true
                    client.value?.networkReturned()
                }

                override fun onLost(network: Network) {
                    online.value = false
                }
            })
    }

    // --- Settings ---

    fun change(edit: (Settings) -> Settings) {
        val new = settings.updateAndKeep(edit)
        useSettings(new)
    }

    private fun MutableStateFlow<Settings>.updateAndKeep(edit: (Settings) -> Settings): Settings {
        update(edit)
        return value.also(store::save)
    }

    private fun useSettings(settings: Settings) {
        camera.extraRotation = settings.rotation
        camera.useFront(settings.frontCamera)
        media.useMicrophone(settings.microphone)
    }

    private fun cameraLabel() = if (settings.value.frontCamera) Texts.CAMERA_LABEL_FRONT else Texts.CAMERA_LABEL_REAR

    /** Signs in once to see whether the code works and keeps it then. */
    suspend fun connect(new: Connection): ClaimResult = switching.withLock {
        withContext(Dispatchers.IO) {
            val result = Server(http, BuildConfig.DEBUG).claim(new, store.deviceKey())
            if (result is ClaimResult.Success) {
                store.saveConnection(new)
                settings.updateAndKeep {
                    it.copy(
                        robotId = result.claim.robotId,
                        robotName = robotNameFrom(result.claim.videoToken),
                        emergency = false,
                    )
                }
                connected.value = true
            }
            result
        }
    }

    suspend fun forgetConnection() = withContext(Dispatchers.IO) {
        store.saveConnection(null)
        settings.updateAndKeep { it.copy(robotId = "", robotName = "", emergency = false) }
        connected.value = false
    }

    fun dashboardUrl(): String? {
        val server = store.connection()?.server ?: return null
        return "$server/dashboard?robot=${settings.value.robotId}"
    }

    // --- On and off ---

    /** False if this phone is not connected to a robot. */
    suspend fun start(): Boolean = switching.withLock {
        if (client.value != null) return true
        val connection = withContext(Dispatchers.IO) { store.connection() } ?: return false
        boardSeen.value = false
        running.value = true
        settings.updateAndKeep { it.copy(running = true) }
        val robot = RobotClient(
            connection = connection,
            deviceKey = withContext(Dispatchers.IO) { store.deviceKey() },
            board = board,
            media = media,
            device = PhoneReport(context),
            boardProblem = ::boardProblem,
            keepEmergency = { owed -> if (settings.value.emergency != owed) change { it.copy(emergency = owed) } },
            http = http,
            allowInsecure = BuildConfig.DEBUG,
        )
        if (settings.value.emergency) robot.emergencyStop()
        client.value = robot.start()
        watchers = listOf(
            scope.launch { watchHeat() },
            scope.launch { board.state.collect { if (it is BoardState.Ready) boardSeen.value = true } },
        )
        true
    }

    /** Stops the motors first, then everything else. */
    suspend fun stop(only: RobotClient? = client.value) = switching.withLock {
        val robot = client.value ?: return@withLock
        if (robot !== only) return@withLock // it was started again in the meantime
        settings.updateAndKeep { it.copy(running = false) }
        robot.shutdown()
        watchers.forEach { it.cancel() }
        client.value = null
        running.value = false
        boardSeen.value = false
        media.release()
        RobotLog.info("The robot is off")
    }

    /** For the end of the service, which does not wait. */
    fun switchOff() {
        val robot = client.value ?: return
        robot.lock()
        scope.launch { stop(robot) }
    }

    fun emergencyStop() {
        client.value?.emergencyStop()
    }

    /** The process is about to end: only the motors matter now. */
    fun lastStop() {
        client.value?.lock()
        board.close()
    }

    /** Something was plugged in or unplugged, or the person answered the question about the board. */
    fun boardChanged() {
        scope.launch { if (client.value == null) board.look() else board.maintain() }
    }

    fun askForBoard() {
        scope.launch(Dispatchers.IO) { usb.first()?.takeIf { !it.allowed }?.requestPermission() }
    }

    private fun boardProblem(): String? = when (val now = board.state.value) {
        is BoardState.None -> Texts.BOARD_MISSING.takeIf { boardSeen.value }
        is BoardState.NeedsPermission -> Texts.BOARD_PERMISSION
        is BoardState.Failed -> now.reason
        else -> null
    }

    private suspend fun watchHeat() {
        val power = context.getSystemService(PowerManager::class.java)
        while (true) {
            val level = if (Build.VERSION.SDK_INT >= 29) {
                Heat.fromThermalStatus(power.currentThermalStatus)
            } else {
                Heat.fromBattery(batteryTemperature(context))
            }
            if (heat.update(level)) {
                RobotLog.info(if (heat.steps > 0) "The phone is hot, the picture gets smaller" else "The phone has cooled down")
                heatSteps.value = heat.steps
                media.adjust()
            }
            delay(5_000)
        }
    }
}

/** True while the robot is on and the server has it. */
val RobotView.live get() = running && client.link == Link.ONLINE
