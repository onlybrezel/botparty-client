import Foundation
@testable import RobotKit
import XCTest

func until(
    _ what: String = "", within seconds: Double = 5, file: StaticString = #filePath, line: UInt = #line,
    _ condition: @RobotActor () async -> Bool
) async {
    let end = monotonicSeconds() + seconds
    while await !condition() {
        if monotonicSeconds() > end { return XCTFail("timeout \(what)", file: file, line: line) }
        try? await Task.sleep(nanoseconds: 2_000_000)
    }
}

func pause(_ seconds: Double) async { try? await Task.sleep(nanoseconds: UInt64(seconds * 1e9)) }

/// A board that takes lines at once, unless a test makes it wait or fail.
final class FakeBoard: Board, @unchecked Sendable {
    private let lock = NSLock()
    private var written: [String] = []
    private var current = BoardState.ready("Test board")
    private var broken = false
    private var gate: AsyncStream<Void>?
    private var taken = 0

    var lines: [String] { lock.withLock { written } }

    /// How many commands have arrived here, also those that still wait.
    var started: Int { lock.withLock { taken } }

    /// Without the repetitions: a board may be stopped more than once.
    var steps: [String] {
        lines.reduce(into: []) { if $0.last != $1 { $0.append($1) } }
    }

    var state: BoardState {
        get { lock.withLock { current } }
        set { lock.withLock { current = newValue } }
    }

    var stopFails: Bool {
        get { lock.withLock { broken } }
        set { lock.withLock { broken = newValue } }
    }

    /// Commands wait until the returned function is called.
    func block() -> () -> Void {
        let (stream, feed) = AsyncStream.makeStream(of: Void.self)
        lock.withLock { gate = stream }
        return { self.lock.withLock { self.gate = nil }; feed.finish() }
    }

    func send(_ line: String, permit: Permit) async throws {
        let gate = lock.withLock { taken += 1; return self.gate }
        if let gate { for await _ in gate {} }
        guard permit.isActive else { throw BoardError.stopped }
        guard state.isReady else { throw BoardError.notConnected }
        lock.withLock { written.append(line) }
    }

    func stop() async throws {
        if stopFails { throw BoardError.notConnected }
        stopNow()
    }

    func stopNow() { lock.withLock { if !broken { written.append("stop") } } }

    func restart() async { lock.withLock { written.append("restart") } }
}

@RobotActor final class FakeMedia: Media {
    var state = MediaState()
    var frames = 7
    var policies: [StreamPolicy] = []
    var events: [String] = []

    nonisolated init() {}

    func report() -> CameraReport {
        CameraReport(label: "Phone, rear camera", state: .live, width: 720, height: 1280, targetFps: 25)
    }

    func setPolicy(_ policy: StreamPolicy) { policies.append(policy) }
    func restart() { events.append("restart") }

    func run(url: String, token: String) async {
        XCTAssertEqual([url, token], ["ws://127.0.0.1:7880", "livekit-token"])
        events.append("run")
        state.connected = true
        while !Task.isCancelled { await pause(0.005) }
        state.connected = false
        events.append("end")
    }
}

/// A small BotParty server with the payloads of the real one, like tests/fake_backend.py.
final class FakeServer: Network, @unchecked Sendable {
    final class Line: Socket, @unchecked Sendable {
        private let server: FakeServer
        private let (texts, feed) = AsyncThrowingStream.makeStream(of: String.self)
        private let lock = NSLock()
        private var iterator: AsyncThrowingStream<String, Error>.Iterator

        init(_ server: FakeServer) {
            self.server = server
            iterator = texts.makeAsyncIterator()
        }

        func send(_ text: String) async throws { server.take(text, from: self) }

        func receive() async throws -> String {
            var copy = lock.withLock { iterator }
            guard let text = try await copy.next() else { throw SocketClosed("") }
            return text
        }

        func close() { feed.finish(throwing: SocketClosed("closed here")) }
        func hangUp(_ reason: String) { feed.finish(throwing: SocketClosed(reason)) }
        func push(_ text: String) { feed.yield(text) }
    }

    private let lock = NSLock()
    private var status = 201
    private var login = ""
    private var claimBodies: [JSON] = []
    private var events: [(event: String, data: JSON)] = []
    private var posts: [(path: String, body: JSON)] = []
    private var line: Line?
    private var open = 0
    private var silent = false
    private var nextActions: JSON = ["actions": .array([])]
    var stream: JSON = ["targetBitrateKbps": .null, "activeCameraId": .null, "cameras": .array([])]
    var rejection: JSON = ["message": "Invalid claim token"]

    var claimStatus: Int {
        get { lock.withLock { status } }
        set { lock.withLock { status = newValue } }
    }

    var validLogin: String {
        get { lock.withLock { login } }
        set { lock.withLock { login = newValue } }
    }

    /// Takes no new control connections.
    var refusesSockets: Bool {
        get { lock.withLock { silent } }
        set { lock.withLock { silent = newValue } }
    }

    var claims: [JSON] { lock.withLock { claimBodies } }
    var connections: Int { lock.withLock { open } }
    var http: [(path: String, body: JSON)] { lock.withLock { posts } }
    var socket: Line? { lock.withLock { line } }
    func queueActions(_ data: JSON) { lock.withLock { nextActions = data } }
    func received(_ event: String) -> [JSON] { lock.withLock { events.filter { $0.event == event }.map(\.data) } }
    var telemetry: JSON? { received("robot:telemetry").last }

    func post(_ url: String, body: JSON, token: String?, timeout _: Double) async throws -> (status: Int, text: String) {
        let path = url.replacingOccurrences(of: "http://server/api/v1/", with: "")
        return lock.withLock {
            if path == "robots/claim" {
                claimBodies.append(body)
                guard status == 201 else { return (status, rejection.serialized) }
                login = "robot-login-\(claimBodies.count)"
                let answer: JSON = [
                    "robotId": "0b8f7a56-6f0c-4c0e-9d53-6f6c40b1a111", "token": "livekit-token",
                    "robotAuthToken": .string(login), "livekitUrl": "ws://127.0.0.1:7880/rtc", "ingress": .null,
                    "stream": stream,
                ]
                return (201, answer.serialized)
            }
            guard token == login else { return (401, #"{"message":"Invalid robot authorization"}"#) }
            posts.append((path, body))
            return (201, path == "robots/actions/poll" ? nextActions.serialized : #"{"ok":true}"#)
        }
    }

    func open(_ url: String) throws -> Socket {
        XCTAssertEqual(url, "ws://server/ws")
        if refusesSockets { throw SocketClosed("refused") }
        return Line(self)
    }

    private func take(_ text: String, from sender: Line) {
        let message = Message(reading: text)
        if message.event == "robot:claim" {
            XCTAssertEqual(message.data["protocolVersion"]?.double, 1)
            guard message.data["robotAuthToken"]?.text == validLogin else {
                sender.push(#"{"event":"error","data":{"message":"Invalid robot authorization"}}"#)
                return sender.hangUp("Invalid robot authorization")
            }
            lock.withLock {
                line = sender
                open += 1
            }
            return sender.push(#"{"event":"robot:claim","data":{"success":true,"protocolVersion":1}}"#)
        }
        lock.withLock { events.append((message.event, message.data)) }
    }

    // What a test does as the server.

    func send(_ event: String, _ data: JSON = [:]) { socket?.push(Message(event: event, data: data).serialized) }

    func sendActions(_ types: String..., stream: JSON = .null, duration: Int? = nil) {
        send("robot:actions", FakeServer.actions(types, stream: stream, duration: duration))
    }

    static func actions(_ types: [String], stream: JSON = .null, duration: Int? = nil) -> JSON {
        ["robotId": "x", "stream": stream, "actions": .array(types.map { type in
            ["id": .string(UUID().uuidString), "type": .string(type), "createdAt": "2027-01-05T10:00:00.000Z",
             "durationSec": duration.map { .number($0) } ?? .null]
        })]
    }

    func press(_ command: String, _ value: JSON = .null) -> String {
        let id = UUID().uuidString
        send("control:command", [
            "commandId": .string(id), "command": .string(command), "value": value, "timestamp": .number(1_000),
            "metadata": ["source": "browser"],
        ])
        return id
    }

    /// The status, with the reason if there is one.
    func answer(_ id: String) async -> String {
        func answers() -> [JSON] { received("control:ack").filter { $0["commandId"]?.text == id } }
        await until("answer") { !answers().isEmpty }
        XCTAssertEqual(answers().count, 1, "answered twice")
        let answer = answers().first
        return [answer?["status"]?.text, answer?["message"]?.text].compactMap { $0 }.joined(separator: " ")
    }

    func command(_ command: String, _ value: JSON = .null) async -> String { await answer(press(command, value)) }
}
