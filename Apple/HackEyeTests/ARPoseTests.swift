//
//  ARPoseTests.swift
//  HackEyeTests
//
//  HKA26.2: the ARKit pose as the live heading / speed source (`ARPoseTrack`, `Stages.arkitHeading`), on synthetic
//  poses and on a recorded walk when it is on this device.
//

import Foundation
import Testing
@testable import HackEye

@Suite("ARKit pose")
struct ARPoseTests {

    /// A camera-to-world transform (column-major) at world position (x, z), yaw `deg` (+ = right of world -z).
    static func T(x: Double, z: Double, yawDeg deg: Double) -> [Float] {
        let r = deg * .pi / 180
        let right = (cos(r), 0.0, sin(r)), up = (0.0, 1.0, 0.0), back = (-sin(r), 0.0, cos(r))
        return [right.0, right.1, right.2, 0, up.0, up.1, up.2, 0, back.0, back.1, back.2, 0, x, 1.4, z, 1].map { Float($0) }
    }

    @Test("Yaw sign, unwrapping, speed chord and start-frame position")
    func track() throws {
        let a = ARPoseTrack()
        // walk 1.5 m/s along the start heading (world -z), then turn right through +-180 to 200 deg
        for i in 0...90 {
            let t = Double(i) / 30
            a.add(t: t, T: Self.T(x: 0, z: -1.5 * t, yawDeg: 0), normal: true)
        }
        #expect(abs(try #require(a.speed(at: 3)) - 1.5) < 1e-3)
        let p = try #require(a.position(at: 3))
        #expect(abs(p.x) < 1e-3 && abs(p.y - 4.5) < 1e-3)  // 4.5 m forward
        for i in 1...60 {
            a.add(t: 3 + Double(i) / 30, T: Self.T(x: 0, z: -4.5, yawDeg: Double(i) * 200 / 60), normal: true)
        }
        let h = try #require(a.heading(at: 5))
        #expect(abs(h.deg - 200) < 1e-3)  // unwrapped past 180, + = right
        #expect(abs(try #require(a.heading(at: 4)).deg - 100) < 1e-3)  // interpolated
        // standing and turning: no travel
        #expect(try #require(a.speed(at: 5)) < 1e-6)
        // too far past the last pose: nothing
        #expect(a.heading(at: 5.6) == nil && a.speed(at: 5.6) == nil)
    }

    @Test("A tracking gap starts a new segment; the speed chord does not cross it")
    func segments() throws {
        let a = ARPoseTrack()
        for i in 0...30 { a.add(t: Double(i) / 30, T: Self.T(x: 0, z: -Double(i) / 30, yawDeg: 0), normal: true) }
        let s0 = try #require(a.heading(at: 1)).segment
        a.add(t: 1.1, T: Self.T(x: 0, z: 0, yawDeg: 0), normal: false)
        // relocalised: the origin jumped 50 m and the yaw by 90 deg
        for i in 0...20 { a.add(t: 1.2 + Double(i) / 30, T: Self.T(x: 50, z: 0, yawDeg: 90), normal: true) }
        let h = try #require(a.heading(at: 1.8))
        #expect(h.segment == s0 + 1)
        #expect(a.speed(at: 1.8) == nil)  // 0.6 s of the new segment: below the 1 s chord
        #expect(a.position(at: 1.8) == nil)  // the start frame is the first segment's
    }

    @Test("The stages: ARKit heading continues the run's heading, a gap follows the gyro, speed is ARKit's")
    func stageHooks() throws {
        let g = try GoldenCase("t0068-0080__lidar")
        let s = RunState(settings: g.inputs.settings)
        let a = ARPoseTrack()
        s.arPose = a
        for i in 0...60 { a.add(t: Double(i) / 30, T: Self.T(x: 0, z: -1.2 * Double(i) / 30, yawDeg: 10 + Double(i) / 6), normal: true) }
        func frame(_ t: Double, legacy: Double) -> FrameState {
            let f = FrameState()
            f.t = t
            f.heading = legacy
            Stages.arkitHeading(s, f)
            return f
        }
        // first frame: the run's heading (gyro 40) is kept; ARKit's own zero (yaw 10 + t * 5) is offset away
        #expect(abs(try #require(frame(0, legacy: 40).heading) - 40) < 1e-4)
        // 1 s later ARKit turned 5 deg (the gyro claims 20): ARKit wins
        let f1 = frame(1, legacy: 60)
        #expect(abs(try #require(f1.heading) - 45) < 1e-4)
        #expect(f1.egoPose["poseY"] != nil)
        // no pose (past the track): the heading follows the gyro's change from the last frame
        #expect(abs(try #require(frame(3, legacy: 63).heading) - 48) < 1e-4)
        #expect(abs(try #require(a.speed(at: 2)) - 1.2) < 1e-3)
    }

    /// The `arpose` lines of a recording on this device (Documents/HackEye/<name>), if there.
    static func recorded(_ name: String) -> (poses: [(Double, [Float], Bool)], gpsSpeed: [Double])? {
        guard let docs = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask).first else { return nil }
        let url = docs.appendingPathComponent("HackEye/\(name)/\(name).telemetry.jsonl")
        guard let text = try? String(contentsOf: url, encoding: .utf8) else { return nil }
        var poses: [(Double, [Float], Bool)] = [], speed: [Double] = []
        for line in text.split(separator: "\n") {
            if line.contains("\"arpose\"") {
                guard let j = try? JSONValue.parse(Data(line.utf8)), let t = j["t"].double,
                      let T = j["T"].array?.compactMap({ $0.double.map(Float.init) }), T.count == 16 else { continue }
                poses.append((t, T, j["tracking"].string == "normal"))
            } else if line.contains("\"gps\""), let j = try? JSONValue.parse(Data(line.utf8)), let v = j["speed"].double, v >= 0 {
                speed.append(v)
            }
        }
        return poses.isEmpty ? nil : (poses, speed)
    }

    @Test("A recorded ARKit walk: walking speed close to GPS", .enabled(if: recorded("Chest-right-iphone-0025") != nil))
    func recordedWalk() throws {
        let r = try #require(Self.recorded("Chest-right-iphone-0025"))
        let a = ARPoseTrack()
        a.keepS = .infinity
        let t0 = r.poses[0].0
        for (t, T, ok) in r.poses { a.add(t: t - t0, T: T, normal: ok) }
        let end = r.poses.last!.0 - t0
        let v = stride(from: 3.0, to: end, by: 1.0).compactMap { a.speed(at: $0) }.sorted()
        let g = r.gpsSpeed.sorted()
        let vp = v[v.count / 2], gp = g[g.count / 2]
        print("ARPOSE|0025: \(v.count) speeds, p50 \(String(format: "%.2f", vp)) m/s vs GPS \(String(format: "%.2f", gp)) m/s")
        #expect(abs(vp - gp) < 0.3)
    }
}
