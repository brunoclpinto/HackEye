//
//  Pipeline.swift
//  HackEye
//
//  engine/pipeline/pipeline.py: `setup`, the registered stages frame by frame, `finish` (S6, X7); and
//  engine/pipeline/keyframe.py (the frozen config analyses every tick: `perception.keyframeEvery` 1, so the
//  propagation between keyframes is never reached and is not ported).
//

import Foundation

public nonisolated enum Keyframe {
    /// `perception.keyframeEvery` (>= 1).
    // py: engine/pipeline/keyframe.py:every
    public static func every(_ config: JSONValue) -> Int {
        max(1, config.section("perception")["keyframeEvery"].int ?? 1)
    }

    // py: engine/pipeline/keyframe.py:is_keyframe
    public static func isKeyframe(_ s: RunState, _ i: Int) -> Bool { s.kfEvery <= 1 || i % s.kfEvery == 0 }
}

// py: engine/pipeline/pipeline.py:Pipeline
public nonisolated final class Pipeline: @unchecked Sendable {
    public let stages: [Stage]

    public init(stages: [Stage] = Stages.all) {
        precondition(stages.allSatisfy { _ in true })
        self.stages = stages
    }

    /// Runs the whole pass over the inputs. `afterStage` is called after every stage (the golden replay compares
    /// the stage's writes there). Returns the final run state with the hazards / events documents (`finish`).
    // py: engine/pipeline/pipeline.py:Pipeline.run
    @discardableResult
    public func run(_ inputs: PipelineInputs, afterStage: ((Stage, RunState, FrameState) -> Void)? = nil) -> RunState {
        let s = Stages.setup(inputs)
        precondition(s.kfEvery == 1, "perception.keyframeEvery > 1 is not ported")
        // v26.6.7: "arkit" / "auto" with usable poses: the track is fed from the recording's arrays, every pose up to
        // the frame time plus ego.setupSensorLeadS (the phone adds each pose when its frame arrives)
        let lead = s.egoCfg["setupSensorLeadS"].double ?? 0.10
        if s.poseEffective == "arkit", s.sensors != nil { s.arPose = ARPoseTrack() }
        for i in 0..<s.n {
            let f = begin(s, i)
            if let ar = s.arPose, let sens = s.sensors { ar.feed(sens, upto: max(f.t + lead, f.t)) }
            for st in stages {
                st.fn(s, f)
                afterStage?(st, s, f)
            }
        }
        Stages.finish(s)
        return s
    }

    /// The frame preamble of the loop: index, time, dt, grid, keyframe.
    public func begin(_ s: RunState, _ i: Int) -> FrameState {
        let f = FrameState()
        f.i = i
        f.t = s.times[i]
        f.dt = max(0.0, f.t - s.prevT)
        s.prevT = f.t
        f.grid = s.grids[i]
        f.keyframe = Keyframe.isKeyframe(s, i)
        return f
    }
}
