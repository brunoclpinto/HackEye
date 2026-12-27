//
//  RunInputs.swift
//  HackEye
//
//  How the Lab turns a recording into the pipeline's inputs (lab/collisions.py, lab/stages/collision.py:
//  collision_pass): the calibrated lens of the recording and the `nolidar` override. The live workflow (X8) and the
//  golden replay both build `PipelineInputs` through these.
//

import Foundation

public nonisolated enum RunInputs {
    /// Without a header hfov: a settings hfov further from K's is a user value and wins over K.
    public static let kHfovTolDeg = 0.15
    /// K's image aspect vs the grid's (the grid height is rounded to whole cells).
    public static let kAspectTol = 0.02

    /// The `Lens` of a run's grid from the recording's telemetry K (`sensors["lens"]`: the median K of the written
    /// frames), or nil (no K, a fisheye run, a user hfov that is not the header's, an aspect that does not match).
    // py: lab/collisions.py:source_lens
    public static func sourceLens(_ sens: Sensors?, hfovDeg: Double, projection: String, gridW: Int, gridH: Int,
                                  headerHfov: Double?) -> Lens? {
        guard let k = sens?.values["lens"], k.truthy,
              EngineSettings.resolveProjection(projection, hfovDeg: hfovDeg) != "fisheye",
              let fx = k["fx"].double, let fy = k["fy"].double, let cx = k["cx"].double, let cy = k["cy"].double,
              let w = k["w"].double, let h = k["h"].double else { return nil }
        let lens = Lens.fromK(fx: fx, fy: fy, cx: cx, cy: cy, w: w, h: h)
        guard lens.fx > 0, lens.fy > 0, lens.w > 0, lens.h > 0 else { return nil }
        if abs((lens.w / lens.h) / (Double(gridW) / Double(gridH)) - 1.0) > kAspectTol { return nil }
        let full = lens.scaledTo(Double(gridW), Double(gridH))
        if let hh = headerHfov {
            if abs(hfovDeg - hh) > 1e-6 { return nil }
        } else if abs(full.hfovDeg - hfovDeg) > kHfovTolDeg {
            return nil
        }
        return full
    }

    /// The collision config of a mode: the frozen config; `nolidar` = `depth.lidar.mode` "off".
    // py: RnD/tools/parity_golden.py:config_for_mode
    public static func configForMode(_ collision: JSONValue, mode: String) -> JSONValue {
        guard mode == "nolidar" else { return collision }
        var cfg = collision
        var depth = cfg["depth"]
        var lidar = depth["lidar"]
        lidar["mode"] = .string("off")
        depth["lidar"] = lidar
        cfg["depth"] = depth
        return cfg
    }
}
