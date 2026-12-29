//
//  Canon.swift
//  HackEye
//
//  HKA26.3 A2: the canonical values of the Swift state (device-parity.md section 2.1), moved here from the
//  parity tests so the stage record (`hackeye-stages/1`) and the golden tests share one encoder.
//

import Foundation


/// A canonical value (contract section 2.1) on the Swift side.
public nonisolated indirect enum Canon: Sendable {
    case null
    case bool(Bool)
    case int(Int)
    case double(Double)
    case string(String)
    case list([Canon])
    case dict([(String, Canon)])
    /// An ndarray: shape, numpy dtype name, values (widened) and the raw C-order bytes for the digest.
    case array(shape: [Int], dtype: String, values: [Double], bytes: [UInt8])

    static func opt(_ v: Double?) -> Canon { v.map { .double($0) } ?? .null }
    static func opt(_ v: String?) -> Canon { v.map { .string($0) } ?? .null }
    static func opt(_ v: Int?) -> Canon { v.map { .int($0) } ?? .null }
    static func opt(_ v: Bool?) -> Canon { v.map { .bool($0) } ?? .null }

    static func f64(_ a: [Double], shape: [Int]? = nil) -> Canon {
        var bytes = [UInt8]()
        bytes.reserveCapacity(a.count * 8)
        for v in a { withUnsafeBytes(of: v.bitPattern.littleEndian) { bytes.append(contentsOf: $0) } }
        return .array(shape: shape ?? [a.count], dtype: "float64", values: a, bytes: bytes)
    }

    static func i64(_ a: [Int], shape: [Int]? = nil) -> Canon {
        var bytes = [UInt8]()
        for v in a { withUnsafeBytes(of: Int64(v).littleEndian) { bytes.append(contentsOf: $0) } }
        return .array(shape: shape ?? [a.count], dtype: "int64", values: a.map(Double.init), bytes: bytes)
    }

    static func bools(_ a: [Bool], shape: [Int]? = nil) -> Canon {
        .array(shape: shape ?? [a.count], dtype: "bool", values: a.map { $0 ? 1 : 0 }, bytes: a.map { $0 ? 1 : 0 })
    }

    static func f64opt(_ a: [Double]?) -> Canon { a.map { f64($0) } ?? .null }

    /// A float16 array (values already rounded to half precision).
    static func f16(_ a: [Float], shape: [Int]) -> Canon {
        var bytes = [UInt8]()
        bytes.reserveCapacity(a.count * 2)
        for v in a { withUnsafeBytes(of: Float16(v).bitPattern.littleEndian) { bytes.append(contentsOf: $0) } }
        return .array(shape: shape, dtype: "float16", values: a.map(Double.init), bytes: bytes)
    }

    static func i32(_ a: [Int32], shape: [Int]) -> Canon {
        var bytes = [UInt8]()
        bytes.reserveCapacity(a.count * 4)
        for v in a { withUnsafeBytes(of: v.littleEndian) { bytes.append(contentsOf: $0) } }
        return .array(shape: shape, dtype: "int32", values: a.map(Double.init), bytes: bytes)
    }

    /// A config / JSON value as it is.
    static func json(_ v: JSONValue) -> Canon {
        switch v {
        case .null: return .null
        case .bool(let b): return .bool(b)
        case .string(let s): return .string(s)
        case .array(let a): return .list(a.map(json))
        case .object(let o): return .dict(o.keys.map { ($0, json(o[$0] ?? .null)) })
        default:
            if let i = v.int, case .number(let tok) = v, Int(tok) != nil { return .int(i) }
            return .opt(v.double)
        }
    }
}

