import SwiftUI

struct AppliedView: View {
    @Environment(AppStore.self) private var store
    @AppStorage("career.applied.closed") private var closed = false
    var body: some View {
        NavigationStack {
            List {
                if !store.applications.isEmpty {
                    Picker("Applications",selection:$closed) {
                        Text("Active · \(store.applications.filter{$0.application?.active == true}.count)").tag(false)
                        Text("Closed · \(store.applications.filter{$0.application?.active == false}.count)").tag(true)
                    }.pickerStyle(.segmented)
                    ForEach(store.applications.filter { ($0.application?.active == false) == closed }) { posting in
                        HStack(alignment:.top,spacing:8) {
                            NavigationLink(value:posting.id) { AppliedRow(posting:posting) }
                            CopyRefButton(text:posting.ref)
                            Button(posting.application?.state == "unconfirmed" ? "Inspect attempt" : "What was sent") { store.openPreview(posting.id) }
                                .buttonStyle(.bordered).controlSize(.small)
                        }
                    }
                    if store.applications.filter({($0.application?.active == false) == closed}).isEmpty { Text(closed ? "No closed applications." : "No active applications.") }
                } else if case .failed(let error) = store.loadState { Text(error).foregroundStyle(.orange);Button("Retry") { Task { await store.refresh() } } }
                else if store.loadState == .loading { ProgressView("Loading applications…") }
                else { Text("Nothing submitted yet. Applications appear after you approve submit.").foregroundStyle(.secondary) }
            }.chatButton().navigationTitle("Applied")
                .navigationDestination(for:String.self) { id in DetailView(id:id) }
                .refreshable { await store.refresh() }
                .toolbar { Button { store.showPairing = true } label: { Image(systemName:"gearshape") }.accessibilityLabel("Pairing") }
                .task { if store.postings.isEmpty { await store.refresh() } }
        }
    }
}
extension ApplicationState {
    var date: Date? { submittedAt.flatMap { try? Date($0,strategy:.iso8601) } }
    var lastActivity: Date { timeline?.compactMap { $0.at.flatMap {try? Date($0,strategy:.iso8601)} }.max() ?? date ?? .distantPast }
    var daysSince: Int? { date.map { Calendar.current.dateComponents([.day],from:$0,to:.now).day ?? 0 } }
    var symbol: String {
        switch state { case "interview":"person.2.fill";case "offer":"checkmark.seal.fill";case "rejected","closed":"xmark.circle.fill";case "under_review":"clock.fill";default:"paperplane.fill" }
    }
    var tint: Color { switch state { case "interview","submitting":.blue;case "offer":.green;case "rejected":.red;case "under_review","unconfirmed":.orange;default:.secondary } }
}
struct AppliedRow: View {
    let posting: Posting
    var body: some View {
        HStack(alignment:.top,spacing:10) {
            CompanyLogoView(logo:posting.logo,company:posting.company,size:28,cornerRadius:6)
            VStack(alignment:.leading,spacing:5) {
                Text(posting.title).font(.headline)
                Text(posting.company).font(.subheadline)
                if let application = posting.application {
                    Label(application.label,systemImage:application.symbol).font(.caption).foregroundStyle(application.tint)
                    if let date = application.date { Text("Submitted \(date.formatted(date:.abbreviated,time:.omitted))"+(application.daysSince.map{" · \($0) d ago"} ?? "")).font(.caption).foregroundStyle(.secondary) }
                    if let event = application.timeline?.first { Text(event.event ?? "").font(.caption).foregroundStyle(.secondary) }
                }
                if let website = posting.website { WebsiteLink(url:website) }
            }
        }
    }
}
struct ApplicationTimelineCard: View {
    @Environment(AppStore.self) private var store
    let application: ApplicationState
    var postingId: String?
    var body: some View {
        Card {
            Label(application.label,systemImage:application.symbol).font(.headline).foregroundStyle(application.tint)
            if let postingId { Button(application.state == "unconfirmed" ? "Inspect attempt" : "What was sent") { store.openPreview(postingId) }.buttonStyle(.bordered) }
            if let date = application.date { Text("Submitted \(date.formatted(date:.abbreviated,time:.shortened))").font(.caption).foregroundStyle(.secondary) }
            ForEach(Array((application.timeline ?? []).enumerated()),id:\.offset) { index,event in
                HStack(alignment:.top,spacing:10) {
                    Circle().fill(index == 0 ? Color.accentColor : .secondary).frame(width:9,height:9).padding(.top,5)
                    VStack(alignment:.leading) {
                        Text(event.event ?? "").font(.callout)
                        if let at = event.at { Text(at).font(.caption).foregroundStyle(.secondary) }
                    }
                }
            }
        }
    }
}

struct CopyRefButton: View {
    @Environment(AppStore.self) private var store
    let text: String
    var body: some View {
        Button { UIPasteboard.general.string = text;store.flash(.info,"Copied") } label: { Label("Copy job reference",systemImage:"doc.on.doc") }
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
