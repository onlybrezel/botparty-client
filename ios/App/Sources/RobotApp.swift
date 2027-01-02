import LiveKit
import SwiftUI

@main struct RobotApp: App {
    @UIApplicationDelegateAdaptor private var delegate: Delegate

    var body: some Scene {
        WindowGroup {
            if let robot = delegate.robot { Root(robot: robot) }
        }
    }
}

final class Delegate: NSObject, UIApplicationDelegate {
    private(set) var robot: Robot?

    func application(
        _: UIApplication, didFinishLaunchingWithOptions _: [UIApplication.LaunchOptionsKey: Any]? = nil
    ) -> Bool {
        LiveKitSDK.disableLogging() // its log contains addresses with tokens
        setUpBars()
        #if SIMULATION
        guard let source = Simulation.shared.prepare() else { return true } // only the unit tests run
        let robot = Robot(source: source)
        Simulation.shared.start(robot)
        #else
        let robot = Robot(source: CameraSource())
        #endif
        self.robot = robot
        let events: [(Notification.Name, @MainActor (Robot) -> Void)] = [
            (UIApplication.willResignActiveNotification, { $0.willResignActive() }),
            (UIApplication.didBecomeActiveNotification, { $0.didBecomeActive() }),
            (UIApplication.didEnterBackgroundNotification, { $0.didEnterBackground() }),
            (UIApplication.willEnterForegroundNotification, { $0.willEnterForeground() }),
            (UIApplication.willTerminateNotification, { $0.willTerminate() }),
        ]
        for (name, action) in events {
            NotificationCenter.default.addObserver(forName: name, object: nil, queue: nil) { _ in
                MainActor.assumeIsolated { action(robot) }
            }
        }
        return true
    }
}
