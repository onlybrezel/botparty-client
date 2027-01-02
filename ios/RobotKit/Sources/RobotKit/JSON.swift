import Foundation

/// JSON that keeps the order of its keys and the spelling of its numbers, because both reach the board.
public enum JSON: Equatable, Sendable {
    case null
    case bool(Bool)
    case number(String)
    case string(String)
    case array([JSON])
    case object([Member])

    public struct Member: Equatable, Sendable {
        public let key: String
        public let value: JSON

        public init(_ key: String, _ value: JSON) {
            self.key = key
            self.value = value
        }
    }

    /// Nil for anything that is not valid, also for NaN and Infinity, which no motor can handle.
    public init?(parsing text: String) {
        var parser = Parser(text)
        guard let value = parser.document() else { return nil }
        self = value
    }

    public static func number(_ value: Int) -> JSON { .number(String(value)) }

    public static func number(_ value: Double) -> JSON {
        value == value.rounded() && abs(value) < 1e15 ? .number(String(Int(value))) : .number("\(value)")
    }

    /// The value of a key. Null means the same as a missing one.
    public subscript(key: String) -> JSON? {
        guard case let .object(members) = self, let value = members.last(where: { $0.key == key })?.value,
              value != .null else { return nil }
        return value
    }

    public var text: String? {
        if case let .string(text) = self { text } else { nil }
    }

    public var flag: Bool? {
        if case let .bool(flag) = self { flag } else { nil }
    }

    public var double: Double? {
        if case let .number(text) = self { Double(text) } else { nil }
    }

    public var items: [JSON] {
        if case let .array(items) = self { items } else { [] }
    }

    public var members: [Member] {
        if case let .object(members) = self { members } else { [] }
    }

    public var isObject: Bool {
        if case .object = self { true } else { false }
    }

    /// Compact and in plain ASCII, as the Python client writes it.
    public var serialized: String {
        switch self {
        case .null: "null"
        case let .bool(flag): flag ? "true" : "false"
        case let .number(text): text
        case let .string(text): Self.quoted(text)
        case let .array(items): "[" + items.map(\.serialized).joined(separator: ",") + "]"
        case let .object(members):
            "{" + members.map { Self.quoted($0.key) + ":" + $0.value.serialized }.joined(separator: ",") + "}"
        }
    }

    private static func quoted(_ text: String) -> String {
        var result = "\""
        for unit in text.utf16 {
            switch unit {
            case 0x22: result += "\\\""
            case 0x5C: result += "\\\\"
            case 0x0A: result += "\\n"
            case 0x0D: result += "\\r"
            case 0x09: result += "\\t"
            case 0x20 ... 0x7E: result.unicodeScalars.append(Unicode.Scalar(UInt8(unit)))
            default:
                let hex = String(unit, radix: 16)
                result += "\\u" + String(repeating: "0", count: 4 - hex.count) + hex
            }
        }
        return result + "\""
    }
}

extension JSON: ExpressibleByDictionaryLiteral, ExpressibleByStringLiteral, ExpressibleByBooleanLiteral {
    public init(dictionaryLiteral elements: (String, JSON)...) {
        self = .object(elements.map { Member($0.0, $0.1) })
    }

    public init(stringLiteral value: String) { self = .string(value) }

    public init(booleanLiteral value: Bool) { self = .bool(value) }
}

private struct Parser {
    private static let maxDepth = 100
    private let bytes: [UInt8]
    private var position = 0

    init(_ text: String) {
        bytes = Array(text.utf8)
    }

    mutating func document() -> JSON? {
        guard let value = value(depth: 0) else { return nil }
        skipSpaces()
        return position == bytes.count ? value : nil
    }

    private var next: UInt8? { position < bytes.count ? bytes[position] : nil }

    private mutating func skipSpaces() {
        while let byte = next, byte == 0x20 || byte == 0x0A || byte == 0x0D || byte == 0x09 { position += 1 }
    }

    private mutating func take(_ character: Character) -> Bool {
        guard next == character.asciiValue else { return false }
        position += 1
        return true
    }

    private mutating func take(word: String) -> Bool {
        guard bytes[position...].starts(with: word.utf8) else { return false }
        position += word.utf8.count
        return true
    }

    private mutating func value(depth: Int) -> JSON? {
        guard depth < Self.maxDepth else { return nil }
        skipSpaces()
        switch next {
        case UInt8(ascii: "{"): return object(depth: depth)
        case UInt8(ascii: "["): return array(depth: depth)
        case UInt8(ascii: "\""): return string().map(JSON.string)
        case UInt8(ascii: "t"): return take(word: "true") ? .bool(true) : nil
        case UInt8(ascii: "f"): return take(word: "false") ? .bool(false) : nil
        case UInt8(ascii: "n"): return take(word: "null") ? .null : nil
        default: return number()
        }
    }

    private mutating func object(depth: Int) -> JSON? {
        position += 1
        var members: [JSON.Member] = []
        skipSpaces()
        if take("}") { return .object([]) }
        repeat {
            skipSpaces()
            guard let key = string() else { return nil }
            skipSpaces()
            guard take(":"), let value = value(depth: depth + 1) else { return nil }
            members.append(JSON.Member(key, value))
            skipSpaces()
        } while take(",")
        return take("}") ? .object(members) : nil
    }

    private mutating func array(depth: Int) -> JSON? {
        position += 1
        var items: [JSON] = []
        skipSpaces()
        if take("]") { return .array([]) }
        repeat {
            guard let value = value(depth: depth + 1) else { return nil }
            items.append(value)
            skipSpaces()
        } while take(",")
        return take("]") ? .array(items) : nil
    }

    private mutating func digits() -> Bool {
        let start = position
        while let byte = next, (0x30 ... 0x39).contains(byte) { position += 1 }
        return position > start
    }

    private mutating func number() -> JSON? {
        let start = position
        _ = take("-")
        let first = next
        let whole = position
        guard digits(), first != UInt8(ascii: "0") || position == whole + 1 else { return nil }
        if take("."), !digits() { return nil }
        if take("e") || take("E") {
            if !take("+") { _ = take("-") }
            guard digits() else { return nil }
        }
        let text = String(decoding: bytes[start ..< position], as: UTF8.self)
        guard let value = Double(text), value.isFinite else { return nil }
        return .number(text)
    }

    private mutating func string() -> String? {
        guard take("\"") else { return nil }
        var units: [UInt8] = []
        while let byte = next {
            position += 1
            switch byte {
            case UInt8(ascii: "\""): return String(decoding: units, as: UTF8.self)
            case 0 ..< 0x20: return nil
            case UInt8(ascii: "\\"):
                guard let scalar = escaped() else { return nil }
                units += Array(String(Character(scalar)).utf8)
            default: units.append(byte)
            }
        }
        return nil
    }

    private mutating func escaped() -> Unicode.Scalar? {
        guard let byte = next else { return nil }
        position += 1
        switch byte {
        case UInt8(ascii: "\""), UInt8(ascii: "\\"), UInt8(ascii: "/"): return Unicode.Scalar(byte)
        case UInt8(ascii: "n"): return "\n"
        case UInt8(ascii: "r"): return "\r"
        case UInt8(ascii: "t"): return "\t"
        case UInt8(ascii: "b"): return "\u{8}"
        case UInt8(ascii: "f"): return "\u{C}"
        case UInt8(ascii: "u"): break
        default: return nil
        }
        guard let high = fourHexDigits() else { return nil }
        guard (0xD800 ..< 0xDC00).contains(high) else { return Unicode.Scalar(high) ?? "\u{FFFD}" }
        let afterHigh = position
        if take(word: "\\u"), let low = fourHexDigits(), (0xDC00 ..< 0xE000).contains(low) {
            return Unicode.Scalar(0x10000 + (high - 0xD800) << 10 + (low - 0xDC00))
        }
        position = afterHigh
        return "\u{FFFD}"
    }

    private mutating func fourHexDigits() -> UInt32? {
        guard position + 4 <= bytes.count else { return nil }
        let text = String(decoding: bytes[position ..< position + 4], as: UTF8.self)
        guard text.utf8.allSatisfy({ Character(Unicode.Scalar($0)).isHexDigit }) else { return nil }
        position += 4
        return UInt32(text, radix: 16)
    }
}
