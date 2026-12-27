//
//  Roles.swift
//  HackEye
//
//  Role assignment (HKA26.2 S3): what each item is to the wearer (danger / context / feature / none), with the
//  predicates behind it. A port of `engine/roles/roles.py` (`speed_witness`, `pole_like`, `is_tall_thin` and
//  `is_static_like` are in `RolePredicates`).
//

import Foundation

public nonisolated enum Roles {
    // py: engine/roles/roles.py:not_approaching
    public static func notApproaching(_ it: Item, _ egoSpeedRaw: Double?) -> Bool {
        guard let c = it.closingRaw, let e = egoSpeedRaw else { return false }
        return e >= 0.5 && c < 0.3 * e
    }

    /// The sideways ground velocity the course uses: 0 inside the dead band, capped.
    // py: engine/roles/roles.py:sideways_mps
    public static func sidewaysMps(_ it: Item, _ roles: JSONValue) -> Double {
        guard let v = it.latVel, abs(v) >= (roles["lateralVelDeadbandMps"].double ?? 2.0) else { return 0.0 }
        let cap = roles["lateralVelMaxMps"].double ?? 8.0
        return max(-cap, min(cap, v))
    }

    // py: engine/roles/roles.py:world_course
    public static func worldCourse(_ it: Item, _ roles: JSONValue) -> (Double, Double, Bool)? {
        (roles["courseSource"].string ?? "image") == "world" ? it.wcourse : nil
    }

    /// (seconds to the meeting, lateral m at the meeting) from the image closing and sideways speed.
    // py: engine/roles/roles.py:image_course
    public static func imageCourse(_ it: Item, _ roles: JSONValue) -> (Double, Double)? {
        guard let c = it.closing, c >= (roles["courseMinClosingMps"].double ?? 0.2) else { return nil }
        let tMeet = it.distanceM / c
        return (tMeet, it.lateralM + sidewaysMps(it, roles) * tMeet)
    }

    // py: engine/roles/roles.py:on_collision_course
    public static func onCollisionCourse(_ it: Item, _ roles: JSONValue) -> Bool {
        let maxS = roles["courseMaxSeconds"].double ?? 8.0, latM = roles["beepLateralM"].double ?? 0.9
        if let w = worldCourse(it, roles) { return w.2 && w.0 <= maxS && abs(w.1) <= latM }
        guard let m = imageCourse(it, roles) else { return false }
        return m.0 <= maxS && abs(m.1) <= latM
    }

    /// A mover with an established approach that meets us inside the people zone.
    // py: engine/roles/roles.py:approach_in_zone
    public static func approachInZone(_ it: Item, _ roles: JSONValue, _ laneHalfM: Double) -> Bool {
        guard it.robust == "approach", let c = it.closing, c >= (roles["courseMinClosingMps"].double ?? 0.2) else { return false }
        let tMeet = (it.robustM ?? it.distanceM) / c
        let lat = it.robustLat ?? it.lateralM
        let zone = roles["approachLateralM"].double ?? (roles["peopleSpeakLateralM"].double ?? laneHalfM)
        return tMeet <= (roles["approachMeetMaxS"].double ?? 12.0) && abs(lat + sidewaysMps(it, roles) * tMeet) <= zone
    }

    // py: engine/roles/roles.py:fast_warning
    public static func fastWarning(_ it: Item, _ roles: JSONValue) -> Bool {
        guard let m = imageCourse(it, roles) else { return false }
        return !it.receding && it.distanceM <= (roles["fastWarnMaxM"].double ?? 30.0)
            && m.0 <= (roles["fastWarnSeconds"].double ?? 6.0) && abs(m.1) <= (roles["movingLaneHalfWidthM"].double ?? 3.0)
    }

    // py: engine/roles/roles.py:assign_role
    public static func assignRole(_ it: Item, _ span: (Double, Double)?, _ roles: JSONValue, _ laneHalfM: Double,
                                  _ stepLengthM: Double, _ stationary: Bool = false, _ thinPole: Bool = false) {
        let dangerSteps = roles["dangerSteps"].double ?? 0, finalSteps = roles["finalSteps"].double ?? 0
        it.role = "none"; it.urgency = "none"; it.collision = false; it.summaryOk = false; it.proximity = false
        if it.group == "moving" && (roles["courseSource"].string ?? "image") == "world" {
            it.courseSrc = it.wcourse != nil ? "world" : "image"
        }
        var bigEnough = it.areaM2 >= (roles["minObstacleAreaM2"].double ?? 0.0)
        var along = it.alongPath
        if thinPole && RolePredicates.isTallThin(it) {
            bigEnough = it.areaM2 >= (roles.section("thinPole")["minAreaM2"].double ?? 0.0)
            along = false
        }
        if RolePredicates.isStaticLike(it) {
            let unmeasuredMover = it.group == "moving" && it.moving == nil && it.egoKnown
            let inLane = it.mapJudged ? it.mapCells > 0 : (it.laneHit && !along) || it.mapCells > 0
            if bigEnough && inLane && it.steps <= dangerSteps && !unmeasuredMover {
                it.role = "danger"; it.collision = true
            } else if it.touches && it.distanceM <= (roles["contextMaxDistanceM"].double ?? 0)
                        && it.areaFrac >= (roles["contextMinAreaFraction"].double ?? 0.0)
                        && it.distanceM <= (roles["contextMaxSteps"].double ?? 1e9) * stepLengthM {
                let latOk = abs(it.lateralM) <= (roles["contextMaxLateralM"].double ?? 1e9)
                    || (it.steps <= (roles["contextNearSteps"].double ?? 0.0)
                        && abs(it.lateralM) <= (roles["contextNearLateralM"].double ?? 0.0))
                if latOk { it.role = "context" } else { it.summaryOk = true }
            }
        } else if it.group == "moving" {
            var inSpan = span.map { $0.0 <= it.contactY && it.contactY <= $0.1 + 1e-9 } ?? false
            inSpan = inSpan || it.coasting
            let lat = abs(it.lateralM)
            if it.people { inSpan = inSpan || span == nil }
            let nowReach = it.people ? (roles["movingLaneHalfWidthM"].double ?? laneHalfM + 1.0) : laneHalfM + 1.0
            var course = false
            if it.robust == "recede" {
                // a mover the robust fit measures moving away is no danger
            } else if it.fast && it.moving == true && inSpan && bigEnough && lat <= nowReach && fastWarning(it, roles) {
                it.role = "danger"; it.collision = onCollisionCourse(it, roles)
            } else if it.people {
                if it.moving == true {
                    course = (onCollisionCourse(it, roles) && !it.receding) || it.nearPass
                } else {
                    course = lat <= (roles["beepLateralM"].double ?? laneHalfM)
                }
                let nearSteps = it.steps < (roles["peopleSpeakMinSteps"].double ?? 0.0)
                let movingd = roles["movingDangerSteps"].double ?? dangerSteps
                var limit = movingd
                if it.robust == "approach", let ads = roles["approachDangerSteps"].double, ads > limit,
                   approachInZone(it, roles, laneHalfM) {
                    limit = ads
                }
                var stepsLim = it.steps
                if it.robust == "approach", let rm = it.robustM { stepsLim = min(stepsLim, rm / max(stepLengthM, 1e-6)) }
                if bigEnough && inSpan && stepsLim <= limit {
                    let extended = limit > movingd && it.robust == "approach"
                    if !nearSteps && (lat <= (roles["peopleSpeakLateralM"].double ?? laneHalfM) || extended) {
                        it.role = "danger"; it.collision = course
                    } else if nearSteps && course {
                        it.role = "danger"; it.collision = true; it.speak = it.nearPass
                    }
                }
                if !it.fast && bigEnough && inSpan && it.moving == true && it.approaching && !it.receding && !course
                    && it.steps <= (roles["proximitySteps"].double ?? 0.0) && lat <= (roles["proximityLateralM"].double ?? 0.0) {
                    it.proximity = true
                }
            }
        } else if it.group == "feature" {
            if it.landmark {
                if it.touches && !it.clipped
                    && it.steps <= (roles["landmarkSteps"].double ?? (roles["featureSteps"].double ?? 0)) {
                    it.role = "feature"
                }
            } else if it.laneHit && !it.alongPath && !it.clipped && it.laneCover >= (roles["featureMinLaneCover"].double ?? 0)
                        && it.steps <= (roles["featureSteps"].double ?? 0) {
                it.role = "feature"
            }
        }
        if it.role == "danger" { it.urgency = it.collision && it.steps <= finalSteps ? "final" : "danger" }
    }
}
