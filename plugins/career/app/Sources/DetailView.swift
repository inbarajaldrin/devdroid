import NaturalLanguage
import SwiftUI

struct DetailView: View {
    @Environment(AppStore.self) private var store
    let id: String

    @State private var sheet: RulingSheet?
    @State private var showPostingText = false
    @State private var showMoreCompany = false
    @State private var pager: PagerSelection?
    @State private var preview: PreviewItem?
    @State private var downloading: String?
    @State private var review: ApplicationReview?
    @State private var fullScreen: PreviewItem?
    @State private var resolveUncertain = false
    @State private var resolutionReason = ""
    @State private var confirmSubmit = false
    @State private var approving = false

    enum RulingSheet: String, Identifiable { case approve, skip; var id: String { rawValue } }

    var body: some View {
        if let p = store.posting(id) {
            content(p)
        } else {
            ContentUnavailableView("Posting not loaded", systemImage: "doc.questionmark")
        }
    }

    private func content(_ p: Posting) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                header(p)
                if (p.coordinationPending ?? 0) > 0 {
                    Text("Saved; delivery to your agent is pending. Ask your agent to inspect career.py events and read this application.").font(.footnote).foregroundStyle(.orange)
                }
                // A competition's dates, prize and eligibility come first; they are what decides it.
                if p.isCompetition, let c = p.competition { competitionCard(c, posting: p) }
                if Self.showsReview(p) {
                    ApplicationReviewCard(posting: p, review: review) { rel, title in
                        Task { await openFullScreen(rel, title: title) }
                    }
                }
                if !p.images.isEmpty {
                    ImageStrip(images: p.images) { pager = PagerSelection(images: p.images, start: $0) }
                }
                if let s = p.summaryAi { summaryCard(s) } else { pendingCard("Summary not generated yet") }
                if let c = p.companyInfo { companyCard(c, company: p.company) } else { pendingCard("Company research not generated yet") }
                if !p.isCompetition {
                    postingCard(p)
                    materialsCard(p)
                    NavigationLink("Comment on this application") { ChatView(postingID: p.id) }
                }
                if let h = p.history, !h.isEmpty { historyCard(h) }
            }
            .padding(.horizontal, 16)
            .padding(.top, 4)
            .padding(.bottom, 16)
        }
        .background(Color(.systemGroupedBackground))
        .navigationTitle(p.company)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            // Same title text as before, with the company mark beside it. navigationTitle stays for the back menu.
            ToolbarItem(placement: .principal) {
                HStack(spacing: 8) {
                    CompanyLogoView(logo: p.logo, company: p.company, size: 24, cornerRadius: 5)
                    Text(p.company)
                        .font(.headline)
                        .lineLimit(1)
                }
                .accessibilityElement(children: .combine)
                .accessibilityAddTraits(.isHeader)
                .accessibilityIdentifier("detail.title")
            }
        }
        .safeAreaInset(edge: .bottom) { rulingBar(p) }
        .sheet(item: $sheet) { which in
            RulingReasonSheet(kind: which, isCompetition: p.isCompetition) { reason in
                Task { await store.rule(p.id, which == .approve ? .approved : .skipped, reason: reason) }
            }
            .presentationDetents([.height(260)])
        }
        .sheet(item: $preview) { item in QuickLookSheet(url: item.url, title: item.title) }
        .fullScreenCover(item: $fullScreen) { item in QuickLookSheet(url: item.url, title: item.title) }
        // Reload the review whenever the record moves (ready → approved → applied) or points at a new fill.
        .task(id: Self.reviewKey(p)) {
            guard Self.showsReview(p) else { review = nil; return }
            review = await ApplicationReview.load(p, store: store)
        }
        .fullScreenCover(item: $pager) { sel in ImagePager(images: sel.images, selection: sel.start) }
    }

    // MARK: cards

    private func header(_ p: Posting) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(p.title)
                .font(.title3.weight(.semibold))
                .fixedSize(horizontal: false, vertical: true)
            if let loc = p.location, !loc.isEmpty {
                Label(loc, systemImage: "mappin.and.ellipse")
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
            }
            if p.isCompetition, let c = p.competition { competitionDateLine(c) } else { dateLine(PostingDates(p)) }
            if let line = Self.variantsLine(p.variants ?? []) {
                Text(line)
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("detail.variants")
            }
            HStack(spacing: 8) {
                StatusBadge(status: p.isCompetition ? (CompetitionStatus.chip(p.status) ?? p.status) : p.status)
                FitBadge(fit: p.fit)
                Spacer()
                if let u = p.postingURL {
                    Link(destination: u) { Label("Open posting", systemImage: "safari") }
                        .font(.subheadline)
                }
            }
            if let r = p.ruling, let d = r.decision {
                Text("Ruled \(d)" + (r.reason.map { " — \($0)" } ?? "") + (r.by.map { " (\($0))" } ?? ""))
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            }
        }
        .padding(.vertical, 4)
    }

    /// "Deadline Nov 8, 2026 — 19 days" or "Posted Sep 22 · rolling", tinted by urgency, with the posting's
    /// own words about timing (`deadline_note`) beneath.
    @ViewBuilder
    private func dateLine(_ d: PostingDates) -> some View {
        if d.detailLine != nil || d.note != nil {
            VStack(alignment: .leading, spacing: 3) {
                if let line = d.detailLine {
                    Label {
                        Text(line)
                            .font(.subheadline.weight(d.deadline != nil ? .semibold : .regular))
                            .foregroundStyle(d.deadline != nil ? .primary : .secondary)
                    } icon: {
                        Image(systemName: d.level.symbol)
                            .foregroundStyle(d.level.tint.map(AnyShapeStyle.init) ?? AnyShapeStyle(.secondary))
                    }
                    .font(.subheadline)
                }
                if let note = d.note {
                    Text(note)
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .fixedSize(horizontal: false, vertical: true)
            .padding(.horizontal, d.level.tint == nil ? 0 : 10)
            .padding(.vertical, d.level.tint == nil ? 0 : 7)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(d.level.tint.map { AnyShapeStyle($0.opacity(0.14)) } ?? AnyShapeStyle(.clear),
                        in: RoundedRectangle(cornerRadius: 10, style: .continuous))
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("detail.dates")
        }
    }

    private func summaryCard(_ s: AISummary) -> some View {
        Card {
            AILabel(text: s.label ?? "AI-generated summary")
                .accessibilityIdentifier("detail.aiLabel.summary")
            if let t = s.text { Text(Self.firstSentences(t, 3)).font(.body).fixedSize(horizontal: false, vertical: true) }
            let reasons = s.fitReasons ?? []
            let fit = s.fit.flatMap(Fit.init(rawValue:))
            if fit != nil || !reasons.isEmpty {
                FlowLayout {
                    FitBadge(fit: fit)
                    ForEach(Array(reasons.enumerated()), id: \.offset) { _, r in Chip(text: r) }
                }
                .accessibilityElement(children: .contain)
                .accessibilityIdentifier("detail.fitChips")
            }
            if let f = s.flags, !f.isEmpty {
                FlowLayout {
                    ForEach(Array(f.enumerated()), id: \.offset) { _, flag in
                        Chip(text: flag, tint: .orange, systemImage: Self.isF1(flag) ? "flag.fill" : nil)
                            .accessibilityLabel("Flag: \(flag)")
                    }
                }
                .accessibilityElement(children: .contain)
                .accessibilityIdentifier("detail.flagChips")
            }
            if let m = s.model {
                Text("model \(m)" + (s.generatedAt.map { " · \($0)" } ?? ""))
                    .font(.caption2).foregroundStyle(.tertiary)
            }
        }
    }

    private func companyCard(_ c: CompanyInfo, company: String) -> some View {
        Card {
            AILabel(text: c.label ?? "AI-researched")
                .accessibilityIdentifier("detail.aiLabel.company")
            if let t = c.whatTheyDo { Text(t).font(.callout).fixedSize(horizontal: false, vertical: true) }
            if let t = c.roboticsWork { Text(t).font(.callout).fixedSize(horizontal: false, vertical: true) }
            let facts = [c.hq.map { "HQ \($0)" }, c.size.map { "size \($0)" }, c.ats.map { "ATS \($0)" }].compactMap { $0 }
            let links = sourceLinks(c)
            let hasMore = !facts.isEmpty || !(c.recent ?? []).isEmpty || !(c.people ?? []).isEmpty || !links.isEmpty
            if hasMore {
                DisclosureGroup(isExpanded: $showMoreCompany) {
                    VStack(alignment: .leading, spacing: 10) {
                        if !facts.isEmpty {
                            Text(facts.joined(separator: " · ")).font(.caption).foregroundStyle(.secondary)
                        }
                        if let r = c.recent, !r.isEmpty { SectionHead(text: "Recent"); BulletList(items: r) }
                        if let r = c.people, !r.isEmpty { SectionHead(text: "People"); BulletList(items: r) }
                        if !links.isEmpty { SectionHead(text: "Sources"); LinkList(urls: links) }
                    }
                    .padding(.top, 8)
                } label: {
                    Text("More about \(company)").font(.subheadline.weight(.semibold))
                }
                .accessibilityIdentifier("detail.moreCompany")
            }
        }
    }

    /// The summary is meant to be at most 3 sentences; older records run longer, so cap it here.
    static func firstSentences(_ text: String, _ n: Int) -> String {
        let tokenizer = NLTokenizer(unit: .sentence)
        tokenizer.string = text
        var end = text.endIndex
        var count = 0
        tokenizer.enumerateTokens(in: text.startIndex..<text.endIndex) { range, _ in
            count += 1
            end = range.upperBound
            return count < n
        }
        return count < n ? text : String(text[..<end]).trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// "Also posted as: <label>[, <label>]" with each label linking to its posting; nil when there are none.
    static func variantsLine(_ variants: [Variant]) -> AttributedString? {
        let items = variants.compactMap { v in v.displayLabel.map { ($0, v.linkURL) } }
        guard !items.isEmpty else { return nil }
        var out = AttributedString("Also posted as: ")
        for (i, item) in items.enumerated() {
            if i > 0 { out += AttributedString(", ") }
            var label = AttributedString(item.0)
            if let u = item.1 { label[AttributeScopes.FoundationAttributes.LinkAttribute.self] = u }
            out += label
        }
        return out
    }

    static func isF1(_ flag: String) -> Bool {
        flag.hasPrefix("F-1") || flag.hasPrefix("F1")
    }

    private func sourceLinks(_ c: CompanyInfo) -> [String] {
        var links = c.sources ?? []
        if let cu = c.careersUrl, !links.contains(cu) { links.append(cu) }
        return links
    }

    private func postingCard(_ p: Posting) -> some View {
        Card {
            DisclosureGroup(isExpanded: $showPostingText) {
                VStack(alignment: .leading, spacing: 10) {
                    if let b = p.posting {
                        let facts = [b.term.map { "Term \($0)" }, b.duration, b.degree.map { "Degree \($0)" },
                                     b.deadline.map { "Deadline \($0)" } ?? "Deadline not stated", b.team].compactMap { $0 }
                        Text(facts.joined(separator: " · ")).font(.caption).foregroundStyle(.secondary)
                        if let d = b.description {
                            Text(d).font(.callout).fixedSize(horizontal: false, vertical: true)
                        }
                        if let r = b.responsibilities, !r.isEmpty { SectionHead(text: "Responsibilities"); BulletList(items: r) }
                        if let r = b.requirements, !r.isEmpty { SectionHead(text: "Requirements"); BulletList(items: r) }
                        if let r = b.preferred, !r.isEmpty { SectionHead(text: "Preferred"); BulletList(items: r) }
                        SectionHead(text: "Work authorization")
                        if let wa = b.workAuthorization, !wa.isEmpty {
                            Text("“\(wa)”").font(.callout.italic()).fixedSize(horizontal: false, vertical: true)
                        } else {
                            Text("Posting says nothing.").font(.callout).foregroundStyle(.secondary)
                        }
                        if let pay = b.pay { SectionHead(text: "Pay"); Text(pay).font(.callout) }
                        if let f = b.fetchedAt { Text("fetched \(f)").font(.caption2).foregroundStyle(.tertiary) }
                    } else {
                        Text("Posting text not fetched yet.").font(.callout).foregroundStyle(.secondary)
                    }
                }
                .padding(.top, 8)
            } label: {
                Label("Posting text (from the company site)", systemImage: "doc.plaintext")
                    .font(.subheadline.weight(.semibold))
            }
            .accessibilityIdentifier("detail.postingText")
        }
    }

    private func materialsCard(_ p: Posting) -> some View {
        Card {
            Text("Materials").font(.subheadline.weight(.semibold))
            let rows = (p.materials ?? Materials()).rows
            ForEach(Array(rows.enumerated()), id: \.offset) { _, row in
                HStack {
                    Text(row.name).font(.callout)
                    Spacer()
                    if let path = row.path {
                        Button {
                            Task { await open(path, title: row.name) }
                        } label: {
                            if downloading == path { ProgressView() } else { Label("Open", systemImage: "arrow.up.forward.app") }
                        }
                        .font(.callout)
                        .disabled(downloading != nil)
                    } else {
                        Text("not yet generated").font(.callout).foregroundStyle(.tertiary)
                    }
                }
            }
        }
    }

    private func historyCard(_ h: [HistoryItem]) -> some View {
        Card {
            Text("History").font(.subheadline.weight(.semibold))
            ForEach(Array(h.enumerated()), id: \.offset) { _, item in
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text(item.at ?? "").font(.caption2.monospaced()).foregroundStyle(.tertiary)
                    Text(item.event ?? "").font(.caption).foregroundStyle(.secondary)
                }
            }
        }
    }

    private func pendingCard(_ text: String) -> some View {
        Card { Text(text).font(.callout).foregroundStyle(.secondary) }
    }

    // MARK: ruling bar

    @ViewBuilder
    private func rulingBar(_ p: Posting) -> some View {
        VStack(spacing: 0) {
            Divider()
            HStack(spacing: 12) {
                switch p.status {
                case _ where p.isCompetition && ["new", "enriched", "approved", "skipped"].contains(p.status):
                    // Competitions: enter or skip; no Apply or submit-approval controls.
                    Button(role: .destructive) { sheet = .skip } label: {
                        Label("Skip", systemImage: "xmark").frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.bordered)
                    .disabled(p.status == "skipped")
                    .accessibilityIdentifier("ruling.skip")
                    Button { sheet = .approve } label: {
                        Label("Will enter", systemImage: "trophy").frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.borderedProminent)
                    .disabled(p.status == "approved")
                    .accessibilityIdentifier("ruling.approve")
                case _ where p.isCompetition:
                    Text(Self.competitionStatusLine(p)).font(.footnote).foregroundStyle(.secondary)
                        .multilineTextAlignment(.center)
                        .frame(maxWidth: .infinity)
                case "new", "enriched", "approved", "skipped":
                    Button(role: .destructive) { sheet = .skip } label: {
                        Label("Skip", systemImage: "xmark").frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.bordered)
                    .disabled(p.status == "skipped")
                    .accessibilityIdentifier("ruling.skip")
                    Button { sheet = .approve } label: {
                        Label("Approve", systemImage: "checkmark").frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.borderedProminent)
                    .disabled(p.status == "approved")
                    .accessibilityIdentifier("ruling.approve")
                case "submission_unconfirmed":
                    VStack {
                        Text("Sending is unconfirmed. Inspect the existing tab.").foregroundStyle(.orange)
                        Button("Release uncertain form") { resolveUncertain = true }
                            .alert("Release the uncertain form?", isPresented: $resolveUncertain) {
                                TextField("What did you verify?", text: $resolutionReason)
                                Button("Keep unconfirmed and release") { Task { await store.resolveUncertain(p.id, reason: resolutionReason) } }
                                Button("Cancel", role: .cancel) {}
                            } message: { Text("If you verify nothing was sent, you may submit manually in that tab and ask your agent to run confirm. Otherwise record your resolution. The agent will not automatically submit again.") }
                    }
                case "ready":
                    readyBar(p)
                default:
                    Text("Status: \(p.status)").font(.footnote).foregroundStyle(.secondary)
                        .frame(maxWidth: .infinity)
                }
            }
            .controlSize(.large)
            .padding(.horizontal, 16)
            .padding(.vertical, 10)
        }
        .background(.bar)
    }

    @ViewBuilder
    private func readyBar(_ p: Posting) -> some View {
        NavigationLink {
            ReviewBoxesView(posting: p)
        } label: {
            Label("Review replies and approve", systemImage: "checkmark.shield")
                .frame(maxWidth: .infinity)
        }
        .buttonStyle(.borderedProminent)
    }

    static func competitionStatusLine(_ p: Posting) -> String {
        switch p.status {
        case "watching":
            return "Watching for the next edition" + (p.competition?.expectedLine.map { ": \($0)" } ?? "")
        case "applied": return "Entered"
        case "ended": return "Ended"
        default: return "Status: \(p.status)"
        }
    }

    // MARK: competition

    /// "Next: registration closes Oct 31, 2026 · 11 days", tinted by closeness.
    @ViewBuilder
    private func competitionDateLine(_ c: Competition) -> some View {
        if let d = c.deadlineDate {
            let n = DayMath.daysUntil(d)
            let tail = n < 0 ? "passed" : n == 0 ? "today" : "\(n) \(n == 1 ? "day" : "days")"
            let level: UrgencyLevel = n <= 2 ? .now : n <= 7 ? .week : .soon
            Label("Next: \(c.nextDeadline?.label ?? "deadline") \(DayMath.long(d)) · \(tail)", systemImage: level.symbol)
                .font(.subheadline.weight(.medium))
                .foregroundStyle(level.tint ?? .primary)
                .accessibilityIdentifier("detail.competition.next")
        } else if let line = c.expectedLine {
            Label("Next expected: \(line)", systemImage: "binoculars")
                .font(.subheadline)
                .foregroundStyle(.secondary)
        }
    }

    /// Dates as a small timeline, then prize, team, travel, eligibility (quoted), the F-1 reading and direct entry.
    private func competitionCard(_ c: Competition, posting p: Posting) -> some View {
        Card {
            SectionHead(text: "Competition")
            HStack(spacing: 6) {
                if let t = Competition.tierTitle(c.tier) { TierBadge(text: t, top: c.tier == "top") }
                if let e = c.editionChip { Chip(text: e) }
                if let w = c.whereText(fallback: p.location) {
                    Label(w, systemImage: c.online == true ? "globe" : "mappin.and.ellipse")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                }
            }
            let steps = Self.timeline(c)
            if !steps.isEmpty {
                VStack(alignment: .leading, spacing: 0) {
                    ForEach(Array(steps.enumerated()), id: \.offset) { i, step in
                        timelineRow(step, isNext: step.date == c.deadlineDate && c.deadlineDate != nil,
                                    isLast: i == steps.count - 1)
                    }
                }
                .accessibilityElement(children: .contain)
                .accessibilityIdentifier("detail.competition.timeline")
            }
            if let n = c.dates?.dateNote { Text(n).font(.footnote).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true) }
            if let x = c.prize { fact("Prize", x, symbol: "rosette") }
            if let x = c.teamSize { fact("Team size", x, symbol: "person.3") }
            if let x = c.travelSupport { fact("Travel support", x, symbol: "airplane") }
            if let x = c.eligibility { fact("Eligibility", "\u{201C}\(x)\u{201D}", symbol: "checkmark.shield", italic: true) }
            if let x = c.f1Note { fact("F-1", x, symbol: "person.text.rectangle") }
            if let x = c.directEntry {
                fact("Direct entry", x, symbol: "star.circle.fill")
                    .padding(8)
                    .background(Color.yellow.opacity(0.12), in: RoundedRectangle(cornerRadius: 8, style: .continuous))
            }
            if let x = c.venue { fact("Venue", x, symbol: "building.columns") }
            let edition = [c.edition, c.editionCadence].compactMap { $0 }.joined(separator: " · ")
            if !edition.isEmpty { fact("Edition", edition, symbol: "calendar") }
            if let x = c.organizer { fact("Organizer", x, symbol: "person.2") }
            if let d = p.posting?.description, !d.isEmpty { fact("About", d, symbol: "text.alignleft") }
            let links = Self.competitionLinks(c)
            if !links.isEmpty {
                FlowLayout(spacing: 12) {
                    ForEach(links, id: \.0) { name, url in
                        Link(destination: url) { Label(name, systemImage: "arrow.up.right.square") }.font(.subheadline)
                    }
                }
            }
        }
        .accessibilityIdentifier("detail.competition")
    }

    struct TimelineStep { let label: String; let date: Date?; let text: String }

    static func timeline(_ c: Competition) -> [TimelineStep] {
        let d = c.dates
        var out: [TimelineStep] = []
        func add(_ label: String, _ raw: String?) {
            guard let raw, let date = DayMath.date(raw) else { return }
            out.append(TimelineStep(label: label, date: date, text: DayMath.long(date)))
        }
        add("Registration opens", d?.registrationOpens)
        add("Registration closes", d?.registrationDeadline)
        add("Submission due", d?.submissionDeadline)
        if let s = DayMath.date(d?.eventStart) {
            let e = DayMath.date(d?.eventEnd)
            let text = e.map { $0 == s ? DayMath.long(s) : "\(DayMath.short(s)) to \(DayMath.long($0))" } ?? DayMath.long(s)
            out.append(TimelineStep(label: "Event", date: s, text: text))
        }
        // Same-day registration/submission/event collapse to one row per date+label already; keep chronological.
        return out.sorted { ($0.date ?? .distantFuture) < ($1.date ?? .distantFuture) }
    }

    private func timelineRow(_ step: TimelineStep, isNext: Bool, isLast: Bool) -> some View {
        let past = step.date.map { DayMath.daysUntil($0) < 0 } ?? false
        return HStack(alignment: .top, spacing: 10) {
            VStack(spacing: 0) {
                Circle()
                    .fill(isNext ? AnyShapeStyle(.tint) : AnyShapeStyle(past ? Color.secondary.opacity(0.4) : Color.secondary))
                    .frame(width: 9, height: 9)
                    .padding(.top, 5)
                if !isLast {
                    Rectangle().fill(Color.secondary.opacity(0.3)).frame(width: 1.5).frame(maxHeight: .infinity)
                }
            }
            .frame(width: 9)
            VStack(alignment: .leading, spacing: 1) {
                Text(step.label).font(.subheadline.weight(isNext ? .semibold : .regular))
                Text(step.text + (isNext ? " · next" : past ? " · passed" : ""))
                    .font(.caption)
                    .foregroundStyle(isNext ? AnyShapeStyle(.tint) : AnyShapeStyle(.secondary))
            }
            .opacity(past ? 0.6 : 1)
            .padding(.bottom, isLast ? 0 : 10)
        }
        .accessibilityElement(children: .combine)
    }

    private func fact(_ label: String, _ value: String, symbol: String, italic: Bool = false) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Label(label, systemImage: symbol)
                .font(.caption.weight(.semibold))
                .foregroundStyle(.secondary)
            Text(value)
                .font(italic ? .callout.italic() : .callout)
                .textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    static func competitionLinks(_ c: Competition) -> [(String, URL)] {
        let order = ["register", "rules", "repo", "results"]
        let named = (c.links ?? [:]).compactMap { k, v -> (String, URL)? in
            guard let u = URL(string: v), u.scheme?.hasPrefix("http") == true else { return nil }
            return (k.capitalized, u)
        }
        return named.sorted { (order.firstIndex(of: $0.0.lowercased()) ?? 9, $0.0) < (order.firstIndex(of: $1.0.lowercased()) ?? 9, $1.0) }
    }

    static func showsReview(_ p: Posting) -> Bool {
        if p.isCompetition { return false }          // career.py is for job forms; competitions have no review
        if p.status == "ready" { return true }
        let m = p.materials ?? Materials()
        return p.section == .applied && (m.confirmationPng != nil || m.confirmationTxt != nil || p.submission != nil)
    }

    static func reviewKey(_ p: Posting) -> String {
        [p.status, p.ruling?.submitApprovedAt ?? "", p.materials?.formFillJson ?? "", p.materials?.confirmationTxt ?? ""]
            .joined(separator: "|")
    }

    private func openFullScreen(_ rel: String, title: String) async {
        do { fullScreen = PreviewItem(url: try await store.download(rel), title: title) }
        catch { store.flash(.error, error.localizedDescription) }
    }

    private func open(_ path: String, title: String) async {
        downloading = path
        defer { downloading = nil }
        do { preview = PreviewItem(url: try await store.download(path), title: title) }
        catch { store.flash(.error, error.localizedDescription) }
    }
}

struct RulingReasonSheet: View {
    let kind: DetailView.RulingSheet
    var isCompetition = false
    let onSubmit: (String?) -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var text = ""
    @FocusState private var focused: Bool

    private var isSkip: Bool { kind == .skip }

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField(isSkip ? "Why skip? (one line)"
                                     : (isCompetition ? "Note (optional)" : "Note for your agent (optional)"),
                              text: $text, axis: .vertical)
                        .lineLimit(1...3)
                        .focused($focused)
                        .accessibilityIdentifier("ruling.reason")
                } footer: {
                    Text(isSkip ? "The reason is stored in the record so the career agent stops re-surfacing similar \(isCompetition ? "competitions" : "postings")."
                                : (isCompetition ? "Marks it as one you will enter; the note goes into ruling.reason."
                                                 : "Goes into ruling.reason; your agent can read it."))
                }
            }
            .navigationTitle(isSkip ? (isCompetition ? "Skip competition" : "Skip posting")
                                    : (isCompetition ? "Will enter" : "Approve posting"))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button(isSkip ? "Skip" : (isCompetition ? "Will enter" : "Approve")) {
                        let t = text.trimmingCharacters(in: .whitespacesAndNewlines)
                        onSubmit(t.isEmpty ? nil : t)
                        dismiss()
                    }
                    .disabled(isSkip && text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                    .accessibilityIdentifier("ruling.submit")
                }
            }
            .onAppear { focused = true }
        }
    }
}
