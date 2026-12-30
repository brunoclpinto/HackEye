//
//  LiveSensors.swift
//  HackEye
//
//  HKA26.2 X8: the sensors dict of a live run, built from the samples the phone delivers (CoreMotion device motion,
//  the raw accelerometer / gyro fallback, GPS fixes and the analysed frames' K / exposure), as the Lab builds it from
//  a recording's telemetry (`RnD/src/engine/egosignals/iphone.py:extract`): times on the video clock
//  (host - `t0`), accelerometer in the GPMF reaction convention (`-(acc + grav) * g`), the axis map of the video
//  orientation, the pseudo GPS fix / DOP from the horizontal accuracy, and the `lens` of the median per-frame K.
//
//  HKA26.4 26.4.4: the samples live in flat columnar ring buffers (`Rows`, time ascending, a sample that arrives out of
//  order is inserted after the equal ones as the old stable sort placed it), the GPS UTC string is parsed on arrival,
//  and samples older than `keepS` (40 s) are dropped. The live refresh no longer builds the dict every frame: the
//  incremental series (`EgoIncremental`) drain each sample once through `drainIMU` / `drainGPS`, mapped to the video
//  orientation of the run as they go. `sensors(...)` still builds the whole dict (the first frame's setup, the fallback
//  refresh, the tests).
//

import Foundation
import os

public nonisolated final class LiveSensors: @unchecked Sendable {
    static let g = 9.80665
    /// Seconds of samples kept.
    public var keepS = 40.0

    // columns
    private enum I { static let t = 0, acc = 1, grav = 4, gyro = 7, q = 10, heading = 14, w = 15 }
    private enum R { static let t = 0, x = 1, w = 4 }
    private enum P { static let t = 0, lat = 1, lon = 2, alt = 3, sp = 4, fix = 5, dop = 6, utc = 7, w = 8 }
    private enum F { static let t = 0, hasK = 1, k = 2, hasExp = 6, exp = 7, hasIso = 8, iso = 9, w = 10 }

    private struct State {
        var imu = Rows(w: I.w, reserve: 4600)
        var accl = Rows(w: R.w), gyro = Rows(w: R.w)
        var gps = Rows(w: P.w, reserve: 64)
        var frames = Rows(w: F.w, reserve: 256)
        /// Bumped when a sample arrives out of order (rows move behind a cursor).
        var imuEpoch = 0, gpsEpoch = 0
    }
    private let lock = OSAllocatedUnfairLock(initialState: State())

    /// A reader's position in the IMU or GPS rows (absolute index; the epoch changes when rows were reordered).
    public struct Cursor: Sendable {
        var idx = 0, epoch = 0, started = false
        public init() {}
    }

    public init() {}

    /// Appends the row, or inserts it after the rows with the same time when it arrives out of order.
    private static func put(_ rows: inout Rows, _ v: [Double], epoch: inout Int) {
        if rows.isEmpty || v[0].isNaN || v[0] >= rows[rows.end - 1, 0] {
            rows.append(v)
        } else {
            rows.insert(v, at: rows.upperBound(col: 0, v[0]))
            epoch += 1
        }
    }

    public func add(imu s: TelemetryIMU) {
        let v = [s.t] + s.acc + s.grav + s.gyro + s.q + [s.headingDeg ?? .nan]
        guard v.count == I.w else { return }  // a sample with other than 3 + 3 + 3 + 4 values cannot be mapped
        lock.withLock { st in Self.put(&st.imu, v, epoch: &st.imuEpoch) }
    }

    public func add(raw s: TelemetryRawVector) {
        let v = [s.t] + s.v
        guard v.count == R.w else { return }
        lock.withLock { st in
            if s.type == "accl" {
                var e = 0
                Self.put(&st.accl, v, epoch: &e)
            } else if s.type == "gyro" {
                var e = 0
                Self.put(&st.gyro, v, epoch: &e)
            }
        }
    }

    public func add(gps s: TelemetryGPS) {
        let sp = s.speed >= 0 ? s.speed : Double.nan
        let h = s.hAcc.isFinite ? s.hAcc : -1
        let fix: Double = h >= 0 && h <= 20 ? 3 : (h > 20 && h <= 50 ? 2 : 0)
        let dop = s.hAcc >= 0 ? s.hAcc / 5.0 : 9999.0
        let utc = (try? Date(s.utc, strategy: Self.utcFormat)).map { $0.timeIntervalSince1970 } ?? Double.nan
        let v = [s.t, s.lat, s.lon, s.alt, sp, fix, dop, utc]
        lock.withLock { st in Self.put(&st.gps, v, epoch: &st.gpsEpoch) }
    }

    /// An analysed (or any) frame: host time, upright K `[fx, fy, cx, cy]`, exposure.
    public func add(frameT t: Double, k: [Double]?, exposureS: Double?, iso: Double?) {
        guard t.isFinite else { return }
        let kk = k ?? [0, 0, 0, 0]
        guard kk.count == 4 else { return }
        let v = [t, k != nil ? 1 : 0] + kk + [exposureS != nil ? 1 : 0, exposureS ?? 0, iso != nil ? 1 : 0, iso ?? 0]
        lock.withLock { st in st.frames.append(v) }
    }

    /// Drops the samples before `now - keepS` (host seconds).
    public func trim(now: Double) {
        let lo = now - keepS
        lock.withLock { st in
            st.imu.trim(before: st.imu.lowerBound(col: 0, lo), chunk: 1)
            st.accl.trim(before: st.accl.lowerBound(col: 0, lo), chunk: 1)
            st.gyro.trim(before: st.gyro.lowerBound(col: 0, lo), chunk: 1)
            st.gps.trim(before: st.gps.lowerBound(col: 0, lo), chunk: 1)
            st.frames.trim(before: st.frames.lowerBound(col: 0, lo), chunk: 1)
        }
    }

    /// HKA26.5 26.5.3: the host times of the oldest device-motion IMU and GPS samples held now (the runner line's
    /// `imuStartT` / `gpsStartT`: an ego source's cursor starts there at its first drain), nil when there is none.
    public var oldestHostTimes: (imu: Double?, gps: Double?) {
        lock.withLock { st in
            (st.imu.isEmpty ? nil : st.imu[st.imu.base, I.t], st.gps.isEmpty ? nil : st.gps[st.gps.base, P.t])
        }
    }

    /// HKA26.5 26.5.3: the host times of the frames whose K enters `lens(frames:)` in `sensors(...)` now (the rows with a
    /// finite K, as `lens(frames:)` keeps them).
    public var lensFrameTimes: [Double] {
        lock.withLock { st in
            let f = st.frames
            guard !f.isEmpty else { return [] }
            return (f.base..<f.end).compactMap { r in
                f[r, F.hasK] != 0 && (0..<4).allSatisfy({ f[r, F.k + $0].isFinite }) ? f[r, F.t] : nil
            }
        }
    }

    /// The IMU sample count (readiness).
    public var imuCount: Int { lock.withLock { $0.imu.count + min($0.accl.count, $0.gyro.count) } }

    /// The device (x, y, z) -> (up, right, back) map of `iphone.AXIS_MAP`.
    // py: engine/egosignals/iphone.py:map_axes
    static func mapAxes(_ v: [Double], _ o: VideoOrientation) -> [Double] {
        let x = v.count > 0 ? v[0] : .nan, y = v.count > 1 ? v[1] : .nan, z = v.count > 2 ? v[2] : .nan
        let m = map3(x, y, z, o)
        return [m.0, m.1, m.2]
    }

    @inline(__always)
    static func map3(_ x: Double, _ y: Double, _ z: Double, _ o: VideoOrientation) -> (Double, Double, Double) {
        switch o {
            case .portrait: return (y, x, z)
            case .portraitUpsideDown: return (-y, -x, z)
            case .landscapeLeft: return (x, -y, z)
            case .landscapeRight: return (-x, y, z)
        }
    }

    static func num(_ v: Double) -> Double { v.isFinite ? v : 0 }  // np.nan_to_num

    static let utcFormat: Date.ISO8601FormatStyle = .init(includingFractionalSeconds: true, timeZone: .gmt)

    // MARK: - Draining (the incremental series)

    /// The IMU samples after `cursor` with video time (host - `t0`) in [lo, hi], axes mapped for `o`; samples before `lo`
    /// are skipped, the first one after `hi` stays for a later call. `lost` when rows the cursor had not read were
    /// trimmed or moved.
    func drainIMU(_ cursor: inout Cursor, t0: Double, orientation o: VideoOrientation, lo: Double, hi: Double) -> EgoIMUBlock {
        var out = EgoIMUBlock()
        lock.withLock { st in
            if !cursor.started {
                cursor.started = true
                cursor.epoch = st.imuEpoch
                cursor.idx = st.imu.base
            } else if cursor.epoch != st.imuEpoch || cursor.idx < st.imu.base {
                out.lost = true
                cursor.epoch = st.imuEpoch
                cursor.idx = max(cursor.idx, st.imu.base)
            }
            var i = cursor.idx
            let e = st.imu.end
            while i < e {
                let t = st.imu[i, I.t] - t0
                if t > hi { break }
                i += 1
                if t < lo { continue }
                out.t.append(t)
                var a = [Double](repeating: 0, count: 3)
                for j in 0..<3 { a[j] = -(Self.num(st.imu[i - 1, I.acc + j]) + Self.num(st.imu[i - 1, I.grav + j])) * Self.g }
                let ma = Self.map3(a[0], a[1], a[2], o)
                out.accl += [ma.0, ma.1, ma.2]
                let mg = Self.map3(Self.num(st.imu[i - 1, I.gyro]), Self.num(st.imu[i - 1, I.gyro + 1]),
                                   Self.num(st.imu[i - 1, I.gyro + 2]), o)
                out.gyro += [mg.0, mg.1, mg.2]
                let mv = Self.map3(-Self.num(st.imu[i - 1, I.grav]), -Self.num(st.imu[i - 1, I.grav + 1]),
                                   -Self.num(st.imu[i - 1, I.grav + 2]), o)
                out.grav += [mv.0, mv.1, mv.2]
            }
            cursor.idx = i
        }
        return out
    }

    /// The GPS fixes after `cursor` with video time in [lo, hi] (as `drainIMU`).
    func drainGPS(_ cursor: inout Cursor, t0: Double, lo: Double, hi: Double) -> EgoGPSBlock {
        var out = EgoGPSBlock()
        lock.withLock { st in
            if !cursor.started {
                cursor.started = true
                cursor.epoch = st.gpsEpoch
                cursor.idx = st.gps.base
            } else if cursor.epoch != st.gpsEpoch || cursor.idx < st.gps.base {
                out.lost = true
                cursor.epoch = st.gpsEpoch
                cursor.idx = max(cursor.idx, st.gps.base)
            }
            var i = cursor.idx
            let e = st.gps.end
            while i < e {
                let t = st.gps[i, P.t] - t0
                if t > hi { break }
                i += 1
                if t < lo { continue }
                let r = i - 1
                out.t.append(t)
                out.fix.append(st.gps[r, P.fix])
                out.dop.append(st.gps[r, P.dop])
                out.gps += [st.gps[r, P.lat], st.gps[r, P.lon], st.gps[r, P.alt], st.gps[r, P.sp], st.gps[r, P.sp]]
            }
            cursor.idx = i
        }
        return out
    }

    // MARK: - The whole dict

    /// The sensors dict on the video clock (`host - t0`), or nil without IMU samples.
    // py: engine/egosignals/iphone.py:extract
    public func sensors(t0: Double, orientation o: VideoOrientation, videoW: Int, videoH: Int) -> Sensors? {
        let st = lock.withLock { $0 }
        var out = Sensors()
        func put(_ k: String, _ rows: [[Double]]) {
            out.arrays[k] = NDArray(shape: [rows.count, rows.first?.count ?? 0], data: rows.flatMap { $0 })
        }
        func imuRows<T>(_ f: (Int) -> T) -> [T] { (st.imu.base..<st.imu.end).map(f) }
        if st.imu.count >= 2 {
            let u = st.imu
            put("accl", imuRows { i in
                Self.mapAxes((0..<3).map { -(Self.num(u[i, I.acc + $0]) + Self.num(u[i, I.grav + $0])) * Self.g }, o)
            })
            put("gyro", imuRows { i in Self.mapAxes((0..<3).map { Self.num(u[i, I.gyro + $0]) }, o) })
            put("grav", imuRows { i in Self.mapAxes((0..<3).map { -Self.num(u[i, I.grav + $0]) }, o) })
            let t = imuRows { u[$0, I.t] - t0 }
            for k in ["accl_t", "gyro_t", "grav_t", "heading_t"] { out.arrays[k] = NDArray(t) }
            out.arrays["heading"] = NDArray(imuRows { u[$0, I.heading] })
            put("q", imuRows { i in (0..<4).map { u[i, I.q + $0] } })
        } else if st.accl.count >= 2, st.gyro.count >= 2 {
            let a = st.accl, gy = st.gyro
            put("accl", (a.base..<a.end).map { i in Self.mapAxes((0..<3).map { -Self.num(a[i, R.x + $0]) * Self.g }, o) })
            out.arrays["accl_t"] = NDArray((a.base..<a.end).map { a[$0, R.t] - t0 })
            put("gyro", (gy.base..<gy.end).map { i in Self.mapAxes((0..<3).map { Self.num(gy[i, R.x + $0]) }, o) })
            out.arrays["gyro_t"] = NDArray((gy.base..<gy.end).map { gy[$0, R.t] - t0 })
        } else {
            return nil
        }
        if !st.gps.isEmpty {
            let g = st.gps
            let rs = g.base..<g.end
            put("gps", rs.map { [g[$0, P.lat], g[$0, P.lon], g[$0, P.alt], g[$0, P.sp], g[$0, P.sp]] })
            out.arrays["gps_t"] = NDArray(rs.map { g[$0, P.t] - t0 })
            out.arrays["gps_fix"] = NDArray(rs.map { g[$0, P.fix] })
            out.arrays["gps_dop"] = NDArray(rs.map { g[$0, P.dop] })
            out.arrays["gps_utc"] = NDArray(rs.map { g[$0, P.utc] })
        }
        let f = st.frames
        if !f.isEmpty {
            let rs = f.base..<f.end
            let ft = rs.map { f[$0, F.t] - t0 }
            if rs.contains(where: { f[$0, F.hasExp] != 0 }) {
                out.arrays["shut"] = NDArray(rs.map { f[$0, F.hasExp] != 0 ? f[$0, F.exp] : Double.nan }); out.arrays["shut_t"] = NDArray(ft)
            }
            if rs.contains(where: { f[$0, F.hasIso] != 0 }) {
                out.arrays["isog"] = NDArray(rs.map { f[$0, F.hasIso] != 0 ? f[$0, F.iso] : Double.nan }); out.arrays["isog_t"] = NDArray(ft)
            }
            out.arrays["frame_t"] = NDArray(ft)
            put("frame_K", rs.map { r in
                f[r, F.hasK] != 0 ? (0..<4).map { f[r, F.k + $0] } : [Double.nan, .nan, .nan, .nan]
            })
        }
        out.values["source"] = .string("iphone")
        out.values["gyro_bias_corrected"] = .bool(true)
        out.values["imu"] = jobj([("host", .bool(true)), ("camera", .string("host"))])
        let ks: [[Double]] = f.isEmpty ? [] : (f.base..<f.end).compactMap { r in
            f[r, F.hasK] != 0 ? (0..<4).map { f[r, F.k + $0] } : nil
        }
        out.values["lens"] = Self.lens(frames: ks, videoW: videoW, videoH: videoH)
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

// MARK: - The motion track as it grows

/// The motion samples of a run (time, dx, dy, resid, foe), appended by the motion queue and read by the analysis queue.
/// Rows older than the retention are dropped; readers address rows by absolute index.
public nonisolated final class LiveMotion: @unchecked Sendable {
    private let lock = OSAllocatedUnfairLock(initialState: Rows(w: 5, reserve: 1400))
    public init() {}

    public func append(t: Double, dx: Double, dy: Double, resid: Double, foe: Double) {
        lock.withLock { $0.append([t, dx, dy, resid, foe]) }
    }

    /// Drops the samples before `t` (video seconds).
    public func trim(before t: Double) {
        lock.withLock { $0.trim(before: $0.lowerBound(col: 0, t), chunk: 64) }
    }

    /// One past the newest sample's absolute index.
    public var end: Int { lock.withLock { $0.end } }

    /// Rows [cursor, end) as a block; `lost` when rows the cursor had not read were trimmed.
    func drain(_ cursor: inout Int, end: Int) -> EgoMotionBlock {
        var out = EgoMotionBlock()
        lock.withLock { r in
            if cursor < r.base { out.lost = true; cursor = r.base }
            let e = min(end, r.end)
            var i = cursor
            while i < e {
                out.t.append(r[i, 0]); out.dx.append(r[i, 1]); out.foe.append(r[i, 4])
                i += 1
            }
            cursor = max(cursor, e)
        }
        return out
    }

    /// Everything stored before absolute index `end`, as the batch's motion input (the first frame's setup, the fallback).
    public func window(end: Int) -> MotionInput {
        lock.withLock { r in
            let e = min(end, r.end)
            return MotionInput(t: r.column(0, r.base, e), dx: r.column(1, r.base, e), dy: r.column(2, r.base, e),
                               resid: r.column(3, r.base, e), foe: r.column(4, r.base, e))
        }
    }
}

// MARK: - The live source of the incremental series

/// One run's `EgoSource`: the sensor rings mapped to the run's orientation, the motion rows up to `motionEnd` (set per
/// frame from the snapshot taken when the frame was offered). Used on the analysis queue only.
public nonisolated final class LiveEgoSource: EgoSource, @unchecked Sendable {
    private let sensors: LiveSensors
    private let motion: LiveMotion
    private let t0: Double
    private let orientation: VideoOrientation
    public var motionEnd = 0
    private var mCursor = 0
    private var iCursor = LiveSensors.Cursor(), gCursor = LiveSensors.Cursor()

    public init(sensors: LiveSensors, motion: LiveMotion, t0: Double, orientation: VideoOrientation) {
        self.sensors = sensors; self.motion = motion; self.t0 = t0; self.orientation = orientation
    }

    public func drainMotion() -> EgoMotionBlock { motion.drain(&mCursor, end: motionEnd) }

    public func drainIMU(lo: Double, hi: Double) -> EgoIMUBlock {
        sensors.drainIMU(&iCursor, t0: t0, orientation: orientation, lo: lo, hi: hi)
    }

    public func drainGPS(lo: Double, hi: Double) -> EgoGPSBlock { sensors.drainGPS(&gCursor, t0: t0, lo: lo, hi: hi) }
}
