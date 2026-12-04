import Foundation

// TBC sessions are stored as UTC midnight of the local day,
// so format those in UTC or they slip a day in the US
enum Fmt {
    static func sessionTime(_ s: Session) -> String {
        guard s.timeConfirmed else { return dayRange(s.startUtc, s.endUtc) + " · time TBC" }
        return s.startUtc.formatted(.dateTime.weekday(.abbreviated).day().month(.abbreviated).hour().minute())
    }

    static func timeOnly(_ date: Date, in zone: TimeZone = .current) -> String {
        var style = Date.FormatStyle.dateTime.hour().minute()
        style.timeZone = zone
        return date.formatted(style)
    }

    // only when the track is in another zone
    static func trackTime(_ s: Session, circuit: Circuit) -> String? {
        guard s.timeConfirmed,
              circuit.timeZone.secondsFromGMT(for: s.startUtc) != TimeZone.current.secondsFromGMT(for: s.startUtc)
        else { return nil }
        return "Track time " + timeOnly(s.startUtc, in: circuit.timeZone)
    }

    static func dayRange(_ start: Date, _ end: Date) -> String {
        var day = Date.FormatStyle.dateTime.weekday(.abbreviated).day().month(.abbreviated)
        day.timeZone = .gmt
        let a = start.formatted(day), b = end.formatted(day)
        return a == b ? a : "\(a) – \(b)"
    }

    static func eventDates(_ e: RaceEvent) -> String {
        let confirmed = e.sessions.filter(\.timeConfirmed)
        if confirmed.count == e.sessions.count, let first = confirmed.first, let last = confirmed.last {
            var day = Date.FormatStyle.dateTime.day().month(.abbreviated)
            day.timeZone = e.circuit.timeZone
            let a = first.startUtc.formatted(day), b = last.startUtc.formatted(day)
            return a == b ? a : "\(a) – \(b)"
        }
        return dayRange(e.firstStart, e.sessions.map(\.endUtc).max() ?? e.firstStart)
    }

    static func place(_ c: Circuit) -> String {
        [c.city, c.country].compactMap { $0 }.joined(separator: ", ")
    }
}
