import CoreBluetoothMock
@testable import RobotKit
@testable import RobotSimulation
import XCTest

/// The real connection code against boards that exist only in software, below CoreBluetooth.
final class BluetoothBoardTests: XCTestCase {
    private let safety = Safety()
    private var board: BluetoothBoard!

    override func tearDown() async throws {
        board?.close()
        board = nil
        try await Task.sleep(nanoseconds: 50_000_000)
        CBMCentralManagerMock.tearDownSimulation()
        CBMCentralManagerMock.simulateAuthorization(.allowedAlways)
    }

    private func simulate(_ boards: TestBoard..., power: CBMManagerState = .poweredOn) {
        CBMCentralManagerMock.simulateInitialState(power)
        CBMCentralManagerMock.simulatePeripherals(boards.map(\.spec))
    }

    private func open(_ device: TestBoard, patience: Double = 8) {
        var timing = BluetoothBoard.Timing()
        timing.patience = patience
        board = BluetoothBoard(timing: timing)
        board.pick(PickedBoard(id: device.spec.identifier, name: device.name))
        board.open()
    }

    private func wait(
        _ what: String, _ seconds: Double = 8, line: UInt = #line, _ condition: () -> Bool
    ) async {
        let end = Date().addingTimeInterval(seconds)
        while !condition() {
            if Date() > end { return XCTFail("timeout: \(what), state \(board.state)", line: line) }
            try? await Task.sleep(nanoseconds: 5_000_000)
        }
    }

    private func ready(_ device: TestBoard, line: UInt = #line) async {
        await wait("ready", line: line) { board.state == .ready(device.name) }
    }

    private func send(_ text: String) async throws { try await board.send(text, permit: safety.issuePermit()) }

    private func error(_ text: String, _ permit: Permit) async -> BoardError? {
        do {
            try await board.send(text, permit: permit)
            return nil
        } catch { return error as? BoardError }
    }

    func testConnectsStopsFirstAndPassesCommandsOn() async throws {
        let car = TestBoard("Robot car", .nordic, mtu: 185)
        simulate(car)
        open(car)
        await ready(car)
        XCTAssertEqual(car.lines, ["stop"])
        try await send("forward")
        try await send("arm 10 -20")
        try await board.stop()
        XCTAssertEqual(car.lines, ["stop", "forward", "arm 10 -20", "stop"])
        board.close()
        await wait("chosen") { board.state == .chosen("Robot car") }
        XCTAssertEqual(car.lines.last, "stop")
    }

    /// The same lines as in the tests of the protocol, over 20 bytes per write.
    func testLongLinesArriveInOnePieceOverAnHM10() async throws {
        let car = TestBoard("HM-10 car", .hm10, mtu: 23)
        simulate(car)
        open(car)
        await ready(car)
        let lines = ["forward", #"light {"color":"gr\u00fcn","level":[0.1]}"#, "say it two words and a break", "light grün"]
        for line in lines { try await send(line) }
        XCTAssertEqual(car.lines, ["stop"] + lines)
        XCTAssertLessThanOrEqual(car.writeSizes.max() ?? 99, 20)
    }

    func testABoardThatConfirmsEveryWrite() async throws {
        let car = TestBoard("Slow car", .hm10, answers: true, mtu: 23)
        simulate(car)
        open(car)
        await ready(car)
        try await send(#"light {"color":"green","level":1}"#)
        try await board.stop()
        XCTAssertEqual(car.lines, ["stop", #"light {"color":"green","level":1}"#, "stop"])
    }

    /// Commands fill the queue of the phone. The stop must not wait behind them.
    func testAStopOvertakesWaitingCommands() async throws {
        let car = TestBoard("Slow car", .hm10, answers: true, mtu: 23)
        simulate(car)
        open(car)
        await ready(car)
        let permit = try safety.issuePermit()
        let board = board!
        let waiting = (0 ..< 20).map { number in
            Task { () -> Bool in (try? await board.send("forward and a longer line \(number)", permit: permit)) != nil }
        }
        await wait("first command") { car.writeSizes.count > 1 }
        safety.stop()
        let pressed = Date()
        try await board.stop()
        XCTAssertLessThan(Date().timeIntervalSince(pressed), 0.5)
        let arrived = car.lines.count
        for task in waiting { _ = await task.value }
        try await Task.sleep(nanoseconds: 300_000_000)
        XCTAssertEqual(car.lines.last, "stop")
        XCTAssertEqual(car.lines.count, arrived, "something came after the stop")
        XCTAssertLessThan(arrived, 8)
        // No line was mixed up with the stop.
        for line in car.lines { XCTAssertTrue(line == "stop" || line.hasPrefix("forward"), line) }
    }

    func testACommandFromBeforeTheStopIsNotSent() async throws {
        let car = TestBoard("Robot car", .nordic)
        simulate(car)
        open(car)
        await ready(car)
        let permit = try safety.issuePermit()
        safety.stop(emergency: true)
        board.stopNow()
        let result = await error("forward", permit)
        XCTAssertEqual(result, .stopped)
        XCTAssertFalse(car.lines.contains("forward"))
    }

    func testReconnectsByItselfAndStopsFirst() async throws {
        let car = TestBoard("Robot car", .nordic)
        simulate(car)
        open(car, patience: 0.5)
        await ready(car)
        try await send("forward")
        XCTAssertTrue(car.isMoving)
        car.spec.simulateProximityChange(.outOfRange)
        await wait("silent") { board.state == .silent("Robot car") }
        let permit = try safety.issuePermit()
        let result = await error("forward", permit)
        XCTAssertEqual(result, .notConnected)
        try await Task.sleep(nanoseconds: 700_000_000)
        XCTAssertFalse(car.isMoving) // the board's own stop
        car.forget()
        car.spec.simulateProximityChange(.near)
        await ready(car)
        XCTAssertEqual(car.lines, ["stop"])
        try await send("left")
        XCTAssertEqual(car.lines, ["stop", "left"])
    }

    func testTheConnectionBreaksInTheMiddleOfACommand() async throws {
        let car = TestBoard("Slow car", .hm10, answers: true, mtu: 23)
        simulate(car)
        open(car)
        await ready(car)
        let board = board!, permit = try safety.issuePermit()
        let sending = Task { () -> BoardError? in
            do {
                try await board.send("light " + String(repeating: "x", count: 300), permit: permit)
                return nil
            } catch { return error as? BoardError }
        }
        await wait("half a line") { car.writeSizes.count > 3 }
        car.spec.simulateDisconnection()
        let result = await sending.value
        XCTAssertEqual(result, .notConnected)
        await ready(car)
        try await send("left")
        // The simulated board may still get a piece after the break. It must not become a part of a command.
        XCTAssertEqual(car.lines.filter { !$0.hasPrefix("x") }, ["stop", "stop", "left"])
    }

    func testBluetoothIsSwitchedOffAndOn() async throws {
        let car = TestBoard("Robot car", .nordic)
        simulate(car, power: .poweredOff)
        open(car)
        await wait("off") { board.state == .bluetoothOff("Robot car") }
        CBMCentralManagerMock.simulatePowerOn()
        await ready(car)
        CBMCentralManagerMock.simulatePowerOff()
        await wait("off again") { board.state == .bluetoothOff("Robot car") }
        try await board.stop() // nothing to stop, and it does not hang
        CBMCentralManagerMock.simulatePowerOn()
        await ready(car)
    }

    func testBluetoothIsNotAllowed() async {
        let car = TestBoard("Robot car", .nordic)
        CBMCentralManagerMock.simulateAuthorization(.denied)
        simulate(car)
        open(car)
        await wait("not allowed") { board.state == .notAllowed("Robot car") }
    }

    func testNeverUsesABoardNobodyPicked() async throws {
        let mine = TestBoard("Mine", .nordic), other = TestBoard("Other", .nordic)
        simulate(mine, other)
        mine.spec.simulateProximityChange(.outOfRange)
        open(mine, patience: 0.3)
        await wait("silent") { board.state == .silent("Mine") }
        try await Task.sleep(nanoseconds: 500_000_000)
        XCTAssertEqual(other.lines, [])
        XCTAssertFalse(other.spec.isConnected)
        board.pick(nil)
        await wait("none") { board.state == .none }
    }

    func testAnotherBoardIsPickedWhileTheRobotRuns() async throws {
        let first = TestBoard("First", .nordic), second = TestBoard("Second", .hm10)
        simulate(first, second)
        open(first)
        await ready(first)
        board.pick(PickedBoard(id: second.spec.identifier, name: second.name))
        await ready(second)
        await wait("first is free") { !first.spec.isConnected }
        try await send("forward")
        XCTAssertEqual(first.lines, ["stop"])
        XCTAssertEqual(second.lines, ["stop", "forward"])
    }

    func testABoardWithoutASerialServiceIsRefused() async {
        let watch = TestBoard("Fitness watch", .foreign)
        simulate(watch)
        open(watch)
        await wait("unsuitable") { board.state == .unsuitable("Fitness watch") }
    }

    /// Driving, stops and a shaky connection at the same time. After the last stop nothing may move.
    func testRaces() async throws {
        let car = TestBoard("Robot car", .nordic)
        simulate(car)
        open(car)
        await ready(car)
        let board = board!, safety = safety
        for round in 0 ..< 40 {
            let permit = try safety.issuePermit()
            let driving = Task.detached { for _ in 0 ..< 10 { try? await board.send("forward", permit: permit) } }
            let button = Task.detached {
                await Task.yield()
                safety.stop()
                board.stopNow()
            }
            if round % 10 == 9 { car.spec.simulateDisconnection() }
            await driving.value
            await button.value
            await ready(car)
            try await board.stop()
            XCTAssertEqual(car.lines.last, "stop")
            safety.rearm()
        }
        XCTAssertTrue(car.lines.contains("forward"))
    }

    @MainActor func testTheSearchFindsOnlyBoardsWithASerialService() async throws {
        let nordic = TestBoard("Robot car", .nordic), hm10 = TestBoard("HM-10 car", .hm10)
        simulate(nordic, hm10)
        let search = BoardSearch(seconds: 1)
        search.start()
        for _ in 0 ..< 400 where search.phase != .finished { try await Task.sleep(nanoseconds: 10_000_000) }
        XCTAssertEqual(search.phase, .finished)
        XCTAssertEqual(Set(search.found.map(\.name)), ["Robot car", "HM-10 car"])
    }
}
