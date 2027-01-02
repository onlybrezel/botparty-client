package live.botparty.robot.net

/** Removes passwords and tokens from texts that leave the phone, as redaction.py does. */
private val SECRETS = listOf(
    Regex(
        "((?:token|password|passphrase|secret|credential|(?:api|private|access)[_-]?key)\\w*[\"']?\\s*[:=]\\s*)[^\\n]+",
        RegexOption.IGNORE_CASE,
    ) to "$1(hidden)",
    Regex("(bearer\\s+)[^\\s,;\\]}]+", RegexOption.IGNORE_CASE) to "$1(hidden)",
    Regex("(\\w+://)[^/@\\s]+@") to "$1(hidden)@",
    Regex("\\beyJ[\\w-]+\\.[\\w-]+(?:\\.[\\w-]+)?") to "(hidden)", // the logins of BotParty and LiveKit
    Regex("\\b[0-9a-fA-F]{32,}\\b") to "(hidden)", // connection codes and device keys
)

fun redact(text: String): String =
    SECRETS.fold(text) { result, (pattern, replacement) -> pattern.replace(result, replacement) }
