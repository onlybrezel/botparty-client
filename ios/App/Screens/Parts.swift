import RobotKit
import SwiftUI

struct BigButton: ButtonStyle {
    enum Kind {
        case primary, quiet, danger, notice
    }

    var kind = Kind.primary
    var height: CGFloat = 52
    var wide = true
    @Environment(\.isEnabled) private var enabled

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.strong)
            .multilineTextAlignment(.center)
            .foregroundStyle(ink)
            .padding(.horizontal, 16)
            .padding(.vertical, 10)
            .frame(maxWidth: wide ? .infinity : nil, minHeight: height)
            .background(enabled ? fill : Palette.muted)
            .overlay(Color.black.opacity(configuration.isPressed ? 0.18 : 0))
            .clipShape(corner)
            .contentShape(corner)
    }

    private var fill: Color {
        switch kind {
        case .primary: Palette.primary
        case .quiet: Palette.muted
        case .danger: Palette.danger
        case .notice: Palette.background
        }
    }

    private var ink: Color { !enabled ? Palette.quiet : kind == .quiet || kind == .notice ? Palette.text : .white }
}

extension View {
    func bigButton(_ kind: BigButton.Kind = .primary, height: CGFloat = 52, wide: Bool = true) -> some View {
        buttonStyle(BigButton(kind: kind, height: height, wide: wide))
    }

    func heading() -> some View { font(.heading).accessibilityAddTraits(.isHeader) }

    /// A box that can be tapped as a whole.
    func card(_ fill: Color = Palette.card) -> some View {
        frame(maxWidth: .infinity, alignment: .leading).padding(12).background(fill).clipShape(corner).contentShape(corner)
    }
}

/// A problem with what helps. Read aloud when it appears.
struct NoticeBox<Action: View>: View {
    let title: String
    let text: String
    let color: Color
    @ViewBuilder var action: Action

    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            VStack(alignment: .leading, spacing: 3) {
                Text(title).font(.strong)
                Text(text).font(.small)
            }
            .accessibilityElement(children: .combine)
            action.padding(.top, 8)
        }
        .foregroundStyle(Palette.text)
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(14)
        .background(color.opacity(0.13))
        .overlay(corner.strokeBorder(color.opacity(0.45)))
        .clipShape(corner)
        .onAppear { UIAccessibility.post(notification: .announcement, argument: "\(title). \(text)") }
    }
}

extension NoticeBox where Action == EmptyView {
    init(title: String, text: String, color: Color) {
        self.init(title: title, text: text, color: color) { EmptyView() }
    }
}

/// The robot of the logo. The lamp on its antenna shows the state.
struct Face: View {
    let mood: Mood
    let size: CGFloat

    var body: some View {
        Canvas { context, area in
            context.scaleBy(x: area.width / 64, y: area.height / 64)
            draw(&context)
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }

    private var lamp: Color {
        switch mood {
        case .asleep: Palette.quiet
        case .waking: Palette.accent
        case .awake: Palette.online
        case .stopped: Palette.danger
        }
    }

    private func draw(_ context: inout GraphicsContext) {
        let head = Color(UIColor(hex: 0x7C3AED)), ears = Color(UIColor(hex: 0x5B21B6)), ink = Color(UIColor(hex: 0x09090B))
        func circle(_ x: CGFloat, _ y: CGFloat, _ radius: CGFloat) -> Path {
            Path(ellipseIn: CGRect(x: x - radius, y: y - radius, width: radius * 2, height: radius * 2))
        }
        func line(_ from: CGPoint, _ to: CGPoint) -> Path {
            Path {
                $0.move(to: from)
                $0.addLine(to: to)
            }
        }
        func stroke(_ path: Path, _ color: Color, _ width: CGFloat = 3) {
            context.stroke(path, with: .color(color), style: StrokeStyle(lineWidth: width, lineCap: .round))
        }
        context.fill(circle(32, 9.5, 8.5), with: .color(lamp.opacity(0.22)))
        stroke(line(CGPoint(x: 32, y: 11.5), CGPoint(x: 32, y: 18.5)), head)
        context.fill(circle(32, 9.5, 3.6), with: .color(lamp))
        for x in [3.0, 52] {
            context.fill(Path(roundedRect: CGRect(x: x, y: 25, width: 9, height: 17), cornerRadius: 4), with: .color(ears))
        }
        context.fill(Path(roundedRect: CGRect(x: 7, y: 16, width: 50, height: 38), cornerRadius: 14), with: .color(head))
        for x in [24.0, 40] {
            if mood == .asleep {
                stroke(line(CGPoint(x: x - 4, y: 34.5), CGPoint(x: x + 4, y: 34.5)), ink, 2.6)
            } else {
                context.fill(circle(x, 33.5, 4.1), with: .color(ink))
                context.fill(circle(x - 1.3, 32.2, 1.15), with: .color(.white))
            }
        }
        if mood == .awake {
            stroke(Path {
                $0.move(to: CGPoint(x: 22.5, y: 42.5))
                $0.addQuadCurve(to: CGPoint(x: 41.5, y: 42.5), control: CGPoint(x: 32, y: 49))
            }, ink)
        } else {
            stroke(line(CGPoint(x: 27, y: 44), CGPoint(x: 37, y: 44)), ink)
        }
    }
}

/// As high as its content, but not higher than `limit`. Then it scrolls.
struct HuggingScroll<Content: View>: View {
    let limit: CGFloat
    @ViewBuilder let content: Content
    @State private var height: CGFloat = 0

    var body: some View {
        ScrollView {
            content.background(GeometryReader { Color.clear.preference(key: HeightKey.self, value: $0.size.height) })
        }
        .onPreferenceChange(HeightKey.self) { height = $0 }
        .frame(height: min(height, limit))
    }
}

private struct HeightKey: PreferenceKey {
    static let defaultValue: CGFloat = 0
    static func reduce(value: inout CGFloat, nextValue: () -> CGFloat) { value = max(value, nextValue()) }
}

/// A page behind the main screen.
struct PageScroll<Content: View>: View {
    let title: String
    @ViewBuilder let content: Content

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 28) { content }
                .frame(maxWidth: 560, alignment: .leading)
                .padding(EdgeInsets(top: 12, leading: 20, bottom: 24, trailing: 20))
                .frame(maxWidth: .infinity)
        }
        .foregroundStyle(Palette.text)
        .background(Palette.background.ignoresSafeArea())
        .navigationTitle(title)
        .navigationBarTitleDisplayMode(.inline)
    }
}

struct PageSection<Content: View>: View {
    let title: String
    @ViewBuilder let content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(title).heading()
            content
        }
    }
}
