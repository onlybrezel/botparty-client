import RobotKit
import SwiftUI

/// Connects the phone to a robot from the dashboard.
struct SetupScreen: View {
    /// The phone is connected to a robot already.
    let again: Bool
    let busy: Bool
    let failure: String?
    let scan: () -> Void
    let connect: (Connection) -> Void

    @State private var code = "" // not kept anywhere, it is a secret
    @State private var otherServer = false
    @State private var server = ""
    @State private var mistake: String?

    var body: some View {
        ScrollViewReader { page in
            ScrollView { form }
                .onChange(of: mistake ?? failure) { problem in
                    guard problem != nil else { return }
                    DispatchQueue.main.async { withAnimation { page.scrollTo(Self.end, anchor: .bottom) } }
                }
        }
        .scrollDismissesKeyboard(.interactively)
        // Nothing may run into the clock.
        .overlay(alignment: .top) { Color.clear.frame(height: 0).background(Palette.background, ignoresSafeAreaEdges: .top) }
        .foregroundStyle(Palette.text)
        .background(Palette.background.ignoresSafeArea())
        .navigationTitle(again ? Texts.newCodeTitle : "")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar(again ? .visible : .hidden, for: .navigationBar)
    }

    private static let end = "end"

    private var form: some View {
        VStack(alignment: .leading, spacing: 0) {
            if !again {
                Face(mood: .awake, size: 84).padding(.bottom, 16)
                Text(Texts.setupTitle).font(.title).accessibilityAddTraits(.isHeader).padding(.bottom, 8)
            }
            Text(Texts.setupText).font(.normal).foregroundStyle(Palette.quiet).padding(.bottom, 22)
            Button(Texts.scan, action: scan).bigButton().disabled(busy).padding(.bottom, 24)
            field(Texts.code, SecretField(text: $code, label: Texts.code, onDone: send))
            if otherServer {
                field(Texts.server, TextField(Texts.serverHint, text: $server).keyboardType(.URL).onSubmit(send)
                    .accessibilityLabel(Texts.server))
                    .padding(.top, 14)
            }
            if let problem = mistake ?? failure {
                NoticeBox(title: Texts.notConnected, text: problem, color: Palette.danger).padding(.top, 12)
            }
            Button(busy ? Texts.connecting : Texts.connect, action: send).bigButton(.quiet)
                .disabled(busy || code.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                .padding(.top, 14)
            if !otherServer {
                Button(Texts.otherServer) { otherServer = true }
                    .font(.strong).foregroundStyle(Palette.link).frame(minHeight: 48).buttonStyle(.plain)
            }
        }
        .frame(maxWidth: 480, alignment: .leading)
        .padding(.horizontal, 20)
        .padding(.vertical, again ? 12 : 28)
        .frame(maxWidth: .infinity)
        .id(Self.end)
    }

    private func field(_ label: String, _ input: some View) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(label).font(.strong).accessibilityHidden(true)
            input
                .font(.normal)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                .padding(.horizontal, 14)
                .frame(minHeight: 52)
                .background(Palette.card)
                .overlay(corner.strokeBorder(Palette.controlBorder))
                .clipShape(corner)
        }
    }

    private func send() {
        let clean = cleanCode(code)
        let address = otherServer ? cleanServer(server, allowInsecure: allowInsecure) : defaultServer
        mistake = clean == nil ? Texts.codeMissing : address == nil ? Texts.serverMissing : nil
        if let clean, let address { connect(Connection(server: address, code: clean)) }
    }
}

/// Readable while typing, but the keyboard learns nothing from it.
private struct SecretField: View {
    @Binding var text: String
    let label: String
    let onDone: () -> Void

    var body: some View {
        TextField("", text: $text)
            .keyboardType(.asciiCapable)
            .textContentType(.oneTimeCode)
            .submitLabel(.done)
            .onSubmit(onDone)
            .privacySensitive()
            .accessibilityLabel(label)
    }
}

struct ScanScreen: View {
    let camera: PhoneCamera
    let onFound: (Connection) -> Void
    let onBack: () -> Void
    @State private var other = false

    var body: some View {
        ZStack {
            Color.black
            CameraPreview(camera: camera, scanning: true)
            GeometryReader { space in
                let side = min(space.size.width, space.size.height) * 0.62
                RoundedRectangle(cornerRadius: 20, style: .continuous).stroke(.white, lineWidth: 3)
                    .frame(width: side, height: side)
                    .position(x: space.size.width / 2, y: space.size.height / 2)
            }
            .accessibilityHidden(true)
        }
        .ignoresSafeArea()
        .overlay(alignment: .topLeading) {
            Button(action: onBack) {
                Image(systemName: "xmark").font(.system(size: 18, weight: .semibold)).foregroundStyle(.white)
                    .frame(width: 48, height: 48).background(.black.opacity(0.6)).clipShape(corner)
            }
            .accessibilityLabel(Texts.back)
            .padding(12)
        }
        .overlay(alignment: .bottom) {
            Text(other ? Texts.scanOther : Texts.scanText)
                .font(.normal).foregroundStyle(.white).multilineTextAlignment(.center)
                .frame(maxWidth: 420).padding(16).frame(maxWidth: .infinity)
                .background(Color.black.opacity(0.7).ignoresSafeArea())
        }
        .onAppear {
            var done = false
            camera.scan { text in
                let connection = Connection(link: text, allowInsecure: allowInsecure)
                DispatchQueue.main.async {
                    guard !done else { return }
                    if let connection {
                        done = true
                        onFound(connection)
                    } else if !other {
                        other = true
                        UIAccessibility.post(notification: .announcement, argument: Texts.scanOther)
                    }
                }
            }
        }
        .onDisappear { camera.scan(nil) }
    }
}
