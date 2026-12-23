//
//  Sensors.swift
//  HackEye
//
//  The sensors dict the pipeline receives (`engine.egosignals.iphone.extract`, device-parity.md section 2.1
//  `inputs/sensors.json`): float64 arrays by key (`accl` (N, 3), `accl_t` (N), `q` (N, 4), `gps` (N, 5), ...), plus the
//  flags and small dicts (`gyro_bias_corrected`, `imu`, `lens`, `source`).
//

import Foundation

public nonisolated struct Sensors: Sendable {
    public var arrays: [String: NDArray] = [:]
    /// Non-array values: `gyro_bias_corrected` (bool), `imu` / `lens` (dicts), `source` (string).
    public var values: [String: JSONValue] = [:]

    public init() {}

    /// The parity corpus's `inputs/sensors.json` (lists become float64 arrays, NaN strings become NaN).
    public init(json: JSONValue) {
        for (k, v) in json.items ?? [] {
            if let a = v.array {
                var shape = [a.count]
                var probe = a.first
                while let inner = probe?.array { shape.append(inner.count); probe = inner.first }
                var data: [Double] = []
                data.reserveCapacity(shape.reduce(1, *))
                func flatten(_ x: JSONValue) {
                    if let arr = x.array { arr.forEach(flatten) } else { data.append(Sensors.number(x)) }
                }
                a.forEach(flatten)
                arrays[k] = NDArray(shape: shape, data: data)
            } else {
                values[k] = v
            }
        }
    }

    static func number(_ v: JSONValue) -> Double {
        if let d = v.double { return d }
        switch v.string {
        case "NaN": return .nan
        case "Infinity": return .infinity
        case "-Infinity": return -.infinity
        default: return .nan
        }
    }

    public func has(_ key: String) -> Bool { arrays[key] != nil || values[key] != nil }

    public subscript(key: String) -> NDArray? { arrays[key] }

    /// `len(s.get(key, ()))`.
    public func count(_ key: String) -> Int { arrays[key]?.count ?? 0 }

    /// A 1-D array (or a column of nothing): `s[key]` as [Double].
    public func vector(_ key: String) -> [Double] { arrays[key]?.data ?? [] }
}
