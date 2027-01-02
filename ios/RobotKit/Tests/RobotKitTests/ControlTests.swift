import Foundation
@testable import RobotKit
import XCTest

final class SafetyTests: XCTestCase {
    func testAStopEndsRunningCommandsAndRearmAllowsNewOnes() throws {
        let safety = Safety()
        let permit = try safety.issuePermit()
        safety.stop()
        XCTAssertFalse(permit.isActive)
        XCTAssertThrowsError(try safety.issuePermit())
        safety.rearm()
        XCTAssertTrue(try safety.issuePermit().isActive)
        XCTAssertFalse(permit.isActive)
    }

    func testOnlyAReleaseEndsAnEmergencyStop() {
        let safety = Safety()
        safety.stop(emergency: true)
        safety.stop()
        safety.rearm()
        XCTAssertTrue(safety.emergency)
        XCTAssertThrowsError(try safety.issuePermit())
        XCTAssertFalse(safety.release(seen: 0))
        XCTAssertTrue(safety.release(seen: 1))
        XCTAssertNoThrow(try safety.issuePermit())
    }

    func testACallHoldsTheRobot() {
        let safety = Safety()
        safety.hold(true)
        safety.rearm()
        XCTAssertThrowsError(try safety.issuePermit())
        safety.hold(false)
        XCTAssertNoThrow(try safety.issuePermit())
    }
}

/// The scenarios of tests/test_control.py.
@RobotActor final class ControlTests: XCTestCase {
    private var board: FakeBoard!
    private var control: RobotControl!
    private var answers: [String: String] = [:]
    private var emergencies: [Bool] = []
    private var count = 0

    private func start(maxRun: Double = 5, maxWait: Double = 1, stopTimeout: Double = 1) {
        board = FakeBoard()
        control = RobotControl(
            board: board, timing: ControlTiming(maxRun: maxRun, maxWait: maxWait, stopTimeout: stopTimeout),
            answer: { event, data in
                XCTAssertEqual(event, "control:ack")
                let id = data["commandId"]?.text ?? ""
                XCTAssertNil(self.answers[id], "answered twice")
                self.answers[id] = [data["status"]?.text, data["message"]?.text].compactMap { $0 }.joined(separator: " ")
            },
            onEmergencyChange: { self.emergencies.append(self.control.safety.emergency) }
        )
        let loop = Task { [control] in await control!.commandLoop() }
        addTeardownBlock { @Sendable in loop.cancel() }
    }

    private func press(_ command: String, _ value: JSON? = nil) -> String {
        count += 1
        let id = "\(command)-\(count)"
        control.onCommand(ControlCommand(command, id: id, value: value))
        return id
    }

    private func answer(_ id: String) async -> String {
        await until(id) { self.answers[id] != nil }
        return answers[id] ?? ""
    }

    private func command(_ command: String, _ value: JSON? = nil) async -> String { await answer(press(command, value)) }

    private func check(_ result: String, _ expected: String, line: UInt = #line) {
        XCTAssertEqual(result, expected, line: line)
    }

    func testDrivesAgainAfterANormalStop() async {
        start()
        await check(command("forward"), "ACK")
        await check(command("stop", ["reason": "Turn ended"]), "ACK")
        await check(command("speed", .number(75)), "ACK")
        await check(command("left"), "ACK")
        XCTAssertEqual(board.lines, ["forward", "stop", "speed 75", "left"])
    }

    func testStopsWhenNoFreshDriveCommandArrives() async {
        start(maxRun: 0.2)
        for _ in 0 ..< 4 {
            await check(command("forward"), "ACK")
            await pause(0.08)
        }
        XCTAssertFalse(board.lines.contains("stop"))
        await until { self.board.lines.last == "stop" }
        await check(command("horn"), "ACK")
        await pause(0.3)
        XCTAssertEqual(board.lines.last, "horn") // only movements end by themselves
    }

    func testAStopWinsOverWaitingAndRunningCommands() async {
        start()
        let go = board.block()
        let running = press("forward")
        await until { self.board.started == 1 }
        let waiting = press("left")
        let stop = press("stop")
        let after = press("right") // pressed after the stop, so this one counts
        await check(answer(stop), "ACK")
        go()
        await check(answer(waiting), "NACK stopped")
        await check(answer(running), "NACK stopped")
        await check(answer(after), "ACK")
        XCTAssertEqual(board.steps, ["stop", "right"])
    }

    func testOnlyTheNewestDriveCommandWaitsAndOldOnesAreDropped() async {
        start(maxWait: 0.05)
        let go = board.block()
        let horn = press("horn")
        await until { self.board.started == 1 }
        let first = press("forward")
        let second = press("left")
        await check(answer(first), "NACK replaced")
        await pause(0.1)
        go()
        await check(answer(horn), "ACK")
        await check(answer(second), "NACK too_late")
        XCTAssertEqual(board.lines, ["horn"])
    }

    func testAnEmergencyStopStaysUntilItIsReleased() async throws {
        start()
        await check(command("forward"), "ACK")
        control.emergencyStop()
        XCTAssertEqual(board.lines.last, "stop") // before anything else had a chance to run
        for name in ["forward", "horn"] { await check(command(name), "NACK emergency_stopped") }
        await check(command("stop"), "ACK")
        await check(command("forward"), "NACK emergency_stopped")
        await control.restartBoard()
        await check(command("forward"), "NACK emergency_stopped")
        try await control.releaseEmergencyStop(seen: control.safety.emergencies)
        await check(command("forward"), "ACK")
        XCTAssertEqual(emergencies, [true, false])
    }

    func testAReleaseDoesNotCancelANewEmergencyStop() async {
        start()
        control.emergencyStop()
        await pause(0.05)
        let release = Task { try await control.releaseEmergencyStop(seen: control.safety.emergencies) }
        await Task.yield()
        control.emergencyStop()
        _ = await release.result
        await pause(0.05)
        XCTAssertTrue(control.safety.emergency)
    }

    func testAFailedStopBlocksDrivingUntilARetryWorks() async {
        start()
        board.stopFails = true
        await check(command("stop"), "NACK stop_unconfirmed")
        XCTAssertTrue(control.stopFailed)
        await check(command("forward"), "NACK stopped")
        board.stopFails = false
        await control.maintain()
        XCTAssertFalse(control.stopFailed)
        await check(command("forward"), "ACK")
    }

    func testWithoutABoardCommandsAreRefused() async {
        start()
        board.state = .connecting("Test board")
        await check(command("forward"), "NACK unsupported_command")
        await check(command("stop"), "ACK")
        await check(command("chat", ["message": "hello"]), "ACK")
        await check(command("say", "hello"), "NACK tts_disabled")
    }

    func testABoardThatIsLostWhileACommandWaits() async {
        start()
        let go = board.block()
        let forward = press("forward")
        await until { self.board.started == 1 }
        board.state = .connecting("Test board")
        go()
        await check(answer(forward), "NACK hardware_error")
        board.state = .ready("Test board")
        await check(command("forward"), "ACK")
    }

    func testACallStopsTheRobotUntilItIsOver() async {
        start()
        await check(command("forward"), "ACK")
        control.hold(true)
        XCTAssertEqual(board.lines.last, "stop")
        await check(command("forward"), "NACK stopped")
        control.hold(false)
        await until { (try? self.control.safety.issuePermit()) != nil }
        await check(command("forward"), "ACK")
        XCTAssertEqual(emergencies, [])
    }

    func testNothingMovesAfterTheEnd() async {
        start()
        await check(command("forward"), "ACK")
        control.lock()
        XCTAssertEqual(board.lines.last, "stop")
        await check(command("forward"), "NACK stopped")
        await control.close()
        XCTAssertFalse(control.safety.emergency)
        XCTAssertEqual(board.lines.last, "stop")
        await check(command("forward"), "NACK stopped")
    }

    func testAStopIsWaitedForEvenIfTheCallerIsCancelled() async {
        start()
        let stopping = Task { await control.stop() }
        stopping.cancel()
        let stopped = await stopping.value
        XCTAssertTrue(stopped)
    }

    /// Commands from the network, stops and the red button from other threads, all at the same time.
    func testRaces() async {
        start(maxRun: 0.05)
        let control = control!, board = board!
        for _ in 0 ..< 60 {
            let red = Task.detached { control.emergencyStop() }
            let others = Task.detached { for _ in 0 ..< 5 { control.stopNow() } }
            for _ in 0 ..< 10 {
                _ = press("forward")
                await Task.yield()
            }
            await red.value
            await others.value
            // From here on the emergency stop is in force: no movement may follow.
            let lines = board.lines.count
            await check(command("left"), "NACK emergency_stopped")
            XCTAssertFalse(board.lines.dropFirst(lines).contains { $0 != "stop" })
            await until { board.lines.last == "stop" }
            await until { (try? await control.releaseEmergencyStop(seen: control.safety.emergencies)) != nil }
        }
        await until { self.answers.count == self.count }
    }
}
