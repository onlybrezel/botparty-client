/// Everything the main screen shows about the robot.
public struct RobotView: Equatable, Sendable {
    public var running = false
    public var client = ClientState()
    public var media = MediaState()
    public var board = BoardState.none
    public var cameraProblem: String?
    public var heatSteps = 0
    /// The phone has a network.
    public var online = true
    public var call = false
    public var note: Note?

    public init() {}

    public var mood: Mood {
        if !running { .asleep } else if client.emergency { .stopped } else if client.link == .online { .awake } else { .waking }
    }
}

public enum Mood: Sendable {
    case asleep, waking, awake, stopped
}

/// What happened while nobody looked at the app.
public enum Note: Equatable, Sendable {
    case wasOff(minutes: Int)
    case ended

    public var title: String {
        switch self {
        case let .wasOff(minutes): Texts.wasOff(minutes: minutes)
        case .ended: Texts.ended
        }
    }

    public var text: String { self == .ended ? Texts.endedText : Texts.wasOffText }
}

/// The state in a few words.
public func statusLine(_ view: RobotView) -> String {
    if !view.running { return Texts.off }
    if view.client.emergency { return Texts.emergencyStop }
    switch view.client.link {
    case .online: return view.media.viewers > 0 ? Texts.online(view.media.viewers) : Texts.onlineAlone
    case .connecting where view.online: return Texts.connecting
    default: return Texts.notConnected
    }
}

public struct Problem: Equatable, Sendable {
    public enum Fix: Sendable {
        case newCode, phoneSettings
    }

    public let title: String
    public let next: String
    public var fix: Fix?
}

/// What is wrong and what helps, the most important first.
public func problems(_ view: RobotView) -> [Problem] {
    var found: [Problem] = []
    func add(_ title: String, _ next: String, _ fix: Problem.Fix? = nil) {
        found.append(Problem(title: title, next: next, fix: fix))
    }
    if view.running {
        switch view.client.link {
        case .codeRejected:
            if let message = view.client.message {
                add(Texts.blocked, message)
            } else {
                add(Texts.codeInvalid, Texts.codeInvalidText, .newCode)
            }
        case .takenOver: add(Texts.takenOver, Texts.takenOverText, .newCode)
        case .connecting where !view.online, .unreachable where !view.online: add(Texts.offline, Texts.offlineText)
        case .unreachable: add(Texts.serverDown, Texts.serverDownText)
        case .connecting, .online:
            if let problem = view.media.problem, problem != view.cameraProblem { add(Texts.noVideo, problem) }
        }
        if view.call { add(Texts.call, Texts.callText) }
    }
    if let problem = view.media.microphoneProblem { add(Texts.noSound, problem) }
    switch view.board {
    case .none, .chosen, .connecting, .ready: break
    case .bluetoothOff: add(Texts.boardBluetoothOff, Texts.bluetoothOff)
    case .notAllowed: add(Texts.bluetoothDenied, Texts.deniedText, .phoneSettings)
    case let .silent(name): add(Texts.boardSilent(name), Texts.bluetoothSilent)
    case let .unsuitable(name): add(Texts.boardUnsuitable(name), Texts.bluetoothForeign)
    }
    if view.heatSteps > 0 { add(Texts.hot, Texts.hotText) }
    return found
}

/// Name and state of the board for its line on the main screen.
public func boardLine(_ board: BoardState) -> (name: String, state: String) {
    let state = switch board {
    case .none: Texts.noBoardText
    case .chosen: Texts.boardChosen
    case .bluetoothOff: Texts.boardBluetoothOff
    case .notAllowed: Texts.boardNotAllowed
    case .connecting: Texts.boardStarting
    case .ready: Texts.boardReady
    case .silent: Texts.boardSilent
    case .unsuitable: Texts.boardUnsuitable
    }
    return (board.name ?? Texts.noBoard, state)
}

/// Why the motors do not work, for the robot's page. Nil while the phone is still connecting.
public func boardProblem(_ board: BoardState) -> String? {
    switch board {
    case .none, .chosen, .connecting, .ready: nil
    case .bluetoothOff: Texts.bluetoothOff
    case .notAllowed: Texts.bluetoothDenied + "."
    case .silent: Texts.boardMissing
    case .unsuitable: Texts.bluetoothForeign
    }
}

/// Why a connection code did not work. Nil if it did.
public func whyNotConnected(_ result: ClaimResult, online: Bool) -> String? {
    switch result {
    case .success: nil
    case let .rejected(message): message ?? Texts.codeRejected
    case .unreachable: online ? Texts.serverSilent : Texts.noInternet
    }
}
