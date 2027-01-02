import AVFoundation
import CallKit
import Network
import RobotKit

/// What happens to the phone while the robot runs. All calls come on the main thread.
@MainActor final class PhoneEvents: NSObject {
    var onCall: ((Bool) -> Void)?
    var onNetwork: ((Bool) -> Void)?
    private(set) var warmth = Warmth.fine
    private(set) var call = false

    private let calls = CXCallObserver()
    private let network = NWPathMonitor()

    override init() {
        super.init()
        warmth = Self.warmth(ProcessInfo.processInfo.thermalState)
        NotificationCenter.default.addObserver(
            forName: ProcessInfo.thermalStateDidChangeNotification, object: nil, queue: .main
        ) { [weak self] _ in
            MainActor.assumeIsolated { self?.warmth = Self.warmth(ProcessInfo.processInfo.thermalState) }
        }
        calls.setDelegate(self, queue: .main)
        network.pathUpdateHandler = { [weak self] path in
            let online = path.status == .satisfied
            MainActor.assumeIsolated { self?.onNetwork?(online) }
        }
        network.start(queue: .main)
    }

    private static func warmth(_ state: ProcessInfo.ThermalState) -> Warmth {
        switch state {
        case .serious: .hot
        case .critical: .critical
        default: .fine
        }
    }

    fileprivate func setCall(_ now: Bool) {
        guard now != call else { return }
        call = now
        onCall?(now)
    }

    #if SIMULATION
    func simulate(warmth: Warmth? = nil, call: Bool? = nil) {
        if let warmth { self.warmth = warmth }
        if let call { setCall(call) }
    }
    #endif
}

extension PhoneEvents: CXCallObserverDelegate {
    nonisolated func callObserver(_ observer: CXCallObserver, callChanged _: CXCall) {
        let busy = observer.calls.contains { !$0.hasEnded }
        MainActor.assumeIsolated { setCall(busy) }
    }
}
