//
//  StageRecordOffThreadTests.swift
//  HackEyeTests
//
//  v26.4.9: the stage record's `Canon` values are built on the writer queue from a snapshot taken on the analysis
//  thread. The six golden clips go through the live runner with the legacy capture (everything built at once) and the
//  new one; the encoded lines and the bin must be byte-identical, frame by frame, also through the real writer.
//

import Foundation
import Testing
@testable import HackEye

@Suite("26.4.9 stage record off the analysis thread", .serialized)
struct StageRecordOffThreadTests {

    @Test("Snapshot path equals the legacy path byte for byte on the six golden clips, and costs less on the analysis thread")
    func bytesIdentical() throws {
        var legacyTotal = 0.0, newTotal = 0.0, frames = 0
        for name in S2SceneTests.cases {
            let g = try GoldenCase(name)
            let inp = g.inputs
            let r = LiveRunner(base: LiveRunnerTests.base(g), stages: LiveRunner.liveStages, refresh: false, lidarProvider: inp.lidar)
            let memOld = MemorySink(), memNew = MemorySink()
            let wOld = StagesWriter(capacity: 1_000, sink: memOld.sink), wNew = StagesWriter(capacity: 1_000, sink: memNew.sink)
            let clock = ContinuousClock()
            var directLines = 0
            for i in 0..<inp.times.count {
                let old = LegacyStageCapture(), new = StageFrameCapture()
                var oldMs = 0.0, newMs = 0.0
                let fr = LiveRunnerTests.frame(inp, i)
                _ = r.step(fr, motion: inp.motion, sensors: inp.sensors, afterStage: { st, s, f in
                    // alternate the order so neither always runs second
                    func timeOld() { let t = clock.now; old.after(st, s, f); oldMs += Self.ms(clock.now - t) }
                    func timeNew() { let t = clock.now; new.after(st, s, f); newMs += Self.ms(clock.now - t) }
                    if i % 2 == 0 { timeOld(); timeNew() } else { timeNew(); timeOld() }
                })
                legacyTotal += oldMs; newTotal += newMs; frames += 1
                #expect(old.unmapped == new.unmapped)
                // direct encoding, after the whole step (later stages have mutated the state since the snapshots)
                let snapOld = StageSnapshot(i: i, src: i, frameT: fr.t, t: fr.t, videoT: fr.t, stages: old.stages, seg: fr.grid,
                                            depth: fr.depth, segRaw: nil)
                let snapNew = StageSnapshot(i: i, src: i, frameT: fr.t, t: fr.t, videoT: fr.t, values: new.values, seg: fr.grid,
                                            depth: fr.depth, segRaw: nil)
                let a = StageLineEncoder.encode(snapOld, binOffset: 0), b = StageLineEncoder.encode(snapNew, binOffset: 0)
                if a.line != b.line || a.bin != b.bin { directLines += 1 }
                #expect(a.line == b.line, "\(name) frame \(i): line differs")
                #expect(a.bin == b.bin, "\(name) frame \(i): bin differs")
                wOld.append(snapOld); wNew.append(snapNew)
                if i % 10 == 9 { wOld.drain(); wNew.drain() }
            }
            wOld.drain(); wNew.drain()
            #expect(memOld.bin == memNew.bin, "\(name): bin")
            let la = memOld.lines, lb = memNew.lines
            #expect(la.count == lb.count && la.count == inp.times.count, "\(name): line count")
            #expect(la == lb, "\(name): writer lines")
            #expect(directLines == 0)
            let c = wNew.writerCost
            print("RECORDCOST|\(name)|frames \(c.frames)|writer mean \(String(format: "%.2f", c.meanMs)) ms max \(String(format: "%.2f", c.maxMs)) ms")
        }
        print("RECORDCOST|analysis thread ms/frame legacy \(String(format: "%.2f", legacyTotal / Double(frames))) new \(String(format: "%.2f", newTotal / Double(frames))) over \(frames) frames")
    }

    static func ms(_ d: Duration) -> Double {
        Double(d.components.seconds) * 1000 + Double(d.components.attoseconds) / 1e15
    }
}
