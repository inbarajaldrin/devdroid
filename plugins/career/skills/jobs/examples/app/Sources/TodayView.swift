import SwiftUI

/// The coordinator chooses the batch; all personal rulings use the usual posting detail.
struct TodayView: View {
    @Environment(AppStore.self) private var store
    @State private var showCleared = false
    var body: some View {
        NavigationStack {
            List {
                ReviewActionSections()
                if let batch = store.batch {
                    let items = batch.items.map { Batch.Item(why:$0.why,record:store.posting($0.record.id) ?? $0.record) }
                    let open = items.filter { $0.record.isOpenForBatch }
                    let cleared = items.filter { !$0.record.isOpenForBatch }
                    if !items.isEmpty {
                        Section {
                            Text("\(cleared.count) of \(items.count) cleared").font(.headline)
                            ProgressView(value:Double(cleared.count),total:Double(items.count))
                            if let note = batch.note { Text(note).foregroundStyle(.secondary) }
                        }
                        if open.isEmpty { Text("Batch cleared. Ask your agent for the next batch.") }
                        else { Section("To clear · \(open.count)") { ForEach(open) { item in row(item) } } }
                        if !cleared.isEmpty {
                            Section {
                                Button("\(showCleared ? "Hide" : "Show") cleared · \(cleared.count)") { showCleared.toggle() }
                                    .accessibilityIdentifier("today.showCleared")
                                if showCleared { ForEach(cleared) { item in row(item).opacity(0.65) } }
                            }
                        }
                    } else { Text("No batch. Ask your agent for the next batch.").foregroundStyle(.secondary) }
                    if !batch.missing.isEmpty { Text("Missing postings: "+batch.missing.joined(separator:", ")).foregroundStyle(.orange) }
                } else if case .failed(let message) = store.batchState { Text(message).foregroundStyle(.red);Button("Retry") { Task { await store.refreshBatch() } } }
                else { ProgressView("Loading the batch…") }
                if let refreshed = store.lastRefreshed { Text("Updated \(refreshed,style:.time) · pull to refresh").font(.caption).foregroundStyle(.secondary) }
            }
            .chatButton()
            .listStyle(.insetGrouped)
            .navigationTitle("Today")
            .navigationDestination(for:String.self) { id in DetailView(id:id) }
            .refreshable { await store.refresh();await store.refreshBatch() }
            .task { if store.batch == nil { await store.checkFresh() } }
            .toolbar { Button { store.showPairing = true } label: { Image(systemName:"gearshape") }.accessibilityLabel("Pairing") }
        }
    }
    private func row(_ item: Batch.Item) -> some View {
        HStack {
            NavigationLink(value:item.record.id) {
                HStack(alignment:.top,spacing:10) {
                CompanyLogoView(logo:item.record.logo,company:item.record.company,size:28,cornerRadius:6)
                VStack(alignment:.leading,spacing:6) {
                    Text(item.record.title).font(.headline)
                    Text(item.record.company)
                    if let url = item.record.website { WebsiteLink(url:url) }
                    if let pay = item.record.posting?.payNormalized { PayChip(pay:pay) }
                    let dates = PostingDates(item.record)
                    if let chip = dates.rowChip { DateChip(text:chip,level:dates.level) }
                    FitBadge(fit:item.record.fit)
                    if let why = item.why { Text("Why: "+why).font(.subheadline).foregroundStyle(.secondary) }
                    Text(item.record.status).font(.caption).foregroundStyle(.secondary)
                }
                }
            }.accessibilityIdentifier("today.row.\(item.record.id)")
            CopyRefButton(text:item.record.ref)
        }
    }
}

/// Shared action sections for Today, Listings and Questions.
struct ReviewActionSections: View {
    @Environment(AppStore.self) private var store
    var order = ["submit","answer","hold"]
    var excludeQuestions = false
    var body: some View {
        ForEach(order,id:\.self) { action in
            let rows = store.postings.filter { $0.application == nil && $0.reviewSummary?.action == action && !(excludeQuestions && action == "answer" && !($0.reviewSummary?.questions ?? []).isEmpty) }
            if !rows.isEmpty {
                Section(action == "submit" ? "Ready to submit" : action == "answer" ? "Needs your answer" : "On hold") {
                    ForEach(rows) { posting in
                        HStack {
                            Button { store.openPreview(posting.id) } label: {
                                VStack(alignment:.leading) {
                                    Text(posting.title)
                                    Text(posting.company).font(.subheadline)
                                    if let url = posting.website { WebsiteLink(url:url) }
                                    if let pay = posting.posting?.payNormalized { PayChip(pay:pay) }
                                    Text(posting.reviewSummary?.why ?? "").font(.caption).foregroundStyle(.secondary)
                                }.frame(maxWidth:.infinity,alignment:.leading)
                            }.buttonStyle(.plain)
                            CopyRefButton(text:posting.ref)
                            if action == "submit" {
                                Button("Approve submit") { store.openPreview(posting.id,approve:true) }.buttonStyle(.bordered)
                            }
                        }
                    }
                }
            }
        }
    }
}

struct UpdateBanner: View {
    @Environment(AppStore.self) private var store
    @Environment(\.openURL) private var openURL
    let update: AppUpdate
    var body: some View {
        HStack {
            Button { openURL(update.link) } label: {
                Label("Update available (build \(update.build))",systemImage:"arrow.down.circle.fill")
                    .font(.subheadline.weight(.semibold)).frame(maxWidth:.infinity,alignment:.leading)
            }.accessibilityIdentifier("update.install")
            Button { store.dismissUpdate() } label: { Image(systemName:"xmark").frame(width:36,height:36) }
                .accessibilityLabel("Dismiss update").accessibilityIdentifier("update.dismiss")
        }.padding(.horizontal,14).background(.bar)
    }
}
