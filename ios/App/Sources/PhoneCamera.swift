@preconcurrency import AVFoundation
import RobotKit
import UIKit

/// One picture and how far it has to be turned clockwise to stand upright.
struct Shot {
    let pixels: CVPixelBuffer
    let time: Int64
    let turn: Int
}

/// Whatever delivers the pictures: the camera, or a test picture in the simulation.
protocol PictureSource: AnyObject {
    var onShot: ((Shot) -> Void)? { get set }
    /// Nil when everything is fine.
    var onProblem: ((String?) -> Void)? { get set }
    /// Starts, or changes to other settings.
    func start(front: Bool, picture: Picture)
    func stop()
}

/// The camera for the preview, the QR scanner and the video. Runs only while one of them needs it.
final class PhoneCamera: @unchecked Sendable {
    enum Use: Hashable {
        case preview, scan, video
    }

    let source: PictureSource
    /// Called on any thread.
    var onProblem: (@Sendable (String?) -> Void)?

    /// Without a picture for this long, something is wrong.
    private let patience: Double

    private let queue = DispatchQueue(label: "live.botparty.robot.camera", qos: .userInitiated)
    private let lock = NSLock()
    private let scaler = Scaler()
    private let reader = CodeReader()

    // Only used on the queue.
    private var uses: Set<Use> = []
    private var previews = 0 // while the phone is turned, the new one appears before the old one goes
    private var front = false
    private var picture = Picture.standard
    private var running: (front: Bool, picture: Picture)?
    private var sourceProblem: String?
    private var watchdog: DispatchSourceTimer?

    // Behind the lock: written by the queue, read for every picture.
    private var sink: ((Shot) -> Void)?
    private var size = (width: 0, height: 0)
    private var scanning = false
    private var extraTurn = 0
    private var lastTurn = 90
    private var lastShot = 0.0
    private var shownProblem: String?

    init(source: PictureSource, patience: Double = 6) {
        self.source = source
        self.patience = patience
        source.onShot = { [weak self] in self?.take($0) }
        source.onProblem = { [weak self] problem in
            self?.queue.async { self?.changed(problem) }
        }
    }

    static var allowed: Bool {
        #if SIMULATION
        Simulation.cameraAllowed
        #else
        AVCaptureDevice.authorizationStatus(for: .video) == .authorized
        #endif
    }

    var problem: String? { lock.withLock { shownProblem } }

    /// The video stands upright and is not wide.
    var upright: Bool { lock.withLock { (lastTurn + extraTurn) % 180 != 0 } }

    func use(_ use: Use, _ on: Bool) {
        queue.async {
            if use == .preview { self.previews += on ? 1 : -1 }
            if on || (use == .preview && self.previews > 0) { self.uses.insert(use) } else { self.uses.remove(use) }
            self.update()
        }
    }

    func settings(front: Bool, turn: Int) {
        lock.withLock { extraTurn = turn }
        queue.async {
            self.front = front
            self.update()
        }
    }

    /// Hands every picture to `sink`, in the wanted size.
    func startVideo(_ picture: Picture, sink: @escaping (Shot) -> Void) {
        lock.withLock {
            self.sink = sink
            size = (picture.width, picture.height)
        }
        queue.async {
            self.picture = picture
            self.uses.insert(.video)
            self.update()
        }
    }

    func stopVideo() {
        lock.withLock { sink = nil }
        queue.async {
            self.uses.remove(.video)
            self.picture = .standard
            self.update()
        }
    }

    /// Calls back with the text of every QR code it sees.
    func scan(_ onText: ((String) -> Void)?) {
        reader.onText = onText
        lock.withLock { scanning = onText != nil }
        use(.scan, onText != nil)
    }

    func restart() {
        queue.async {
            self.source.stop()
            self.running = nil
            self.update()
        }
    }

    private func update() {
        guard !uses.isEmpty, Self.allowed else {
            if running != nil { source.stop() }
            running = nil
            sourceProblem = nil
            watchdog?.cancel()
            watchdog = nil
            return show(nil)
        }
        if let running, running == (front, picture) { return }
        running = (front, picture)
        source.start(front: front, picture: picture)
        if watchdog == nil { watch() }
    }

    private func changed(_ problem: String?) {
        // It gets time for the first picture, also after a problem.
        if problem != sourceProblem { lock.withLock { lastShot = monotonicSeconds() } }
        sourceProblem = problem
        // A frozen camera is not fine yet only because it has started again.
        if problem != nil || self.problem != Texts.cameraFrozen { show(problem) }
    }

    /// A camera can freeze without an error, or fail to start.
    private func watch() {
        lock.withLock { lastShot = monotonicSeconds() }
        var triedAt = 0.0
        let patience = patience
        let timer = DispatchSource.makeTimerSource(queue: queue)
        timer.schedule(deadline: .now() + patience / 3, repeating: patience / 3)
        timer.setEventHandler { [weak self] in
            guard let self, sourceProblem == nil || sourceProblem == Texts.cameraFailed else { return }
            let now = monotonicSeconds()
            if now - lock.withLock({ self.lastShot }) < patience {
                if sourceProblem == nil { show(nil) }
                return
            }
            if sourceProblem == nil { show(Texts.cameraFrozen) }
            guard now - triedAt >= patience else { return }
            triedAt = now
            RobotLog.warn("The camera sends no pictures, starting it again")
            restart()
        }
        timer.resume()
        watchdog = timer
    }

    private func show(_ problem: String?) {
        let changed = lock.withLock {
            defer { shownProblem = problem }
            return shownProblem != problem
        }
        if changed { onProblem?(problem) }
    }

    /// On the queue of the source.
    private func take(_ shot: Shot) {
        let (sink, size, scanning, turn) = lock.withLock {
            lastShot = monotonicSeconds()
            lastTurn = shot.turn
            return (self.sink, self.size, self.scanning, (shot.turn + extraTurn) % 360)
        }
        if scanning { reader.read(shot.pixels) }
        guard let sink, let pixels = scaler.scale(shot.pixels, to: size) else { return }
        sink(Shot(pixels: pixels, time: shot.time, turn: turn))
    }
}

/// The real camera.
final class CameraSource: NSObject, PictureSource, AVCaptureVideoDataOutputSampleBufferDelegate, @unchecked Sendable {
    let session = AVCaptureSession()
    var onShot: ((Shot) -> Void)?
    var onProblem: ((String?) -> Void)?

    private let output = AVCaptureVideoDataOutput()
    private let pictures = DispatchQueue(label: "live.botparty.robot.pictures", qos: .userInitiated)
    private let turning = Turning()
    private var started = false

    override init() {
        super.init()
        session.automaticallyConfiguresApplicationAudioSession = false // there is no sound in this session
        output.videoSettings = [
            kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange,
        ]
        output.alwaysDiscardsLateVideoFrames = true
        output.setSampleBufferDelegate(self, queue: pictures)
        let center = NotificationCenter.default
        center.addObserver(self, selector: #selector(interrupted), name: .AVCaptureSessionWasInterrupted, object: session)
        center.addObserver(self, selector: #selector(goesOn), name: .AVCaptureSessionInterruptionEnded, object: session)
        center.addObserver(self, selector: #selector(failed), name: .AVCaptureSessionRuntimeError, object: session)
    }

    func start(front: Bool, picture: Picture) {
        guard let device = Self.device(front: front) else { return report(Texts.noCamera) }
        session.beginConfiguration()
        let current = session.inputs.first as? AVCaptureDeviceInput
        if current?.device != device {
            if let current { session.removeInput(current) }
            guard let input = try? AVCaptureDeviceInput(device: device), session.canAddInput(input) else {
                session.commitConfiguration()
                return report(Texts.cameraFailed)
            }
            session.addInput(input)
            turning.follow(device, front: front)
        }
        if session.outputs.isEmpty, session.canAddOutput(output) { session.addOutput(output) }
        let wanted: [AVCaptureSession.Preset] = picture.width > 1280 ? [.hd1920x1080, .hd1280x720, .high] : [.hd1280x720, .high]
        if let preset = wanted.first(where: session.canSetSessionPreset) { session.sessionPreset = preset }
        session.commitConfiguration()
        setSpeed(device, picture.fps)
        if !session.isRunning { session.startRunning() }
        started = true
        report(nil)
    }

    func stop() {
        started = false
        session.stopRunning()
    }

    private static func device(front: Bool) -> AVCaptureDevice? {
        AVCaptureDevice.default(.builtInWideAngleCamera, for: .video, position: front ? .front : .back)
            ?? AVCaptureDevice.default(for: .video)
    }

    private func setSpeed(_ device: AVCaptureDevice, _ fps: Int) {
        let possible = device.activeFormat.videoSupportedFrameRateRanges.contains {
            $0.minFrameRate <= Double(fps) && Double(fps) <= $0.maxFrameRate
        }
        guard possible, (try? device.lockForConfiguration()) != nil else { return }
        let duration = CMTime(value: 1, timescale: CMTimeScale(fps))
        device.activeVideoMinFrameDuration = duration
        device.activeVideoMaxFrameDuration = duration
        device.unlockForConfiguration()
    }

    private func report(_ problem: String?) { onProblem?(problem) }

    @objc private func interrupted(_ notification: Notification) {
        let number = notification.userInfo?[AVCaptureSessionInterruptionReasonKey] as? Int
        switch number.flatMap(AVCaptureSession.InterruptionReason.init(rawValue:)) {
        case .videoDeviceNotAvailableInBackground: break // the robot is switched off then anyway
        case .videoDeviceNotAvailableDueToSystemPressure: report(Texts.cameraHot)
        default: report(Texts.cameraBusy)
        }
    }

    @objc private func goesOn(_: Notification) { report(nil) }

    @objc private func failed(_ notification: Notification) {
        let error = notification.userInfo?[AVCaptureSessionErrorKey] as? AVError
        RobotLog.warn("The camera stopped (\(error?.code.rawValue ?? 0))")
        report(Texts.cameraFailed)
        pictures.asyncAfter(deadline: .now() + 2) { [self] in
            guard started, !session.isRunning else { return }
            session.startRunning()
            if session.isRunning { report(nil) }
        }
    }

    func captureOutput(_: AVCaptureOutput, didOutput buffer: CMSampleBuffer, from _: AVCaptureConnection) {
        guard let pixels = CMSampleBufferGetImageBuffer(buffer) else { return }
        let time = CMTimeConvertScale(
            CMSampleBufferGetPresentationTimeStamp(buffer), timescale: 1_000_000_000, method: .default
        )
        onShot?(Shot(pixels: pixels, time: time.value, turn: turning.degrees))
    }
}

/// How the phone is held.
private final class Turning: @unchecked Sendable {
    private let lock = NSLock()
    private var value = 90
    private var coordinator: NSObject?
    private var observation: NSKeyValueObservation?
    private var front = false

    var degrees: Int { lock.withLock { value } }

    private func set(_ degrees: Int) { lock.withLock { value = degrees } }

    func follow(_ device: AVCaptureDevice, front: Bool) {
        DispatchQueue.main.async { [self] in
            self.front = front
            if #available(iOS 17, *) {
                let coordinator = AVCaptureDevice.RotationCoordinator(device: device, previewLayer: nil)
                self.coordinator = coordinator
                observation = coordinator.observe(
                    \.videoRotationAngleForHorizonLevelCapture, options: [.initial, .new]
                ) { [weak self] coordinator, _ in
                    self?.set(Int(coordinator.videoRotationAngleForHorizonLevelCapture.rounded()) % 360)
                }
            } else {
                NotificationCenter.default.removeObserver(self)
                NotificationCenter.default.addObserver(
                    self, selector: #selector(look), name: UIDevice.orientationDidChangeNotification, object: nil
                )
                MainActor.assumeIsolated { look() }
            }
        }
    }

    /// Before iOS 17: as the screen is turned.
    @MainActor @objc private func look() {
        switch UIApplication.shared.screenOrientation {
        case .portraitUpsideDown: set(270)
        case .landscapeRight: set(front ? 180 : 0)
        case .landscapeLeft: set(front ? 0 : 180)
        default: set(90)
        }
    }
}

extension UIApplication {
    @MainActor var screenOrientation: UIInterfaceOrientation {
        connectedScenes.lazy.compactMap { $0 as? UIWindowScene }.first?.interfaceOrientation ?? .portrait
    }
}
