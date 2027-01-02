import AVFoundation
import RobotKit
import SwiftUI

/// Decides which screen is shown and asks what has to be asked.
struct Root: View {
    @ObservedObject var robot: Robot
    @State private var path: [Page] = []
    @State private var scanning = false
    @State private var busy = false
    @State private var failure: String?
    @State private var question: Connection?
    /// What the phone does not allow.
    @State private var denied: String?
    @State private var cameraAllowed = PhoneCamera.allowed
    @Environment(\.openURL) private var openURL
    @Environment(\.scenePhase) private var phase

    var body: some View {
        ZStack {
            if robot.connected {
                NavigationStack(path: $path) {
                    MainScreen(robot: robot, cameraAllowed: cameraAllowed, actions: Actions(
                        start: start, microphone: microphone, allowCamera: { allow(.video, Texts.cameraDenied) {} },
                        openPage: openPage, openPhoneSettings: openPhoneSettings
                    ))
                    .navigationDestination(for: Page.self) { page in
                        content(page).safeAreaInset(edge: .bottom, spacing: 0) {
                            if robot.view.running { BottomBar(robot: robot) }
                        }
                    }
                }
                .tint(Palette.link)
            } else {
                setup(again: false)
            }
            if robot.dark { DarkScreen(robot: robot) }
        }
        .fullScreenCover(isPresented: $scanning) {
            ScanScreen(camera: robot.camera, onFound: scanned) { scanning = false }
        }
        .alert(Texts.linkTitle, isPresented: isSet($question), presenting: question) { link in
            Button(Texts.connect) { connect(link) }
            Button(Texts.cancel, role: .cancel) {}
        } message: { link in
            Text([
                link.server == defaultServer ? nil : Texts.linkServer(link.server),
                robot.connected ? Texts.linkReplaces : nil,
                Texts.linkText,
            ].compactMap { $0 }.joined(separator: "\n\n"))
        }
        .alert(denied ?? "", isPresented: isSet($denied)) {
            Button(Texts.openPhoneSettings, action: openPhoneSettings)
            Button(Texts.cancel, role: .cancel) {}
        } message: { Text(Texts.deniedText) }
        // Any app and any web page can open such a link, so it never connects without asking.
        .onOpenURL { question = Connection(link: $0.absoluteString, allowInsecure: allowInsecure) }
        .onChange(of: phase) { _ in cameraAllowed = PhoneCamera.allowed }
    }

    @ViewBuilder private func content(_ page: Page) -> some View {
        switch page {
        case .board: BoardScreen(robot: robot, openPhoneSettings: openPhoneSettings)
        case .settings: SettingsScreen(robot: robot, openPage: openPage, forget: forget)
        case .licences: LicencesScreen()
        case .newCode: setup(again: true)
        }
    }

    private func setup(again: Bool) -> some View {
        SetupScreen(again: again, busy: busy, failure: failure, scan: scan, connect: connect)
            .onDisappear { failure = nil }
    }

    private func isSet<T>(_ value: Binding<T?>) -> Binding<Bool> {
        Binding(get: { value.wrappedValue != nil }, set: { if !$0 { value.wrappedValue = nil } })
    }

    // MARK: Connection

    private func scan() { allow(.video, Texts.cameraDenied) { scanning = true } }

    private func scanned(_ connection: Connection) {
        scanning = false
        if connection.server == defaultServer, !robot.connected { return connect(connection) }
        // The question cannot appear while the scanner is still closing.
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.6) { question = connection }
    }

    private func connect(_ connection: Connection) {
        guard !busy else { return }
        busy = true
        failure = nil
        Task {
            failure = await robot.connect(connection)
            busy = false
            if failure == nil {
                path = []
            } else if robot.connected, path.last != .newCode {
                path = [.newCode] // after a link, to show what went wrong
            }
        }
    }

    private func forget() {
        Task {
            await robot.forgetConnection()
            path = []
        }
    }

    // MARK: Robot

    private func start() { allow(.video, Texts.cameraDenied) { Task { await robot.start() } } }

    private func microphone(_ on: Bool) {
        if !on { return robot.change { $0.microphone = false } }
        allow(.audio, Texts.microphoneDenied) { robot.change { $0.microphone = true } }
    }

    private func openPage() { if let url = robot.pageURL { openURL(url) } }

    private func openPhoneSettings() {
        if let url = URL(string: UIApplication.openSettingsURLString) { openURL(url) }
    }

    /// Asks only when it is needed. iOS shows its question once, later only its settings help.
    private func allow(_ media: AVMediaType, _ refusal: String, _ next: @escaping () -> Void) {
        #if SIMULATION
        if PhoneCamera.allowed { next() } else { denied = refusal }
        #else
        switch AVCaptureDevice.authorizationStatus(for: media) {
        case .authorized: next()
        case .notDetermined:
            AVCaptureDevice.requestAccess(for: media) { granted in
                DispatchQueue.main.async {
                    cameraAllowed = PhoneCamera.allowed
                    if granted { next() }
                }
            }
        default: denied = refusal
        }
        #endif
    }
}
