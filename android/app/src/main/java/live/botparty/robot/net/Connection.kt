package live.botparty.robot.net

import java.net.URI
import java.net.URISyntaxException
import java.net.URLDecoder
import java.util.Base64

const val DEFAULT_SERVER = "https://botparty.live"

/** Which robot this phone is. Contains secrets, so it has no toString. */
class Connection(val server: String, val code: String)

/** The content of the QR code: botparty-robot://connect?server=...&code=... */
fun readConnectLink(text: String, allowInsecure: Boolean): Connection? {
    val uri = try {
        URI(text.trim())
    } catch (_: URISyntaxException) {
        return null
    }
    if (uri.scheme != "botparty-robot" || uri.host != "connect") return null
    val values = uri.rawQuery.orEmpty().split('&').associate {
        val name = it.substringBefore('=')
        name to try {
            URLDecoder.decode(it.substringAfter('=', ""), "UTF-8")
        } catch (_: IllegalArgumentException) {
            ""
        }
    }
    val server = cleanServer(values["server"].orEmpty(), allowInsecure) ?: return null
    return Connection(server, cleanCode(values["code"].orEmpty()) ?: return null)
}

/** The code without the spaces and line breaks that come with copying. Null if it cannot be one. */
fun cleanCode(text: String): String? =
    text.filterNot(Char::isWhitespace).takeIf { it.length in 8..512 && it.all { c -> c in '!'..'~' } }

/** Only the origin, always encrypted except in debug builds. */
fun cleanServer(text: String, allowInsecure: Boolean): String? {
    val typed = text.trim().trimEnd('/')
    val uri = try {
        URI(if ("://" in typed) typed else "https://$typed")
    } catch (_: URISyntaxException) {
        return null
    }
    val scheme = uri.scheme?.lowercase()
    if (scheme != "https" && !(scheme == "http" && allowInsecure)) return null
    val host = uri.host?.lowercase() ?: return null
    if (uri.rawUserInfo != null || uri.rawQuery != null || uri.rawFragment != null || !uri.rawPath.isNullOrEmpty()) {
        return null
    }
    return "$scheme://$host" + if (uri.port == -1) "" else ":${uri.port}"
}

/** The server writes the name of the robot into the token for the video. */
fun robotNameFrom(videoToken: String): String = try {
    val middle = videoToken.split('.').getOrNull(1).orEmpty()
    parseObject(String(Base64.getUrlDecoder().decode(middle)))?.text("name").orEmpty()
} catch (_: IllegalArgumentException) {
    ""
}
