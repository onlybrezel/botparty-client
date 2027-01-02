import Foundation

/// The one place where the robot thinks. Nothing here ever waits for the screen.
@globalActor public actor RobotActor {
    public static let shared = RobotActor()
}

struct ControlTiming: Sendable {
    var maxRun = 1.0
    var maxWait = 1.0
    var stopTimeout = 1.0
}

struct ControlError: Error, CustomStringConvertible {
    let description: String
}

/// Runs commands on the board and makes sure it always stops, as control.py does.
@RobotActor public final class RobotControl {
    public nonisolated let safety = Safety()
    public private(set) var commandsReceived = 0
    /// The board did not confirm a stop. Commands stay blocked until one has worked.
    public private(set) var stopFailed = false

    private nonisolated let board: Board
    private let answer: @RobotActor (String, JSON) -> Void
    private let onEmergencyChange: @RobotActor () -> Void
    private let timing: ControlTiming

    private var queue = CommandQueue(capacity: 64)
    private let (wake, bell) = AsyncStream.makeStream(of: Void.self, bufferingPolicy: .bufferingNewest(1))
    private var motion = 0
    private var deadline: Task<Void, Never>?
    private var stopWorker: Task<Bool, Never>?

    nonisolated init(
        board: Board,
        timing: ControlTiming = ControlTiming(),
        answer: @escaping @RobotActor (String, JSON) -> Void,
        onEmergencyChange: @escaping @RobotActor () -> Void
    ) {
        self.board = board
        self.timing = timing
        self.answer = answer
        self.onEmergencyChange = onEmergencyChange
    }

    // MARK: Incoming messages

    func onCommand(_ command: ControlCommand) {
        commandsReceived += 1
        switch canonicalCommand(command.command) {
        case "stop":
            halt()
            Task { await applyStop() ? ack(command) : nack(command, "stop_unconfirmed") }
        case "chat":
            ack(command)
        default:
            if isSpeech(command.command) { nack(command, "tts_disabled") } else { enqueue(command) }
        }
    }

    /// Takes effect before it returns, on whatever thread it is called.
    public nonisolated func emergencyStop() {
        safety.stop(emergency: true)
        board.stopNow()
        RobotLog.warn("Emergency stop")
        Task { @RobotActor in
            halt()
            onEmergencyChange()
            _ = await applyStop()
        }
    }

    /// A call, or another app that took the camera. Nothing moves until it is over.
    public nonisolated func hold(_ on: Bool) {
        guard safety.held != on else { return }
        safety.hold(on)
        if on { board.stopNow() }
        Task { @RobotActor in _ = await stop() }
    }

    /// Stops the motors once, for example when the phone shows something else. From any thread.
    public nonisolated func stopNow() {
        safety.stop()
        board.stopNow()
        Task { @RobotActor in _ = await stop() }
    }

    /// Nothing moves any more from here on. For the end of the app.
    public nonisolated func lock() {
        safety.finish()
        board.stopNow()
    }

    // MARK: Commands

    private func enqueue(_ command: ControlCommand) {
        if safety.emergency { return nack(command, "emergency_stopped") }
        if safety.held || safety.locked { return nack(command, "stopped") }
        guard board.state.isReady else { return nack(command, "unsupported_command") }

        var item = Waiting(command: command, receivedAt: monotonicSeconds())
        if isMovement(command.command) {
            motion += 1
            item.motion = motion
        }
        let (accepted, replaced) = queue.offer(item)
        replaced.forEach { nack($0.command, "replaced") }
        guard accepted else { return nack(command, "queue_full") }
        if item.motion != nil { setDeadline() }
        bell.yield()
    }

    func commandLoop() async {
        for await _ in wake {
            while !Task.isCancelled, let item = queue.take() { await run(item) }
        }
    }

    private func run(_ item: Waiting) async {
        let command = item.command
        _ = await stopWorker?.value
        if let number = item.motion {
            if number != motion { return nack(command, "replaced") }
            if monotonicSeconds() - item.receivedAt > timing.maxWait { return nack(command, "too_late") }
        }
        do {
            try await board.send(boardLine(command.command, command.value), permit: safety.issuePermit())
            ack(command)
        } catch BoardError.stopped {
            nack(command, "stopped")
        } catch is RobotStopped {
            nack(command, "stopped")
        } catch {
            RobotLog.warn("Command \(command.command) failed: the board did not take it")
            nack(command, "hardware_error")
        }
    }

    // MARK: Stopping

    private func setDeadline() {
        deadline?.cancel()
        deadline = Task {
            try? await Task.sleep(nanoseconds: UInt64(timing.maxRun * 1e9))
            guard !Task.isCancelled else { return }
            RobotLog.info("No new drive command arrived, stopping")
            deadline = nil
            _ = await stop()
        }
    }

    /// Cancel everything that moves. Runs at once, before any later command is read.
    private func halt() {
        safety.stop()
        motion += 1
        deadline?.cancel()
        deadline = nil
        queue.cancelMotion().forEach { nack($0.command, "stopped") }
    }

    /// Stop the motors. True once the board has taken it.
    public func stop() async -> Bool {
        halt()
        return await applyStop()
    }

    private func applyStop() async -> Bool {
        let worker = stopWorker ?? Task { await stopBoard() }
        stopWorker = worker
        if let result = await value(of: worker, within: timing.stopTimeout) { return result }
        RobotLog.warn("The motors did not confirm the stop in time")
        return false
    }

    private func stopBoard() async -> Bool {
        defer { stopWorker = nil }
        do {
            try await board.stop()
        } catch {
            if !stopFailed { RobotLog.warn("The motors could not be stopped, trying again") }
            stopFailed = true
            return false
        }
        stopFailed = false
        safety.rearm()
        return true
    }

    /// Called every second: repeats a failed stop.
    func maintain() async {
        if stopFailed { _ = await stop() }
    }

    /// Only for the owner, by the website. Releases nothing that was pressed after `seen` stops.
    func releaseEmergencyStop(seen: Int) async throws {
        guard await stop() else { throw ControlError(description: "the motors did not confirm the stop") }
        guard safety.release(seen: seen) else {
            throw ControlError(description: "the emergency stop was pressed again")
        }
        RobotLog.info("Emergency stop released")
        onEmergencyChange()
    }

    func restartBoard() async {
        _ = await stop()
        await board.restart()
    }

    /// Stop for good: nothing may move once the robot is switched off.
    func close() async {
        lock()
        _ = await stop()
        bell.finish()
    }

    // MARK: Answers to the server

    private func ack(_ command: ControlCommand) { reply(command, ["status": "ACK"]) }

    private func nack(_ command: ControlCommand, _ message: String) {
        reply(command, ["status": "NACK", "message": .string(message)])
    }

    private func reply(_ command: ControlCommand, _ result: JSON) {
        guard let id = command.id else { return }
        answer(Event.controlAck, .object([.init("commandId", .string(id))] + result.members))
    }
}

/// The result of a task, or nil if it takes longer. The task goes on.
public func value<T: Sendable>(of task: Task<T, Never>, within seconds: Double) async -> T? {
    let (results, feed) = AsyncStream.makeStream(of: T?.self)
    let limit = Task {
        try? await Task.sleep(nanoseconds: UInt64(seconds * 1e9))
        feed.yield(nil)
    }
    Task { feed.yield(await task.value) }
    // Not in the calling task, which may already be cancelled: a stop has to be waited for even then.
    let first = Task { await results.first { _ in true } ?? nil }
    defer { limit.cancel() }
    return await first.value
}
