//
//  LegacyStageCapture.swift
//  HackEyeTests
//
//  v26.4.9 reference: `StageFrameCapture.after` as it was through v26.4.8 (the `Canon` values of every write built
//  on the analysis thread). `StageRecordOffThreadTests` compares the new snapshot path with it byte for byte.
//

import Foundation
@testable import HackEye

final class LegacyStageCapture {
    private(set) var stages: [(stage: String, writes: [(String, Canon)])] = []
    private(set) var unmapped: [String] = []

    func after(_ st: Stage, _ s: RunState, _ f: FrameState) {
        var writes: [(String, Canon)] = []
        for attr in st.writes {
            let key = "\(st.name).\(attr)"
            if StageRecordSpec.skipped[key] != nil { continue }
            guard let v = SceneCanon.value(attr, s, f) ?? ObjectCanon.value(attr, s, f) else {
                unmapped.append(key)
                continue
            }
            if StageRecordSpec.skippedWhenObject[key] != nil, case .string = v { continue }
            writes.append((attr, v))
        }
        if !writes.isEmpty { stages.append((st.name, writes)) }
    }
}
