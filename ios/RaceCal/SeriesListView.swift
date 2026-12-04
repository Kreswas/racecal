import SwiftUI

struct SeriesListView: View {
    @Environment(DataStore.self) private var store

    private let categories: [(key: String, title: String)] = [
        ("open-wheel", "Open-wheel"), ("endurance", "Endurance"), ("gt", "GT"),
        ("touring", "Touring cars"), ("stock-car", "Stock cars"),
    ]

    var body: some View {
        NavigationStack {
            List {
                if let error = store.lastError {
                    Label(error, systemImage: "wifi.exclamationmark").font(.footnote).foregroundStyle(.secondary)
                }
                Section {
                    NavigationLink(value: Route.crownJewels) {
                        Label("Crown Jewels", systemImage: "crown.fill").font(.headline).foregroundStyle(.yellow)
                    }
                }
                ForEach(categories, id: \.key) { category in
                    let members = store.series.filter { $0.category == category.key }
                    if !members.isEmpty {
                        Section(category.title) {
                            ForEach(members) { series in
                                NavigationLink(value: Route.series(series)) { SeriesRow(series: series) }
                            }
                        }
                    }
                }
            }
            .navigationTitle("RaceCal")
            .navigationDestination(for: Route.self) { route in
                switch route {
                case .series(let s): SeriesDetailView(series: s)
                case .crownJewels: CrownJewelsView()
                case .event(let e): EventDetailView(event: e)
                }
            }
            .refreshable { await store.refresh() }
            .overlay { if store.series.isEmpty && store.isLoading { ProgressView() } }
        }
    }
}

enum Route: Hashable {
    case series(Series)
    case crownJewels
    case event(RaceEvent)
}

struct SeriesRow: View {
    @Environment(DataStore.self) private var store
    let series: Series

    var body: some View {
        HStack(spacing: 12) {
            RoundedRectangle(cornerRadius: 2).fill(series.tint).frame(width: 4, height: 40)
            VStack(alignment: .leading, spacing: 2) {
                Text(series.shortName).font(.headline)
                if let event = store.nextEvent(for: series) {
                    Text(event.name).font(.subheadline).foregroundStyle(.secondary).lineLimit(1)
                    NextLabel(event: event).font(.caption)
                } else {
                    Text("No upcoming events").font(.subheadline).foregroundStyle(.secondary)
                }
            }
        }
        .padding(.vertical, 2)
    }
}

// "LIVE · Race" / "Qualifying in 2 hr, 5 min" / dates + TBC
struct NextLabel: View {
    let event: RaceEvent

    var body: some View {
        if let s = event.nextSession() {
            if s.isLive() {
                Text("LIVE · \(s.name)").bold().foregroundStyle(.red)
            } else if s.timeConfirmed {
                Text("\(s.name) ") + Text(s.startUtc, style: .relative).foregroundColor(.accentColor)
            } else {
                Text(Fmt.sessionTime(s)).foregroundStyle(.secondary)
            }
        }
    }
}
