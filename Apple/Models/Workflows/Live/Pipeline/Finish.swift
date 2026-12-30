//
//  Finish.swift
//  HackEye
//
//  engine/pipeline/stages.py (HKA26.2 S6): `output_frame` (one hazards.json frame per analysed frame), `_lidar_ego`
//  and `finish` (the tone events and beeps episodes, the sorted events list, the hazards document).
//

import Foundation

extension Stages {
    @inline(__always) static func r(_ x: Double?, _ nd: Int) -> JSONValue { jopt(roundOpt(x, nd)) }

    /// The ego block's camera height (with its source) and LiDAR fields; nothing without a LiDAR run.
    // py: engine/pipeline/stages.py:_lidar_ego
    static func lidarEgo(_ s: RunState, _ f: FrameState) -> [(String, JSONValue)] {
        guard let lidar = s.lidar else { return [] }
        let h = lidar.heightM()
        var out: [(String, JSONValue)] = [("cameraHeightM", r(h ?? s.settings.cameraHeightM, 3)),
                                          ("cameraHeightSource", .string(h == nil ? "setting" : "lidar"))]
        if let lo = f.lidOut {
            out += [("lidarPixels", jint(lo.lidarPixels)), ("lidarHeightM", jopt(lo.lidarHeightM)),
                    ("lidarPitchDeg", jopt(lo.lidarPitchDeg))]
        }
        return out
    }

    static func egoSensPairs(_ e: EgoSens) -> [(String, JSONValue)] {
        guard e.present else { return [] }
        var d: [(String, JSONValue)] = [("pitchDeg", jopt(e.pitchDeg)), ("rollDeg", jopt(e.rollDeg))]
        if let g = e.gps {
            d.append(("gps", jobj([("lat", jopt(g.lat)), ("lon", jopt(g.lon)), ("speedMps", jopt(g.speedMps)),
                                   ("dop", jnum(g.dop)), ("fix", jint(g.fix)), ("good", .bool(g.good))])))
        } else {
            d.append(("gps", .null))
        }
        if let v = e.rollCorrectDeg { d.append(("rollCorrectDeg", jnum(v))) }
        if let v = e.horizonImageY { d.append(("horizonImageY", jnum(v))) }
        if let v = e.pitchRateDegS { d.append(("pitchRateDegS", jnum(v))) }
        return d
    }

    // py: engine/pipeline/stages.py:output_frame
    static func outputFrame(_ s: RunState, _ f: FrameState) {
        f.speedKnown = f.egoSpeed != nil
        guard let geo = f.geo else { return }
        var ego: [(String, JSONValue)] = [
            ("speedMps", r(f.egoSpeed, 2)), ("cadenceHz", r(f.cadence, 2)), ("stepLengthM", jnum(pyRound(s.stepLen, 2))),
            ("headingDeg", r(f.heading, 1)), ("stationary", .bool(f.stationary)),
        ]
        ego += egoSensPairs(f.egoSens)
        ego += f.egoPose.sorted { $0.key < $1.key }.map { ($0.key, jnum($0.value)) }
        let dsOff = s.depthMaps == nil || f.ds == nil
        ego += [
            ("depthAnchor", r(f.aNow, 4)), ("depthAnchorMode", s.anchorMode.map { .string($0) } ?? .null),
            ("depthPitchDeg", s.plane ? r(s.anchor?.pitchDeg, 1) : .null),
            ("depthCameraHeightUnits", s.plane ? r(s.anchor?.heightUnits, 4) : .null),
            ("depthGaitCheck", s.plane ? r(s.gaitCheck?.value, 3) : .null),
            ("depthScale", jopt(f.depthScaleOut)),
            ("depthScaleSource", .string(dsOff ? "none" : (s.depthScaleSource ?? "none"))),
            ("depthLevel", !s.relative || f.ds == nil ? .null : r(f.ds, 4)),
            ("depthLevelSource", !s.relative || f.ds == nil ? .null : (s.cSource.map { .string($0) } ?? .null)),
            ("scale", jnum(pyRound(s.scale.value, 3))),
            ("scaleSource", .string(s.scale.fromGait ? "gait" : s.scale.k != nil ? "prior" : "none")),
            ("estimated", jobj([("speed", .bool(f.speedKnown!)), ("cadence", .bool(f.cadence != nil)), ("stepLength", .bool(false))])),
        ]
        if s.mobile { ego.append(("groundVisibleFromM", r(f.groundVisible, 2))) }
        ego += lidarEgo(s, f)
        if s.walkOn { ego += [("walkYawDeg", r(f.walkYaw, 2)), ("walkYawSource", f.walkSrc.map { .string($0) } ?? .null)] }
        var frame: [(String, JSONValue)] = [
            ("index", jint(f.i)), ("t", jnum(pyRound(f.t, 4))), ("horizonY", jnum(pyRound(s.horizon, 4))),
            ("horizonEstimated", .bool(f.raw != nil || s.hzAbs)),
            ("region", f.region.map { jobj([("surface", .string($0.group)), ("label", .string($0.label)),
                                           ("rows", Hazards.regionRows($0))]) } ?? .null),
            ("lane", Hazards.lanePolygon(geo, s.laneHalf, (s.roles["dangerSteps"].double ?? 0) * s.stepLen,
                                         s.geoCfg["dangerConeFromM"].double)),
            ("ego", jobj(ego)),
            ("pathChange", .bool(f.pathChange ?? false)),
        ]
        if s.kfEvery > 1 { frame.append(("keyframe", .bool(f.keyframe))) }
        if let dc = f.dcRep { frame.append(("depthCorrection", dc)) }
        if let smap = s.smap {
            frame.append(("corridor", f.corridorOut ?? .null))
            if let fe = smap.feLines, fe.truthy { frame.append(("faceEdgeLines", fe)) }
        }
        if let wt = f.wtOut { frame.append(("worldTracks", .array(wt))) }
        let items = (f.items ?? []).stableSorted { $0.steps < $1.steps }
        frame.append(("hazards", .array(items.map { Hazards.hazardJSON($0, s.gh, s.gw, s.fullAll) })))
        s.framesOut.append(jobj(frame))
    }

    /// World-track defaults (engine/worldtracks/tracks.py `DEFAULTS`): the settings block of the hazards document.
    static let worldTracksDefaults = #"{"enabled": true, "accelStaticMps2": 0.05, "accelMoverMps2": 1.5, "rangeSigmaFrac": 0.12, "bearingSigmaDeg": 1.0, "rangeSigmaMinM": 0.1, "nonDepthRangeFactor": 2.0, "initSpeedSigmaStaticMps": 0.3, "initSpeedSigmaMoverMps": 2.0, "gateChi2": 9.21, "fovMarginDeg": 3.0, "coastMaxS": 4.0, "maxSigmaM": 3.0, "behindDropM": 2.0, "maxRangeM": 30.0, "horizonS": 8.0, "itemRadiusM": 0.3, "maxTracksOut": 40, "skipClasses": ["building", "structure bridge", "structure tunnel", "bridge", "tunnel"], "extendedClasses": ["curb", "crosswalk", "barrier", "barrier fence", "barrier guard-rail", "barrier wall", "divider", "nature vegetation", "vegetation", "terrain", "nature terrain", "fence", "wall", "guard-rail"], "headingSigmaDegPerS": 0.5, "poseSigmaMaxS": 4.0, "staticVelocityDamping": 0.5, "dampingDirectionalS": 1.0, "dampingDirectionalMinM": 0.15, "dampingDirectionalRatio": 0.6, "moverPromoteMps": 0.8, "moverPromoteS": 1.0, "missDropS": 1.0, "reviveS": 1.0, "reidOneToOne": true, "classMismatchCost": 2.0, "trustMinS": 0.5, "trustMaxSigmaM": 0.5, "trustMaxSpeedSigmaMps": 0.3, "model": "rule", "learnedWeights": "/hackeye-models/Tracks-HackEye26.4.6.pt", "assocMinP": 0.0, "assocPreGateChi2": 0.0}"#
    static let learnedKeys = ["model", "learnedWeights", "assocMinP", "assocPreGateChi2"]

    /// The tone events, the sorted events list and the hazards document (`s.hazardsDoc`, `s.eventsDoc`).
    // py: engine/pipeline/stages.py:finish
    static func finish(_ s: RunState) {
        let tones = s.config["tones"]
        let (toneEv, episodes) = Tones.toneEvents(s.frameCollision, s.times, tones, s.frameProximity, s.cwMarks,
                                                  Tones.resolveSounds(tones, s.sounds).kinds)
        SpeechPolicy.exportSpoken(s.events)
        s.events += toneEv
        s.events += episodes
        s.events = s.events.stableSorted { a, b in
            func key(_ e: SpeechEvent) -> (Double, Int, Int) {
                let ty = e["type"]?.string ?? ""
                return (e["t"]?.double ?? 0, ty != "speech" ? 1 : 0, ty != "beeps" ? 1 : 0)
            }
            return key(a) < key(b)
        }
        let version = s.config["version"]
        let st = s.settings
        var settings: [(String, JSONValue)] = [("mount", .string(st.mount)), ("hfovDeg", jnum(st.hfovDeg))]
        if let k = s.kLens {
            settings.append(("lens", jobj([("fx", jnum(k.fx)), ("fy", jnum(k.fy)), ("cx", jnum(k.cx)), ("cy", jnum(k.cy)),
                                           ("w", jnum(k.w)), ("h", jnum(k.h)), ("model", .string(k.model.rawValue)),
                                           ("source", .string("K"))])))
        }
        if s.tilt { settings.append(("groundGeometry", .string("tilt"))) }
        settings += [
            ("cameraHeightM", jnum(st.cameraHeightM)), ("laneHalfWidthM", jnum(s.laneHalf)), ("priorStepLengthM", jnum(s.stepLen0)),
            ("stepLengthM", ["gps", "noGps"].contains(s.stepSource) ? jnum(s.stepLen0) : jopt(st.stepLengthM)),
            ("stepLengthSource", .string(s.stepSource)), ("gpsStepWindowsS", jnum(s.stepWindowsS)),
        ]
        if let g = s.stepInfo {
            settings.append(("gpsStep", jobj([("stepM", jnum(pyRound(g.stepM, 3))), ("raw", jnum(pyRound(g.raw, 3))),
                                              ("windowsS", jnum(pyRound(g.windowsS, 3))), ("samples", jint(g.samples)),
                                              ("p10", jnum(pyRound(g.p10, 3))), ("p90", jnum(pyRound(g.p90, 3)))])))
        }
        settings.append(("userHeightM", jopt(st.userHeightM)))
        if let sr = st.stepRatio { settings.append(("stepRatio", jnum(pyRound(sr, 4)))) }
        settings += [
            ("cameraLocation", st.cameraLocation.map { .string($0) } ?? .null),
            ("cameraSide", st.cameraSide.map { .string($0) } ?? .null), ("lateralOffsetM", jnum(s.latOff)),
            ("objectDistance", .string(st.objectDistance)), ("useHorizon", .bool(st.useHorizon)),
        ]
        var doc: [(String, JSONValue)] = [
            ("version", version), ("projection", .string(s.projection)), ("distanceSource", .string(s.source)),
            ("settings", .null), ("gridW", jint(s.gw)), ("gridH", jint(s.gh)), ("egoAvailable", .bool(s.mser != nil)),
            ("frames", .array(s.framesOut)),
        ]
        if s.onePose && s.smap != nil { settings.append(("onePose", .bool(true))) }
        // v26.4.4: only when the ARKit pose runs, so the legacy output is unchanged
        if s.poseEffective == "arkit" {
            settings.append(("ego", jobj([("poseSource", .string(s.poseSource)), ("poseSourceEffective", .string("arkit"))])))
        }
        if s.mapMode {
            settings.append(("sourceMode", .string("map")))
            settings.append(("sourceCounts", jobj(["map", "track", "image"].map { ($0, jint(s.srcCounts[$0] ?? 0)) })))
        }
        if s.policy.predOn {
            let p = s.policy.predStats
            settings.append(("predictive", jobj([("phrases", jint(p.phrases)), ("changed", jint(p.changed)), ("dropped", jint(p.dropped))])))
        }
        if let sser = s.sser {
            settings += [
                ("headingSource", .string(s.headingSource)), ("cadenceSource", .string(s.cadenceSource)),
                ("stationarySource", .string(s.stationarySource)), ("horizonSource", .string(s.hzSource)),
                ("gyroBiasDegPerS", jnum(sser.biasDegPerS)), ("gyroBiasSource", .string(sser.biasSource)),
                ("gpsUpdates", jint(s.headingSource == "imu+gps" ? (sser.gpsUpdates ?? 0) : 0)),
            ]
        }
        if s.cellScale.on {
            let c = s.cellScale
            settings.append(("cells", jobj([
                ("on", .bool(c.on)), ("cellDeg", jnum(pyRound(c.cellDeg, 5))), ("goproCellDeg", jnum(pyRound(Cells.goproCellDeg, 5))),
                ("linear", jnum(pyRound(c.lin, 5))), ("area", jnum(pyRound(c.area, 5))),
                ("keys", jobj(s.cellKeys.map { ($0.0, .array([jnum($0.1), jnum($0.2)])) })),
            ])))
        }
        if s.walkOn {
            var wf: [(String, JSONValue)] = [("mode", .string("walking")), ("estimator", .string(s.walkLabel))]
            // v26.4.10: with the ARKit estimator its totals are the run's (the series' are the fallback's)
            if let ar = s.arWalk {
                let w = ar.info()
                wf += [("observations", jint(w.observations)), ("estimates", jint(w.estimates)),
                       ("medianDeg", jnum(w.medianDeg)), ("iqrDeg", jnum(w.iqrDeg))]
                if let base = s.walkBase, let fb = s.walkInfo {
                    wf += [("fallback", .string(base)),
                           ("fallbackInfo", jobj([("observations", jint(fb.observations)), ("estimates", jint(fb.estimates)),
                                                  ("medianDeg", jnum(fb.medianDeg)), ("iqrDeg", jnum(fb.iqrDeg))]))]
                }
            } else if let w = s.walkInfo {
                wf += [("observations", jint(w.observations)), ("estimates", jint(w.estimates)),
                       ("medianDeg", jnum(w.medianDeg)), ("iqrDeg", jnum(w.iqrDeg))]
                // `walking_yaw_foe` names its source (its harness diagnostics shifts / segments are offline only)
                if s.walkLabel == "foe" { wf.append(("source", .string("foe"))) }
            }
            settings.append(("walkingFrame", jobj(wf)))
        }
        if s.objFactor != nil || s.lidar != nil {
            var dm: [(String, JSONValue)] = []
            if let of = s.objFactor { dm.append(("objectFactor", jnum(of))) }
            if s.lidar != nil {
                dm.append(("lidar", jobj([("nearM", jnum(s.lidCfg["nearM"].double ?? 5.0)), ("blendM", jnum(s.lidCfg["blendM"].double ?? 1.0)),
                                          ("holdOut", s.lidCfg["holdOut"].isNull ? jint(0) : s.lidCfg["holdOut"])])))
            }
            settings.append(("depthMobile", jobj(dm)))
        }
        doc[3] = ("settings", jobj(settings))
        let tEnd = s.n > 0 ? s.times[s.times.count - 1] : 0.0
        if s.coast.on {
            for tid in s.coast.active.keys { s.coast.end(tid, tEnd, "end") }
            doc.append(("coast", jobj([("episodes", .array(s.coast.episodes))])))
        }
        if s.pbOn {
            doc.append(("people", jobj([("counts", jobj(s.pbCounts.keys.sorted().map { ($0, jint(s.pbCounts[$0]!)) })),
                                        ("log", .array(s.pbLog))])))
        }
        if s.hold.on {
            for tid in s.hold.active.keys { s.hold.end(tid, tEnd, "end") }
            doc.append(("hold", jobj([("episodes", .array(s.hold.episodes))])))
        }
        if s.wtracks.on {
            var wt = (try? JSONValue.parse(Data(worldTracksDefaults.utf8))) ?? .null
            wt = wt.merged(s.config.section("worldTracks"))
            if case .object(var o) = wt {
                for k in learnedKeys { o.removeValue(forKey: k) }
                wt = .object(o)
            }
            doc.append(("worldTracksSettings", wt))
        }
        if let w = s.window { doc.append(("window", jobj([("c0", jint(w.c0)), ("cols", jint(w.cols))]))) }
        s.hazardsDoc = jobj(doc)
        s.eventsDoc = jobj([("version", version), ("events", .array(s.events.map(\.json)))])
    }
}
