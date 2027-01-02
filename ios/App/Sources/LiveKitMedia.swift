import Foundation
import LiveKit
import RobotKit

/// Publishes the camera and the microphone, with the rules of client_media.py.
@RobotActor final class LiveKitMedia: Media {
    private(set) var state = MediaState() { didSet { if state != oldValue { onState?(state) } } }
    private(set) var frames = 0

    private let camera: PhoneCamera
    private let label: @Sendable () -> String
    private nonisolated(unsafe) var onState: (@Sendable (MediaState) -> Void)?
    private let wake = Pause()
    private var policy = StreamPolicy()
    private var heatSteps = 0
    private var microphoneWanted = false
    private var restartWanted = false
    private var soundRestartWanted = false

    private var video: LocalVideoTrack?
    private var videoPublication: LocalTrackPublication?
    private var audio: LocalAudioTrack?
    private var audioPublication: LocalTrackPublication?
    /// The choice of the website.
    private var published: Picture?
    /// What the camera does now, smaller when the phone is hot.
    private var captured: Picture?
    private var delivery = Delivery(now: 0)
    private var problem: String?
    private var ended: String?

    nonisolated init(
        camera: PhoneCamera, label: @escaping @Sendable () -> String, onState: @escaping @Sendable (MediaState) -> Void
    ) {
        self.camera = camera
        self.label = label
        self.onState = onState
    }

    func setPolicy(_ policy: StreamPolicy) {
        self.policy = policy
        wake.end()
    }

    func useMicrophone(_ on: Bool) {
        microphoneWanted = on
        if !on { state.microphoneProblem = nil }
        wake.end()
    }

    func setHeat(_ steps: Int) {
        heatSteps = steps
        wake.end()
    }

    func restart() {
        restartWanted = true
        wake.end()
    }

    /// A call has used the microphone in the meantime.
    func restartSound() {
        soundRestartWanted = true
        wake.end()
    }

    func report() -> CameraReport {
        let picture = captured ?? Picture(policy).cooler(heatSteps)
        let upright = camera.upright
        return CameraReport(
            label: label(), state: state.camera,
            width: upright ? picture.height : picture.width, height: upright ? picture.width : picture.height,
            targetFps: picture.fps, fps: state.camera == .live ? delivery.fps : nil, paused: state.resting,
            error: state.problem
        )
    }

    // MARK: Connection

    func run(url: String, token: String) async {
        let listener = Listener { [weak self] reason in
            Task { @RobotActor in
                if let reason { self?.ended = reason }
                self?.wake.end()
            }
        }
        let room = Room(
            delegate: listener, connectOptions: ConnectOptions(autoSubscribe: false),
            roomOptions: RoomOptions(suspendLocalVideoTracksInBackground: false)
        )
        ended = nil
        await withTaskCancellationHandler {
            do {
                try await room.connect(url: url, token: token)
                if problem != nil { RobotLog.info("The video server is reachable again") }
                problem = nil
                state.problem = nil
                state.connected = true
                await work(room)
            } catch {
                if !Task.isCancelled { say(Texts.videoUnreachable) }
            }
        } onCancel: {
            Task { await room.disconnect() }
        }
        // In a task of its own, because this one may have been cancelled.
        await Task {
            await unpublishVideo(room)
            await unpublishAudio(room)
            await room.disconnect()
        }.value
        var rest = MediaState()
        rest.problem = problem
        rest.microphoneProblem = state.microphoneProblem
        state = rest
        withExtendedLifetime(listener) {}
    }

    private func say(_ text: String) {
        if text != problem { RobotLog.warn(text) }
        problem = text
    }

    private func work(_ room: Room) async {
        var rest = RestTimer(now: monotonicSeconds())
        var videoRetryAt = 0.0
        var videoRetry = 2.0
        var audioRetryAt = 0.0
        while !Task.isCancelled {
            if let ended { return say(ended) }
            let viewers = countViewers(room.remoteParticipants.keys.map(\.stringValue))
            var resting = rest.shouldRest(
                watched: viewers > 0 || room.isRecording, efficiencyMode: policy.efficiencyMode, now: monotonicSeconds()
            )
            // A camera that does not work keeps trying, so that the owner sees when it does.
            if resting, !state.resting, state.camera != .live { resting = false }
            if resting != state.resting {
                RobotLog.info(resting ? "Nobody is watching, the video rests" : "The video starts again")
            }
            state.viewers = viewers
            state.resting = resting

            if restartWanted {
                restartWanted = false
                videoRetryAt = 0
                await unpublishVideo(room)
                camera.restart()
            }
            let picture = Picture(policy)
            if video != nil, resting || picture != published { await unpublishVideo(room) }
            if resting {
                setCamera(.off, nil)
            } else if video != nil {
                feed(picture)
                await checkDelivery()
            } else if monotonicSeconds() >= videoRetryAt {
                setCamera(.starting, state.problem)
                if await publishVideo(room, picture) {
                    videoRetry = 2
                } else {
                    setCamera(.error, camera.problem ?? Texts.videoRefused)
                    videoRetryAt = monotonicSeconds() + videoRetry
                    videoRetry = min(videoRetry * 2, 30)
                }
            }

            let listen = microphoneWanted && !resting
            if !listen || soundRestartWanted { await unpublishAudio(room) }
            soundRestartWanted = false
            if listen, audio == nil, monotonicSeconds() >= audioRetryAt, await !publishAudio(room) {
                audioRetryAt = monotonicSeconds() + 10
            }
            await wake.wait(1)
        }
    }

    // MARK: Camera

    private func setCamera(_ camera: CameraState, _ problem: String?) {
        state.camera = camera
        state.problem = problem
    }

    private func publishVideo(_ room: Room, _ picture: Picture) async -> Bool {
        let track = await LocalVideoTrack.createBufferTrack(
            name: "camera", source: .camera,
            options: BufferCaptureOptions(
                dimensions: Dimensions(width: Int32(picture.width), height: Int32(picture.height)), fps: picture.fps
            ),
            reportStatistics: true
        )
        video = track
        published = picture
        delivery = Delivery(now: monotonicSeconds())
        feed(picture) // the library waits for the first picture
        let options = VideoPublishOptions(
            name: "camera", encoding: VideoEncoding(maxBitrate: picture.kbps * 1000, maxFps: picture.fps),
            simulcast: false, preferredCodec: .h264
        )
        videoPublication = await within(15) { try await room.localParticipant.publish(videoTrack: track, options: options) }
        if videoPublication == nil { await unpublishVideo(room) }
        return videoPublication != nil
    }

    /// Smaller pictures when the phone is hot, without publishing again.
    private func feed(_ picture: Picture) {
        let wanted = picture.cooler(heatSteps)
        guard wanted != captured, let capturer = video?.capturer as? BufferCapturer else { return }
        captured = wanted
        delivery.excuse(now: monotonicSeconds())
        camera.startVideo(wanted) { shot in
            capturer.capture(shot.pixels, timeStampNs: shot.time, rotation: VideoRotation(rawValue: shot.turn) ?? ._0)
        }
    }

    private func unpublishVideo(_ room: Room) async {
        guard let track = video else { return }
        camera.stopVideo()
        video = nil
        published = nil
        captured = nil
        let publication = videoPublication
        videoPublication = nil
        if let publication { try? await room.localParticipant.unpublish(publication: publication) }
        try? await track.stop()
    }

    /// See whether pictures leave. After a longer outage a connection can stay stuck.
    private func checkDelivery() async {
        let sent = video?.statistics?.outboundRtpStream.first
        let now = monotonicSeconds()
        let wasLive = state.camera == .live
        let verdict = delivery.update(packets: Int(sent?.packetsSent ?? 0), framesSent: Int(sent?.framesSent ?? 0), now: now)
        frames += delivery.newFrames
        if let problem = camera.problem {
            delivery.excuse(now: now)
            return setCamera(.error, problem)
        }
        switch verdict {
        case .waiting: break
        case .blocked: setCamera(.error, Texts.videoBlocked)
        case .stuck: ended = Texts.videoStuck
        case .live:
            setCamera(.live, nil)
            if !wasLive, let captured {
                let encoder = sent?.encoderImplementation ?? "H.264"
                RobotLog.info("The camera is live: \(captured.width)x\(captured.height), \(encoder)")
            }
        }
    }

    // MARK: Microphone

    private func publishAudio(_ room: Room) async -> Bool {
        // The phone only listens, so there is no echo to remove.
        let track = await LocalAudioTrack.createTrack(name: "microphone", options: AudioCaptureOptions(
            echoCancellation: false, autoGainControl: true, noiseSuppression: true
        ))
        audio = track
        let options = AudioPublishOptions(name: "microphone")
        audioPublication = await within(15) { try await room.localParticipant.publish(audioTrack: track, options: options) }
        let done = audioPublication != nil
        if done { RobotLog.info("The microphone is live") } else { await unpublishAudio(room) }
        state.microphoneProblem = done ? nil : Texts.microphoneFailed
        return done
    }

    private func unpublishAudio(_ room: Room) async {
        guard let track = audio else { return }
        audio = nil
        let publication = audioPublication
        audioPublication = nil
        if let publication { try? await room.localParticipant.unpublish(publication: publication) }
        try? await track.stop()
    }

    /// Nil if it failed or took too long.
    private func within<T: Sendable>(_ seconds: Double, _ work: @escaping @Sendable () async throws -> T) async -> T? {
        let task = Task { try? await work() }
        defer { task.cancel() }
        return await value(of: task, within: seconds) ?? nil
    }
}

/// Events of the room. The reason is set when the connection has ended.
private final class Listener: NSObject, RoomDelegate, @unchecked Sendable {
    private let onEvent: @Sendable (String?) -> Void

    init(_ onEvent: @escaping @Sendable (String?) -> Void) {
        self.onEvent = onEvent
    }

    func room(_: Room, didDisconnectWithError error: LiveKitError?) {
        onEvent(error?.type == .duplicateIdentity ? Texts.videoTwice : Texts.videoLost)
    }

    func room(_: Room, participantDidConnect _: RemoteParticipant) { onEvent(nil) }
    func room(_: Room, participantDidDisconnect _: RemoteParticipant) { onEvent(nil) }
    func room(_: Room, didUpdateIsRecording _: Bool) { onEvent(nil) }
}
