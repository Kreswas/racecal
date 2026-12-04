import Foundation
import SwiftUI

// same shape as racecal/models.py

struct Series: Codable, Identifiable, Hashable {
    let id: String
    let name: String
    let shortName: String
    let category: String
    let color: String
    let standingsUrl: String?

    var tint: Color { Color(hex: color) }
}

struct Circuit: Codable, Hashable {
    let id: String?
    let name: String
    let city: String?
    let country: String
    let timezone: String

    var timeZone: TimeZone { TimeZone(identifier: timezone) ?? .gmt }
}

struct Session: Codable, Identifiable, Hashable {
    let id: String
    let type: String          // practice, qualifying, sprint-qualifying, sprint, warmup, race, other
    let name: String
    let startUtc: Date
    let endUtc: Date
    let timeConfirmed: Bool
    let status: String        // scheduled, delayed, postponed, cancelled, finished

    var isRace: Bool { type == "race" || type == "sprint" }
    var isCancelled: Bool { status == "cancelled" }

    func isLive(at now: Date = .now) -> Bool {
        timeConfirmed && !isCancelled && startUtc <= now && now < endUtc
    }

    func isOver(at now: Date = .now) -> Bool {
        timeConfirmed ? endUtc <= now : Calendar.utc.startOfDay(for: endUtc).addingTimeInterval(86_400) <= now
    }
}

struct RaceEvent: Codable, Identifiable, Hashable {
    let id: String
    let seriesId: String
    let season: Int
    let round: Int
    let name: String
    let tags: [String]
    let circuit: Circuit
    let sessions: [Session]

    var isSpecial: Bool { tags.contains("special") || seriesId == "specials" }
    var firstStart: Date { sessions.map(\.startUtc).min() ?? .distantFuture }
    var lastEnd: Date { sessions.map(\.endUtc).max() ?? .distantPast }

    func isOver(at now: Date = .now) -> Bool { sessions.allSatisfy { $0.isOver(at: now) } }

    // live > next with a time > next TBC
    func nextSession(after now: Date = .now) -> Session? {
        if let live = sessions.first(where: { $0.isLive(at: now) }) { return live }
        let upcoming = sessions.filter { !$0.isOver(at: now) && !$0.isCancelled }
        return upcoming.first(where: \.timeConfirmed) ?? upcoming.first
    }
}

struct SeasonFile: Codable {
    let seriesId: String
    let season: Int
    let events: [RaceEvent]
}

struct DataIndex: Codable {
    let seasons: [Int]
    let files: [String: [String]]
}

extension Calendar {
    static let utc: Calendar = {
        var c = Calendar(identifier: .gregorian)
        c.timeZone = .gmt
        return c
    }()
}

extension Color {
    init(hex: String) {
        let s = hex.trimmingCharacters(in: CharacterSet(charactersIn: "#"))
        var v: UInt64 = 0
        Scanner(string: s).scanHexInt64(&v)
        self.init(red: Double((v >> 16) & 0xFF) / 255, green: Double((v >> 8) & 0xFF) / 255, blue: Double(v & 0xFF) / 255)
    }
}
