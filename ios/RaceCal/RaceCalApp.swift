import SwiftUI

@main
struct RaceCalApp: App {
    @State private var store = DataStore()

    var body: some Scene {
        WindowGroup {
            SeriesListView()
                .environment(store)
                .task { await store.load() }
        }
    }
}
