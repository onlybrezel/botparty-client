package live.botparty.robot.ui

import androidx.annotation.DrawableRes
import androidx.compose.animation.animateColorAsState
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsFocusedAsState
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicText
import androidx.compose.foundation.text.TextAutoSize
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ColorFilter
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import live.botparty.robot.Texts

val Corner = RoundedCornerShape(10.dp)

@Composable
fun Text(
    text: String,
    modifier: Modifier = Modifier,
    style: TextStyle = Type.body,
    color: Color = colors.text,
    align: TextAlign = TextAlign.Start,
    maxLines: Int = Int.MAX_VALUE,
) = BasicText(
    text, modifier, style.copy(color = color, textAlign = align), maxLines = maxLines, overflow = TextOverflow.Ellipsis,
)

@Composable
fun Heading(text: String, modifier: Modifier = Modifier, style: TextStyle = Type.heading, maxLines: Int = Int.MAX_VALUE) =
    Text(text, modifier.semantics { heading() }, style, maxLines = maxLines)

@Composable
fun Icon(@DrawableRes id: Int, color: Color, modifier: Modifier = Modifier, size: Dp = 24.dp) =
    Image(painterResource(id), null, modifier.size(size), colorFilter = ColorFilter.tint(color))

enum class Kind { PRIMARY, QUIET, DANGER }

@Composable
fun Button(
    text: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    kind: Kind = Kind.PRIMARY,
    enabled: Boolean = true,
    height: Dp = 52.dp,
) {
    val touches = remember { MutableInteractionSource() }
    val pressed by touches.collectIsPressedAsState()
    val focused by touches.collectIsFocusedAsState()
    val base = when (kind) {
        Kind.PRIMARY -> colors.primary
        Kind.QUIET -> colors.muted
        Kind.DANGER -> colors.danger
    }
    val fill = when {
        !enabled -> colors.muted
        pressed -> lerp(base, Color.Black, 0.18f)
        else -> base
    }
    Box(
        modifier
            .defaultMinSize(minHeight = height)
            .clip(Corner)
            .background(fill)
            .then(if (focused) Modifier.border(2.dp, colors.link, Corner) else Modifier)
            .clickable(touches, null, enabled, role = Role.Button, onClick = onClick)
            .padding(horizontal = 16.dp, vertical = 10.dp),
        contentAlignment = Alignment.Center,
    ) {
        val ink = if (!enabled) colors.quiet else if (kind == Kind.QUIET) colors.text else Color.White
        // Stays on one line: large letters get as large as the button allows.
        BasicText(
            text,
            style = Type.strong.copy(color = ink, textAlign = TextAlign.Center),
            maxLines = 1,
            autoSize = TextAutoSize.StepBased(minFontSize = 6.sp, maxFontSize = Type.strong.fontSize),
        )
    }
}

@Composable
fun IconButton(
    @DrawableRes icon: Int,
    label: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    tint: Color = colors.text,
    fill: Color = Color.Transparent,
) {
    val touches = remember { MutableInteractionSource() }
    val focused by touches.collectIsFocusedAsState()
    Box(
        modifier
            .size(48.dp)
            .clip(Corner)
            .background(fill)
            .then(if (focused) Modifier.border(2.dp, colors.link, Corner) else Modifier)
            .clickable(touches, null, role = Role.Button, onClick = onClick)
            .semantics { contentDescription = label },
        contentAlignment = Alignment.Center,
    ) { Icon(icon, tint) }
}

/** A problem with what helps. Read aloud when it appears. */
@Composable
fun Notice(
    title: String,
    text: String,
    color: Color,
    modifier: Modifier = Modifier,
    action: (@Composable () -> Unit)? = null,
) {
    Column(
        modifier
            .fillMaxWidth()
            .clip(Corner)
            .background(color.copy(alpha = 0.13f))
            .border(1.dp, color.copy(alpha = 0.45f), Corner)
            .padding(14.dp),
        Arrangement.spacedBy(3.dp),
    ) {
        Column(Modifier.semantics(mergeDescendants = true) { liveRegion = LiveRegionMode.Polite }) {
            Text(title, style = Type.strong)
            Text(text, style = Type.small, color = colors.text)
        }
        if (action != null) Box(Modifier.padding(top = 8.dp)) { action() }
    }
}

@Composable
fun TopBar(title: String, onBack: () -> Unit, modifier: Modifier = Modifier) {
    Row(modifier.fillMaxWidth().padding(4.dp), verticalAlignment = Alignment.CenterVertically) {
        IconButton(live.botparty.robot.R.drawable.ic_back, Texts.BACK, onBack)
        Heading(title, Modifier.padding(start = 4.dp))
    }
}

enum class Mood { ASLEEP, WAKING, AWAKE, STOPPED }

/** The robot of the logo. The lamp on its antenna shows the state. */
@Composable
fun Face(mood: Mood, modifier: Modifier = Modifier) {
    val lamp by animateColorAsState(
        when (mood) {
            Mood.ASLEEP -> colors.quiet
            Mood.WAKING -> colors.accent
            Mood.AWAKE -> colors.online
            Mood.STOPPED -> colors.danger
        },
        label = "lamp",
    )
    Canvas(modifier) {
        val unit = size.minDimension / 64f
        fun at(x: Float, y: Float) = Offset(x * unit, y * unit)
        fun block(color: Color, x: Float, y: Float, width: Float, height: Float, corner: Float) = drawRoundRect(
            color, at(x, y), Size(width * unit, height * unit), CornerRadius(corner * unit),
        )
        val ink = Color(0xFF09090B)
        drawCircle(lamp.copy(alpha = 0.22f), 8.5f * unit, at(32f, 9.5f))
        drawLine(Color(0xFF7C3AED), at(32f, 11.5f), at(32f, 18.5f), 3 * unit, StrokeCap.Round)
        drawCircle(lamp, 3.6f * unit, at(32f, 9.5f))
        block(Color(0xFF5B21B6), 3f, 25f, 9f, 17f, 4f)
        block(Color(0xFF5B21B6), 52f, 25f, 9f, 17f, 4f)
        block(Color(0xFF7C3AED), 7f, 16f, 50f, 38f, 14f)
        for (x in listOf(24f, 40f)) {
            if (mood == Mood.ASLEEP) {
                drawLine(ink, at(x - 4, 34.5f), at(x + 4, 34.5f), 2.6f * unit, StrokeCap.Round)
            } else {
                drawCircle(ink, 4.1f * unit, at(x, 33.5f))
                drawCircle(Color.White, 1.15f * unit, at(x - 1.3f, 32.2f))
            }
        }
        if (mood == Mood.AWAKE) {
            val smile = Path().apply {
                moveTo(22.5f * unit, 42.5f * unit)
                quadraticTo(32 * unit, 49 * unit, 41.5f * unit, 42.5f * unit)
            }
            drawPath(smile, ink, style = Stroke(3 * unit, cap = StrokeCap.Round))
        } else {
            drawLine(ink, at(27f, 44f), at(37f, 44f), 3 * unit, StrokeCap.Round)
        }
    }
}

@Composable
fun TextLink(text: String, onClick: () -> Unit) = Box(
    Modifier.clip(Corner).clickable(role = Role.Button, onClick = onClick).defaultMinSize(minHeight = 48.dp),
    contentAlignment = Alignment.CenterStart,
) { Text(text, style = Type.strong, color = colors.link) }

/** Asks before something that cannot be taken back. */
@Composable
fun Question(title: String, texts: List<String>, yes: String, onYes: () -> Unit, onNo: () -> Unit) {
    Dialog(onNo) {
        Column(
            Modifier
                .widthIn(max = 440.dp)
                .clip(RoundedCornerShape(14.dp))
                .background(colors.background)
                .border(1.dp, colors.border, RoundedCornerShape(14.dp))
                .verticalScroll(rememberScrollState())
                .padding(20.dp),
            Arrangement.spacedBy(10.dp),
        ) {
            Heading(title)
            for (text in texts) Text(text, color = colors.quiet)
            Button(yes, onYes, Modifier.fillMaxWidth().padding(top = 8.dp))
            Button(Texts.CANCEL, onNo, Modifier.fillMaxWidth(), Kind.QUIET)
        }
    }
}

/** Free of the system bars and the camera hole. */
fun Modifier.safeArea() = safeDrawingPadding()
