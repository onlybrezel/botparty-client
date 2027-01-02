import Foundation

public enum BoardState: Equatable, Sendable {
    /// The owner has not picked one.
    case none
    /// The robot is off.
    case chosen(String)
    case bluetoothOff(String)
    case notAllowed(String)
    case connecting(String)
    case ready(String)
    /// Still trying, but for a while already.
    case silent(String)
    /// Connected, but without the service for commands.
    case unsuitable(String)

    public var isReady: Bool {
        if case .ready = self { true } else { false }
    }

    public var name: String? {
        switch self {
        case .none: nil
        case let .chosen(name), let .bluetoothOff(name), let .notAllowed(name), let .connecting(name),
             let .ready(name), let .silent(name), let .unsuitable(name): name
        }
    }
}

/// Something that turns lines of text into movement.
public protocol Board: AnyObject, Sendable {
    var state: BoardState { get }

    /// Returns once the board has taken the line. Throws `BoardError`.
    func send(_ line: String, permit: Permit) async throws

    /// Stops everything that moves and overtakes every waiting line. Without a board there is nothing to
    /// stop, and a new connection starts with a stop.
    func stop() async throws

    /// The same from any thread and without waiting for the result.
    func stopNow()

    /// Connect again.
    func restart() async
}

public enum BoardError: Error, Equatable {
    case notConnected
    /// A stop came first.
    case stopped
    case tooSlow
}

/// The Bluetooth connection below the lines.
public protocol LineTransport: AnyObject {
    /// How many bytes one write may carry.
    var maxLength: Int { get }
    /// False while the phone has no room for another write. `LineWriter.proceed` has to follow.
    var hasRoom: Bool { get }
    /// True if every write is answered by `LineWriter.confirmed`.
    var confirms: Bool { get }
    func write(_ piece: Data)
}

/// Decides what goes to the board next: cuts lines into pieces and lets a stop overtake everything.
///
/// Used on one queue only. Checks the permit right before a line leaves, so nothing that was
/// allowed before a stop can follow it.
public final class LineWriter {
    public typealias Result = Swift.Result<Void, BoardError>

    private final class Line {
        var rest: Data
        let permit: Permit?
        var started = false
        var done: [(Result) -> Void]

        init(_ text: String, permit: Permit?, done: [(Result) -> Void]) {
            rest = Data((text + "\n").utf8)
            self.permit = permit
            self.done = done
        }

        func finish(_ result: Result) {
            let waiting = done
            done = []
            waiting.forEach { $0(result) }
        }
    }

    private let transport: LineTransport
    private var commands: [Line] = []
    private var stop: Line?
    /// Written pieces without an answer yet. The value is the line that is complete with this piece.
    private var unconfirmed: [Line?] = []
    /// The board has the beginning of a line that will not be finished.
    private var brokenOff = false

    public init(_ transport: LineTransport) {
        self.transport = transport
    }

    public func send(_ text: String, permit: Permit, done: @escaping (Result) -> Void) {
        commands.append(Line(text, permit: permit, done: [done]))
        proceed()
    }

    public func stop(done: @escaping (Result) -> Void) {
        dropCommands(.stopped)
        if let waiting = stop {
            waiting.done.append(done) // nothing can get in between
        } else {
            stop = Line("stop", permit: nil, done: [done])
        }
        proceed()
    }

    /// Ends the line that an earlier connection may have left unfinished, then stops.
    public func begin(done: @escaping (Result) -> Void) {
        brokenOff = true
        stop(done: done)
    }

    /// Give up on lines that the connection does not take.
    public func dropCommands(_ reason: BoardError) {
        for line in commands {
            if line.started { brokenOff = true }
            line.finish(.failure(reason))
        }
        commands = []
    }

    /// There may be room again.
    public func proceed() {
        while transport.hasRoom, let line = nextLine() {
            var piece = Data()
            if !line.started, brokenOff {
                piece.append(0x0A)
                brokenOff = false
            }
            line.started = true
            let count = min(line.rest.count, max(1, transport.maxLength) - piece.count)
            piece.append(line.rest.prefix(count))
            line.rest = line.rest.dropFirst(count)
            let complete = line.rest.isEmpty
            if complete {
                if line === stop { stop = nil } else { commands.removeFirst() }
            }
            if transport.confirms {
                unconfirmed.append(complete ? line : nil)
                transport.write(piece)
            } else {
                transport.write(piece)
                if complete { line.finish(.success(())) }
            }
        }
    }

    /// The board has answered the oldest write.
    public func confirmed(_ success: Bool) {
        guard !unconfirmed.isEmpty else { return }
        unconfirmed.removeFirst()?.finish(success ? .success(()) : .failure(.notConnected))
        proceed()
    }

    /// The connection is gone.
    public func close() {
        dropCommands(.notConnected)
        let lines = unconfirmed.compactMap { $0 } + [stop].compactMap { $0 }
        unconfirmed = []
        stop = nil
        lines.forEach { $0.finish(.failure(.notConnected)) }
    }

    private func nextLine() -> Line? {
        if let stop { return stop }
        while let line = commands.first {
            if line.started || line.permit?.isActive == true { return line }
            commands.removeFirst()
            line.finish(.failure(.stopped))
        }
        return nil
    }
}
