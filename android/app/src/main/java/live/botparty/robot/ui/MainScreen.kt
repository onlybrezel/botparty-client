package live.botparty.robot.ui

import androidx.annotation.DrawableRes
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import live.botparty.robot.R
import live.botparty.robot.RobotView
import live.botparty.robot.Texts
import live.botparty.robot.board.BoardState
import live.botparty.robot.media.PhoneCamera
import live.botparty.robot.net.Link

/** Everything a person can do on the main screen. */
class Actions(
    val start: () -> Unit,
    val stop: () -> Unit,
    val emergencyStop: () -> Unit,
    val switchCamera: () -> Unit,
    val microphone: (Boolean) -> Unit,
    val allowCamera: () -> Unit,
    val allowBoard: () -> Unit,
    val newCode: () -> Unit,
    val board: () -> Unit,
    val settings: () -> Unit,
    val openDashboard: () -> Unit,
)

@Composable
fun MainScreen(view: RobotView, camera: PhoneCamera, cameraAllowed: Boolean, actions: Actions) {
    val bothCameras by camera.hasBoth.collectAsStateWithLifecycle()
    BoxWithConstraints(Modifier.fillMaxSize().background(colors.background).safeArea()) {
        val picture: @Composable (Modifier) -> Unit = { Picture(view, camera, cameraAllowed, actions, it) }
        val wide = maxWidth
        val tall = maxHeight
        if (wide > tall) {
            Row(Modifier.fillMaxSize()) {
                picture(Modifier.weight(1f).fillMaxHeight())
                Column(Modifier.width((wide * 0.44f).coerceIn(280.dp, 380.dp)).fillMaxHeight()) {
                    Header(view, actions, lines = 1)
                    Panel(view, bothCameras, actions, Modifier.weight(1f))
                    BottomBar(view, actions)
                }
            }
        } else {
            Column(Modifier.fillMaxSize()) {
                Header(view, actions)
                picture(Modifier.weight(1f).fillMaxWidth())
                Panel(view, bothCameras, actions, Modifier.heightIn(max = tall * 0.46f))
                BottomBar(view, actions)
            }
        }
    }
}

@Composable
private fun Header(view: RobotView, actions: Actions, lines: Int = 2) {
    Row(
        Modifier.fillMaxWidth().padding(start = 16.dp, end = 6.dp, top = 6.dp, bottom = 8.dp),
        Arrangement.spacedBy(12.dp),
        Alignment.CenterVertically,
    ) {
        Face(
            when {
                !view.running -> Mood.ASLEEP
                view.client.emergency -> Mood.STOPPED
                view.client.link == Link.ONLINE -> Mood.AWAKE
                else -> Mood.WAKING
            },
            Modifier.size(42.dp),
        )
        Column(Modifier.weight(1f)) {
            Heading(view.settings.robotName.ifEmpty { Texts.YOUR_ROBOT }, maxLines = lines)
            Text(
                statusLine(view),
                Modifier.semantics { liveRegion = LiveRegionMode.Polite },
                Type.small,
                when {
                    !view.running -> colors.quiet
                    view.client.emergency -> colors.danger
                    view.client.link == Link.ONLINE -> colors.online
                    else -> colors.warning
                },
            )
        }
        IconButton(R.drawable.ic_settings, Texts.SETTINGS, actions.settings, tint = colors.quiet)
    }
}

@Composable
private fun Picture(
    view: RobotView,
    camera: PhoneCamera,
    cameraAllowed: Boolean,
    actions: Actions,
    modifier: Modifier,
) {
    Box(modifier.background(colors.card), contentAlignment = Alignment.Center) {
        val resting = view.running && view.media.resting
        when {
            !cameraAllowed -> Placeholder(Texts.CAMERA_NEEDED, Texts.CAMERA_NEEDED_TEXT) {
                Button(Texts.ALLOW_CAMERA, actions.allowCamera)
            }
            resting -> Placeholder(Texts.RESTING, Texts.RESTING_TEXT)
            else -> CameraPreview(camera, mirror = view.settings.frontCamera)
        }
        if (cameraAllowed && !resting && view.cameraProblem != null) {
            Box(Modifier.fillMaxSize().background(colors.card), contentAlignment = Alignment.Center) {
                Placeholder(Texts.NO_PICTURE, view.cameraProblem)
            }
        }
    }
}

@Composable
private fun Placeholder(title: String, text: String, action: (@Composable () -> Unit)? = null) {
    Column(
        Modifier.widthIn(max = 340.dp).verticalScroll(rememberScrollState()).padding(20.dp),
        Arrangement.spacedBy(6.dp),
        Alignment.CenterHorizontally,
    ) {
        Text(title, style = Type.strong, align = TextAlign.Center)
        Text(text, style = Type.small, color = colors.quiet, align = TextAlign.Center)
        if (action != null) Box(Modifier.padding(top = 8.dp)) { action() }
    }
}

@Composable
private fun Panel(view: RobotView, bothCameras: Boolean, actions: Actions, modifier: Modifier) {
    Column(
        modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp, vertical = 12.dp),
        Arrangement.spacedBy(10.dp),
    ) {
        if (view.running && view.client.emergency) {
            Notice(
                Texts.STOPPED_TITLE,
                Texts.STOPPED_TEXT,
                colors.danger,
            ) { Button(Texts.OPEN_ROBOT_PAGE, actions.openDashboard, kind = Kind.QUIET, height = 48.dp) }
        }
        for (problem in problems(view)) {
            Notice(
                problem.title,
                problem.next,
                colors.warning,
                action = when (problem.fix) {
                    Fix.NEW_CODE -> {
                        { Button(Texts.ENTER_NEW_CODE, actions.newCode, kind = Kind.QUIET, height = 48.dp) }
                    }
                    Fix.ALLOW_BOARD -> {
                        { Button(Texts.ALLOW, actions.allowBoard, kind = Kind.QUIET, height = 48.dp) }
                    }
                    Fix.NONE -> null
                },
            )
        }
        val microphone = view.settings.microphone
        val front = view.settings.frontCamera
        val camera: @Composable (Modifier) -> Unit = {
            Tile(
                R.drawable.ic_switch_camera,
                if (front) Texts.FRONT_CAMERA else Texts.REAR_CAMERA,
                it.clickable(
                    onClickLabel = if (front) Texts.USE_REAR_CAMERA else Texts.USE_FRONT_CAMERA,
                    role = Role.Button,
                    onClick = actions.switchCamera,
                ),
                active = false,
            )
        }
        Tiles(camera.takeIf { bothCameras }) {
            Tile(
                if (microphone) R.drawable.ic_mic else R.drawable.ic_mic_off,
                if (microphone) Texts.MICROPHONE_ON else Texts.MICROPHONE_OFF,
                it.toggleable(microphone, role = Role.Switch, onValueChange = actions.microphone),
                active = microphone,
            )
        }
        BoardRow(view.board, actions.board)
    }
}

/** Side by side, or below each other when the letters are large. */
@Composable
private fun Tiles(first: (@Composable (Modifier) -> Unit)?, second: @Composable (Modifier) -> Unit) {
    if (LocalDensity.current.fontScale > 1.5f) {
        first?.invoke(Modifier.fillMaxWidth())
        second(Modifier.fillMaxWidth())
    } else {
        Row(Modifier.height(IntrinsicSize.Min), Arrangement.spacedBy(10.dp)) {
            first?.invoke(Modifier.weight(1f).fillMaxHeight())
            second(Modifier.weight(1f).fillMaxHeight())
        }
    }
}

@Composable
private fun Tile(@DrawableRes icon: Int, label: String, modifier: Modifier, active: Boolean) {
    Column(
        Modifier
            .clip(Corner)
            .then(modifier)
            .background(if (active) colors.secondary else colors.card)
            .padding(12.dp),
        Arrangement.spacedBy(6.dp),
    ) {
        val ink = if (active) colors.onSecondary else colors.text
        Icon(icon, ink)
        Text(label, style = Type.small, color = ink)
    }
}

@Composable
private fun BoardRow(board: BoardState, onClick: () -> Unit) {
    val (name, state) = boardLine(board)
    Row(
        Modifier
            .fillMaxWidth()
            .clip(Corner)
            .background(colors.card)
            .clickable(onClickLabel = Texts.BOARD, role = Role.Button, onClick = onClick)
            .padding(12.dp),
        Arrangement.spacedBy(12.dp),
        Alignment.CenterVertically,
    ) {
        Icon(R.drawable.ic_board, if (board is BoardState.Ready) colors.online else colors.quiet)
        Column(Modifier.weight(1f)) {
            Text(name, style = Type.strong)
            Text(state, style = Type.small, color = colors.quiet)
        }
        Icon(R.drawable.ic_next, colors.quiet, size = 20.dp)
    }
}

/** Always on the screen while the robot runs, also in the settings. */
@Composable
fun BottomBar(view: RobotView, actions: Actions, modifier: Modifier = Modifier) {
    Row(
        modifier.fillMaxWidth().height(IntrinsicSize.Min).padding(start = 16.dp, end = 16.dp, top = 4.dp, bottom = 14.dp),
        Arrangement.spacedBy(10.dp),
    ) {
        if (!view.running) {
            Button(Texts.START, actions.start, Modifier.fillMaxWidth(), height = 60.dp)
        } else {
            Button(Texts.SWITCH_OFF, actions.stop, Modifier.weight(2f).fillMaxHeight(), Kind.QUIET, height = 60.dp)
            Button(
                if (view.client.emergency) Texts.STOPPED else Texts.EMERGENCY_STOP,
                actions.emergencyStop,
                Modifier.weight(3f).fillMaxHeight(),
                Kind.DANGER,
                enabled = !view.client.emergency,
                height = 60.dp,
            )
        }
    }
}
