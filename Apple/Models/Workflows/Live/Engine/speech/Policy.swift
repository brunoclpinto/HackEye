//
//  Policy.swift
//  HackEye
//
//  engine/speech/policy.py: `SpeechPolicy`. HKA26.2 X3 has only the skeleton the scene stages call; the policy itself
//  (phrases, timing, composition rules) is ported in X7 (S6).
//

import Foundation

// py: engine/speech/policy.py:SpeechPolicy
public nonisolated final class SpeechPolicy: @unchecked Sendable {
    /// The `surface_adopted` calls so far (old, new, announce); X7 turns them into phrases.
    public private(set) var adoptions: [(t: Double?, old: String?, new: String, announce: Bool)] = []

    public init() {}

    // py: engine/speech/policy.py:SpeechPolicy.surface_adopted
    public func surfaceAdopted(_ old: String?, _ new: String, _ surfaces: JSONValue, _ announce: Bool) {
        adoptions.append((nil, old, new, announce))
    }
}
