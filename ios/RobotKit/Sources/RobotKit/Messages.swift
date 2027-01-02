import Foundation

/// The same messages as in botparty_robot/protocol.py and ws_protocol.py.
enum Event {
    static let error = "error"
    static let robotClaim = "robot:claim"
    static let robotHeartbeat = "robot:heartbeat"
    static let robotTelemetry = "robot:telemetry"
    static let robotActionsPull = "robot:actions:pull"
    static let robotActions = "robot:actions"
    static let controlCommand = "control:command"
    static let controlAck = "control:ack"
    static let controlEmergencyStop = "control:emergency-stop"
    static let serverShutdown = "server:shutdown"
}

let protocolVersion = 1
public let maxMessageBytes = 64 * 1024

struct Message {
    let event: String
    let data: JSON

    init(event: String, data: JSON) {
        self.event = event
        self.data = data
    }

    /// An unreadable message has an empty event.
    init(reading text: String) {
        let payload = text.utf8.count <= maxMessageBytes ? JSON(parsing: text) : nil
        event = payload?["event"]?.text ?? ""
        let data = payload?["data"]
        self.data = data?.isObject == true ? data! : [:]
    }

    var serialized: String { JSON.object([.init("event", .string(event)), .init("data", data)]).serialized }

    func says(otherwise text: String) -> String {
        String(redact(data["message"]?.text ?? text).prefix(240))
    }
}

public struct ControlCommand: Equatable, Sendable {
    public let command: String
    public let id: String?
    public let value: JSON?

    public init(_ command: String, id: String? = nil, value: JSON? = nil) {
        self.command = command
        self.id = id
        self.value = value
    }

    init?(_ data: JSON) {
        guard let command = data["command"]?.text, (1 ... 64).contains(command.count) else { return nil }
        self.init(command, id: data["commandId"]?.text, value: data["value"])
    }
}

/// What the owner chose on the website.
public struct StreamPolicy: Equatable, Sendable {
    public var bitrateLimit: Int?
    /// Camera ID to the name of a picture.
    public var pictures: [String: String]
    /// Pause the camera and the microphone while nobody is watching.
    public var efficiencyMode: Bool

    public init(bitrateLimit: Int? = nil, pictures: [String: String] = [:], efficiencyMode: Bool = true) {
        self.bitrateLimit = bitrateLimit
        self.pictures = pictures
        self.efficiencyMode = efficiencyMode
    }

    init(_ data: JSON) {
        bitrateLimit = data["targetBitrateKbps"]?.double.flatMap { (1 ... 1_000_000).contains($0) ? Int($0) : nil }
        pictures = [:]
        for member in data["pictures"]?.members ?? [] { pictures[member.key] = member.value.text }
        efficiencyMode = data["efficiencyMode"]?.flag ?? true
    }
}

/// The answer to a connection code. Contains secrets, so it never describes itself.
public struct Claim: Sendable, CustomStringConvertible, CustomReflectable {
    public let robotID: String
    public let videoToken: String
    public let videoURL: String
    let robotToken: String
    let stream: StreamPolicy?

    init?(_ data: JSON, allowInsecure: Bool) {
        func required(_ key: String) -> String? { data[key]?.text.flatMap { $0.isEmpty ? nil : $0 } }
        guard let robotID = required("robotId"), let videoToken = required("token"),
              let address = required("livekitUrl"), let robotToken = required("robotAuthToken"),
              let videoURL = cleanVideoURL(address, allowInsecure: allowInsecure) else { return nil }
        self.robotID = robotID
        self.videoToken = videoToken
        self.videoURL = videoURL
        self.robotToken = robotToken
        stream = data["stream"].map(StreamPolicy.init)
    }

    public var description: String { "Claim" }
    public var customMirror: Mirror { Mirror(self, children: [:]) }

    /// The server writes the name of the robot into the token for the video.
    public var robotName: String {
        let parts = videoToken.split(separator: ".", omittingEmptySubsequences: false)
        guard parts.count > 1 else { return "" }
        var middle = parts[1].replacingOccurrences(of: "-", with: "+").replacingOccurrences(of: "_", with: "/")
        middle += String(repeating: "=", count: (4 - middle.count % 4) % 4)
        guard let data = Data(base64Encoded: middle) else { return "" }
        return JSON(parsing: String(decoding: data, as: UTF8.self))?["name"]?.text ?? ""
    }
}

struct RemoteAction {
    let id: String
    let type: String
    let durationSec: Double?

    /// Unreadable entries are left out, the others still count.
    static func read(_ data: JSON) -> [RemoteAction] {
        (data["actions"]?.items ?? []).compactMap { item in
            guard let id = item["id"]?.text, !id.isEmpty, let type = item["type"]?.text else { return nil }
            return RemoteAction(id: id, type: type, durationSec: item["durationSec"]?.double)
        }
    }
}
