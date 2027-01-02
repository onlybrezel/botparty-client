package live.botparty.robot.ui

import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import live.botparty.robot.BuildConfig
import live.botparty.robot.RobotView
import live.botparty.robot.Settings
import live.botparty.robot.Texts

@Composable
fun SettingsScreen(
    view: RobotView,
    change: ((Settings) -> Settings) -> Unit,
    actions: Actions,
    onForget: () -> Unit,
    onLicences: () -> Unit,
    onBack: () -> Unit,
    bottom: @Composable () -> Unit,
) {
    var asking by remember { mutableStateOf(false) }
    Page(Texts.SETTINGS, onBack, bottom) {
        Section(Texts.PICTURE) {
            Text(Texts.PICTURE_TEXT, color = colors.quiet)
            Choice(listOf(0, 90, 180, 270), view.settings.rotation, Texts::degrees) { angle ->
                change { it.copy(rotation = angle) }
            }
        }
        Section(view.settings.robotName.ifEmpty { Texts.ROBOT }) {
            val wide = Modifier.fillMaxWidth()
            Button(Texts.OPEN_ROBOT_PAGE, actions.openDashboard, wide, Kind.QUIET)
            Button(Texts.ENTER_NEW_CODE, actions.newCode, wide, Kind.QUIET)
            Button(Texts.FORGET_ROBOT, { asking = true }, wide, Kind.QUIET)
        }
        Section(Texts.version(BuildConfig.VERSION_NAME)) { TextLink(Texts.LICENCES, onLicences) }
    }
    if (asking) {
        Question(
            Texts.FORGET_ROBOT_TITLE,
            listOf(Texts.FORGET_ROBOT_TEXT),
            Texts.DISCONNECT,
            onYes = {
                asking = false
                onForget()
            },
            onNo = { asking = false },
        )
    }
}

@Composable
fun LicencesScreen(onBack: () -> Unit) {
    val assets = LocalContext.current.assets
    var texts by remember { mutableStateOf(listOf<String>()) }
    LaunchedEffect(Unit) {
        texts = withContext(Dispatchers.IO) {
            assets.list("licences").orEmpty().map { file -> assets.open("licences/$file").bufferedReader().readText() }
        }
    }
    Page(Texts.LICENCES, onBack, {}) {
        for (text in texts) Text(text.trim(), Modifier.padding(bottom = 8.dp), Type.small)
    }
}
