import Foundation

@RobotActor protocol GatewayHandler: AnyObject {
    func onCommand(_ command: ControlCommand)
    func onEmergencyStop()
    func onActions(_ data: JSON)
    func onConnected()
    func onDisconnected() async
    /// Another device with the same connection code has taken over.
    func onReplaced()
    /// Sign in again. Nil if that worked, otherwise the seconds to wait.
    func refreshLogin() async -> Double?
}

struct GatewayTiming: Sendable {
    var claimTimeout = 10.0
    var maxRetry = 30.0
    var maxAnnouncedPause = 60.0
    var stableAfter = 10.0
    var firstRetry = 1.0
    var jitter: @Sendable () -> Double = { .random(in: 0 ..< 0.5) }
}

/// Keeps the control connection open and hands incoming messages to the robot, as gateway.py does.
@RobotActor final class Gateway {
    private struct LoginRejected: Error { let reason: String }
    private struct Replaced: Error {}

    private let url: String
    private let network: Network
    private let token: @RobotActor () -> String
    private let timing: GatewayTiming
    private weak var handler: GatewayHandler?
    private var outgoing: AsyncStream<String>.Continuation?
    private let pause = Pause()
    /// The next pause is there for a reason and must not be cut short.
    private var patient = false
    private var announcedPause: Double?
    private var justSignedIn = false
    private var wasStable = false

    nonisolated init(url: String, network: Network, timing: GatewayTiming, token: @escaping @RobotActor () -> String) {
        self.url = url
        self.network = network
        self.timing = timing
        self.token = token
    }

    func use(_ handler: GatewayHandler) { self.handler = handler }

    var connected: Bool { outgoing != nil }

    /// False if there is no connection.
    @discardableResult
    func send(_ event: String, _ data: JSON) -> Bool {
        guard let outgoing else { return false }
        outgoing.yield(Message(event: event, data: data).serialized)
        return true
    }

    /// The network is back: do not wait for the next try.
    func retryNow() {
        if !patient, !connected { pause.end() }
    }

    func run() async {
        var failures = 0
        while !Task.isCancelled {
            announcedPause = nil
            patient = false
            var wait: Double?
            do {
                try await connectAndListen()
            } catch let error as LoginRejected {
                RobotLog.info("The robot login is no longer valid (\(error.reason)), signing in again")
                wait = await handler?.refreshLogin()
                if wait == nil, !justSignedIn {
                    justSignedIn = true
                    wait = 0
                }
            } catch is Replaced {
                RobotLog.warn("Another device is using this connection code. Waiting before the next try.")
                handler?.onReplaced()
                wait = timing.maxRetry
            } catch let error as SocketClosed {
                RobotLog.warn("Control connection closed \(redact(error.reason))")
            } catch {
                RobotLog.warn("Control connection failed")
            }
            if Task.isCancelled { return }
            if wasStable {
                failures = 0
                wasStable = false
            }
            let backoff = min(timing.firstRetry * pow(2, Double(min(failures, 10))), timing.maxRetry)
            let seconds = wait ?? (announcedPause ?? backoff) + timing.jitter()
            failures += 1
            if seconds > 0 {
                RobotLog.info("Reconnecting in \(Int(seconds.rounded())) s")
                if patient { pause.forget() } // the network may have returned while it was connecting
                await pause.wait(seconds)
            }
        }
    }

    private func connectAndListen() async throws {
        let socket = try network.open(url)
        defer { socket.close() }
        try await withTaskCancellationHandler {
            try await listen(to: socket)
        } onCancel: {
            socket.close()
        }
    }

    private func listen(to socket: Socket) async throws {
        let limit = Task { [timing] in
            try await Task.sleep(nanoseconds: UInt64(timing.claimTimeout * 1e9))
            socket.close()
        }
        defer { limit.cancel() }
        try await claim(socket)
        limit.cancel()

        // One writer, so that the messages keep their order.
        let (texts, feed) = AsyncStream.makeStream(of: String.self)
        let writer = Task {
            for await text in texts {
                do { try await socket.send(text) } catch { return socket.close() }
            }
        }
        outgoing = feed
        justSignedIn = false
        let connectedAt = monotonicSeconds()
        RobotLog.info("The robot is online")
        handler?.onConnected()
        var end: Error = SocketClosed("")
        do {
            while true { handle(Message(reading: try await socket.receive())) }
        } catch {
            end = error
        }
        let replaced = (end as? SocketClosed)?.reason.hasPrefix("Replaced") == true
        if replaced { patient = true }
        wasStable = monotonicSeconds() - connectedAt > timing.stableAfter
        outgoing = nil
        feed.finish()
        writer.cancel()
        await handler?.onDisconnected()
        throw replaced ? Replaced() : end
    }

    private func claim(_ socket: Socket) async throws {
        let login: JSON = ["robotAuthToken": .string(token()), "protocolVersion": .number(protocolVersion)]
        try await socket.send(Message(event: Event.robotClaim, data: login).serialized)
        while true {
            let message = Message(reading: try await socket.receive())
            switch message.event {
            case Event.robotClaim where message.data["success"]?.flag == true: return
            case Event.robotClaim, Event.error: throw LoginRejected(reason: message.says(otherwise: "no reason given"))
            default: handle(message)
            }
        }
    }

    private func handle(_ message: Message) {
        switch message.event {
        case Event.controlEmergencyStop: handler?.onEmergencyStop()
        case Event.controlCommand:
            if let command = ControlCommand(message.data) {
                handler?.onCommand(command)
            } else {
                RobotLog.warn("Ignored an unreadable command")
            }
        case Event.robotActions: handler?.onActions(message.data)
        case Event.error: RobotLog.warn("Message from the server: \(message.says(otherwise: "unknown error"))")
        case Event.serverShutdown:
            let seconds = (message.data["retryAfterMs"]?.double ?? 12_000) / 1_000
            announcedPause = min(max(1, seconds), timing.maxAnnouncedPause)
            patient = true
            RobotLog.info(message.says(otherwise: "The server restarts."))
        default: break
        }
    }
}

/// Waiting that can be cut short.
@RobotActor public final class Pause {
    private var sleeper: Task<Void, Never>?
    private var ended = false

    public nonisolated init() {}

    /// Ends the wait, or the next one if nobody is waiting.
    public func end() {
        ended = true
        sleeper?.cancel()
    }

    /// The next wait takes its full time.
    func forget() { ended = false }

    public func wait(_ seconds: Double) async {
        defer { ended = false }
        if ended { return }
        let sleeper = Task { _ = try? await Task.sleep(nanoseconds: UInt64(max(0, seconds) * 1e9)) }
        self.sleeper = sleeper
        await withTaskCancellationHandler { await sleeper.value } onCancel: { sleeper.cancel() }
        self.sleeper = nil
    }
}
