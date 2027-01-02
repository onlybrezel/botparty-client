import RobotKit
import SwiftUI

/// What the main screen leads to.
enum Page: Hashable {
    case settings, board, newCode, licences
}

struct MainScreen: View {
    @ObservedObject var robot: Robot
    let cameraAllowed: Bool
    let actions: Actions

    private var view: RobotView { robot.view }

    var body: some View {
        GeometryReader { space in
            if space.size.width > space.size.height {
                HStack(spacing: 0) {
                    picture.ignoresSafeArea(edges: [.vertical, .leading])
                    VStack(spacing: 0) {
                        header
                        ScrollView { panel }.frame(maxHeight: .infinity)
                        BottomBar(robot: robot, start: actions.start)
                    }
                    .frame(width: min(max(space.size.width * 0.44, 290), 380))
                }
            } else {
                VStack(spacing: 0) {
                    header
                    picture
                    HuggingScroll(limit: space.size.height * 0.46) { panel }
                    BottomBar(robot: robot, start: actions.start)
                }
            }
        }
        .foregroundStyle(Palette.text)
        .background(Palette.background.ignoresSafeArea())
        .toolbar(.hidden, for: .navigationBar)
    }

    private var header: some View {
        HStack(spacing: 12) {
            Face(mood: view.mood, size: 42)
            VStack(alignment: .leading, spacing: 0) {
                Text(robot.settings.robotName.isEmpty ? Texts.yourRobot : robot.settings.robotName).heading().lineLimit(2)
                Text(statusLine(view)).font(.small).foregroundStyle(statusColor)
                    .accessibilityIdentifier("status").accessibilityAddTraits(.updatesFrequently)
            }
            Spacer(minLength: 0)
            NavigationLink(value: Page.settings) {
                Image(systemName: "gearshape").font(.system(size: 21)).foregroundStyle(Palette.quiet)
                    .frame(width: 48, height: 48).contentShape(Rectangle())
            }
            .accessibilityLabel(Texts.settings)
        }
        .padding(EdgeInsets(top: 6, leading: 16, bottom: 8, trailing: 6))
    }

    private var statusColor: Color {
        switch view.mood {
        case .asleep: Palette.quiet
        case .stopped: Palette.dangerText
        case .awake: Palette.online
        case .waking: Palette.warning
        }
    }

    private var picture: some View {
        ZStack {
            Palette.card
            if !cameraAllowed {
                Placeholder(title: Texts.cameraNeeded, text: Texts.cameraNeededText) {
                    Button(Texts.allowCamera, action: actions.allowCamera).bigButton(wide: false)
                }
            } else if view.running, view.media.resting {
                Placeholder(title: Texts.resting, text: Texts.restingText) { EmptyView() }
            } else {
                if !robot.dark { Color.clear.overlay(CameraPreview(camera: robot.camera)).clipped() }
                if let problem = view.cameraProblem {
                    Palette.card
                    Placeholder(title: Texts.noPicture, text: problem) { EmptyView() }
                }
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private var panel: some View {
        VStack(spacing: 10) {
            if let note = view.note {
                NoticeBox(title: note.title, text: note.text, color: Palette.link) {
                    Button(Texts.hide, action: robot.hideNote).bigButton(.notice, height: 48, wide: false)
                }
            }
            if view.running, view.client.emergency {
                NoticeBox(title: Texts.stoppedTitle, text: Texts.stoppedText, color: Palette.danger) {
                    Button(Texts.openRobotPage, action: actions.openPage).bigButton(.notice, height: 48, wide: false)
                }
            }
            ForEach(problems(view), id: \.title) { problem in
                NoticeBox(title: problem.title, text: problem.next, color: Palette.warning) {
                    switch problem.fix {
                    case .newCode:
                        NavigationLink(Texts.enterNewCode, value: Page.newCode).bigButton(.notice, height: 48, wide: false)
                    case .phoneSettings:
                        Button(Texts.openPhoneSettings, action: actions.openPhoneSettings)
                            .bigButton(.notice, height: 48, wide: false)
                    case nil: EmptyView()
                    }
                }
            }
            tiles
            boardRow
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 12)
    }

    private var tiles: some View {
        let front = robot.settings.frontCamera, microphone = robot.settings.microphone
        return Tiles {
            Button { robot.change { $0.frontCamera.toggle() } } label: {
                Tile(icon: "arrow.triangle.2.circlepath.camera", label: front ? Texts.frontCamera : Texts.rearCamera)
            }
            .accessibilityHint(front ? Texts.useRearCamera : Texts.useFrontCamera)
            Button { actions.microphone(!microphone) } label: {
                Tile(icon: microphone ? "mic" : "mic.slash", label: microphone ? Texts.microphoneOn : Texts.microphoneOff,
                     active: microphone)
            }
            if view.running {
                Button { robot.dark = true } label: { Tile(icon: "moon", label: Texts.darkScreen) }
            }
        }
        .buttonStyle(.plain)
    }

    private var boardRow: some View {
        let line = boardLine(view.board)
        return NavigationLink(value: Page.board) {
            HStack(spacing: 12) {
                Image(systemName: "cpu").font(.system(size: 21))
                    .foregroundStyle(view.board.isReady ? Palette.online : Palette.quiet).accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 0) {
                    Text(line.name).font(.strong)
                    Text(line.state).font(.small).foregroundStyle(Palette.quiet)
                }
                .multilineTextAlignment(.leading)
                Spacer(minLength: 0)
                Image(systemName: "chevron.right").font(.system(size: 14, weight: .semibold)).foregroundStyle(Palette.quiet)
                    .accessibilityHidden(true)
            }
            .card()
        }
        .buttonStyle(.plain)
        .accessibilityIdentifier("board")
    }
}

/// What the main screen cannot do alone.
struct Actions {
    let start: () -> Void
    let microphone: (Bool) -> Void
    let allowCamera: () -> Void
    let openPage: () -> Void
    let openPhoneSettings: () -> Void
}

private struct Placeholder<Action: View>: View {
    let title: String
    let text: String
    @ViewBuilder let action: Action

    var body: some View {
        ViewThatFits(in: .vertical) {
            content
            ScrollView { content }
        }
    }

    private var content: some View {
        VStack(spacing: 6) {
            Text(title).font(.strong)
            Text(text).font(.small).foregroundStyle(Palette.quiet)
            action.padding(.top, 8)
        }
        .multilineTextAlignment(.center)
        .frame(maxWidth: 340)
        .padding(20)
    }
}

/// Side by side, or below each other when the text is large.
private struct Tiles<Content: View>: View {
    @ViewBuilder let content: Content
    @Environment(\.dynamicTypeSize) private var size

    var body: some View {
        if size.isAccessibilitySize {
            VStack(spacing: 10) { content }
        } else {
            HStack(spacing: 10) { content }.fixedSize(horizontal: false, vertical: true)
        }
    }
}

private struct Tile: View {
    let icon: String
    let label: String
    var active = false
    @Environment(\.dynamicTypeSize) private var size

    var body: some View {
        let layout = size.isAccessibilitySize
            ? AnyLayout(HStackLayout(spacing: 12)) : AnyLayout(VStackLayout(alignment: .leading, spacing: 6))
        layout {
            Image(systemName: icon).font(.system(size: 19)).frame(width: 26, height: 24, alignment: .leading)
                .accessibilityHidden(true)
            if size.isAccessibilitySize {
                Text(label).font(.small).multilineTextAlignment(.leading)
            } else {
                // One word in each line, a little smaller where a long one does not fit.
                Text(label.replacingOccurrences(of: " ", with: "\n")).font(.small).lineLimit(2).minimumScaleFactor(0.6)
                    .multilineTextAlignment(.leading).accessibilityLabel(label)
            }
        }
        .foregroundStyle(active ? Palette.onSecondary : Palette.text)
        .frame(maxHeight: .infinity, alignment: .topLeading)
        .card(active ? Palette.secondary : Palette.card)
    }
}

/// Always on the screen while the robot runs, also in the settings.
struct BottomBar: View {
    @ObservedObject var robot: Robot
    var start: (() -> Void)?

    var body: some View {
        Group {
            if robot.view.running {
                // One above the other when large letters need the width.
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: 10) {
                        switchOff.bigButton(.quiet, height: 60, wide: false)
                        emergencyStop
                    }
                    .fixedSize(horizontal: false, vertical: true)
                    VStack(spacing: 8) {
                        emergencyStop
                        switchOff.bigButton(.quiet)
                    }
                    .fixedSize(horizontal: false, vertical: true)
                }
            } else if let start {
                Button(Texts.start, action: start).bigButton(height: 60)
            }
        }
        .padding(EdgeInsets(top: 4, leading: 16, bottom: 10, trailing: 16))
        .frame(maxWidth: 592)
        .frame(maxWidth: .infinity)
        .background(Palette.background.ignoresSafeArea())
    }

    private var switchOff: some View {
        Button(Texts.switchOff) { Task { await robot.stop() } }
    }

    private var emergencyStop: some View {
        let stopped = robot.view.client.emergency
        return Button(action: robot.emergencyStop) {
            // Keeps its size, so that no button moves under the finger.
            Text(Texts.emergencyStop).hidden().overlay { Text(stopped ? Texts.stopped : Texts.emergencyStop) }
        }
        .bigButton(.danger, height: 60)
        .disabled(stopped)
    }
}

/// Black, so that the phone stays cool and the battery lasts. The robot goes on.
struct DarkScreen: View {
    @ObservedObject var robot: Robot

    var body: some View {
        ZStack {
            Color.black.ignoresSafeArea().contentShape(Rectangle()).onTapGesture { robot.dark = false }
                .accessibilityHidden(true)
            VStack(spacing: 6) {
                Text(statusLine(robot.view)).font(.strong)
                Button(Texts.darkScreenText) { robot.dark = false }.font(.small).buttonStyle(.plain)
                Spacer()
                Button(robot.view.client.emergency ? Texts.stopped : Texts.emergencyStop, action: robot.emergencyStop)
                    .font(.strong)
                    .frame(maxWidth: .infinity, minHeight: 72)
                    .overlay(corner.strokeBorder(Color(white: 0.45), lineWidth: 1.5))
                    .contentShape(corner)
                    .buttonStyle(.plain)
                    .disabled(robot.view.client.emergency)
            }
            .foregroundStyle(Color(white: 0.62))
            .frame(maxWidth: 480)
            .padding(24)
        }
        .statusBarHidden()
        .persistentSystemOverlays(.hidden)
    }
}
