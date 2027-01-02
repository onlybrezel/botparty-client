package live.botparty.robot.ui

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.LifecycleStartEffect
import kotlinx.coroutines.delay
import live.botparty.robot.R
import live.botparty.robot.RobotView
import live.botparty.robot.Settings
import live.botparty.robot.Texts
import live.botparty.robot.allowed
import live.botparty.robot.board.BluetoothBoard
import live.botparty.robot.board.BluetoothSearch
import live.botparty.robot.board.bluetoothPermissions

/** How the board is connected. */
@Composable
fun BoardScreen(
    view: RobotView,
    change: ((Settings) -> Settings) -> Unit,
    openPhoneSettings: () -> Unit,
    onBack: () -> Unit,
    bottom: @Composable () -> Unit,
) {
    Page(Texts.BOARD, onBack, bottom) {
        val (name, state) = boardLine(view.board)
        Section(name) { Text(state, color = colors.quiet) }

        Section(Texts.USB) {
            Text(Texts.USB_TEXT, color = colors.quiet)
            Text(Texts.SPEED, Modifier.padding(top = 8.dp), Type.strong)
            Text(Texts.SPEED_TEXT, style = Type.small, color = colors.quiet)
            Choice(BAUD_RATES, view.settings.baudRate, Int::toString) { rate -> change { it.copy(baudRate = rate) } }
        }

        Section(Texts.BLUETOOTH) {
            Text(Texts.BLUETOOTH_TEXT, color = colors.quiet)
            Bluetooth(view.settings.bluetooth, { board -> change { it.copy(bluetooth = board) } }, openPhoneSettings)
        }
    }
}

@Composable
private fun Bluetooth(
    picked: BluetoothBoard?,
    pick: (BluetoothBoard?) -> Unit,
    openPhoneSettings: () -> Unit,
) {
    val context = LocalContext.current
    var searching by remember { mutableStateOf(false) }
    var denied by remember { mutableStateOf(false) }
    val ask = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { answers ->
        searching = answers.values.all { it }
        denied = !searching
    }

    if (picked != null) {
        Line(picked.name.ifEmpty { Texts.NAMELESS_BOARD }, Texts.FORGET_BOARD) { pick(null) }
    }
    if (denied) {
        Notice(Texts.BLUETOOTH_DENIED, Texts.DENIED_TEXT, colors.warning) {
            Button(Texts.OPEN_PHONE_SETTINGS, openPhoneSettings, kind = Kind.QUIET, height = 48.dp)
        }
    }
    if (searching) {
        Search(picked) {
            pick(it)
            searching = false
        }
    } else {
        if (android.os.Build.VERSION.SDK_INT < 31) Text(Texts.LOCATION_NEEDED, style = Type.small, color = colors.quiet)
        Button(
            if (picked == null) Texts.FIND_BOARD else Texts.FIND_OTHER_BOARD,
            { if (bluetoothPermissions.all(context::allowed)) searching = true else ask.launch(bluetoothPermissions.toTypedArray()) },
            Modifier.fillMaxWidth(),
            Kind.QUIET,
        )
    }
}

@Composable
private fun Search(picked: BluetoothBoard?, pick: (BluetoothBoard) -> Unit) {
    val context = LocalContext.current
    var round by remember { mutableIntStateOf(0) }
    var active by remember { mutableStateOf(true) }
    var obstacle by remember { mutableStateOf<String?>(null) }
    var found by remember { mutableStateOf(listOf<BluetoothBoard>()) }

    LifecycleStartEffect(round) {
        val search = BluetoothSearch(context) { board ->
            // The name often comes a little later than the board itself.
            val known = found.firstOrNull { it.address == board.address }
            found = when {
                known == null -> found + board
                known.name.isEmpty() && board.name.isNotEmpty() -> found.map { if (it === known) board else it }
                else -> found
            }
        }
        obstacle = search.start()
        active = obstacle == null
        onStopOrDispose { search.stop() }
    }
    LaunchedEffect(round, active) {
        if (active) {
            delay(SEARCH_MILLIS)
            active = false
        }
    }

    for (board in found.filter { it.address != picked?.address }) {
        Line(board.name.ifEmpty { Texts.NAMELESS_BOARD }, Texts.USE) {
            pick(board.copy(name = board.name.ifEmpty { Texts.NAMELESS_BOARD }))
        }
    }
    when {
        obstacle != null -> Notice(Texts.NOTHING_FOUND, obstacle.orEmpty(), colors.warning)
        active -> Text(Texts.SEARCHING, color = colors.quiet)
        found.isEmpty() -> Notice(Texts.NOTHING_FOUND, Texts.NOTHING_FOUND_TEXT, colors.warning)
    }
    if (!active) Button(Texts.SEARCH_AGAIN, { round++ }, Modifier.fillMaxWidth(), Kind.QUIET)
}

/** A board with the one thing that can be done with it. */
@Composable
private fun Line(name: String, action: String, onClick: () -> Unit) {
    Row(
        Modifier
            .fillMaxWidth()
            .clip(Corner)
            .background(colors.card)
            .clickable(role = Role.Button, onClick = onClick)
            .heightIn(min = 52.dp)
            .padding(horizontal = 14.dp, vertical = 10.dp),
        Arrangement.spacedBy(12.dp),
        Alignment.CenterVertically,
    ) {
        Icon(R.drawable.ic_board, colors.quiet)
        Text(name, Modifier.weight(1f), Type.strong)
        Text(action, style = Type.strong, color = colors.link)
    }
}

/** A page behind the main screen. [bottom] keeps the emergency stop in reach. */
@Composable
fun Page(title: String, onBack: () -> Unit, bottom: @Composable () -> Unit, content: @Composable ColumnScope.() -> Unit) {
    Column(Modifier.fillMaxSize().background(colors.background).safeArea(), horizontalAlignment = Alignment.CenterHorizontally) {
        TopBar(title, onBack)
        Box(Modifier.weight(1f).fillMaxWidth(), contentAlignment = Alignment.TopCenter) {
            Column(
                Modifier
                    .verticalScroll(rememberScrollState())
                    .widthIn(max = 560.dp)
                    .fillMaxWidth()
                    .padding(start = 20.dp, end = 20.dp, top = 8.dp, bottom = 24.dp),
                Arrangement.spacedBy(28.dp),
                content = content,
            )
        }
        bottom()
    }
}

@Composable
fun Section(title: String, content: @Composable ColumnScope.() -> Unit) {
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Heading(title)
        content()
    }
}

/** One of a few values. */
@Composable
fun <T> Choice(values: List<T>, chosen: T, label: (T) -> String, onChoose: (T) -> Unit) {
    FlowRow(
        Modifier.selectableGroup().padding(top = 4.dp),
        Arrangement.spacedBy(8.dp),
        Arrangement.spacedBy(8.dp),
    ) {
        for (value in values) {
            val selected = value == chosen
            Box(
                Modifier
                    .clip(Corner)
                    .background(if (selected) colors.secondary else colors.card)
                    .border(1.5.dp, if (selected) colors.link else colors.border, Corner)
                    .selectable(selected, role = Role.RadioButton) { onChoose(value) }
                    .defaultMinSize(64.dp, 48.dp)
                    .padding(horizontal = 14.dp, vertical = 12.dp),
                contentAlignment = Alignment.Center,
            ) { Text(label(value), style = Type.strong, color = if (selected) colors.onSecondary else colors.text) }
        }
    }
}

private val BAUD_RATES = listOf(9_600, 19_200, 38_400, 57_600, 115_200, 250_000)
private const val SEARCH_MILLIS = 15_000L
