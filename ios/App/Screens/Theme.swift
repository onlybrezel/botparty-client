import RobotKit
import SwiftUI

/// The colours of the website, see globals.css there.
enum Palette {
    static let background = color(0xFFFFFF, 0x1C1B22)
    static let text = color(0x1E1C27, 0xEFEEF4)
    static let quiet = color(0x615E6E, 0xAAA7B8)
    static let card = color(0xF3F2F7, 0x24232B)
    static let muted = color(0xE9E7F0, 0x302E39)
    static let border = color(0xE3E2EA, 0x383642)
    static let controlBorder = color(0x8D8A9B, 0x5A5768)
    static let primary = color(0x6536D8, 0x7446E8)
    static let secondary = color(0xEFE9FD, 0x35295A)
    static let onSecondary = color(0x4C22AD, 0xD5C7FF)
    static let accent = color(0xF59E0B, 0xF59E0B)
    static let danger = color(0xCF2431, 0xCF2F3B)
    static let dangerText = color(0xCF2431, 0xF2727C)
    static let online = color(0x1C7F4B, 0x5FCF92)
    static let warning = color(0xA45A08, 0xF0B04A)
    static let link = color(0x5A2CC9, 0xBDA6FF)

    private static func color(_ light: UInt32, _ dark: UInt32) -> Color {
        Color(UIColor { UIColor(hex: $0.userInterfaceStyle == .dark ? dark : light) })
    }
}

extension UIColor {
    convenience init(hex: UInt32) {
        self.init(
            red: CGFloat(hex >> 16 & 0xFF) / 255, green: CGFloat(hex >> 8 & 0xFF) / 255, blue: CGFloat(hex & 0xFF) / 255,
            alpha: 1
        )
    }
}

/// All sizes follow the text size of the phone.
extension Font {
    static let title = custom("Figtree-Bold", size: 26, relativeTo: .title)
    static let heading = custom("Figtree-Bold", size: 18, relativeTo: .headline)
    static let strong = custom("Figtree-SemiBold", size: 16, relativeTo: .body)
    static let normal = custom("Figtree-Regular", size: 16, relativeTo: .body)
    static let small = custom("Figtree-Regular", size: 14, relativeTo: .subheadline)
}

let corner = RoundedRectangle(cornerRadius: 10, style: .continuous)

/// The title in the bar of a page.
@MainActor func setUpBars() {
    let look = UINavigationBarAppearance()
    look.configureWithDefaultBackground()
    if let font = UIFont(name: "Figtree-Bold", size: 18) { look.titleTextAttributes = [.font: font] }
    UINavigationBar.appearance().standardAppearance = look
}
