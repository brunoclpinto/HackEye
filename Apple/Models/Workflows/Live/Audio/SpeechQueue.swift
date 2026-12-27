//
//  SpeechQueue.swift
//  HackEye
//
//  HKA26.2 X7: the queueing and interruption rules of the Lab player (audio.js, v26.1.15 "the player owns the speech
//  queue"): one phrase speaks at a time; a phrase of higher priority (final > danger > feature > surface > context)
//  cuts the one speaking and speaks at once (a cut phrase that was never heard goes back to the queue); an equal or
//  lower one waits, best first, then oldest; a waiting phrase that cannot start within `lateS` of its event time is
//  dropped (speech that is out of time is worse than none).
//

import Foundation

public nonisolated struct SpeechQueue: Sendable {
    public struct Entry: Sendable, Equatable {
        public var t: Double
        public var role: String
        public var text: String
        public var trackId: Int?
        public var prio: Int { SpeechQueue.priority(role) }
        public init(t: Double, role: String, text: String, trackId: Int? = nil) {
            self.t = t; self.role = role; self.text = text; self.trackId = trackId
        }
    }

    /// What the caller must do with the synthesizer.
    public enum Action: Equatable, Sendable {
        case speak(Entry)
        /// Stop the phrase speaking now, then speak this one.
        case interrupt(Entry)
        case none
    }

    public static let lateS = 1.0
    static let priorities = ["final": 5, "danger": 4, "feature": 3, "surface": 2, "context": 1]
    public static func priority(_ role: String) -> Int { priorities[role] ?? 1 }

    /// The phrase handed to the synthesizer, and whether it has started being heard.
    public private(set) var current: Entry?
    public private(set) var started = false
    public private(set) var waiting: [Entry] = []
    /// Phrases dropped as late (the `skipped` events of the sidecar).
    public private(set) var dropped: [Entry] = []

    public init() {}

    private mutating func enqueue(_ e: Entry) {
        waiting.append(e)
        waiting = waiting.enumerated().sorted { a, b in
            if a.element.prio != b.element.prio { return a.element.prio > b.element.prio }
            if a.element.t != b.element.t { return a.element.t < b.element.t }
            return a.offset < b.offset
        }.map(\.element)
    }

    mutating func dropLate(_ now: Double) {
        let late = waiting.filter { now - $0.t > Self.lateS }
        dropped += late
        waiting.removeAll { now - $0.t > Self.lateS }
    }

    /// A phrase whose time has come (`now` in event time).
    public mutating func submit(_ e: Entry, now: Double) -> Action {
        if let cur = current {
            if e.prio > cur.prio {
                if !started { enqueue(cur) }
                current = e; started = false
                return .interrupt(e)
            }
            enqueue(e)
            return .none
        }
        enqueue(e)
        return pump(now)
    }

    /// The synthesizer started the current phrase.
    public mutating func didStart() { started = true }

    /// The current phrase ended (spoken, failed or cancelled): the next may go.
    public mutating func didFinish(now: Double) -> Action {
        current = nil; started = false
        return pump(now)
    }

    /// Every tick: late phrases leave the queue.
    public mutating func housekeeping(now: Double) { if !waiting.isEmpty { dropLate(now) } }

    mutating func pump(_ now: Double) -> Action {
        guard current == nil else { return .none }
        dropLate(now)
        guard !waiting.isEmpty else { return .none }
        let next = waiting.removeFirst()
        current = next; started = false
        return .speak(next)
    }
}
