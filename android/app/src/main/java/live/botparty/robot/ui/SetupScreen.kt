package live.botparty.robot.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import live.botparty.robot.BuildConfig
import live.botparty.robot.Texts
import live.botparty.robot.net.Connection
import live.botparty.robot.net.DEFAULT_SERVER
import live.botparty.robot.net.cleanCode
import live.botparty.robot.net.cleanServer

/** Connects the phone to a robot from the dashboard. */
@Composable
fun SetupScreen(
    busy: Boolean,
    failure: String?,
    onScan: () -> Unit,
    onConnect: (Connection) -> Unit,
    onBack: (() -> Unit)?,
) {
    var code by remember { mutableStateOf("") } // not saved anywhere, it is a secret
    var otherServer by rememberSaveable { mutableStateOf(false) }
    var server by rememberSaveable { mutableStateOf("") }
    var mistake by remember { mutableStateOf<String?>(null) }

    fun connect() {
        val cleanServer = if (otherServer) cleanServer(server, BuildConfig.DEBUG) else DEFAULT_SERVER
        val cleanCode = cleanCode(code)
        mistake = when {
            cleanCode == null -> Texts.CODE_MISSING
            cleanServer == null -> Texts.SERVER_MISSING
            else -> null
        }
        if (cleanServer != null && cleanCode != null) onConnect(Connection(cleanServer, cleanCode))
    }

    Column(
        Modifier
            .fillMaxSize()
            .background(colors.background)
            .safeArea()
            .imePadding()
            .verticalScroll(rememberScrollState()),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        if (onBack != null) TopBar(Texts.NEW_CODE_TITLE, onBack)
        Column(Modifier.widthIn(max = 480.dp).padding(horizontal = 20.dp, vertical = if (onBack == null) 28.dp else 8.dp)) {
            if (onBack == null) {
                Face(Mood.AWAKE, Modifier.size(84.dp))
                Spacer(Modifier.height(16.dp))
                Heading(Texts.SETUP_TITLE, style = Type.title)
                Spacer(Modifier.height(8.dp))
            }
            Text(Texts.SETUP_TEXT, color = colors.quiet)
            Spacer(Modifier.height(22.dp))
            Button(Texts.SCAN, onScan, Modifier.fillMaxWidth(), enabled = !busy)
            Spacer(Modifier.height(24.dp))
            Field(Texts.CODE, code, { code = it }, KeyboardType.Password, ::connect)
            if (otherServer) {
                Spacer(Modifier.height(14.dp))
                Field(Texts.SERVER, server, { server = it }, KeyboardType.Uri, ::connect, Texts.SERVER_HINT)
            }
            (mistake ?: failure)?.let {
                Spacer(Modifier.height(12.dp))
                Notice(Texts.NOT_CONNECTED, it, colors.danger)
            }
            Spacer(Modifier.height(14.dp))
            Button(
                if (busy) Texts.CONNECTING else Texts.CONNECT,
                ::connect,
                Modifier.fillMaxWidth(),
                Kind.QUIET,
                enabled = !busy && code.isNotBlank(),
            )
            if (!otherServer) {
                Spacer(Modifier.height(4.dp))
                TextLink(Texts.OTHER_SERVER) { otherServer = true }
            }
        }
    }
}

@Composable
fun Field(
    label: String,
    value: String,
    onChange: (String) -> Unit,
    keyboard: KeyboardType,
    onDone: () -> Unit,
    hint: String = "",
) {
    var focused by remember { mutableStateOf(false) }
    Column {
        Text(label, Modifier.padding(bottom = 6.dp), Type.strong)
        BasicTextField(
            value,
            onChange,
            Modifier
                .fillMaxWidth()
                .onFocusChanged { focused = it.isFocused }
                .semantics { contentDescription = label },
            textStyle = Type.body.copy(color = colors.text),
            cursorBrush = SolidColor(colors.link),
            singleLine = true,
            keyboardOptions = KeyboardOptions(
                autoCorrectEnabled = false, keyboardType = keyboard, imeAction = ImeAction.Done,
            ),
            keyboardActions = KeyboardActions(onDone = { onDone() }),
            decorationBox = { inner ->
                Row(
                    Modifier
                        .clip(Corner)
                        .background(colors.card)
                        .border(if (focused) 2.dp else 1.dp, if (focused) colors.link else colors.controlBorder, Corner)
                        .heightIn(min = 52.dp)
                        .padding(horizontal = 14.dp),
                    Arrangement.Start,
                    Alignment.CenterVertically,
                ) {
                    Box(Modifier.weight(1f)) {
                        if (value.isEmpty()) Text(hint, color = colors.quiet)
                        inner()
                    }
                }
            },
        )
    }
}
