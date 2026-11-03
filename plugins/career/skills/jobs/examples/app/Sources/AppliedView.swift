import SwiftUI

struct AppliedView: View {
    @Environment(AppStore.self) private var store
    @State private var closed = false
    var body: some View {
        NavigationStack {
            List {
                Picker("Applications",selection:$closed) { Text("Active").tag(false);Text("Closed").tag(true) }
                    .pickerStyle(.segmented)
                ForEach(store.applications.filter { ($0.application?.active == false) == closed }) { p in
                    HStack {
                        Button { store.openPreview(p.id) } label: {
                            VStack(alignment:.leading,spacing:6) {
                                Text(p.title).font(.headline)
                                Text(p.company).font(.subheadline)
                                Text(p.application?.label ?? "").font(.caption).foregroundStyle(.secondary)
                            }.frame(maxWidth:.infinity,alignment:.leading)
                        }.buttonStyle(.plain)
                        CopyRefButton(text:p.ref)
                    }
                }
                if store.applications.isEmpty { Text("Nothing submitted yet.").foregroundStyle(.secondary) }
            }.navigationTitle("Applied").refreshable { await store.checkFresh() }
        }
    }
}
struct ApplicationTimelineCard: View {
    let application: ApplicationState
    var body: some View {
        VStack(alignment:.leading,spacing:8) {
            Text(application.label).font(.headline)
            if let at = application.submittedAt { Text(at).font(.caption).foregroundStyle(.secondary) }
            ForEach(Array((application.timeline ?? []).enumerated()),id:\.offset) { _, event in
                Text(event.event ?? "").font(.callout)
                if let at = event.at { Text(at).font(.caption).foregroundStyle(.secondary) }
            }
        }
    }
}

struct CopyRefButton: View {
    let text: String
    var body: some View {
        Button { UIPasteboard.general.string = text } label: { Label("Copy job reference",systemImage:"doc.on.doc") }
            .buttonStyle(.borderless).font(.caption)
    }
}

extension View {
    /// Hardware Return sends; Shift+Return preserves the text field's newline behavior.
    func returnSends(_ send: @escaping () -> Void) -> some View {
        onKeyPress(keys:[.return],phases:.down) { press in
            if press.modifiers.contains(.shift) { return .ignored }
            send();return .handled
        }
    }
}
