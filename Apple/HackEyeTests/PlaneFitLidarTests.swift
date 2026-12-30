//
//  PlaneFitLidarTests.swift
//  HackEyeTests
//
//  v26.4.14 (user): LiDAR on = plane fit off (live runner); LiDAR off has no plane fit anyway (the anchor mode
//  "plane-lidar" resolves to none without LiDAR). `planeFitWithLidar` keeps the old behaviour.
//

import Testing
@testable import HackEye

struct PlaneFitLidarTests {
    /// Runs a golden clip through the live runner; returns (the run skipped the fit, frames that ran the plane fit).
    static func run(_ name: String, withLidar: Bool) throws -> (off: Bool, fits: Int) {
        let g = try GoldenCase(name)
        let inp = g.inputs
        let r = LiveRunner(base: LiveRunnerTests.base(g), stages: LiveRunner.liveStages, refresh: false, lidarProvider: inp.lidar)
        r.planeFitWithLidar = withLidar
        var fits = 0
        for i in 0..<inp.times.count {
            let o = r.step(LiveRunnerTests.frame(inp, i), motion: inp.motion, sensors: inp.sensors)
            if o.sub.contains(where: { $0.0 == "detection.planeFit" }) { fits += 1 }
        }
        return (r.planeFitOff, fits)
    }

    @Test("LiDAR clip: no plane fit on any frame")
    func lidarSkipsTheFit() throws {
        let (off, fits) = try Self.run("t0068-0080__lidar", withLidar: false)
        #expect(off)
        #expect(fits == 0)
    }

    /// The config's anchor is "plane-lidar": the plane only when LiDAR is read, else none (the depth map is metric, with
    /// the no-LiDAR curve). So without LiDAR there never was a plane fit; the switch changes nothing there.
    @Test("No-LiDAR clip: no plane anchor at all (plane-lidar -> none), with or without the switch")
    func noLidarHasNoFit() throws {
        for withLidar in [false, true] {
            let (off, fits) = try Self.run("t0068-0080__nolidar", withLidar: withLidar)
            #expect(!off)
            #expect(fits == 0)
        }
    }

    @Test("planeFitWithLidar keeps the old behaviour on a LiDAR clip")
    func switchKeepsTheOldBehaviour() throws {
        let (off, fits) = try Self.run("t0068-0080__lidar", withLidar: true)
        #expect(!off)
        #expect(fits > 0)
    }
}
