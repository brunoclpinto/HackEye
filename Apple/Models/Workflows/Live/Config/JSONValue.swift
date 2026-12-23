//
//  JSONValue.swift
//  HackEye
//
//  A JSON tree for the frozen device config (HKA26.2, common/docs/device-parity.md section 1). Numbers keep the
//  exact text of the file, so the canonical form (Python `json.dumps(obj, sort_keys=True, separators=(",", ":"),
//  ensure_ascii=False)`) and its sha256 can be rebuilt bit for bit: the file is written by Python, so every number
//  token already is Python's repr of the value.
//

import Foundation
import CryptoKit

public nonisolated enum JSONValue: Sendable, Equatable {
    case null
    case bool(Bool)
    /// The number token as written in the file (e.g. `1.0`, `118`, `-0.025`).
    case number(String)
    case string(String)
    case array([JSONValue])
    /// An object, keys in file order (Python dicts keep insertion order, and the engine iterates them).
    case object(JSONObject)

    // MARK: Access (Python-style: `cfg["ego"]["imu"]["pitchSign"].double`)

    public subscript(key: String) -> JSONValue {
        get {
            if case .object(let o) = self, let v = o[key] { return v }
            return .null
        }
        set {
            guard case .object(var o) = self else { return }
            o[key] = newValue
            self = .object(o)
        }
    }

    public subscript(index: Int) -> JSONValue {
        if case .array(let a) = self, a.indices.contains(index) { return a[index] }
        return .null
    }

    public var isNull: Bool { self == .null }

    /// The value as a Double (numbers only; Python `float(x)`).
    public var double: Double? {
        if case .number(let s) = self { return Double(s) }
        return nil
    }

    /// The value as an Int: integer tokens, or float tokens with an integral value.
    public var int: Int? {
        guard case .number(let s) = self else { return nil }
        if let i = Int(s) { return i }
        if let d = Double(s), d.rounded() == d, abs(d) < 9e15 { return Int(d) }
        return nil
    }

    public var bool: Bool? {
        if case .bool(let b) = self { return b }
        return nil
    }

    public var string: String? {
        if case .string(let s) = self { return s }
        return nil
    }

    public var array: [JSONValue]? {
        if case .array(let a) = self { return a }
        return nil
    }

    public var object: [String: JSONValue]? {
        if case .object(let o) = self { return o.values }
        return nil
    }

    /// The (key, value) pairs of an object in file order (Python `d.items()`), nil for anything else.
    public var items: [(key: String, value: JSONValue)]? {
        if case .object(let o) = self { return o.keys.map { ($0, o.values[$0] ?? .null) } }
        return nil
    }

    /// Python truthiness (`x or default`): null, false, 0, "", [] and {} are false.
    public var truthy: Bool {
        switch self {
        case .null: return false
        case .bool(let b): return b
        case .number: return (double ?? 0) != 0
        case .string(let s): return !s.isEmpty
        case .array(let a): return !a.isEmpty
        case .object(let o): return !o.keys.isEmpty
        }
    }

    /// Python `{**self, **other}` for two objects (other's keys win; new keys are appended in other's order).
    public func merged(_ other: JSONValue) -> JSONValue {
        guard case .object(var o) = self else { return other }
        for (k, v) in other.items ?? [] { o[k] = v }
        return .object(o)
    }

    /// Python `d.get(key) or {}`: the value when truthy, else an empty object.
    public func section(_ key: String) -> JSONValue {
        let v = self[key]
        return v.truthy ? v : .object(JSONObject())
    }

    public var doubles: [Double]? { array?.compactMap(\.double) }
    public var ints: [Int]? { array?.compactMap(\.int) }
    public var strings: [String]? { array?.compactMap(\.string) }

    // MARK: Canonical form

    /// Python `json.dumps(self, sort_keys=True, separators=(",", ":"), ensure_ascii=False)`.
    public var canonical: String {
        var out = ""
        write(canonical: &out)
        return out
    }

    private func write(canonical out: inout String) {
        switch self {
        case .null: out += "null"
        case .bool(let b): out += b ? "true" : "false"
        case .number(let s): out += s
        case .string(let s): Self.writeString(s, to: &out)
        case .array(let a):
            out += "["
            for (i, v) in a.enumerated() {
                if i > 0 { out += "," }
                v.write(canonical: &out)
            }
            out += "]"
        case .object(let o):
            out += "{"
            // Python sorts str keys by code point.
            for (i, k) in o.values.keys.sorted(by: { $0.unicodeScalars.lexicographicallyPrecedes($1.unicodeScalars) }).enumerated() {
                if i > 0 { out += "," }
                Self.writeString(k, to: &out)
                out += ":"
                o[k]?.write(canonical: &out)
            }
            out += "}"
        }
    }

    /// Python's json string escaping with ensure_ascii=False: `"` `\` and control characters only.
    private static func writeString(_ s: String, to out: inout String) {
        out += "\""
        for u in s.unicodeScalars {
            switch u {
            case "\"": out += "\\\""
            case "\\": out += "\\\\"
            case "\n": out += "\\n"
            case "\r": out += "\\r"
            case "\t": out += "\\t"
            case "\u{08}": out += "\\b"
            case "\u{0C}": out += "\\f"
            default:
                if u.value < 0x20 {
                    out += String(format: "\\u%04x", u.value)
                } else {
                    out.unicodeScalars.append(u)
                }
            }
        }
        out += "\""
    }

    /// Hex sha256 of the UTF-8 canonical form.
    public var canonicalSHA256: String {
        SHA256.hash(data: Data(canonical.utf8)).map { String(format: "%02x", $0) }.joined()
    }

    // MARK: Parsing

    public enum ParseError: Error, Equatable {
        case unexpected(offset: Int)
        case trailing(offset: Int)
    }

    public static func parse(_ data: Data) throws -> JSONValue {
        var p = Parser(bytes: [UInt8](data))
        p.skipSpace()
        let v = try p.value()
        p.skipSpace()
        guard p.i == p.bytes.count else { throw ParseError.trailing(offset: p.i) }
        return v
    }

    private struct Parser {
        let bytes: [UInt8]
        var i = 0

        mutating func skipSpace() {
            while i < bytes.count, [0x20, 0x09, 0x0A, 0x0D].contains(bytes[i]) { i += 1 }
        }

        mutating func value() throws -> JSONValue {
            guard i < bytes.count else { throw ParseError.unexpected(offset: i) }
            switch bytes[i] {
            case UInt8(ascii: "{"): return try object()
            case UInt8(ascii: "["): return try array()
            case UInt8(ascii: "\""): return .string(try string())
            case UInt8(ascii: "t"): try literal("true"); return .bool(true)
            case UInt8(ascii: "f"): try literal("false"); return .bool(false)
            case UInt8(ascii: "n"): try literal("null"); return .null
            // Python's non-standard tokens are accepted as numbers (json.dumps writes them as is).
            case UInt8(ascii: "N"): try literal("NaN"); return .number("NaN")
            case UInt8(ascii: "I"): try literal("Infinity"); return .number("Infinity")
            default: return try number()
            }
        }

        mutating func literal(_ s: String) throws {
            let u = Array(s.utf8)
            guard i + u.count <= bytes.count, Array(bytes[i..<(i + u.count)]) == u else {
                throw ParseError.unexpected(offset: i)
            }
            i += u.count
        }

        mutating func number() throws -> JSONValue {
            let start = i
            if i < bytes.count, bytes[i] == UInt8(ascii: "-") {
                i += 1
                if i < bytes.count, bytes[i] == UInt8(ascii: "I") { try literal("Infinity"); return .number("-Infinity") }
            }
            while i < bytes.count, (0x30...0x39).contains(bytes[i]) || [0x2E, 0x65, 0x45, 0x2B, 0x2D].contains(bytes[i]) {
                i += 1
            }
            guard i > start else { throw ParseError.unexpected(offset: i) }
            return .number(String(decoding: bytes[start..<i], as: UTF8.self))
        }

        mutating func string() throws -> String {
            i += 1  // opening quote
            var scalars = String.UnicodeScalarView()
            var raw: [UInt8] = []
            func flush() {
                if !raw.isEmpty { scalars.append(contentsOf: String(decoding: raw, as: UTF8.self).unicodeScalars); raw = [] }
            }
            while i < bytes.count {
                let c = bytes[i]
                if c == UInt8(ascii: "\"") { i += 1; flush(); return String(scalars) }
                if c == UInt8(ascii: "\\") {
                    flush()
                    guard i + 1 < bytes.count else { throw ParseError.unexpected(offset: i) }
                    let e = bytes[i + 1]
                    i += 2
                    switch e {
                    case UInt8(ascii: "n"): scalars.append("\n")
                    case UInt8(ascii: "r"): scalars.append("\r")
                    case UInt8(ascii: "t"): scalars.append("\t")
                    case UInt8(ascii: "b"): scalars.append("\u{08}")
                    case UInt8(ascii: "f"): scalars.append("\u{0C}")
                    case UInt8(ascii: "u"):
                        var code = try hex4()
                        if (0xD800..<0xDC00).contains(code), i + 1 < bytes.count, bytes[i] == UInt8(ascii: "\\"),
                           bytes[i + 1] == UInt8(ascii: "u") {
                            i += 2
                            let low = try hex4()
                            code = 0x10000 + ((code - 0xD800) << 10) + (low - 0xDC00)
                        }
                        guard let s = Unicode.Scalar(code) else { throw ParseError.unexpected(offset: i) }
                        scalars.append(s)
                    default: scalars.append(Unicode.Scalar(e))  // \" \\ \/
                    }
                    continue
                }
                raw.append(c)
                i += 1
            }
            throw ParseError.unexpected(offset: i)
        }

        mutating func hex4() throws -> UInt32 {
            guard i + 4 <= bytes.count, let v = UInt32(String(decoding: bytes[i..<(i + 4)], as: UTF8.self), radix: 16) else {
                throw ParseError.unexpected(offset: i)
            }
            i += 4
            return v
        }

        mutating func array() throws -> JSONValue {
            i += 1
            var out: [JSONValue] = []
            skipSpace()
            if i < bytes.count, bytes[i] == UInt8(ascii: "]") { i += 1; return .array(out) }
            while true {
                skipSpace()
                out.append(try value())
                skipSpace()
                guard i < bytes.count else { throw ParseError.unexpected(offset: i) }
                if bytes[i] == UInt8(ascii: ",") { i += 1; continue }
                if bytes[i] == UInt8(ascii: "]") { i += 1; return .array(out) }
                throw ParseError.unexpected(offset: i)
            }
        }

        mutating func object() throws -> JSONValue {
            i += 1
            var out = JSONObject()
            skipSpace()
            if i < bytes.count, bytes[i] == UInt8(ascii: "}") { i += 1; return .object(out) }
            while true {
                skipSpace()
                guard i < bytes.count, bytes[i] == UInt8(ascii: "\"") else { throw ParseError.unexpected(offset: i) }
                let k = try string()
                skipSpace()
                guard i < bytes.count, bytes[i] == UInt8(ascii: ":") else { throw ParseError.unexpected(offset: i) }
                i += 1
                skipSpace()
                out[k] = try value()
                skipSpace()
                guard i < bytes.count else { throw ParseError.unexpected(offset: i) }
                if bytes[i] == UInt8(ascii: ",") { i += 1; continue }
                if bytes[i] == UInt8(ascii: "}") { i += 1; return .object(out) }
                throw ParseError.unexpected(offset: i)
            }
        }
    }
}

/// A JSON object that keeps its keys in insertion (file) order, like a Python dict.
public nonisolated struct JSONObject: Sendable, Equatable {
    public private(set) var keys: [String] = []
    public private(set) var values: [String: JSONValue] = [:]

    public init() {}

    public subscript(key: String) -> JSONValue? {
        get { values[key] }
        set {
            if let v = newValue {
                if values.updateValue(v, forKey: key) == nil { keys.append(key) }
            } else {
                removeValue(forKey: key)
            }
        }
    }

    @discardableResult
    public mutating func removeValue(forKey key: String) -> JSONValue? {
        guard let v = values.removeValue(forKey: key) else { return nil }
        keys.removeAll { $0 == key }
        return v
    }

    // Python dicts compare equal regardless of order.
    public static func == (a: JSONObject, b: JSONObject) -> Bool { a.values == b.values }
}
