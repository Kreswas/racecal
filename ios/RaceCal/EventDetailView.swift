import SwiftUI

struct EventDetailView: View {
    let event: RaceEvent

    var body: some View {
        List {
            Section {
                VStack(alignment: .leading, spacing: 4) {
                    Text(event.circuit.name).font(.headline)
                    Text(Fmt.place(event.circuit)).foregroundStyle(.secondary)
                    Text("Round \(event.round) · \(event.season)").font(.caption).foregroundStyle(.secondary)
                }
            }
            Section("Sessions (your time)") {
                ForEach(event.sessions) { s in
                    VStack(alignment: .leading, spacing: 2) {
                        HStack {
                            Text(s.name).font(s.isRace ? .body.weight(.bold) : .body)
                            Spacer()
                            if s.isLive() { Text("LIVE").font(.caption.bold()).foregroundStyle(.white)
                                .padding(.horizontal, 6).padding(.vertical, 2).background(.red, in: Capsule()) }
                            if s.isCancelled { Text("Cancelled").font(.caption).foregroundStyle(.red) }
                        }
                        Text(Fmt.sessionTime(s)).font(.subheadline).foregroundStyle(s.isOver() ? .secondary : .primary)
                        if let track = Fmt.trackTime(s, circuit: event.circuit) {
                            Text(track).font(.caption).foregroundStyle(.secondary)
                        }
                    }
                    .opacity(s.isOver() ? 0.6 : 1)
                }
            }
        }
        .navigationTitle(event.name)
        .navigationBarTitleDisplayMode(.inline)
    }
}

struct CrownJewelsView: View {
    @Environment(DataStore.self) private var store

    var body: some View {
        let all = store.allEvents.filter(\.isSpecial).sorted { $0.firstStart < $1.firstStart }
        let upcoming = all.filter { !$0.isOver() }
        List {
            if upcoming.isEmpty { Text("No upcoming crown jewels").foregroundStyle(.secondary) }
            ForEach(upcoming) { event in
                let series = store.series.first { $0.id == event.seriesId }
                VStack(alignment: .leading, spacing: 0) {
                    if let series { Text(series.shortName).font(.caption2.bold()).foregroundStyle(series.tint) }
                    EventRow(event: event)
                }
            }
        }
        .navigationTitle("Crown Jewels")
    }
}
