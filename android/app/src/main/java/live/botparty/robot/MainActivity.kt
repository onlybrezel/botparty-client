package live.botparty.robot

import android.Manifest
import android.content.ActivityNotFoundException
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings.ACTION_APPLICATION_DETAILS_SETTINGS
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.core.net.toUri
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.launch
import live.botparty.robot.board.TestBoard
import live.botparty.robot.board.bluetoothPermissions
import live.botparty.robot.board.BoardState
import live.botparty.robot.net.Connection
import live.botparty.robot.net.DEFAULT_SERVER
import live.botparty.robot.net.readConnectLink
import live.botparty.robot.ui.Actions
import live.botparty.robot.ui.BoardScreen
import live.botparty.robot.ui.BottomBar
import live.botparty.robot.ui.FollowRotation
import live.botparty.robot.ui.LicencesScreen
import live.botparty.robot.ui.MainScreen
import live.botparty.robot.ui.Question
import live.botparty.robot.ui.ScanScreen
import live.botparty.robot.ui.SettingsScreen
import live.botparty.robot.ui.SetupScreen
import live.botparty.robot.ui.Theme
import live.botparty.robot.ui.colors
import live.botparty.robot.ui.whyNotConnected

private enum class Screen { MAIN, SETUP, SCAN, BOARD, SETTINGS, LICENCES }

class MainActivity : ComponentActivity() {
    private var screen by mutableStateOf(Screen.MAIN)
    private var busy by mutableStateOf(false)
    private var failure by mutableStateOf<String?>(null)
    private var question by mutableStateOf<Connection?>(null)
    private var denied by mutableStateOf<String?>(null)
    private var cameraAllowed by mutableStateOf(false)

    private var afterPermission: (() -> Unit)? = null
    private var asked = ""
    private var deniedText = ""
    private var couldAsk = false
    private val permission = registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        cameraAllowed = allowed(Manifest.permission.CAMERA)
        val next = afterPermission
        afterPermission = null
        // Android shows its question only twice and then says no by itself.
        if (granted) next?.invoke() else if (!couldAsk && !shouldShowRequestPermissionRationale(asked)) denied = deniedText
    }
    private val notifications = registerForActivityResult(ActivityResultContracts.RequestPermission()) { startRobot() }
    private val bluetooth = registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { answers ->
        if (answers.values.all { it }) robot.boardChanged() else denied = Texts.BLUETOOTH_DENIED
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        if (savedInstanceState == null) read(intent)
        screen = savedInstanceState?.getString("screen")?.let(Screen::valueOf) ?: Screen.MAIN
        setContent { Theme { Content() } }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        read(intent)
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putString("screen", screen.name)
    }

    override fun onResume() {
        super.onResume()
        cameraAllowed = allowed(Manifest.permission.CAMERA)
        robot.boardChanged()
    }

    /** Any app and any web page can open such a link, so it never connects without asking. */
    private fun read(intent: Intent) {
        if (BuildConfig.DEBUG) TestBoard.use(intent.getStringExtra("board"))
        val link = intent.dataString ?: return
        intent.data = null // the code is a secret and must not come back with the activity
        question = readConnectLink(link, BuildConfig.DEBUG)
    }

    @Composable
    private fun Content() {
        val connected by robot.connected.collectAsStateWithLifecycle()
        val view by robot.view.collectAsStateWithLifecycle()
        FollowRotation(robot.camera)
        val setup = connected == false || screen == Screen.SETUP || screen == Screen.SCAN
        when {
            connected == null -> Box(Modifier.fillMaxSize().background(colors.background))
            setup && screen == Screen.SCAN -> {
                BackHandler { screen = Screen.SETUP }
                ScanScreen(robot.camera, BuildConfig.DEBUG, ::scanned) { screen = Screen.SETUP }
            }
            setup -> {
                val back = { screen = Screen.MAIN }.takeIf { connected == true }
                if (back != null) BackHandler(onBack = back)
                SetupScreen(busy, failure, ::scan, ::connect, back)
            }
            else -> Connected(view)
        }
        question?.let { link ->
            val texts = listOfNotNull(
                Texts.linkServer(link.server).takeIf { link.server != DEFAULT_SERVER },
                Texts.LINK_REPLACES.takeIf { connected == true },
                Texts.LINK_TEXT,
            )
            Question(Texts.LINK_TITLE, texts, Texts.CONNECT, { question = null; connect(link) }, { question = null })
        }
        denied?.let { what ->
            Question(what, listOf(Texts.DENIED_TEXT), Texts.OPEN_PHONE_SETTINGS, { denied = null; openPhoneSettings() }, { denied = null })
        }
    }

    @Composable
    private fun Connected(view: RobotView) {
        val actions = Actions(
            start = ::start,
            stop = { RobotService.stop(this) },
            emergencyStop = robot::emergencyStop,
            switchCamera = { robot.change { it.copy(frontCamera = !it.frontCamera) } },
            microphone = ::microphone,
            allowCamera = { ask(Manifest.permission.CAMERA, Texts.CAMERA_DENIED) {} },
            allowBoard = {
                val wireless = (view.board as? BoardState.NeedsPermission)?.name == view.settings.bluetooth?.name
                if (wireless) bluetooth.launch(bluetoothPermissions.toTypedArray()) else robot.askForBoard()
            },
            newCode = { failure = null; screen = Screen.SETUP },
            board = { screen = Screen.BOARD },
            settings = { screen = Screen.SETTINGS },
            openDashboard = ::openDashboard,
        )
        val bottom: @Composable () -> Unit = { if (view.running) BottomBar(view, actions) }
        val home = { screen = Screen.MAIN }
        if (screen != Screen.MAIN) BackHandler { screen = if (screen == Screen.LICENCES) Screen.SETTINGS else Screen.MAIN }
        when (screen) {
            Screen.BOARD -> BoardScreen(view, ::changeBoard, ::openPhoneSettings, home, bottom)
            Screen.SETTINGS ->
                SettingsScreen(view, robot::change, actions, ::forget, { screen = Screen.LICENCES }, home, bottom)
            Screen.LICENCES -> LicencesScreen { screen = Screen.SETTINGS }
            else -> MainScreen(view, robot.camera, cameraAllowed, actions)
        }
    }

    // --- Connection ---

    private fun scan() = ask(Manifest.permission.CAMERA, Texts.CAMERA_DENIED) { screen = Screen.SCAN }

    private fun scanned(connection: Connection) {
        screen = Screen.SETUP
        if (connection.server != DEFAULT_SERVER || robot.connected.value == true) question = connection else connect(connection)
    }

    private fun connect(connection: Connection) {
        if (busy) return
        busy = true
        failure = null
        lifecycleScope.launch {
            val wasRunning = robot.view.value.running
            if (wasRunning) robot.stop()
            failure = whyNotConnected(robot.connect(connection), robot.view.value.online)
            busy = false
            screen = if (failure == null) Screen.MAIN else Screen.SETUP
            if (wasRunning) if (failure == null) startRobot() else RobotService.stop(this@MainActivity)
        }
    }

    private fun forget() {
        RobotService.stop(this)
        lifecycleScope.launch {
            robot.stop()
            robot.forgetConnection()
            screen = Screen.MAIN
        }
    }

    // --- On and off ---

    private fun start() = ask(Manifest.permission.CAMERA, Texts.CAMERA_DENIED) {
        if (Build.VERSION.SDK_INT >= 33 && !allowed(Manifest.permission.POST_NOTIFICATIONS)) {
            notifications.launch(Manifest.permission.POST_NOTIFICATIONS) // the robot also runs without
        } else {
            startRobot()
        }
    }

    private fun startRobot() {
        RobotService.start(this)
    }

    private fun microphone(on: Boolean) {
        if (!on) return robot.change { it.copy(microphone = false) }
        ask(Manifest.permission.RECORD_AUDIO, Texts.MICROPHONE_DENIED) { robot.change { it.copy(microphone = true) } }
    }

    private fun changeBoard(edit: (Settings) -> Settings) {
        robot.change(edit)
        robot.boardChanged()
    }

    // --- Permissions and other apps ---

    private fun ask(name: String, deniedText: String, next: () -> Unit) {
        if (allowed(name)) return next()
        asked = name
        this.deniedText = deniedText
        couldAsk = shouldShowRequestPermissionRationale(name)
        afterPermission = next
        permission.launch(name)
    }

    private fun openPhoneSettings() =
        open(Intent(ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", packageName, null)))

    private fun openDashboard() {
        lifecycleScope.launch {
            robot.dashboardUrl()?.let { open(Intent(Intent.ACTION_VIEW, it.toUri())) }
        }
    }

    private fun open(intent: Intent) {
        try {
            startActivity(intent)
        } catch (_: ActivityNotFoundException) {
            // no browser on this phone
        }
    }
}
