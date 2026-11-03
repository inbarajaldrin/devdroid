import SwiftUI

/// Field review and submission approval both live in the application preview.
struct ApplicationLinkCard: View {
    @Environment(AppStore.self) private var store
    let posting: Posting
    var body: some View {
        Card {
            Text(posting.reviewSummary?.why ?? posting.application?.label ?? "Application preview").font(.subheadline)
            Button { store.openPreview(posting.id) } label: {
                Label(posting.application == nil ? "Open application preview" : "What was sent",systemImage:"doc.text.magnifyingglass")
            }.buttonStyle(.bordered)
        }
    }
}
