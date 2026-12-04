import SwiftUI

struct SeriesDetailView: View {
    @Environment(DataStore.self) private var store
    @Environment(\.openURL) private var openURL
    let series: Series

    enum Tab: String, CaseIterable { case schedule = "Schedule", next = "Next", standings = "Standings", watch = "Watch" }
    @State private var tab: Tab = .schedule

    var body: some View {
        let events = store.events(for: series)
        VStack(spacing: 0) {
            Picker("Section", selection: $tab) {
                ForEach(Tab.allCases, id: \.self) { Text($0.rawValue).tag($0) }
            }
            .pickerStyle(.segmented)
            .padding()

            switch tab {
            case .schedule: ScheduleList(events: events)
            case .next: NextView(event: store.nextEvent(for: series))
            case .standings: StandingsView(series: series)
            case .watch: WatchView()
            }
        }
        .navigationTitle(series.shortName)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            if let feed = store.calendarFeedURL(for: series) {
                Button { openURL(feed) } label: { Label("Add to Calendar", systemImage: "calendar.badge.plus") }
            }
        }
        .tint(series.tint)
    }
}

struct ScheduleList: View {
    let events: [RaceEvent]
    @State private var showPast = false

    var body: some View {
        let upcoming = events.filter { !$0.isOver() }
        let past = events.filter { $0.isOver() }
        List {
            Section("Upcoming") {
                if upcoming.isEmpty { Text("Nothing scheduled yet").foregroundStyle(.secondary) }
                ForEach(upcoming) { EventRow(event: $0) }
            }
            if !past.isEmpty {
                Section {
                    DisclosureGroup("Past events (\(past.count))", isExpanded: $showPast) {
                        ForEach(Array(past.reversed())) { EventRow(event: $0) }
                    }
                }
            }
        }
    }
}

struct EventRow: View {
    let event: RaceEvent

    var body: some View {
        NavigationLink(value: Route.event(event)) {
            HStack(alignment: .firstTextBaseline, spacing: 12) {
                Text("R\(event.round)").font(.caption.monospacedDigit()).foregroundStyle(.secondary).frame(width: 30, alignment: .leading)
                VStack(alignment: .leading, spacing: 2) {
                    HStack {
                        Text(event.name).font(.body.weight(.semibold))
                        if event.isSpecial { Image(systemName: "crown.fill").foregroundStyle(.yellow).font(.caption) }
                    }
                    Text("\(Fmt.place(event.circuit)) · \(Fmt.eventDates(event)) \(event.season)")
                        .font(.caption).foregroundStyle(.secondary)
                    if !event.isOver() { NextLabel(event: event).font(.caption) }
                }
            }
        }
    }
}

struct NextView: View {
    let event: RaceEvent?

    var body: some View {
        if let event, let s = event.nextSession() {
            VStack(spacing: 16) {
                Text(event.name).font(.title2.bold()).multilineTextAlignment(.center)
                Text(Fmt.place(event.circuit)).foregroundStyle(.secondary)
                Divider()
                Text(s.name).font(.headline)
                if s.isLive() {
                    Text("LIVE NOW").font(.largeTitle.bold()).foregroundStyle(.red)
                } else if s.timeConfirmed {
                    Text(s.startUtc, style: .relative).font(.system(size: 40, weight: .bold, design: .rounded)).monospacedDigit()
                    Text(Fmt.sessionTime(s)).foregroundStyle(.secondary)
                    if let track = Fmt.trackTime(s, circuit: event.circuit) { Text(track).font(.caption).foregroundStyle(.secondary) }
                } else {
                    Text(Fmt.sessionTime(s)).font(.title3)
                    Text("Session times not published yet").font(.caption).foregroundStyle(.secondary)
                }
                Spacer()
            }
            .padding()
        } else {
            ContentUnavailableView("No upcoming events", systemImage: "flag.checkered")
        }
    }
}

struct StandingsView: View {
    let series: Series

    var body: some View {
        if let link = series.standingsUrl, let url = URL(string: link) {
            ContentUnavailableView {
                Label("Standings", systemImage: "list.number")
            } description: {
                Text("Live standings are coming to the app. For now, here's the official table.")
            } actions: {
                Link("Open official standings", destination: url).buttonStyle(.borderedProminent)
            }
        } else {
            ContentUnavailableView("No standings yet", systemImage: "list.number")
        }
    }
}

struct WatchView: View {
    var body: some View {
        ContentUnavailableView("Where to watch", systemImage: "tv",
                               description: Text("Broadcasters for your country are coming soon."))
    }
}
