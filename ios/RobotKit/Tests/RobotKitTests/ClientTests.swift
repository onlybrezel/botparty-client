import Foundation
@testable import RobotKit
import XCTest

/// The complete robot against a server with the real payloads, the scenarios of test_e2e_fake_backend.py.
@RobotActor final class ClientTests: XCTestCase {
    private final class Box<T: Sendable>: @unchecked Sendable {
        private let lock = NSLock()
        private var items: [T] = []
        var all: [T] { lock.withLock { items } }
        func add(_ item: T) { lock.withLock { items.append(item) } }
    }

    private let server = FakeServer()
    private let board = FakeBoard()
    private let media = FakeMedia()
    private let states = Box<ClientState>()
    private let kept = Box<Bool>()
    private var client: RobotClient!

    private func start(_ adjust: (inout ClientTiming) -> Void = { _ in }) {
        var timing = ClientTiming()
        timing.log = 0.02
        timing.mediaRetry = 0.05
        timing.gateway.firstRetry = 0.02
        timing.gateway.jitter = { 0 }
        adjust(&timing)
        let states = states, kept = kept
        let parts = RobotParts(
            board: board, media: media, device: { ["clientVersion": "iOS 1.0"] },
            boardProblem: { [board] in board.state.isReady ? nil : "The board is not connected." },
            onState: { states.add($0) }, keepEmergency: { kept.add($0) }
        )
        client = RobotClient(
            connection: Connection(server: "http://server", code: "0123abcd"), deviceKey: "device", parts: parts,
            network: server, allowInsecure: true, timing: timing
        )
        client.start()
    }

    private func online(_ count: Int = 1) async { await until("online") { self.server.connections == count } }

    /// The next connection comes after `seconds`, and a network that returns does not cut the pause short.
    private func expectPause(_ seconds: Double, line: UInt = #line, after event: () -> Void) async {
        let start = monotonicSeconds()
        event()
        await until("online again", line: line) {
            self.client.networkReturned()
            return self.server.connections == 2
        }
        XCTAssertGreaterThanOrEqual(monotonicSeconds() - start, seconds, line: line)
    }

    private func check(_ result: String, _ expected: String, line: UInt = #line) {
        XCTAssertEqual(result, expected, line: line)
    }

    func testDriveStopDriveEmergencyStopAndRelease() async {
        start()
        await online()
        await until { self.server.telemetry?["controlConnected"]?.flag == true }
        XCTAssertEqual(server.claims, [["claimToken": "0123abcd", "deviceKey": "device"]])
        XCTAssertEqual(server.telemetry?["emergencyStopped"], false)
        XCTAssertEqual(server.telemetry?["clientVersion"], "iOS 1.0")
        XCTAssertEqual(server.telemetry?["cameras"]?.items.first?["id"], "front")
        XCTAssertNil(server.telemetry?["motorProblem"])
        XCTAssertEqual(board.steps, ["stop"]) // stopped once at the start

        await check(server.command("forward"), "ACK")
        await check(server.command("stop", ["reason": "Turn ended"]), "ACK")
        await check(server.command("forward", .number(120)), "ACK")
        XCTAssertEqual(board.steps, ["stop", "forward", "stop", "forward 120"])

        server.send("control:emergency-stop", ["robotId": "x"])
        await check(server.command("forward"), "NACK emergency_stopped")
        await until { self.server.telemetry?["emergencyStopped"] == true }
        XCTAssertEqual(states.all.last?.emergency, true)
        XCTAssertEqual(kept.all, [false])

        server.sendActions("reset_safety")
        await until { self.server.telemetry?["emergencyStopped"] == false }
        await check(server.command("forward"), "ACK")
        XCTAssertEqual(states.all.last, { var state = ClientState(); state.link = .online; return state }())
        await client.shutdown()
    }

    func testTheRedButtonIsRememberedUntilTheOwnerReleasesIt() async {
        start()
        await online()
        client.emergencyStop()
        await until { self.server.telemetry?["emergencyStopped"] == true }
        await check(server.command("forward"), "NACK emergency_stopped")
        XCTAssertEqual(kept.all, [true])
        server.sendActions("reset_safety")
        await until { self.kept.all == [true, false] }
        await client.shutdown()
    }

    func testAReleaseThatStillWaitsDoesNotReleaseALaterEmergencyStop() async {
        start()
        await online()
        client.emergencyStop()
        releaseAndPressAgain()
        await until { self.server.telemetry?["emergencyStopped"] == true }
        await pause(0.1)
        await check(server.command("forward"), "NACK emergency_stopped")
        server.sendActions("reset_safety")
        await until { !self.client.control.safety.emergency }
        await client.shutdown()
    }

    /// Both before the robot gets round to the release.
    @RobotActor private func releaseAndPressAgain() {
        client.onActions(FakeServer.actions(["reset_safety", "reset_safety"]))
        client.onEmergencyStop()
    }

    func testAnEmergencyStopSurvivesAReconnectAndANormalStopDoesNot() async {
        start()
        await online()
        await check(server.command("forward"), "ACK")
        server.socket?.hangUp("")
        await online(2)
        XCTAssertEqual(board.lines.last, "stop")
        await check(server.command("forward"), "ACK")
        server.send("control:emergency-stop")
        await until { self.client.control.safety.emergency }
        server.socket?.hangUp("")
        await online(3)
        await check(server.command("forward"), "NACK emergency_stopped")
        XCTAssertEqual(server.claims.count, 1)
        await client.shutdown()
    }

    func testSignsInAgainWhenTheLoginHasExpired() async {
        start()
        await online()
        server.validLogin = "another-login"
        server.socket?.hangUp("")
        await online(2)
        XCTAssertEqual(server.claims.count, 2)
        await check(server.command("forward"), "ACK")
        await client.shutdown()
    }

    func testARejectedCodeIsTriedAgainLaterAndTakesTheVideoOffline() async {
        start { $0.rejectedRetry = 0.05 }
        await online()
        await until { self.media.events == ["run"] }
        server.claimStatus = 403
        server.rejection = ["message": "A moderator took this robot offline."]
        server.validLogin = "withdrawn"
        server.socket?.hangUp("")
        await until { self.media.events == ["run", "end"] }
        XCTAssertEqual(states.all.last?.link, .codeRejected)
        XCTAssertEqual(states.all.last?.message, "A moderator took this robot offline.")
        server.claimStatus = 201
        await online(2)
        await until { self.media.events == ["run", "end", "run"] }
        XCTAssertEqual(states.all.last?.link, .online)
        XCTAssertNil(states.all.last?.message)
        await client.shutdown()
    }

    func testAnUnreachableServerIsTriedAgain() async {
        server.claimStatus = 502
        start { $0.minRetry = 0.02 }
        await until { self.server.claims.count >= 3 }
        XCTAssertEqual(states.all.last?.link, .unreachable)
        server.claimStatus = 201
        await online()
        await client.shutdown()
    }

    func testAServerRestartUsesTheAnnouncedPause() async {
        start()
        await online()
        server.send("server:shutdown", ["retryAfterMs": .number(1_000), "message": "Update"])
        client.networkReturned() // nothing to do, it is connected
        await pause(0.02)
        await expectPause(1) { self.server.socket?.hangUp("") }
        XCTAssertTrue(states.all.contains { $0.link == .connecting })
        await client.shutdown()
    }

    func testAReplacedRobotWaitsInsteadOfFighting() async {
        start { $0.gateway.maxRetry = 0.4 }
        client.networkReturned() // while it is still connecting
        await online()
        await expectPause(0.4) { self.server.socket?.hangUp("Replaced by a newer connection") }
        XCTAssertTrue(states.all.contains { $0.link == .takenOver })
        await client.shutdown()
    }

    func testBrokenMessagesDoNotEndTheConnection() async {
        start()
        await online()
        for text in ["", "[]", "{", #"{"event":"control:command","data":{"command":5}}"#,
                     #"{"event":"control:command","data":{"command":"forward","value":NaN}}"#,
                     #"{"event":"robot:actions","data":{"actions":[5,{"id":""}]}}"#, #"{"event":"news"}"#] {
            server.socket?.push(text)
        }
        await check(server.command("forward"), "ACK")
        XCTAssertEqual(server.connections, 1)
        await client.shutdown()
    }

    func testDashboardActionsAndVideoSettings() async {
        start()
        await online()
        let actions = FakeServer.actions(["restart_video", "restart_control", "restart_chat"], stream: [
            "targetBitrateKbps": .number(900), "pictures": ["front": "SMOOTH"], "efficiencyMode": false,
        ])
        server.send("robot:actions", actions)
        server.send("robot:actions", actions) // the same again
        await until { self.media.policies.count == 3 }
        XCTAssertEqual(media.policies.last, StreamPolicy(
            bitrateLimit: 900, pictures: ["front": "SMOOTH"], efficiencyMode: false
        ))
        XCTAssertEqual(media.events.filter { $0 == "restart" }.count, 1)
        XCTAssertEqual(board.lines.filter { $0 == "restart" }.count, 1)
        server.sendActions("set_log_stream", duration: 60)
        await until { self.server.http.contains { $0.path == "robots/logs" } }
        let lines = server.http.last { $0.path == "robots/logs" }?.body["lines"]?.items.compactMap(\.text) ?? []
        XCTAssertFalse(lines.isEmpty)
        XCTAssertFalse(lines.contains { $0.contains("0123abcd") || $0.contains("robot-login") })
        RobotLog.shared.enable(seconds: -1)
        await client.shutdown()
    }

    func testReportsOverHTTPWhileTheControlConnectionIsDown() async {
        server.refusesSockets = true
        server.queueActions(FakeServer.actions(["restart_video"]))
        board.state = .none
        start { $0.report = 0.05 }
        await until { self.media.events.contains("restart") }
        await until { self.server.http.contains { $0.path == "robots/telemetry" } }
        XCTAssertTrue(server.http.contains { $0.path == "robots/heartbeat" })
        let telemetry = server.http.last { $0.path == "robots/telemetry" }?.body
        XCTAssertEqual(telemetry?["controlConnected"], false)
        XCTAssertEqual(telemetry?["motorProblem"], "The board is not connected.")
        await client.shutdown()
    }

    func testSwitchingOffStopsTheMotorsAndDoesNotLookLikeAnEmergencyStop() async {
        start()
        await online()
        await check(server.command("forward"), "ACK")
        await client.shutdown()
        XCTAssertEqual(board.lines.last, "stop")
        await pause(0.05)
        XCTAssertFalse(server.received("robot:telemetry").contains { $0["emergencyStopped"] == true })
        XCTAssertFalse(states.all.contains { $0.emergency })
        XCTAssertEqual(media.events.last, "end")
        XCTAssertEqual(kept.all, [])
    }

    func testSwitchingOffWhileTheServerDoesNotAnswer() async {
        server.claimStatus = 500
        start()
        await until { !self.server.claims.isEmpty }
        let started = monotonicSeconds()
        await client.shutdown()
        XCTAssertLessThan(monotonicSeconds() - started, 1)
    }
}
