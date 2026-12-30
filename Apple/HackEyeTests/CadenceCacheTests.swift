//
//  CadenceCacheTests.swift
//  HackEyeTests
//
//  The cadence window memo: a hit is exactly what a recompute gives; the hit rate on a live replay.
//

import Foundation
import Testing
@testable import HackEye

@Suite("Cadence window cache")
struct CadenceCacheTests {
  private func series(seed: UInt64, n: Int, hz: Double, step: Double) -> (t: [Double], y: [Double], x: [Double]) {
    var s = seed
    func r() -> Double {
      s = s &* 6_364_136_223_846_793_005 &+ 1_442_695_040_888_963_407
      return Double(s >> 11) / Double(1 << 53) - 0.5
    }
    let t = (0..<n).map { Double($0) / hz }
    let y = t.map { sin(2 * .pi * step * $0) + 0.3 * r() }
    let x = t.map { 0.5 * sin(2 * .pi * step * 0.5 * $0) + 0.3 * r() }
    return (t, y, x)
  }

  @Test func cachedEqualsRecomputeBitwise() {
    let cache = Cadence.WindowCache(generationSize: 64)  // small, so the generations roll over (few hits)
    let big = Cadence.WindowCache(generationSize: 8192)
    var compared = 0
    for (seed, hz, step) in [(1, 30.0, 1.9), (2, 60.0, 2.4), (3, 29.7, 0.5), (4, 60.0, 1.1)] as [(UInt64, Double, Double)] {
      let sr = series(seed: seed, n: 1500, hz: hz, step: step)
      for pass in 0..<3 {
        for withDx in [false, true] {
          let args = (windowS: 4.0, bandHz: [0.8, 3.5], minPeakRatio: 3.0)
          let a = Cadence.estimateCadence(sr.t, sr.y, windowS: args.windowS, bandHz: args.bandHz,
                                          minPeakRatio: args.minPeakRatio, dx: withDx ? sr.x : nil, cache: cache)
          let c = Cadence.estimateCadence(sr.t, sr.y, windowS: args.windowS, bandHz: args.bandHz,
                                          minPeakRatio: args.minPeakRatio, dx: withDx ? sr.x : nil, cache: big)
          let b = Cadence.estimateCadence(sr.t, sr.y, windowS: args.windowS, bandHz: args.bandHz,
                                          minPeakRatio: args.minPeakRatio, dx: withDx ? sr.x : nil)
          #expect(c.map(\.bitPattern) == b.map(\.bitPattern))
          #expect(a.map(\.bitPattern) == b.map(\.bitPattern), "seed \(seed) pass \(pass) dx \(withDx)")
          compared += a.count
        }
      }
    }
    #expect(compared > 10_000)
    #expect(cache.misses > 0 && big.hits > big.misses)
  }

  @Test func differentParametersDoNotShareEntries() {
    let cache = Cadence.WindowCache()
    let sr = series(seed: 7, n: 300, hz: 30, step: 1.8)
    let seg = sr.y[0..<120]
    func run(_ band: (Double, Double), _ ratio: Double, _ minStep: Double, _ h: Double, dt: Double = 1 / 30) -> (Double, Double) {
      (Cadence.windowCadence(seg, dt: dt, band: band, minPeakRatio: ratio, segDx: nil, minStepHz: minStep,
                             harmonicRatio: h, cache: cache),
       Cadence.windowCadence(seg, dt: dt, band: band, minPeakRatio: ratio, segDx: nil, minStepHz: minStep,
                             harmonicRatio: h))
    }
    for _ in 0..<2 {
      let cases: [((Double, Double), Double, Double, Double, Double)] = [
        ((0.8, 3.5), 3.0, 1.4, 0.25, 1.0 / 30.0), ((0.8, 3.5), 3.0, 1.4, 0.25, 1.0 / 29.0),
        ((1.0, 3.5), 3.0, 1.4, 0.25, 1.0 / 30.0), ((0.8, 3.5), 1.5, 1.4, 0.25, 1.0 / 30.0),
        ((0.8, 3.5), 3.0, 2.4, 0.25, 1.0 / 30.0), ((0.8, 3.5), 3.0, 1.4, 0.05, 1.0 / 30.0),
      ]
      for (b, r, m, h, dt) in cases {
        let (c, u) = run(b, r, m, h, dt: dt)
        #expect(c.bitPattern == u.bitPattern)
      }
    }
    #expect(cache.hits == 6 && cache.misses == 6)
  }

  /// The causal replay (as `LiveRunnerTests.causal`) with the cache and without: the same documents; reports the hit rate.
  @Test("Live replay: same events with the cache, and its hit rate", arguments: S2SceneTests.cases)
  func replayHitRate(_ name: String) throws {
    let g = try GoldenCase(name)
    let inp = g.inputs
    let m = try #require(inp.motion)
    func run(cached: Bool) -> (LiveRunner, Double) {
      let r = LiveRunner(base: LiveRunnerTests.base(g))
      for i in 0..<inp.times.count {
        let t = inp.times[i]
        let mi = LiveRunnerTests.motion(m, upTo: t)
        let si = inp.sensors.map { LiveRunnerTests.sensors($0, upTo: t) }
        guard r.state != nil || LiveRunner.ready(motion: mi, sensors: si) else { continue }
        if cached, r.state?.cadenceCache == nil { r.state?.cadenceCache = Cadence.WindowCache() }  // the runner has none since 26.4.2
        r.step(LiveRunnerTests.frame(inp, i), motion: mi, sensors: si)
      }
      return (r, r.state?.cadenceCache?.hitRate ?? 0)
    }
    let (a, rate) = run(cached: true)
    let (b, _) = run(cached: false)
    let sa = try #require(a.finish()), sb = try #require(b.finish())
    #expect(sa.eventsDoc == sb.eventsDoc)
    #expect(sa.hazardsDoc == sb.hazardsDoc)
    let c = a.state?.cadenceCache
    print("CADHIT|\(name)|frames \(a.frames) hits \(c?.hits ?? 0) misses \(c?.misses ?? 0) rate \(String(format: "%.3f", rate))")
  }

  @Test func benchmarkRefreshSizedSequence() {
    // a refresh: ~276 windows of 4 s at 60 Hz (240 samples) with a side channel, 30 s of series
    let sr = series(seed: 11, n: 1800, hz: 60, step: 1.9)
    func once(_ cache: Cadence.WindowCache?) -> Double {
      Cadence.estimateCadence(sr.t, sr.y, windowS: 4, bandHz: [0.8, 3.5], minPeakRatio: 3, dx: sr.x, cache: cache).reduce(0, +)
    }
    let reps = 5
    var sink = 0.0
    let t0 = ContinuousClock.now
    for _ in 0..<reps { sink += once(nil) }
    let t1 = ContinuousClock.now
    let cache = Cadence.WindowCache(generationSize: 4096)
    sink += once(cache)  // the first call fills
    let t2 = ContinuousClock.now
    for _ in 0..<reps { sink += once(cache) }  // all hits
    let t3 = ContinuousClock.now
    func ms(_ d: Duration, _ n: Int) -> Double { (Double(d.components.attoseconds) / 1e15 + Double(d.components.seconds) * 1e3) / Double(n) }
    print("BENCH cadence refresh (30 s @60 Hz, 4 s windows, dx): uncached \(String(format: "%.1f", ms(t1 - t0, reps))) ms,"
          + " first (miss + key) \(String(format: "%.1f", ms(t2 - t1, 1))) ms, all hits \(String(format: "%.1f", ms(t3 - t2, reps))) ms (\(sink))")
  }

  /// Longer than the 30 s window (the clip tiled, as `LiveRunnerTests.refreshCostIsBounded`): the crop slides.
  @Test func slidingWindowHitRate() throws {
    let g = try GoldenCase("t0068-0080__nolidar")
    let inp = g.inputs
    let m = try #require(inp.motion), sens = try #require(inp.sensors)
    let lo = max(m.t.first ?? 0, inp.times[0] - 1), hi = m.t.last ?? 0
    let mc = LiveRunnerTests.motion(m, upTo: hi), period = hi - lo + 0.05
    let (mt, st) = LiveRunnerTests.tiled(LiveRunner.crop(mc, from: lo), LiveRunner.crop(sens, from: lo), period: period, n: 8)
    let r = LiveRunner(base: LiveRunnerTests.base(g))
    var t = inp.times[0] + 2
    let tEnd = lo + 8 * period - 1
    var i = 0
    var atEarly: (Int, Int) = (0, 0)
    while t < tEnd {
      let k = i % inp.times.count
      let fr = LiveRunner.Frame(t: t, grid: inp.grids[k], depth: inp.depth.map { $0.maps[k] })
      r.step(fr, motion: LiveRunnerTests.motion(mt, upTo: t), sensors: LiveRunnerTests.sensors(st, upTo: t))
      if r.state?.cadenceCache == nil { r.state?.cadenceCache = Cadence.WindowCache() }  // the runner has none since 26.4.2
      if t - lo < 30, let c = r.state?.cadenceCache { atEarly = (c.hits, c.misses) }
      t += 1.0; i += 1
    }
    let c = try #require(r.state?.cadenceCache)
    print("CADHIT|sliding|steps \(i) before 30 s: hits \(atEarly.0) misses \(atEarly.1); total hits \(c.hits) misses \(c.misses)"
          + " rate \(String(format: "%.3f", c.hitRate)); after 30 s rate "
          + String(format: "%.3f", Double(c.hits - atEarly.0) / Double(max(1, c.hits + c.misses - atEarly.0 - atEarly.1))))
  }
}
