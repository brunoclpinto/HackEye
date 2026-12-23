//
//  Classes.swift
//  HackEye
//
//  engine/core/classes.py: config class names resolved to the ids of the model, plus the grid constants.
//

import Foundation

public nonisolated enum Classes {
    public static let itemGroups = ["static", "moving", "feature"]
    /// A grid cell outside the analysed window: no class, never a surface or an item.
    public static let noData: UInt8 = 255
}

// py: engine/core/classes.py:ClassIds
public nonisolated struct ClassIds: Sendable {
    /// Surface group -> class ids, in config order (Python dict order: ties go to the first group).
    public var surfaceGroups: [(group: String, ids: [Int])]
    public var inside: [Int]
    public var items: [String: [Int]]
    public var names: [String]
    public var people: Set<String>
    public var fast: Set<String>
    public var thin: Set<String>
    public var landmark: Set<String>

    public func surfaceGroup(_ name: String) -> [Int] { surfaceGroups.first { $0.group == name }?.ids ?? [] }
}

// py: engine/core/classes.py:resolve_class_ids
public nonisolated func resolveClassIds(_ config: JSONValue, _ classNames: [String]) -> ClassIds {
    var index: [String: Int] = [:]
    for (i, n) in classNames.enumerated() where index[n] == nil { index[n] = i }
    func idsOf(_ names: [String]) -> [Int] { names.compactMap { index[$0] } }  // unknown names: skipped (warned once)
    let surf = config["surfaces"], cls = config["classes"]
    return ClassIds(
        surfaceGroups: (surf["groups"].items ?? []).map { ($0.key, idsOf($0.value["classes"].strings ?? [])) },
        inside: idsOf(surf["inside"].strings ?? []),
        items: Dictionary(uniqueKeysWithValues: Classes.itemGroups.map { ($0, idsOf(cls[$0].strings ?? [])) }),
        names: classNames,
        people: Set(cls["people"].strings ?? []),
        fast: Set(cls["fast"].strings ?? []),
        thin: Set(cls["thin"].strings ?? []),
        landmark: Set(cls["landmark"].strings ?? []))
}
