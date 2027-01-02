import Foundation

/// The robot's own log. It goes to the dashboard while the owner is looking at it, without secrets.
public final class RobotLog: @unchecked Sendable {
    public static let shared = RobotLog()

    private let lock = NSLock()
    private var lines: [String] = []
    private var batch: [String] = []
    private var enabledUntil = -Double.infinity

    public static func info(_ message: String) { shared.add("INFO", message) }
    public static func warn(_ message: String) { shared.add("WARNING", message) }

    private func add(_ level: String, _ message: String) {
        let time = Calendar.current.dateComponents([.hour, .minute, .second], from: Date())
        let clock = [time.hour, time.minute, time.second]
            .map { $0! < 10 ? "0\($0!)" : "\($0!)" }.joined(separator: ":")
        let line = String("\(clock) [\(level)] \(redact(message))".prefix(1_000))
        lock.withLock {
            if lines.count == 400 { lines.removeFirst() }
            lines.append(line)
        }
        #if DEBUG
            print(line)
        #endif
    }

    func enable(seconds: Double) {
        lock.withLock { enabledUntil = monotonicSeconds() + seconds }
    }

    /// The next lines to send. They come again until `delivered` is called.
    func nextBatch() -> [String] {
        lock.withLock {
            guard monotonicSeconds() < enabledUntil else { return [] }
            if batch.isEmpty {
                batch = Array(lines.prefix(50))
                lines.removeFirst(batch.count)
            }
            return batch
        }
    }

    func delivered() {
        lock.withLock { batch = [] }
    }
}

/// Seconds that also count while the phone sleeps.
public func monotonicSeconds() -> Double {
    var time = timespec()
    clock_gettime(CLOCK_MONOTONIC, &time)
    return Double(time.tv_sec) + Double(time.tv_nsec) / 1e9
}
