//
//  CanonJSON.swift
//  HackEye
//
//  HKA26.3 A2: `Canon` as the compact JSON text of RnD/tools/parity_golden.py:dumps (separators `,` `:`, UTF-8 text,
//  non-finite numbers as the strings "NaN" / "Infinity" / "-Infinity", ndarrays below 64 elements as nested lists,
//  bigger ones as the digest {shape, dtype, mean, min, max, sha256}). The stage record and the golden tests use it.
//

import CryptoKit
import Foundation

public nonisolated enum CanonJSON {
    /// Arrays of at least this many elements are digests (the corpus' `canonical.listMax` + 1).
    public static let digestFrom = 64
    /// A value this long (in characters) that equals one dumped earlier in the frame becomes a `$same` reference.
    public static let sameMinChars = 256

    public static func text(_ c: Canon) -> String {
        var out = [UInt8]()
        encode(c, into: &out)
        return String(decoding: out, as: UTF8.self)
    }

    public static func encode(_ c: Canon, into out: inout [UInt8]) {
        switch c {
        case .null: out.append(contentsOf: "null".utf8)
        case .bool(let b): out.append(contentsOf: (b ? "true" : "false").utf8)
        case .int(let i): out.append(contentsOf: String(i).utf8)
        case .double(let x): double(x, into: &out)
        case .string(let s): string(s, into: &out)
        case .list(let a):
            out.append(0x5B)
            for (k, x) in a.enumerated() {
                if k > 0 { out.append(0x2C) }
                encode(x, into: &out)
            }
            out.append(0x5D)
        case .dict(let d):
            out.append(0x7B)
            for (k, (key, x)) in d.enumerated() {
                if k > 0 { out.append(0x2C) }
                string(key, into: &out)
                out.append(0x3A)
                encode(x, into: &out)
            }
            out.append(0x7D)
        case .array(let shape, let dtype, let values, let bytes):
            if shape.reduce(1, *) < digestFrom {
                var pos = 0
                nested(shape[...], dtype, values, &pos, &out)
            } else {
                digest(shape: shape, dtype: dtype, values: values, bytes: bytes, into: &out)
            }
        }
    }

    public static func double(_ x: Double, into out: inout [UInt8]) {
        if x.isNaN { out.append(contentsOf: "\"NaN\"".utf8) }
        else if x.isInfinite { out.append(contentsOf: (x < 0 ? "\"-Infinity\"" : "\"Infinity\"").utf8) }
        else { out.append(contentsOf: x.description.utf8) }
    }

    /// json.dumps(ensure_ascii=False): escapes the quote, the backslash and the control characters.
    public static func string(_ s: String, into out: inout [UInt8]) {
        out.append(0x22)
        for b in s.utf8 {
            switch b {
            case 0x22: out.append(contentsOf: [0x5C, 0x22])
            case 0x5C: out.append(contentsOf: [0x5C, 0x5C])
            case 0x0A: out.append(contentsOf: [0x5C, 0x6E])
            case 0x0D: out.append(contentsOf: [0x5C, 0x72])
            case 0x09: out.append(contentsOf: [0x5C, 0x74])
            case 0x08: out.append(contentsOf: [0x5C, 0x62])
            case 0x0C: out.append(contentsOf: [0x5C, 0x66])
            case 0..<0x20: out.append(contentsOf: String(format: "\\u%04x", Int(b)).utf8)
            default: out.append(b)
            }
        }
        out.append(0x22)
    }

    private static func scalar(_ dtype: String, _ v: Double, into out: inout [UInt8]) {
        if dtype == "bool" { out.append(contentsOf: (v != 0 ? "true" : "false").utf8) }
        else if dtype.hasPrefix("int") || dtype.hasPrefix("uint") { out.append(contentsOf: String(Int(v)).utf8) }
        else { double(v, into: &out) }
    }

    private static func nested(_ shape: ArraySlice<Int>, _ dtype: String, _ v: [Double], _ pos: inout Int, _ out: inout [UInt8]) {
        guard let n = shape.first else { scalar(dtype, v[pos], into: &out); pos += 1; return }
        out.append(0x5B)
        for k in 0..<n {
            if k > 0 { out.append(0x2C) }
            nested(shape.dropFirst(), dtype, v, &pos, &out)
        }
        out.append(0x5D)
    }

    /// Stats of the finite values as numpy computes them (the corpus writer: mean / min / max over finite values,
    /// float16 means as a float32 pairwise sum rounded to float16), or nil with none.
    static func stats(dtype: String, values: [Double]) -> (mean: Double, min: Double, max: Double)? {
        let fin = values.filter(\.isFinite)
        guard let lo = fin.min(), let hi = fin.max() else { return nil }
        let mean = dtype == "float16" ? Double(Float16(NP16.pairwiseSum(fin.map(Float.init)[...]) / Float(fin.count)))
            : NP.mean(fin)
        return (mean, lo, hi)
    }

    static func hex(_ digest: SHA256.Digest) -> String { digest.map { String(format: "%02x", $0) }.joined() }

    static func digest(shape: [Int], dtype: String, values: [Double], bytes: [UInt8], into out: inout [UInt8]) {
        let st = stats(dtype: dtype, values: values)
        let sha = bytes.withUnsafeBytes { hex(SHA256.hash(data: $0)) }
        digestObject(shape: shape, dtype: dtype, stats: st, sha256: sha, into: &out)
    }

    static func digestObject(shape: [Int], dtype: String, stats st: (mean: Double, min: Double, max: Double)?, sha256: String,
                             into out: inout [UInt8]) {
        out.append(contentsOf: "{\"shape\":[\(shape.map(String.init).joined(separator: ","))],\"dtype\":\"\(dtype)\"".utf8)
        for (k, v) in [("mean", st?.mean), ("min", st?.min), ("max", st?.max)] {
            out.append(contentsOf: ",\"\(k)\":".utf8)
            if let v { double(v, into: &out) } else { out.append(contentsOf: "null".utf8) }
        }
        out.append(contentsOf: ",\"sha256\":\"\(sha256)\"}".utf8)
    }
}
