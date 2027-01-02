import Foundation

/// A command wants to run while the robot is stopped.
public struct RobotStopped: Error {}

/// Lets one command run until the next stop.
public struct Permit: Sendable {
    private let safety: Safety
    private let issuedAt: Int

    fileprivate init(_ safety: Safety, _ stops: Int) {
        self.safety = safety
        issuedAt = stops
    }

    public var isActive: Bool { safety.stops == issuedAt }
}

/// Every stop ends the permits of all running commands; only an emergency stop stays in force.
///
/// Can be called from every thread: the red button must not wait for anything.
public final class Safety: @unchecked Sendable {
    private let lock = NSLock()
    private var stopped = false
    private var stopCount = 0
    private var emergencyOn = false
    private var emergencyCount = 0
    private var interrupted = false
    private var finished = false

    var stops: Int { lock.withLock { stopCount } }

    public var emergency: Bool { lock.withLock { emergencyOn } }

    /// How often an emergency stop was pressed.
    var emergencies: Int { lock.withLock { emergencyCount } }

    /// Something else uses the phone, for example a call. Nothing may move until that is over.
    public var held: Bool { lock.withLock { interrupted } }

    /// The robot is being switched off.
    var locked: Bool { lock.withLock { finished } }

    func issuePermit() throws -> Permit {
        try lock.withLock {
            guard !stopped, !interrupted else { throw RobotStopped() }
            return Permit(self, stopCount)
        }
    }

    func stop(emergency: Bool = false) {
        lock.withLock {
            stopped = true
            stopCount += 1
            if emergency {
                emergencyOn = true
                emergencyCount += 1
            }
        }
    }

    /// Stops for good.
    func finish() {
        lock.withLock { finished = true }
        stop()
    }

    func hold(_ on: Bool) {
        lock.withLock { interrupted = on }
        if on { stop() } // last, so that no permit from in between stays valid
    }

    /// Allow commands again after a normal stop. Does nothing during an emergency stop.
    func rearm() {
        lock.withLock { if !emergencyOn, !finished { stopped = false } }
    }

    /// Release the emergency stop, but not one that was pressed after `seen` were counted.
    func release(seen: Int) -> Bool {
        lock.withLock {
            guard emergencyCount == seen else { return false }
            emergencyOn = false
            stopped = finished
            return true
        }
    }
}
