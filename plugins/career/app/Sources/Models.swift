import Foundation

// Mirrors workspace/data/postings/SCHEMA.md. Everything the phone does not strictly need is optional so a
// half-filled record (status `new`, no summary yet) still decodes. Decoded with .convertFromSnakeCase.

struct Posting: Codable, Identifiable, Hashable {
    let id: String
    var coordinationPending: Int?
    var company: String
    var title: String
    var url: String?
    var location: String?
    var source: String?
    var firstSeen: String?
    var status: String
    var posting: PostingBody?
    var summaryAi: AISummary?
    var companyInfo: CompanyInfo?
    var materials: Materials?
    var ruling: Ruling?
    var history: [HistoryItem]?
    /// Primary only: the same role posted other ways (other degree track, term or site).
    var variants: [Variant]?
    /// Folded record only (`status: variant`): id of the primary it belongs to.
    var variantOf: String?
    /// Computed by the enricher from the posting's dates (SCHEMA.md "Dates and urgency"). Absent until then.
    var urgency: Urgency?
    /// Written only by `career.py submit` (SCHEMA.md `submission`). Absent until then.
    var submission: Submission?
    /// `"competition"` for a competition record (SCHEMA.md "Competitions"); absent on job postings.
    var kind: String?
    var competition: Competition?

    var isCompetition: Bool { kind == "competition" }

    /// Folded into another record; never shown in the inbox or counted.
    var isVariant: Bool { status == "variant" }

    var postingURL: URL? { url.flatMap(URL.init(string:)) }
    var fit: Fit? { summaryAi?.fit.flatMap(Fit.init(rawValue:)) }
    var flagCount: Int { summaryAi?.flags?.count ?? 0 }
    var images: [CompanyImage] { companyInfo?.images ?? [] }
    var logo: CompanyLogo? { companyInfo?.logo.flatMap { $0.filesPath == nil ? nil : $0 } }
    var section: InboxSection { InboxSection(status: status) }
}

/// `competition` on a `kind: "competition"` record (SCHEMA.md "Competitions"). Decoded leniently, field by
/// field: a value of an unexpected type reads as nil instead of failing the whole postings list.
struct Competition: Codable, Hashable {
    var organizer: String?
    var venue: String?
    var location: String?
    var online: Bool?
    var dates: CompetitionDates?
    var nextDeadline: NextDeadline?
    var nextExpected: NextExpected?
    var prize: String?
    var travelSupport: String?
    var teamSize: String?
    var eligibility: String?
    var f1Note: String?
    var tier: String?
    var program: String?
    var edition: String?
    var editionCadence: String?
    var editionStatus: String?
    var directEntry: String?
    var links: [String: String]?
    var topics: [String]?

    struct CompetitionDates: Codable, Hashable {
        var registrationOpens: String?
        var registrationDeadline: String?
        var submissionDeadline: String?
        var eventStart: String?
        var eventEnd: String?
        var dateNote: String?
    }

    struct NextDeadline: Codable, Hashable {
        var date: String?
        var label: String?
        var passed: Bool?
    }

    struct NextExpected: Codable, Hashable {
        var date: String?
        var approx: Bool?
        var what: String?
        var basis: String?
    }

    private enum CodingKeys: String, CodingKey {
        case organizer, venue, location, online, dates, nextDeadline, nextExpected, prize, travelSupport, teamSize,
             eligibility, f1Note, tier, program, edition, editionCadence, editionStatus, directEntry, links, topics
    }

    init(from decoder: Decoder) throws {
        let c = try? decoder.container(keyedBy: CodingKeys.self)
        func str(_ k: CodingKeys) -> String? {
            (try? c?.decodeIfPresent(String.self, forKey: k)).flatMap { $0?.trimmingCharacters(in: .whitespacesAndNewlines) }
                .flatMap { $0.isEmpty ? nil : $0 }
        }
        organizer = str(.organizer); venue = str(.venue); location = str(.location)
        online = (try? c?.decodeIfPresent(Bool.self, forKey: .online)) ?? nil
        dates = (try? c?.decodeIfPresent(CompetitionDates.self, forKey: .dates)) ?? nil
        nextDeadline = (try? c?.decodeIfPresent(NextDeadline.self, forKey: .nextDeadline)) ?? nil
        nextExpected = (try? c?.decodeIfPresent(NextExpected.self, forKey: .nextExpected)) ?? nil
        prize = str(.prize); travelSupport = str(.travelSupport); teamSize = str(.teamSize)
        eligibility = str(.eligibility); f1Note = str(.f1Note); tier = str(.tier); program = str(.program)
        edition = str(.edition); editionCadence = str(.editionCadence); editionStatus = str(.editionStatus)
        directEntry = str(.directEntry)
        // Link maps carry nulls for links that do not exist ("repo": null); keep only the real ones.
        links = ((try? c?.decodeIfPresent([String: String?].self, forKey: .links)) ?? nil)?.compactMapValues { $0 }
        topics = (try? c?.decodeIfPresent([String].self, forKey: .topics)) ?? nil
    }

    var deadlineDate: Date? { DayMath.date(nextDeadline?.date) }
    var expectedDate: Date? { DayMath.date(nextExpected?.date) }
    /// "Online", else the competition's (or the record's) location.
    func whereText(fallback: String?) -> String? { online == true ? "Online" : (location ?? fallback) }
}

/// One entry of a primary record's `variants`. Every field optional; a malformed entry decodes empty.
struct Variant: Codable, Hashable {
    var id: String?
    var label: String?
    var url: String?
    var note: String?

    var displayLabel: String? {
        [label, id].compactMap { $0?.trimmingCharacters(in: .whitespaces) }.first { !$0.isEmpty }
    }
    var linkURL: URL? { url.flatMap(URL.init(string:)) }

    private enum CodingKeys: String, CodingKey { case id, label, url, note }

    init(from decoder: Decoder) throws {
        let c = try? decoder.container(keyedBy: CodingKeys.self)
        id = (try? c?.decodeIfPresent(String.self, forKey: .id)) ?? nil
        label = (try? c?.decodeIfPresent(String.self, forKey: .label)) ?? nil
        url = (try? c?.decodeIfPresent(String.self, forKey: .url)) ?? nil
        note = (try? c?.decodeIfPresent(String.self, forKey: .note)) ?? nil
    }
}

struct PostingBody: Codable, Hashable {
    var fetchedAt: String?
    var term: String?
    var duration: String?
    /// ISO `YYYY-MM-DD`; older records may carry trailing prose, so read with `DayMath.date`.
    var postedOn: String?
    var deadline: String?
    /// The posting's own words about timing when `deadline` is null or soft.
    var deadlineNote: String?
    var degree: String?
    var description: String?
    var responsibilities: [String]?
    var requirements: [String]?
    var preferred: [String]?
    var workAuthorization: String?
    var pay: String?
    var team: String?
}

struct AISummary: Codable, Hashable {
    var label: String?
    var text: String?
    var fit: String?
    var fitReasons: [String]?
    var flags: [String]?
    var model: String?
    var generatedAt: String?
}

struct CompanyInfo: Codable, Hashable {
    var label: String?
    var whatTheyDo: String?
    var roboticsWork: String?
    var hq: String?
    var size: String?
    var ats: String?
    var careersUrl: String?
    var recent: [String]?
    var people: [String]?
    var sources: [String]?
    var researchedAt: String?
    var logo: CompanyLogo?
    var images: [CompanyImage]?
}

/// `company_info.logo`: one mark per company, shared by all its records. Every field is optional and a
/// malformed value decodes as an empty logo, so a bad logo never costs the phone the whole record.
struct CompanyLogo: Codable, Hashable {
    /// Relative to workspace/data/postings/, e.g. `media/_companies/nvidia/logo.png`.
    var file: String?
    var sourceUrl: String?
    var background: String?

    enum Background { case light, dark, any }

    /// Which tile the mark needs: `dark` = the mark reads on dark, so it sits on a dark tile.
    var tile: Background {
        switch background?.lowercased() {
        case "light": .light
        case "dark": .dark
        default: .any
        }
    }

    /// Path under serve.py's `/files` root (workspace/), or nil when there is no file.
    var filesPath: String? {
        guard let f = file?.trimmingCharacters(in: .whitespaces), !f.isEmpty else { return nil }
        return "data/postings/" + f
    }

    private enum CodingKeys: String, CodingKey { case file, sourceUrl, background }

    init(file: String? = nil, sourceUrl: String? = nil, background: String? = nil) {
        self.file = file
        self.sourceUrl = sourceUrl
        self.background = background
    }

    init(from decoder: Decoder) throws {
        let c = try? decoder.container(keyedBy: CodingKeys.self)
        file = (try? c?.decodeIfPresent(String.self, forKey: .file)) ?? nil
        sourceUrl = (try? c?.decodeIfPresent(String.self, forKey: .sourceUrl)) ?? nil
        background = (try? c?.decodeIfPresent(String.self, forKey: .background)) ?? nil
    }
}

struct CompanyImage: Codable, Hashable, Identifiable {
    /// Relative to workspace/data/postings/, e.g. `media/<id>/01-lab-arm.jpg`.
    var file: String
    var caption: String?
    var sourceUrl: String?
    var source: String?
    var relevance: String?

    var id: String { file }
    /// Path under serve.py's `/files` root (workspace/).
    var filesPath: String { "data/postings/" + file }
    var sourceURL: URL? { sourceUrl.flatMap(URL.init(string:)) }
}

/// `urgency`: how soon to act on a posting. Every field optional and a malformed value decodes empty,
/// so a bad block never costs the phone the whole record.
struct Urgency: Codable, Hashable {
    /// `now | week | soon | rolling | none`
    var level: String?
    /// ISO date the level is measured against (deadline, stated date or mirror expiry).
    var by: String?
    var daysLeft: Int?
    var reason: String?
    var computedAt: String?

    var kind: UrgencyLevel { level.flatMap { UrgencyLevel(rawValue: $0.lowercased()) } ?? .none }

    private enum CodingKeys: String, CodingKey { case level, by, daysLeft, reason, computedAt }

    init(level: String? = nil, by: String? = nil, daysLeft: Int? = nil, reason: String? = nil, computedAt: String? = nil) {
        self.level = level
        self.by = by
        self.daysLeft = daysLeft
        self.reason = reason
        self.computedAt = computedAt
    }

    init(from decoder: Decoder) throws {
        let c = try? decoder.container(keyedBy: CodingKeys.self)
        level = (try? c?.decodeIfPresent(String.self, forKey: .level)) ?? nil
        by = (try? c?.decodeIfPresent(String.self, forKey: .by)) ?? nil
        daysLeft = ((try? c?.decodeIfPresent(Int.self, forKey: .daysLeft)) ?? nil)
            ?? ((try? c?.decodeIfPresent(Double.self, forKey: .daysLeft)) ?? nil).map { Int($0.rounded()) }
        reason = (try? c?.decodeIfPresent(String.self, forKey: .reason)) ?? nil
        computedAt = (try? c?.decodeIfPresent(String.self, forKey: .computedAt)) ?? nil
    }
}

enum UrgencyLevel: String {
    case now, week, soon, rolling, none

    /// Levels listed in the inbox's "Act soon" section.
    var actSoon: Bool { self == .now || self == .week }
}

struct Materials: Codable, Hashable {
    var resumePdf: String?
    var figurePng: String?
    var clipMp4: String?
    var coverLetterMd: String?
    var formAnswersMd: String?
    // Apply stage (career.py). Paths relative to Career/, served at `/files/<path>` (e.g. `applications/1x/…`).
    var applicationDir: String?
    var formScreenshot: String?
    var formFillJson: String?
    var confirmationPng: String?
    var confirmationTxt: String?
    // Workday (the named-step bridge): one screenshot per wizard step, the last being the Review page, and its text.
    var reviewTxt: String?

    /// Display order for the materials card. `path` is nil when not yet generated.
    var rows: [(name: String, path: String?)] {
        [("Resume (PDF)", resumePdf), ("Figure (PNG)", figurePng), ("Clip (MP4)", clipMp4),
         ("Cover letter", coverLetterMd), ("Form answers", formAnswersMd)]
    }
}

struct Ruling: Codable, Hashable {
    var decision: String?
    var reason: String?
    var decidedAt: String?
    var by: String?
    /// Set by `POST /postings/<id>/approve-submit` (phone) or `career.py approve-submit` (typed yes).
    var submitApprovedAt: String? = nil
    var submitApprovedBy: String? = nil
    var submitApprovalNote: String? = nil
}

/// `submission`: what `career.py submit` saw after clicking Submit. Every field optional; a malformed
/// value decodes empty so it never costs the phone the whole record.
struct Submission: Codable, Hashable {
    var clickedAt: String?
    var confirmedAt: String?
    var submittedAt: String?
    var confirmation: String?
    var confirmationText: String?
    var url: String?
    var ats: String?

    /// The one line the confirmation page said, from whichever key the writer used.
    var line: String? {
        [confirmation, confirmationText].compactMap { $0?.trimmingCharacters(in: .whitespacesAndNewlines) }
            .first { !$0.isEmpty }
    }

    private enum CodingKeys: String, CodingKey {
        case clickedAt, confirmedAt, submittedAt, confirmation, confirmationText, url, ats
    }

    init(from decoder: Decoder) throws {
        let c = try? decoder.container(keyedBy: CodingKeys.self)
        func str(_ k: CodingKeys) -> String? { (try? c?.decodeIfPresent(String.self, forKey: k)) ?? nil }
        clickedAt = str(.clickedAt)
        confirmedAt = str(.confirmedAt)
        submittedAt = str(.submittedAt)
        confirmation = str(.confirmation)
        confirmationText = str(.confirmationText)
        url = str(.url)
        ats = str(.ats)
    }
}

/// `GET /postings/<id>/fill`: the Apply stage's `form_fill.json`. Only what the phone shows is decoded;
/// every field is optional and a malformed row decodes empty.
struct FormFill: Decodable, Hashable {
    var postingId: String?
    var filledAt: String?
    var screenshot: String?
    var submitControl: SubmitControl?
    var rows: [FormFillRow]

    struct SubmitControl: Decodable, Hashable {
        var text: String?
        var visible: Bool?
    }

    var needsUser: [FormFillRow] { rows.filter(\.needsUser) }

    private enum CodingKeys: String, CodingKey { case postingId, filledAt, screenshot, submitControl, rows }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        postingId = (try? c.decodeIfPresent(String.self, forKey: .postingId)) ?? nil
        filledAt = (try? c.decodeIfPresent(String.self, forKey: .filledAt)) ?? nil
        screenshot = (try? c.decodeIfPresent(String.self, forKey: .screenshot)) ?? nil
        submitControl = (try? c.decodeIfPresent(SubmitControl.self, forKey: .submitControl)) ?? nil
        rows = (try? c.decodeIfPresent([FormFillRow].self, forKey: .rows)) ?? []
    }
}

struct FormFillRow: Decodable, Hashable {
    var label: String?
    var type: String?
    var required: Bool?
    var value: String?
    var source: String?
    var status: String?
    var verified: Bool?
    var question: Bool?

    /// career.py marks a row the career agent could not fill with "needs user" in its status; such rows block the submit.
    var needsUser: Bool { (status ?? "").contains("needs user") }

    private enum CodingKeys: String, CodingKey { case label, type, required, value, source, status, verified, question }

    init(from decoder: Decoder) throws {
        let c = try? decoder.container(keyedBy: CodingKeys.self)
        func str(_ k: CodingKeys) -> String? { (try? c?.decodeIfPresent(String.self, forKey: k)) ?? nil }
        func bool(_ k: CodingKeys) -> Bool? { (try? c?.decodeIfPresent(Bool.self, forKey: k)) ?? nil }
        label = str(.label)
        type = str(.type)
        required = bool(.required)
        // `value` is usually a string; tolerate numbers and booleans.
        if let v = str(.value) {
            value = v
        } else if let n: Double = (try? c?.decodeIfPresent(Double.self, forKey: .value)) ?? nil {
            value = n == n.rounded() ? String(Int(n)) : String(n)
        } else if let b = bool(.value) {
            value = b ? "Yes" : "No"
        } else {
            value = nil
        }
        source = str(.source)
        status = str(.status)
        verified = bool(.verified)
        question = bool(.question)
    }
}

/// `GET /postings/<id>/approve-submit`: whether the phone may approve the submit, and what is missing.
struct SubmitGate: Decodable, Hashable {
    var allowed: Bool
    var missing: [String]

    private enum CodingKeys: String, CodingKey { case allowed, missing }

    init(allowed: Bool, missing: [String]) {
        self.allowed = allowed
        self.missing = missing
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        allowed = (try? c.decode(Bool.self, forKey: .allowed)) ?? false
        missing = (try? c.decodeIfPresent([String].self, forKey: .missing)) ?? []
    }
}

struct HistoryItem: Codable, Hashable {
    var at: String?
    var event: String?
}

enum Fit: String {
    case direct, adjacent
    case offTarget = "off-target"

    var title: String { rawValue }

    /// Inbox sort order: direct first.
    var rank: Int {
        switch self {
        case .direct: 0
        case .adjacent: 1
        case .offTarget: 2
        }
    }
}

/// Inbox grouping. Order of cases is display order.
enum InboxSection: Int, CaseIterable, Identifiable {
    case toReview, approved, skipped, applied, other

    init(status: String) {
        switch status {
        case "new", "enriched": self = .toReview
        case "approved", "tailored", "ready", "submission_unconfirmed", "filling": self = .approved
        case "skipped": self = .skipped
        case "applied", "interview", "offer", "rejected", "closed": self = .applied
        default: self = .other
        }
    }

    var id: Int { rawValue }
    var title: String {
        switch self {
        case .toReview: "To review"
        case .approved: "Approved"
        case .skipped: "Skipped"
        case .applied: "Applied"
        case .other: "Other"
        }
    }
}

struct Health: Codable { var ok: Bool; var postings: Int?; var version: String? }

enum Decision: String { case approved, skipped }

extension JSONDecoder {
    static let career: JSONDecoder = {
        let d = JSONDecoder()
        d.keyDecodingStrategy = .convertFromSnakeCase
        return d
    }()
}

// MARK: - Questions inbox (workspace/data/questions/SCHEMA.md)

/// Something the career agent or an agent needs the user to decide. Answered on the phone; serve.py runs
/// tools/questions.py, which writes the answer where the tools read it (profile.yml, form_answers.md, the ruling).
struct Question: Codable, Identifiable, Hashable {
    let id: String
    var askedAt: String?
    var by: String?
    var topic: String
    var postingId: String?
    var title: String
    var question: String
    var context: String?
    /// One shell command for the user to run (a sign-in, say), from the latest ask. Shown with Copy and Share.
    var command: String?
    var kind: String
    var options: [String]?
    var answer: String?
    var answeredAt: String?
    var answeredBy: String?
    var appliesTo: AppliesTo?
    var status: String
    var applied: Applied?
    var applyError: String?
    /// The user's latest free-text comment (any kind); sent with an answer or alone.
    var note: String?
    var noteAt: String?
    /// Answered with a comment alone: `answer` is nil, `applied` is false, the agent that asked reads the note.
    var needsReading: Bool?
    /// The conversation: turn 1 is the original ask; user turns are answers/comments; later ask turns are re-asks.
    /// The top-level question/kind/options/context always mirror the latest ask turn.
    var thread: [Turn]?
    /// Ids of old follow-up records folded into this thread (a link to one of them opens this thread).
    var mergedFrom: [String]?

    struct Turn: Codable, Hashable, Identifiable {
        var n: Int
        var at: String?
        var by: String?
        var role: String
        var text: String?
        var kind: String?
        var options: [String]?
        var context: String?
        /// This ask's shell command, when it has one (SCHEMA.md "Commands").
        var command: String?
        var answer: String?
        var title: String?

        var id: Int { n }
        var isAsk: Bool { role == "ask" }
        var date: Date? { at.flatMap { try? Date($0, strategy: .iso8601) } }
    }

    /// The thread, or a one-turn thread built from the top-level fields for a record from an older server.
    var turns: [Turn] {
        if let thread, !thread.isEmpty { return thread }
        return [Turn(n: 1, at: askedAt, by: by, role: "ask", text: question, kind: kind, options: options, context: context,
                     command: command)]
    }

    struct AppliesTo: Codable, Hashable {
        var setupObject: String?
        var setting: String?
        var profileKey: String?
        var postingId: String?
        var formQuestion: String?
        var ruling: String?
        var note: Bool?
    }

    struct Applied: Codable, Hashable {
        var at: String?
        var result: String?

        private enum CodingKeys: String, CodingKey { case at, result }

        /// Tolerant: a comment-answered record stores `applied: false`, which must not break the whole list.
        init(from decoder: Decoder) throws {
            let c = try? decoder.container(keyedBy: CodingKeys.self)
            at = try? c?.decodeIfPresent(String.self, forKey: .at)
            result = try? c?.decodeIfPresent(String.self, forKey: .result)
        }
    }

    var isOpen: Bool { status == "open" }
    var answeredByComment: Bool { needsReading == true && answer == nil }
    var isDismissed: Bool { status == "dismissed" }
    var kindValue: QuestionKind { QuestionKind(rawValue: kind) ?? .text }
    var topicValue: QuestionTopic { QuestionTopic(rawValue: topic) ?? .other }
    var askedDate: Date? { askedAt.flatMap { try? Date($0, strategy: .iso8601) } }
    var answeredDate: Date? { answeredAt.flatMap { try? Date($0, strategy: .iso8601) } }

    /// One line on what the answer changes, shown above the controls.
    var effectLine: String {
        if let kind = appliesTo?.setupObject { return "Confirm or edit your \(kind); it is saved immediately after validation." }
        if let setting = appliesTo?.setting { return "Your answer sets \(setting)." }
        if let k = appliesTo?.profileKey { return "Your answer is written to profile.yml (\(k))." }
        if let f = appliesTo?.formQuestion {
            return kindValue == .confirm ? "Confirming makes this text the form's answer to “\(f)”."
                                         : "Your answer becomes the form's answer to “\(f)”."
        }
        if appliesTo?.ruling == "approve" { return "Yes approves this posting, the same as Approve in the Inbox. No changes nothing." }
        return "Your answer is kept with the question for the career agent to act on."
    }
}

enum QuestionKind: String {
    case choice, yesno, text, confirm

    var symbol: String {
        switch self {
        case .choice: "list.bullet.circle"
        case .yesno: "checkmark.circle"
        case .text: "text.bubble"
        case .confirm: "checkmark.seal"
        }
    }
}

enum QuestionTopic: String, CaseIterable {
    case application, profile, site, github, referral, other

    var title: String {
        switch self {
        case .application: "Applications"
        case .profile: "Profile"
        case .site: "Website"
        case .github: "GitHub"
        case .referral: "Referrals"
        case .other: "Other"
        }
    }

    var symbol: String {
        switch self {
        case .application: "paperplane"
        case .profile: "person.text.rectangle"
        case .site: "globe"
        case .github: "chevron.left.forwardslash.chevron.right"
        case .referral: "person.2"
        case .other: "questionmark.circle"
        }
    }
}
