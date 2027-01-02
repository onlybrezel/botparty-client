import AVFoundation
import RobotKit
import UIKit

/// The robot behind the screens. There is one as long as the app runs.
@MainActor final class Robot: ObservableObject {
    @Published private(set) var view = RobotView()
    @Published private(set) var settings: Settings
    /// The phone belongs to a robot.
    @Published private(set) var connected = false
    /// The black screen that saves power. The robot goes on.
    @Published var dark = false { didSet { if dark != oldValue { applyDarkness() } } }

    let camera: PhoneCamera
    let board: BluetoothBoard
    let events = PhoneEvents()

    private let store = Store()
    private let network = SystemNetwork()
    private let report = PhoneReport()
    private let media: LiveKitMedia
    private let label: Shared<String>
    private var client: RobotClient?
    private var switching: Task<Void, Never>?
    private var heat = Heat()
    private var heatTimer: Timer?
    private var leftAt: Date?
    private var brightness: CGFloat?

    /// A restart after coming back only makes sense if the owner was not away for long.
    private static let returnWithin = 600.0

    init(source: PictureSource) {
        let settings = store.settings()
        self.settings = settings
        let label = Shared(Self.cameraLabel(settings))
        self.label = label
        camera = PhoneCamera(source: source)
        board = BluetoothBoard()
        let changes = Shared<(@Sendable (MediaState) -> Void)?>(nil)
        media = LiveKitMedia(camera: camera, label: { label.value }, onState: { changes.value?($0) })

        changes.value = { [weak self] state in self?.later { $0.view.media = state } }
        camera.onProblem = { [weak self] problem in
            self?.later {
                $0.view.cameraProblem = problem
                $0.hold()
            }
        }
        board.onState = { [weak self] state in self?.later { $0.view.board = state } }
        events.onNetwork = { [weak self] online in
            self?.view.online = online
            if online, let client = self?.client { Task { await client.networkReturned() } }
        }
        events.onCall = { [weak self] call in self?.callChanged(call) }

        connected = store.connection() != nil
        board.pick(settings.board)
        apply(settings)
        if settings.running { view.note = .ended }
        change { $0.running = false }
    }

    private nonisolated func later(_ work: @escaping @MainActor (Robot) -> Void) {
        DispatchQueue.main.async { MainActor.assumeIsolated { work(self) } }
    }

    // MARK: Settings

    func change(_ edit: (inout Settings) -> Void) {
        var new = settings
        edit(&new)
        guard new != settings else { return }
        settings = new
        store.save(new)
        apply(new)
    }

    private func apply(_ settings: Settings) {
        label.value = Self.cameraLabel(settings)
        camera.settings(front: settings.frontCamera, turn: settings.turn)
        board.pick(settings.board)
        let media = media, microphone = settings.microphone
        Task { await media.useMicrophone(microphone) }
    }

    private static func cameraLabel(_ settings: Settings) -> String {
        settings.frontCamera ? Texts.cameraLabelFront : Texts.cameraLabelRear
    }

    func hideNote() { view.note = nil }

    // MARK: Connection

    /// Signs in once to see whether the code works, and keeps it then. Returns what went wrong.
    func connect(_ new: Connection) async -> String? {
        let wasRunning = client != nil
        await stop()
        let failure = await tryConnection(new)
        if failure == nil { connected = true }
        if wasRunning { await start() }
        return failure
    }

    private func tryConnection(_ new: Connection) async -> String? {
        guard let key = store.deviceKey() else { return Texts.notStored }
        let result = await claim(new, deviceKey: key, network: network, allowInsecure: allowInsecure)
        guard case let .success(claim) = result else { return whyNotConnected(result, online: view.online) }
        guard store.save(new) else { return Texts.notStored }
        change {
            $0.robotID = claim.robotID
            $0.robotName = claim.robotName
            $0.emergency = false
        }
        return nil
    }

    func forgetConnection() async {
        await stop()
        _ = store.save(nil)
        change {
            $0.robotID = ""
            $0.robotName = ""
            $0.emergency = false
        }
        connected = false
    }

    var pageURL: URL? {
        guard let server = store.connection()?.server else { return nil }
        return URL(string: "\(server)/dashboard?robot=\(settings.robotID)")
    }

    // MARK: On and off

    func start() async { await serial { await self.switchOn() } }

    /// Stops the motors first, then everything else.
    func stop() async {
        client?.control.lock()
        await serial { await self.shutDown() }
    }

    /// One after the other, however fast someone taps.
    private func serial(_ work: @escaping @MainActor () async -> Void) async {
        let before = switching
        let task = Task {
            await before?.value
            await work()
        }
        switching = task
        await task.value
    }

    private func switchOn() async {
        guard client == nil, UIApplication.shared.applicationState != .background,
              let connection = store.connection(), let key = store.deviceKey() else { return }
        view.note = nil
        view.client = ClientState()
        view.running = true
        change { $0.running = true }
        UIApplication.shared.isIdleTimerDisabled = true
        board.open()
        let board = board, report = report
        let client = RobotClient(
            connection: connection, deviceKey: key,
            parts: RobotParts(
                board: board, media: media, device: { report.read() }, boardProblem: { boardProblem(board.state) },
                onState: { [weak self] state in self?.later { $0.view.client = state } },
                keepEmergency: { [weak self] on in self?.later { $0.change { $0.emergency = on } } }
            ),
            network: network, allowInsecure: allowInsecure
        )
        self.client = client
        if settings.emergency { client.emergencyStop() }
        hold()
        await client.start()
        watchHeat()
        RobotLog.info("The robot is on")
    }

    private func shutDown() async {
        guard let client else { return }
        await client.shutdown()
        self.client = nil
        board.close()
        heatTimer?.invalidate()
        heatTimer = nil
        heat = Heat()
        await media.setHeat(0)
        dark = false
        UIApplication.shared.isIdleTimerDisabled = false
        view.running = false
        view.heatSteps = 0
        view.media = MediaState()
        view.client = ClientState()
        change { $0.running = false }
        RobotLog.info("The robot is off")
    }

    func emergencyStop() { client?.emergencyStop() }

    /// Nothing moves during a call or while another app has the camera.
    private func hold() {
        view.call = events.call
        client?.control.hold(events.call || view.cameraProblem == Texts.cameraBusy)
    }

    private func callChanged(_ call: Bool) {
        hold()
        if !call {
            let media = media
            Task { await media.restartSound() }
        }
    }

    private func watchHeat() {
        heatTimer = Timer.scheduledTimer(withTimeInterval: 5, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated { self?.checkHeat() }
        }
        checkHeat()
    }

    private func checkHeat() {
        guard heat.update(events.warmth, now: monotonicSeconds()) else { return }
        RobotLog.info(heat.steps > 0 ? "The phone is hot, the picture gets smaller" : "The phone has cooled down")
        view.heatSteps = heat.steps
        let media = media, steps = heat.steps
        Task { await media.setHeat(steps) }
    }

    // MARK: The app leaves the screen and comes back

    func willResignActive() {
        client?.control.stopNow()
        applyDarkness(active: false)
    }

    func didBecomeActive() {
        applyDarkness()
        if !connected { connected = store.connection() != nil }
    }

    /// The camera stops in the background, so the robot does too. iOS gives the app a few seconds for that.
    func didEnterBackground() {
        guard let client else { return }
        client.control.lock()
        leftAt = Date()
        let application = UIApplication.shared
        var task = UIBackgroundTaskIdentifier.invalid
        func finish() {
            guard task != .invalid else { return }
            application.endBackgroundTask(task)
            task = .invalid
        }
        task = application.beginBackgroundTask { MainActor.assumeIsolated { finish() } }
        Task {
            await stop()
            change { $0.running = true } // not by the owner
            finish()
        }
    }

    func willEnterForeground() {
        guard let leftAt else { return }
        self.leftAt = nil
        let away = Date().timeIntervalSince(leftAt)
        Task {
            await serial {}
            if away >= 0, away < Self.returnWithin {
                await start()
                if view.running { view.note = .wasOff(minutes: Int(away / 60)) }
            } else {
                change { $0.running = false }
                view.note = .ended
            }
        }
    }

    /// The last moment of the app: only the motors matter now.
    func willTerminate() {
        guard let client else { return }
        client.control.lock()
        Thread.sleep(forTimeInterval: 0.2) // until the stop has left the phone
    }

    private func applyDarkness(active: Bool = true) {
        let screen = UIScreen.main
        if dark, active {
            if brightness == nil { brightness = screen.brightness }
            screen.brightness = 0
        } else if let brightness {
            screen.brightness = brightness
            self.brightness = nil
        }
    }
}

/// A value for several threads.
final class Shared<T>: @unchecked Sendable {
    private let lock = NSLock()
    private var stored: T

    init(_ value: T) { stored = value }

    var value: T {
        get { lock.withLock { stored } }
        set { lock.withLock { stored = newValue } }
    }

    func change(_ edit: (inout T) -> Void) { lock.withLock { edit(&stored) } }
}

#if SIMULATION
let allowInsecure = true
#else
let allowInsecure = false
#endif
