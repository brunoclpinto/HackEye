//
//  LiveSensors.swift
//  HackEye
//
//  HKA26.2 X8: the sensors dict of a live run, built from the samples the phone delivers (CoreMotion device motion,
//  the raw accelerometer / gyro fallback, GPS fixes and the analysed frames' K / exposure), as the Lab builds it from
//  a recording's telemetry (`RnD/src/engine/egosignals/iphone.py:extract`): times on the video clock
//  (host - `t0`), accelerometer in the GPMF reaction convention (`-(acc + grav) * g`), the axis map of the video
//  orientation, the pseudo GPS fix / DOP from the horizontal accuracy, and the `lens` of the median per-frame K.
//  Samples older than `keepS` are dropped (the live refresh reads the last 30 s plus the 6 s margin).
//

import Foundation
import os

public nonisolated final class LiveSensors: @unchecked Sendable {
    static let g = 9.80665
    /// Seconds of samples kept.
    public var keepS = 60.0

    private struct Imu { var t: Double; var acc: [Double]; var grav: [Double]; var gyro: [Double]; var q: [Double]; var heading: Double }
    private struct Frame { var t: Double; var k: [Double]?; var exposureS: Double?; var iso: Double? }
    private struct State {
        var imu: [Imu] = []
        var accl: [(Double, [Double])] = []
        var gyro: [(Double, [Double])] = []
        var gps: [TelemetryGPS] = []
        var frames: [Frame] = []
    }
    private let lock = OSAllocatedUnfairLock(initialState: State())

    public init() {}

    public func add(imu s: TelemetryIMU) {
        let v = Imu(t: s.t, acc: s.acc, grav: s.grav, gyro: s.gyro, q: s.q, heading: s.headingDeg ?? .nan)
        lock.withLock { $0.imu.append(v) }
    }

    public func add(raw s: TelemetryRawVector) {
        lock.withLock { st in
            if s.type == "accl" { st.accl.append((s.t, s.v)) } else if s.type == "gyro" { st.gyro.append((s.t, s.v)) }
        }
    }

    public func add(gps s: TelemetryGPS) { lock.withLock { $0.gps.append(s) } }

    /// An analysed (or any) frame: host time, upright K `[fx, fy, cx, cy]`, exposure.
    public func add(frameT t: Double, k: [Double]?, exposureS: Double?, iso: Double?) {
        lock.withLock { $0.frames.append(Frame(t: t, k: k, exposureS: exposureS, iso: iso)) }
    }

    /// Drops the samples before `now - keepS` (host seconds).
    public func trim(now: Double) {
        let lo = now - keepS
        lock.withLock { st in
            st.imu.removeAll { $0.t < lo }
            st.accl.removeAll { $0.0 < lo }
            st.gyro.removeAll { $0.0 < lo }
            st.gps.removeAll { $0.t < lo }
            st.frames.removeAll { $0.t < lo }
        }
    }

    /// The IMU sample count (readiness).
    public var imuCount: Int { lock.withLock { $0.imu.count + min($0.accl.count, $0.gyro.count) } }

    /// The device (x, y, z) -> (up, right, back) map of `iphone.AXIS_MAP`.
    // py: engine/egosignals/iphone.py:map_axes
    static func mapAxes(_ v: [Double], _ o: VideoOrientation) -> [Double] {
        let x = v.count > 0 ? v[0] : .nan, y = v.count > 1 ? v[1] : .nan, z = v.count > 2 ? v[2] : .nan
        switch o {
            case .portrait: return [y, x, z]
            case .portraitUpsideDown: return [-y, -x, z]
            case .landscapeLeft: return [x, -y, z]
            case .landscapeRight: return [-x, y, z]
        }
    }

    static func num(_ v: Double) -> Double { v.isFinite ? v : 0 }  // np.nan_to_num

    static let utcFormat: Date.ISO8601FormatStyle = .init(includingFractionalSeconds: true, timeZone: .gmt)

    /// The sensors dict on the video clock (`host - t0`), or nil without IMU samples.
    // py: engine/egosignals/iphone.py:extract
    public func sensors(t0: Double, orientation o: VideoOrientation, videoW: Int, videoH: Int) -> Sensors? {
        let st = lock.withLock { $0 }
        var out = Sensors()
        func put(_ k: String, _ rows: [[Double]]) {
            out.arrays[k] = NDArray(shape: [rows.count, rows.first?.count ?? 0], data: rows.flatMap { $0 })
        }
        if st.imu.count >= 2 {
            let imu = st.imu.enumerated().sorted { $0.element.t != $1.element.t ? $0.element.t < $1.element.t : $0.offset < $1.offset }
                .map(\.element)
            let t = imu.map { $0.t - t0 }
            put("accl", imu.map { s in Self.mapAxes((0..<3).map { -(Self.num(s.acc[$0]) + Self.num(s.grav[$0])) * Self.g }, o) })
            put("gyro", imu.map { Self.mapAxes($0.gyro.map(Self.num), o) })
            put("grav", imu.map { Self.mapAxes($0.grav.map { -Self.num($0) }, o) })
            for k in ["accl_t", "gyro_t", "grav_t", "heading_t"] { out.arrays[k] = NDArray(t) }
            out.arrays["heading"] = NDArray(imu.map(\.heading))
            put("q", imu.map(\.q))
        } else if st.accl.count >= 2, st.gyro.count >= 2 {
            let a = st.accl.sorted { $0.0 < $1.0 }, gy = st.gyro.sorted { $0.0 < $1.0 }
            put("accl", a.map { Self.mapAxes($0.1.map { -Self.num($0) * Self.g }, o) })
            out.arrays["accl_t"] = NDArray(a.map { $0.0 - t0 })
            put("gyro", gy.map { Self.mapAxes($0.1.map(Self.num), o) })
            out.arrays["gyro_t"] = NDArray(gy.map { $0.0 - t0 })
        } else {
            return nil
        }
        if !st.gps.isEmpty {
            let gps = st.gps.enumerated().sorted { $0.element.t != $1.element.t ? $0.element.t < $1.element.t : $0.offset < $1.offset }
                .map(\.element)
            put("gps", gps.map { g in
                let sp = g.speed >= 0 ? g.speed : Double.nan
                return [g.lat, g.lon, g.alt, sp, sp]
            })
            out.arrays["gps_t"] = NDArray(gps.map { $0.t - t0 })
            out.arrays["gps_fix"] = NDArray(gps.map { g in
                let h = g.hAcc.isFinite ? g.hAcc : -1
                return h >= 0 && h <= 20 ? 3 : (h > 20 && h <= 50 ? 2 : 0)
            })
            out.arrays["gps_dop"] = NDArray(gps.map { $0.hAcc >= 0 ? $0.hAcc / 5.0 : 9999.0 })
            out.arrays["gps_utc"] = NDArray(gps.map { g in
                (try? Date(g.utc, strategy: Self.utcFormat)).map { $0.timeIntervalSince1970 } ?? .nan
            })
        }
        let fr = st.frames.filter { $0.t.isFinite }
        if !fr.isEmpty {
            let ft = fr.map { $0.t - t0 }
            if fr.contains(where: { $0.exposureS != nil }) {
                out.arrays["shut"] = NDArray(fr.map { $0.exposureS ?? .nan }); out.arrays["shut_t"] = NDArray(ft)
            }
            if fr.contains(where: { $0.iso != nil }) {
                out.arrays["isog"] = NDArray(fr.map { $0.iso ?? .nan }); out.arrays["isog_t"] = NDArray(ft)
            }
            out.arrays["frame_t"] = NDArray(ft)
            put("frame_K", fr.map { $0.k ?? [.nan, .nan, .nan, .nan] })
        }
        out.values["source"] = .string("iphone")
        out.values["gyro_bias_corrected"] = .bool(true)
        out.values["imu"] = jobj([("host", .bool(true)), ("camera", .string("host"))])
        out.values["lens"] = Self.lens(frames: fr.compactMap(\.k), videoW: videoW, videoH: videoH)
        return out
    }

    /// `lens_from`: the median per-frame K as {hfovDeg, projection, fx, fy, cx, cy, w, h}, or null.
    // py: engine/egosignals/iphone.py:lens_from
    static func lens(frames: [[Double]], videoW: Int, videoH: Int) -> JSONValue {
        let ok = frames.filter { $0.count == 4 && $0.allSatisfy(\.isFinite) }
        guard !ok.isEmpty, videoW > 0 else { return .null }
        let k = (0..<4).map { j in NP.median(ok.map { $0[j] }) }
        guard k[0] > 0 else { return .null }
        let w = Double(videoW)
        return jobj([("hfovDeg", jnum(2.0 * atan(w / (2.0 * k[0])) * 180.0 / .pi)), ("projection", .string("rectilinear")),
                     ("fx", jnum(k[0])), ("fy", jnum(k[1])), ("cx", jnum(k[2])), ("cy", jnum(k[3])),
                     ("w", jint(videoW)), ("h", jint(videoH))])
    }
}
