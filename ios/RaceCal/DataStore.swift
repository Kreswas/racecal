import Foundation
import Observation

// pulls everything from the pages site, keeps a copy on disk so it opens offline
@Observable
@MainActor
final class DataStore {
    static let baseURL = URL(string: "https://kreswas.github.io/racecal/")!

    private(set) var series: [Series] = []
    private(set) var eventsBySeries: [String: [RaceEvent]] = [:]   // seriesId -> events, all seasons, sorted
    private(set) var isLoading = false
    private(set) var lastError: String?

    private let cacheDir: URL = {
        let dir = FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)[0].appendingPathComponent("racecal")
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir
    }()

    private static let decoder: JSONDecoder = {
        let d = JSONDecoder()
        // FormatStyle is Sendable, ISO8601DateFormatter isn't (Swift 6 complains)
        let plain = Date.ISO8601FormatStyle()
        let fractional = Date.ISO8601FormatStyle(includingFractionalSeconds: true)
        d.dateDecodingStrategy = .custom { decoder in
            let text = try decoder.singleValueContainer().decode(String.self)
            if let date = (try? plain.parse(text)) ?? (try? fractional.parse(text)) { return date }
            throw DecodingError.dataCorrupted(.init(codingPath: decoder.codingPath, debugDescription: "Bad date \(text)"))
        }
        return d
    }()

    func load() async {
        await read(fromNetwork: false)
        await refresh()
    }

    func refresh() async {
        isLoading = true
        defer { isLoading = false }
        await read(fromNetwork: true)
    }

    func events(for series: Series) -> [RaceEvent] { eventsBySeries[series.id] ?? [] }

    var allEvents: [RaceEvent] { eventsBySeries.values.flatMap { $0 } }

    func nextEvent(for series: Series, now: Date = .now) -> RaceEvent? {
        events(for: series).first { !$0.isOver(at: now) }
    }

    func calendarFeedURL(for series: Series) -> URL? {
        var parts = URLComponents(url: Self.baseURL.appendingPathComponent("ics/\(series.id).ics"), resolvingAgainstBaseURL: false)
        parts?.scheme = "webcal"
        return parts?.url
    }

    // MARK: - Loading

    private func read(fromNetwork: Bool) async {
        do {
            let index: DataIndex = try await fetch("data/index.json", network: fromNetwork)
            let allSeries: [Series] = try await fetch("data/series.json", network: fromNetwork)
            var byId: [String: [RaceEvent]] = [:]
            for season in index.seasons {
                for id in index.files[String(season)] ?? [] {
                    if let file: SeasonFile = try? await fetch("data/\(season)/\(id).json", network: fromNetwork) {
                        byId[id, default: []] += file.events
                    }
                }
            }
            series = allSeries.filter { byId[$0.id]?.isEmpty == false }
            eventsBySeries = byId.mapValues { list in list.sorted { $0.firstStart < $1.firstStart } }
            lastError = nil
        } catch {
            if fromNetwork { lastError = "Couldn't refresh: \(error.localizedDescription)" }
        }
    }

    private func fetch<T: Decodable>(_ path: String, network: Bool) async throws -> T {
        let cacheFile = cacheDir.appendingPathComponent(path.replacingOccurrences(of: "/", with: "_"))
        let data: Data
        if network {
            var request = URLRequest(url: Self.baseURL.appendingPathComponent(path))
            request.cachePolicy = .reloadIgnoringLocalCacheData
            let (body, response) = try await URLSession.shared.data(for: request)
            guard (response as? HTTPURLResponse)?.statusCode == 200 else { throw URLError(.badServerResponse) }
            data = body
            try? data.write(to: cacheFile)
        } else {
            data = try Data(contentsOf: cacheFile)
        }
        return try Self.decoder.decode(T.self, from: data)
    }
}
