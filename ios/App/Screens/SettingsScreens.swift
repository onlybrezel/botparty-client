import RobotKit
import SwiftUI

/// How the board is connected.
struct BoardScreen: View {
    @ObservedObject var robot: Robot
    let openPhoneSettings: () -> Void
    @StateObject private var search = BoardSearch()

    var body: some View {
        let line = boardLine(robot.view.board)
        let picked = robot.settings.board
        PageScroll(title: Texts.board) {
            PageSection(title: line.name) { Text(line.state).font(.normal).foregroundStyle(Palette.quiet) }
            PageSection(title: Texts.bluetooth) {
                Text(Texts.bluetoothText).font(.normal).foregroundStyle(Palette.quiet)
                if let picked {
                    row(picked, Texts.forgetBoard) { robot.change { $0.board = nil } }
                }
                ForEach(search.found.filter { $0.id != picked?.id }) { board in
                    row(board, Texts.use) {
                        search.stop()
                        let name = board.name.isEmpty ? Texts.namelessBoard : board.name
                        robot.change { $0.board = PickedBoard(id: board.id, name: name) }
                    }
                }
                state
                if search.phase != .searching {
                    Button(searchLabel(picked != nil), action: search.start).bigButton(.quiet)
                }
            }
        }
        .onDisappear(perform: search.stop)
    }

    private func searchLabel(_ picked: Bool) -> String {
        search.phase == .idle ? picked ? Texts.findOtherBoard : Texts.findBoard : Texts.searchAgain
    }

    @ViewBuilder private var state: some View {
        switch search.phase {
        case .idle: EmptyView()
        case .searching:
            HStack(spacing: 10) {
                ProgressView()
                Text(Texts.searching).font(.normal).foregroundStyle(Palette.quiet)
            }
            .frame(minHeight: 52)
        case .finished:
            if search.found.isEmpty {
                NoticeBox(title: Texts.nothingFound, text: Texts.nothingFoundText, color: Palette.warning)
            }
        case .off: NoticeBox(title: Texts.nothingFound, text: Texts.bluetoothOff, color: Palette.warning)
        case .impossible: NoticeBox(title: Texts.nothingFound, text: Texts.noBluetooth, color: Palette.warning)
        case .notAllowed:
            NoticeBox(title: Texts.bluetoothDenied, text: Texts.deniedText, color: Palette.warning) {
                Button(Texts.openPhoneSettings, action: openPhoneSettings).bigButton(.quiet, height: 48, wide: false)
            }
        }
    }

    /// A board with the one thing that can be done with it.
    private func row(_ board: PickedBoard, _ action: String, _ onTap: @escaping () -> Void) -> some View {
        Button(action: onTap) {
            HStack(spacing: 12) {
                Image(systemName: "cpu").font(.system(size: 21)).foregroundStyle(Palette.quiet).accessibilityHidden(true)
                Text(board.name.isEmpty ? Texts.namelessBoard : board.name).font(.strong).multilineTextAlignment(.leading)
                Spacer(minLength: 0)
                Text(action).font(.strong).foregroundStyle(Palette.link)
            }
            .frame(minHeight: 28)
            .card()
        }
        .buttonStyle(.plain)
    }
}

struct SettingsScreen: View {
    @ObservedObject var robot: Robot
    let openPage: () -> Void
    let forget: () -> Void
    @State private var asking = false

    var body: some View {
        PageScroll(title: Texts.settings) {
            PageSection(title: Texts.picture) {
                Text(Texts.pictureText).font(.normal).foregroundStyle(Palette.quiet)
                Picker(Texts.picture, selection: Binding(
                    get: { robot.settings.turn }, set: { turn in robot.change { $0.turn = turn } }
                )) {
                    ForEach([0, 90, 180, 270], id: \.self) { Text(Texts.degrees($0)) }
                }
                .pickerStyle(.segmented)
                .frame(minHeight: 44)
            }
            PageSection(title: robot.settings.robotName.isEmpty ? Texts.robot : robot.settings.robotName) {
                Button(Texts.openRobotPage, action: openPage).bigButton(.quiet)
                NavigationLink(Texts.enterNewCode, value: Page.newCode).bigButton(.quiet)
                Button(Texts.forgetRobot) { asking = true }.bigButton(.quiet)
            }
            PageSection(title: Texts.version(appVersion)) {
                NavigationLink(Texts.licences, value: Page.licences)
                    .font(.strong).foregroundStyle(Palette.link).frame(minHeight: 44).buttonStyle(.plain)
            }
        }
        .alert(Texts.forgetRobotTitle, isPresented: $asking) {
            Button(Texts.disconnect, role: .destructive, action: forget)
            Button(Texts.cancel, role: .cancel) {}
        } message: { Text(Texts.forgetRobotText) }
    }
}

struct LicencesScreen: View {
    @State private var texts: [(name: String, text: String)] = []

    var body: some View {
        PageScroll(title: Texts.licences) {
            LazyVStack(alignment: .leading, spacing: 28) {
                ForEach(texts, id: \.name) { licence in
                    PageSection(title: licence.name) { Text(licence.text).font(.small) }
                }
            }
        }
        .task {
            let files = Bundle.main.urls(forResourcesWithExtension: "txt", subdirectory: "Licences") ?? []
            texts = files.sorted { $0.lastPathComponent < $1.lastPathComponent }.compactMap { file in
                (try? String(contentsOf: file, encoding: .utf8)).map { (file.deletingPathExtension().lastPathComponent, unwrapped($0)) }
            }
        }
    }
}
