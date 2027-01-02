import Foundation

/// Removes passwords and tokens from texts that leave the phone, as redaction.py does.
public func redact(_ text: String) -> String {
    secrets.reduce(text) { result, secret in
        secret.0.stringByReplacingMatches(
            in: result, range: NSRange(result.startIndex..., in: result), withTemplate: secret.1
        )
    }
}

private let secrets: [(NSRegularExpression, String)] = [
    // name: value, also inside longer names such as claim_token
    (#"(?i)((?:token|password|passphrase|secret|credential|(?:api|private|access)[_-]?key)\w*["']?\s*[:=]\s*)[^\n]+"#,
     "$1(hidden)"),
    (#"(?i)(bearer\s+)[^\s,;\]\}]+"#, "$1(hidden)"),
    (#"([?&]code=)[^\s&]+"#, "$1(hidden)"), // the content of a QR code
    (#"(\w+://)[^/@\s]+@"#, "$1(hidden)@"),
    (#"\beyJ[\w-]+\.[\w-]+(?:\.[\w-]+)?"#, "(hidden)"), // the logins of BotParty and LiveKit
    (#"\b[0-9a-fA-F]{32,}\b"#, "(hidden)"), // connection codes and device keys
].map { (try! NSRegularExpression(pattern: $0.0), $0.1) }
