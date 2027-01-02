import Foundation

/// The phone sends one camera at a time. The website knows it by this name.
public let cameraID = "front"

public struct Picture: Equatable, Sendable {
    public var width: Int
    public var height: Int
    public var fps: Int
    public var kbps: Int

    public init(_ width: Int, _ height: Int, _ fps: Int, _ kbps: Int) {
        self.width = width
        self.height = height
        self.fps = fps
        self.kbps = kbps
    }

    /// Without a choice on the website, like the default of the Python client.
    public static let standard = Picture(1280, 720, 25, 1200)

    private static let choices = [
        "DATA_SAVER": Picture(640, 360, 20, 500),
        "SMOOTH": Picture(864, 480, 30, 2500),
        "BALANCED": Picture(1280, 720, 25, 2000),
        "SHARP": Picture(1920, 1080, 30, 5000),
    ]
    private static let sizes = [(1920, 1080), (1280, 720), (864, 480), (640, 360)]

    /// The bitrate from the website is a limit for a camera without a picture of its own.
    public init(_ policy: StreamPolicy) {
        if let choice = policy.pictures[cameraID].flatMap({ Self.choices[$0] }) {
            self = choice
        } else {
            self = .standard
            kbps = min(policy.bitrateLimit ?? kbps, kbps)
        }
    }

    /// Less work for a phone that is too hot. Each step is one size smaller.
    public func cooler(_ steps: Int) -> Picture {
        guard steps > 0 else { return self }
        let current = Self.sizes.firstIndex { $0.0 <= width } ?? Self.sizes.count - 1
        let size = Self.sizes[min(current + steps, Self.sizes.count - 1)]
        return Picture(size.0, size.1, min(fps, [25, 20, 15][min(steps, 3) - 1]), kbps)
    }
}

public enum CameraState: String, Sendable {
    case off, starting, live, error
}

public struct CameraReport: Sendable {
    public var label: String
    public var state: CameraState
    public var width: Int
    public var height: Int
    public var targetFps: Int
    public var fps: Double?
    public var paused: Bool
    public var error: String?

    public init(label: String, state: CameraState, width: Int, height: Int, targetFps: Int,
                fps: Double? = nil, paused: Bool = false, error: String? = nil) {
        self.label = label
        self.state = state
        self.width = width
        self.height = height
        self.targetFps = targetFps
        self.fps = fps
        self.paused = paused
        self.error = error
    }

    var json: JSON {
        var members: [JSON.Member] = [
            .init("id", .string(cameraID)), .init("label", .string(label)), .init("state", .string(state.rawValue)),
            .init("width", .number(width)), .init("height", .number(height)), .init("targetFps", .number(targetFps)),
        ]
        if paused { members.append(.init("paused", true)) }
        if let error { members.append(.init("error", .string(String(redact(error).prefix(200))))) }
        if let fps { members.append(.init("fps", .number(fps))) }
        return .object(members)
    }
}

public struct MediaState: Equatable, Sendable {
    public var connected = false
    public var viewers = 0
    /// Nobody is watching, so the camera and the microphone are off.
    public var resting = false
    public var camera = CameraState.off
    public var problem: String?
    public var microphoneProblem: String?

    public init() {}
}

/// Sends the camera and the microphone to the video server.
@RobotActor public protocol Media: AnyObject, Sendable {
    var state: MediaState { get }
    /// Pictures that reached the video server since the start.
    var frames: Int { get }
    func report() -> CameraReport
    func setPolicy(_ policy: StreamPolicy)
    /// "Restart video" from the dashboard.
    func restart()
    /// Sends until the connection ends or the task is cancelled. A camera without a picture does not end it.
    func run(url: String, token: String) async
}

/// Efficiency mode: everything rests a minute after the last viewer has left.
public struct RestTimer: Sendable {
    private let restAfter: Double
    private var watchedAt: Double

    public init(restAfter: Double = 60, now: Double) {
        self.restAfter = restAfter
        watchedAt = now
    }

    public mutating func shouldRest(watched: Bool, efficiencyMode: Bool, now: Double) -> Bool {
        if watched || !efficiencyMode { watchedAt = now }
        return now - watchedAt >= restAfter
    }
}

/// Cameras from OBS are in the room too, but they are named robot-... and watch nothing.
public func countViewers(_ identities: some Sequence<String>) -> Int {
    identities.filter { !$0.hasPrefix("robot-") }.count
}

/// Sees from the statistics whether pictures really leave the phone.
public struct Delivery: Sendable {
    public enum Verdict: Equatable, Sendable {
        case waiting, live
        /// Nothing got through since the start.
        case blocked
        /// It worked, but the connection has died.
        case stuck
    }

    private var packets = 0
    private var framesSent = 0
    private var progressAt: Double
    private var delivered = false
    private var window: (start: Double, frames: Int)
    /// Pictures that were sent since the last call.
    public private(set) var newFrames = 0
    /// Pictures per second over the last seconds.
    public private(set) var fps: Double?

    public init(now: Double) {
        progressAt = now
        window = (now, 0)
    }

    /// The camera itself has a problem or a new size, so the measuring starts again.
    public mutating func excuse(now: Double) {
        progressAt = now
        window = (now, framesSent)
    }

    public mutating func update(packets: Int, framesSent: Int, now: Double) -> Verdict {
        newFrames = max(0, framesSent - self.framesSent)
        self.framesSent = max(self.framesSent, framesSent)
        if packets > self.packets {
            self.packets = packets
            progressAt = now
            if !delivered {
                delivered = true
                window = (now, self.framesSent)
            }
        }
        if now - window.start >= 5 {
            fps = (Double(self.framesSent - window.frames) / (now - window.start) * 10).rounded() / 10
            window = (now, self.framesSent)
        }
        let quiet = now - progressAt
        if delivered { return quiet > 8 ? .stuck : .live }
        return quiet > 12 ? .blocked : .waiting
    }
}

public enum Warmth: Sendable {
    case fine, hot, critical
}

/// How many steps smaller the picture has to be because the phone is hot.
///
/// One step at once when it gets serious and one more for every minute it stays so. All steps when it is
/// critical. Back one step at a time, so that the picture does not jump back and forth.
public struct Heat: Sendable {
    public static let maxSteps = 3
    public private(set) var steps = 0
    private var changedAt = -Double.infinity
    private var hotAt = -Double.infinity

    public init() {}

    /// True if the steps have changed.
    public mutating func update(_ warmth: Warmth, now: Double) -> Bool {
        let before = steps
        switch warmth {
        case .critical: steps = Self.maxSteps
        case .hot:
            if steps == 0 || now - changedAt >= 60 { steps = min(steps + 1, Self.maxSteps) }
        case .fine:
            if steps > 0, now - max(changedAt, hotAt) >= 180 { steps -= 1 }
        }
        if warmth != .fine { hotAt = now }
        if steps != before { changedAt = now }
        return steps != before
    }
}
