import Foundation

// Command names, the same rules as in hardware/common.py.
private let aliases = [
    "f": "forward", "forwards": "forward",
    "b": "backward", "back": "backward", "backwards": "backward", "reverse": "backward",
    "l": "left",
    "r": "right",
    "s": "stop",
]
private let movements: Set<Substring> = [
    "forward", "forwards", "backward", "backwards", "back", "reverse", "left", "right", "up", "down", "drive",
    "move", "turn", "rotate", "spin", "strafe", "steer", "throttle", "joystick", "go", "run",
]

func canonicalCommand(_ command: String) -> String {
    var name = "", gap = false
    for character in trimmed(command).lowercased() {
        let separates = isSpace(character) || character == "-"
        if separates, !gap { name += "_" } else if !separates { name.append(character) }
        gap = separates
    }
    return aliases[name] ?? name
}

/// True for names such as forward, turn_left or arm_up. They stop by themselves.
func isMovement(_ command: String) -> Bool {
    canonicalCommand(command).split(separator: "_").contains { movements.contains($0) }
}

/// Commands for a robot that talks. The phone does not, and the board must not see them as its own.
func isSpeech(_ command: String) -> Bool {
    let name = trimmed(command).lowercased()
    return ["say", "speak", "tts"].contains(name) || name.hasSuffix("_tts")
        || ["tts:", "tts.", "tts_", "say:", "speak:"].contains { name.hasPrefix($0) }
}

/// One command as one line of text, for example "forward", "speed 75" or "arm 10 -20" (x and y).
/// Exactly what hardware/serial.py sends, without the line break.
public func boardLine(_ command: String, _ value: JSON?) -> String {
    let name = lineText(.string(command))
    guard let value, value != .null else { return name }
    return name + " " + lineText(value)
}

private func lineText(_ value: JSON) -> String {
    let text: String
    switch value {
    case let .object(members) where Set(members.map(\.key)) == ["x", "y"]:
        return lineText(value["x"] ?? .null) + " " + lineText(value["y"] ?? .null)
    case let .number(literal):
        let number = Double(literal) ?? 0
        text = number == number.rounded() && !isWhole(literal) ? String(format: "%.0f", number == 0 ? 0 : number) : pythonStyle(value)
    case let .string(string): text = string
    default: text = pythonStyle(value)
    }
    return text.split(whereSeparator: isSpace).joined(separator: " ") // one command is always one line
}

private func trimmed(_ text: String) -> Substring {
    var rest = text.drop(while: isSpace)
    while let last = rest.last, isSpace(last) { rest.removeLast() }
    return rest
}

/// Python counts four old control characters as spaces too.
private func isSpace(_ character: Character) -> Bool {
    character.isWhitespace || ("\u{1C}" ... "\u{1F}").contains(character)
}

private func isWhole(_ literal: String) -> Bool {
    !literal.contains { ".eE".contains($0) }
}

/// Python spells the numbers anew, for example 1.50 as 1.5.
private func pythonStyle(_ value: JSON) -> String {
    func spelled(_ value: JSON) -> JSON {
        switch value {
        case let .number(literal): isWhole(literal) ? value : .number("\(Double(literal) ?? 0)")
        case let .array(items): .array(items.map(spelled))
        case let .object(members): .object(members.map { .init($0.key, spelled($0.value)) })
        default: value
        }
    }
    return spelled(value).serialized
}
