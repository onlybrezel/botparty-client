import Foundation

public enum Link: Equatable, Sendable {
    case connecting, online, unreachable, codeRejected, takenOver
}

public struct ClientState: Equatable, Sendable {
    public var link = Link.connecting
    /// What the server said, for example that a moderator took the robot offline.
    public var message: String?
    public var emergency = false

    public init() {}
}

struct ClientTiming: Sendable {
    var report = 10.0
    var telemetry = 30.0
    var log = 2.0
    var maintain = 1.0
    var minRetry = 5.0
    var maxRetry = 30.0
    var rejectedRetry = 60.0
    var renewalPause = 60.0
    var mediaRetry = 2.0
    var gateway = GatewayTiming()
    var control = ControlTiming()
}

/// What a running robot needs from the app.
public struct RobotParts: Sendable {
    let board: Board
    let media: Media
    /// What only the phone knows about itself. Values it cannot measure are missing.
    let device: @Sendable () -> JSON
    /// Why the motors do not work, for the owner.
    let boardProblem: @Sendable () -> String?
    let onState: @Sendable (ClientState) -> Void
    /// Remembers an emergency stop on the phone until the owner has released it.
    let keepEmergency: @Sendable (Bool) -> Void

    public init(
        board: Board, media: Media, device: @escaping @Sendable () -> JSON,
        boardProblem: @escaping @Sendable () -> String?, onState: @escaping @Sendable (ClientState) -> Void,
        keepEmergency: @escaping @Sendable (Bool) -> Void
    ) {
        self.board = board
        self.media = media
        self.device = device
        self.boardProblem = boardProblem
        self.onState = onState
        self.keepEmergency = keepEmergency
    }
}

/// Signs in, keeps the connections and starts everything else, as client.py and server_api.py do.
@RobotActor public final class RobotClient {
    public nonisolated let control: RobotControl

    private let connection: Connection
    private let deviceKey: String
    private let parts: RobotParts
    private let network: Network
    private let allowInsecure: Bool
    private let timing: ClientTiming
    private let gateway: Gateway
    private let login: Login

    private var state = ClientState() { didSet { if state != oldValue { parts.onState(state) } } }
    private var tasks: [Task<Void, Never>] = []
    private var gatewayRuns = false
    private var mediaTask: Task<Void, Never>?
    private let claimPause = Pause()
    private var claimed: Claim?
    private var claimRetry = 0.0
    private var nextRenewal = -Double.infinity
    private var telemetryAt = -Double.infinity
    private var stopping = false
    private var seenActions: [String] = []
    private var actions: Task<Void, Never>?

    /// Holds the robot token for the gateway.
    @RobotActor private final class Login {
        var token = ""
        weak var client: RobotClient?
        nonisolated init() {}
    }

    public nonisolated convenience init(
        connection: Connection, deviceKey: String, parts: RobotParts, network: Network, allowInsecure: Bool = false
    ) {
        self.init(connection: connection, deviceKey: deviceKey, parts: parts, network: network,
                  allowInsecure: allowInsecure, timing: ClientTiming())
    }

    nonisolated init(
        connection: Connection, deviceKey: String, parts: RobotParts, network: Network, allowInsecure: Bool,
        timing: ClientTiming
    ) {
        self.connection = connection
        self.deviceKey = deviceKey
        self.parts = parts
        self.network = network
        self.allowInsecure = allowInsecure
        self.timing = timing
        let login = Login()
        self.login = login
        let gateway = Gateway(
            url: webSocketURL(connection.server), network: network, timing: timing.gateway, token: { login.token }
        )
        self.gateway = gateway
        control = RobotControl(
            board: parts.board, timing: timing.control,
            answer: { gateway.send($0, $1) },
            onEmergencyChange: { login.client?.emergencyChanged() }
        )
    }

    // MARK: Start and stop

    public func start() {
        login.client = self
        gateway.use(self)
        parts.onState(state)
        tasks.append(Task { _ = await control.stop() })
        tasks.append(Task { await control.commandLoop() })
        every(timing.maintain) { await $0.control.maintain() }
        every(timing.report) { await $0.report() }
        every(timing.log) { await $0.sendLogs() }
        tasks.append(Task { await publish() })
    }

    /// Stops the motors first and waits until the board has taken it.
    public func shutdown() async {
        stopping = true // so that this does not look like an emergency stop to the server
        await control.close()
        mediaTask?.cancel()
        tasks.forEach { $0.cancel() }
        await mediaTask?.value
        for task in tasks { await task.value }
        actions?.cancel()
    }

    /// The red button on the phone. From any thread, works without a connection.
    public nonisolated func emergencyStop() {
        control.emergencyStop()
        parts.keepEmergency(true)
    }

    /// The network is back: try again at once.
    public func networkReturned() {
        gateway.retryNow()
        if state.link != .codeRejected { claimPause.end() }
    }

    private func every(_ seconds: Double, _ work: @escaping @RobotActor (RobotClient) async -> Void) {
        tasks.append(Task {
            while !Task.isCancelled {
                await work(self)
                try? await Task.sleep(nanoseconds: UInt64(seconds * 1e9))
            }
        })
    }

    private func publish() async {
        var retry = timing.mediaRetry
        while !Task.isCancelled {
            guard await signIn(), let claimed else {
                await claimPause.wait(claimRetry)
                continue
            }
            if !gatewayRuns {
                gatewayRuns = true
                tasks.append(Task { await gateway.run() })
            }
            let started = monotonicSeconds()
            let task = Task { await parts.media.run(url: claimed.videoURL, token: claimed.videoToken) }
            mediaTask = task
            await withTaskCancellationHandler { await task.value } onCancel: { task.cancel() }
            let stable = monotonicSeconds() - started > timing.maxRetry
            retry = stable ? timing.mediaRetry : min(retry * 2, timing.maxRetry)
            if Task.isCancelled { return }
            await claimPause.wait(retry)
        }
    }

    // MARK: Signing in

    /// Also used when the robot login has expired.
    private func signIn() async -> Bool {
        let result = await claim(connection, deviceKey: deviceKey, network: network, allowInsecure: allowInsecure)
        if stopping { return false }
        switch result {
        case let .success(claim):
            claimRetry = 0
            claimed = claim
            login.token = claim.robotToken
            if let stream = claim.stream { parts.media.setPolicy(stream) }
            return true
        case let .rejected(message):
            mediaTask?.cancel() // nothing of this robot may stay online with a withdrawn code
            claimRetry = timing.rejectedRetry
            show(.codeRejected, message, "BotParty rejected the connection code")
        case let .unreachable(reason):
            claimRetry = min(max(claimRetry * 2, timing.minRetry), timing.maxRetry)
            show(.unreachable, nil, reason)
        }
        return false
    }

    /// Says the same problem only once.
    private func show(_ link: Link, _ message: String?, _ log: String) {
        if state.link != link || state.message != message { RobotLog.warn(message ?? log) }
        state.link = link
        state.message = message
    }

    /// Replace a login that the server no longer takes. At most once a minute.
    private func renewLogin(_ expired: String) async -> Bool {
        if login.token != expired { return true }
        let now = monotonicSeconds()
        guard !stopping, now >= nextRenewal else { return false }
        nextRenewal = now + timing.renewalPause
        return await signIn()
    }

    // MARK: Actions from the dashboard

    private func run(_ action: RemoteAction, emergencies: Int) async {
        RobotLog.info("Dashboard action: \(action.type)")
        switch action.type {
        case "restart_video": parts.media.restart()
        case "restart_control": await control.restartBoard()
        case "reset_safety":
            do {
                try await control.releaseEmergencyStop(seen: emergencies)
                parts.keepEmergency(false)
            } catch {
                RobotLog.warn("The emergency stop stays: \(error)")
            }
        case "set_log_stream": RobotLog.shared.enable(seconds: action.durationSec ?? 120)
        default: RobotLog.info("This version does not know the action \(action.type)")
        }
    }

    // MARK: Reports

    private func report() async {
        if gateway.connected {
            gateway.send(Event.robotHeartbeat, [:])
            gateway.send(Event.robotActionsPull, [:])
        } else {
            _ = await post("robots/heartbeat", [:])
            if let answer = await post("robots/actions/poll", [:]) { onActions(answer) }
        }
        if monotonicSeconds() - telemetryAt >= timing.telemetry { await sendTelemetry() }
    }

    fileprivate func emergencyChanged() {
        if stopping { return }
        state.emergency = control.safety.emergency
        Task { await sendTelemetry() }
    }

    private func sendTelemetry() async {
        if stopping { return } // the motors are locked now, but nobody pressed the emergency stop
        telemetryAt = monotonicSeconds()
        let telemetry = telemetry()
        if gateway.send(Event.robotTelemetry, telemetry) { return }
        if await post("robots/telemetry", telemetry) == nil { telemetryAt = -.infinity }
    }

    private func telemetry() -> JSON {
        var members = parts.device().members + [
            .init("controlConnected", .bool(gateway.connected)),
            .init("livekitConnected", .bool(parts.media.state.connected)),
            .init("commandsReceived", .number(control.commandsReceived)),
            .init("cameraFrames", .number(parts.media.frames)),
            .init("cameras", .array([parts.media.report().json])),
            .init("emergencyStopped", .bool(control.safety.emergency)),
        ]
        let problem = control.stopFailed ? Texts.stopUnconfirmed : parts.boardProblem()
        if let problem { members.append(.init("motorProblem", .string(problem))) }
        return .object(members)
    }

    private func sendLogs() async {
        let lines = RobotLog.shared.nextBatch()
        if !lines.isEmpty, await post("robots/logs", ["lines": .array(lines.map(JSON.string))]) != nil {
            RobotLog.shared.delivered()
        }
    }

    /// The answer, or nil if it was refused or did not arrive.
    private func post(_ path: String, _ body: JSON) async -> JSON? {
        for _ in 0 ..< 2 {
            let token = login.token
            guard !token.isEmpty, let answer = try? await network.post(
                connection.server + "/api/v1/" + path, body: body, token: token, timeout: 5
            ) else { return nil }
            if answer.status == 401, await renewLogin(token) { continue }
            return [200, 201, 204].contains(answer.status) ? JSON(parsing: answer.text) ?? [:] : nil
        }
        return nil
    }
}

extension RobotClient: GatewayHandler {
    func onCommand(_ command: ControlCommand) { control.onCommand(command) }

    /// The server keeps the stop from now on and sends it again after every connection.
    func onEmergencyStop() {
        control.emergencyStop()
        parts.keepEmergency(false)
    }

    /// Runs in the background so that a stop is never kept waiting.
    func onActions(_ data: JSON) {
        var new: [RemoteAction] = []
        for action in RemoteAction.read(data) where !seenActions.contains(action.id) {
            seenActions.append(action.id) // the same action can arrive by WebSocket and by HTTP
            new.append(action)
        }
        if seenActions.count > 256 { seenActions.removeFirst(seenActions.count - 256) }
        let policy = data["stream"].map(StreamPolicy.init)
        if policy == nil, new.isEmpty { return }
        let earlier = actions
        let emergencies = control.safety.emergencies // a release that waits must not release a later stop
        actions = Task {
            await earlier?.value
            for action in new where !stopping { await run(action, emergencies: emergencies) }
            if let policy { parts.media.setPolicy(policy) }
        }
    }

    func onConnected() {
        state.link = .online
        state.message = nil
        Task {
            await report()
            await sendTelemetry()
        }
    }

    func onDisconnected() async {
        if state.link == .online { state.link = .connecting }
        _ = await control.stop()
    }

    func onReplaced() { state.link = .takenOver }

    func refreshLogin() async -> Double? { await signIn() ? nil : claimRetry }
}
