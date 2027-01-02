package live.botparty.robot.ui

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.ExperimentalTextApi
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontVariation
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp
import live.botparty.robot.R

/** The colours of the website, see globals.css there. */
class Palette(
    val background: Color,
    val text: Color,
    val quiet: Color,
    val card: Color,
    val muted: Color,
    val border: Color,
    val controlBorder: Color,
    val primary: Color,
    val secondary: Color,
    val onSecondary: Color,
    val accent: Color,
    val danger: Color,
    val online: Color,
    val warning: Color,
    val link: Color,
)

private val Dark = Palette(
    background = Color(0xFF1C1B22),
    text = Color(0xFFEFEEF4),
    quiet = Color(0xFFAAA7B8),
    card = Color(0xFF24232B),
    muted = Color(0xFF302E39),
    border = Color(0xFF383642),
    controlBorder = Color(0xFF5A5768),
    primary = Color(0xFF7446E8),
    secondary = Color(0xFF35295A),
    onSecondary = Color(0xFFD5C7FF),
    accent = Color(0xFFF59E0B),
    danger = Color(0xFFCF2F3B),
    online = Color(0xFF5FCF92),
    warning = Color(0xFFF0B04A),
    link = Color(0xFFBDA6FF),
)

private val Light = Palette(
    background = Color(0xFFFFFFFF),
    text = Color(0xFF1E1C27),
    quiet = Color(0xFF615E6E),
    card = Color(0xFFF3F2F7),
    muted = Color(0xFFE9E7F0),
    border = Color(0xFFE3E2EA),
    controlBorder = Color(0xFF8D8A9B),
    primary = Color(0xFF6536D8),
    secondary = Color(0xFFEFE9FD),
    onSecondary = Color(0xFF4C22AD),
    accent = Color(0xFFF59E0B),
    danger = Color(0xFFCF2431),
    online = Color(0xFF1C7F4B),
    warning = Color(0xFFA45A08),
    link = Color(0xFF5A2CC9),
)

@OptIn(ExperimentalTextApi::class)
private fun figtree(weight: FontWeight) =
    Font(R.font.figtree, weight, variationSettings = FontVariation.Settings(FontVariation.weight(weight.weight)))

private val Figtree = FontFamily(figtree(FontWeight.Normal), figtree(FontWeight.SemiBold), figtree(FontWeight.Bold))

object Type {
    val title = TextStyle(fontFamily = Figtree, fontWeight = FontWeight.Bold, fontSize = 26.sp, lineHeight = 31.sp)
    val heading = TextStyle(fontFamily = Figtree, fontWeight = FontWeight.Bold, fontSize = 18.sp, lineHeight = 23.sp)
    val strong = TextStyle(fontFamily = Figtree, fontWeight = FontWeight.SemiBold, fontSize = 16.sp, lineHeight = 21.sp)
    val body = TextStyle(fontFamily = Figtree, fontWeight = FontWeight.Normal, fontSize = 16.sp, lineHeight = 22.sp)
    val small = TextStyle(fontFamily = Figtree, fontWeight = FontWeight.Normal, fontSize = 14.sp, lineHeight = 19.sp)
}

private val LocalPalette = staticCompositionLocalOf { Dark }

val colors: Palette @Composable get() = LocalPalette.current

@Composable
fun Theme(content: @Composable () -> Unit) {
    CompositionLocalProvider(LocalPalette provides if (isSystemInDarkTheme()) Dark else Light, content = content)
}
