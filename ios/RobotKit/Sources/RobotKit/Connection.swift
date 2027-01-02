import Foundation

public let defaultServer = "https://botparty.live"

/// Which robot this phone is. Contains secrets, so it never describes itself.
public struct Connection: Equatable, Sendable, CustomStringConvertible, CustomReflectable {
    public let server: String
    public let code: String

    public init(server: String, code: String) {
        self.server = server
        self.code = code
    }

    /// The content of the QR code: botparty-robot://connect?server=...&code=...
    public init?(link: String, allowInsecure: Bool = false) {
        guard let parts = URLComponents(string: link.trimmingCharacters(in: .whitespacesAndNewlines)),
              parts.scheme?.lowercased() == "botparty-robot", parts.host?.lowercased() == "connect" else { return nil }
        func value(_ name: String) -> String { parts.queryItems?.last { $0.name == name }?.value ?? "" }
        guard let server = cleanServer(value("server"), allowInsecure: allowInsecure),
              let code = cleanCode(value("code")) else { return nil }
        self.init(server: server, code: code)
    }

    public var description: String { "Connection" }
    public var customMirror: Mirror { Mirror(self, children: [:]) }

    /// The address without https://, for questions to the owner.
    public var serverName: String { server.components(separatedBy: "://").last ?? server }
}

/// The code without the spaces and line breaks that come with copying. Nil if it cannot be one.
public func cleanCode(_ text: String) -> String? {
    let code = text.filter { !$0.isWhitespace }
    guard (8 ... 512).contains(code.count), code.utf8.allSatisfy({ (0x21 ... 0x7E).contains($0) }) else { return nil }
    return code
}

/// Only the origin, always encrypted except in debug builds.
public func cleanServer(_ text: String, allowInsecure: Bool = false) -> String? {
    var typed = text.trimmingCharacters(in: .whitespacesAndNewlines)
    while typed.hasSuffix("/") { typed.removeLast() }
    guard let parts = URLComponents(string: typed.contains("://") ? typed : "https://" + typed),
          let scheme = parts.scheme?.lowercased(), scheme == "https" || (scheme == "http" && allowInsecure),
          let host = parts.host?.lowercased(), !host.isEmpty, !host.contains(" "),
          parts.user == nil, parts.password == nil, parts.query == nil, parts.fragment == nil, parts.path.isEmpty
    else { return nil }
    return "\(scheme)://\(host)" + (parts.port.map { ":\($0)" } ?? "")
}

func webSocketURL(_ server: String) -> String {
    (server.hasPrefix("http://") ? "ws://" : "wss://") + (server.components(separatedBy: "://").last ?? "") + "/ws"
}

/// LiveKit adds /rtc itself, so an address that already ends with it has to be shortened.
func cleanVideoURL(_ text: String, allowInsecure: Bool) -> String? {
    var address = text.trimmingCharacters(in: .whitespacesAndNewlines)
    while address.hasSuffix("/") { address.removeLast() }
    if address.hasSuffix("/rtc") { address.removeLast(4) }
    guard let parts = URLComponents(string: address), parts.host?.isEmpty == false,
          parts.scheme == "wss" || (parts.scheme == "ws" && allowInsecure) else { return nil }
    return address
}
