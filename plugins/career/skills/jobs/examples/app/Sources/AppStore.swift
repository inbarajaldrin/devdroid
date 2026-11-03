import Foundation
import Observation
import UIKit

struct Toast: Equatable {
    enum Kind { case info, error }
    var kind: Kind
    var text: String
}

@MainActor
@Observable
final class AppStore {
    enum LoadState: Equatable { case idle, loading, loaded, failed(String) }

    private(set) var pairing: Pairing?
    private var client: APIClient?

    var postings: [Posting] = []
    var loadState: LoadState = .idle

    enum Tab: Hashable { case today, inbox, questions, applied }
    var tab: Tab = .today
    var batch: Batch?
    var batchState: LoadState = .idle
    var todayOpenCount: Int { (batch?.items ?? []).filter { (posting($0.record.id) ?? $0.record).isOpenForBatch }.count }
    var update: AppUpdate?
    private var updateKey: String { "update.dismissed."+(pairing?.host ?? "") }
    private let ownBuild = Int(Bundle.main.infoDictionary?["CFBundleVersion"] as? String ?? "") ?? 0
    func dismissUpdate() {
        if let update { UserDefaults.standard.set(update.build,forKey:updateKey) }
        update = nil
    }
    func refreshBatch() async {
        guard let client else { return }
        batchState = .loading
        do { batch = try await client.batch();batchState = .loaded }
        catch { batchState = .failed(error.localizedDescription) }
    }
    var previewPosting: Posting?
    var previewApprovalRequested = false
    var previewEditName: String?
    var dataGeneration = 0
    private var lastStamp: String?
    private var checkingFresh = false
    var applications: [Posting] { postings.filter { $0.application != nil }.sorted { ($0.application?.lastActivity ?? .distantPast) > ($1.application?.lastActivity ?? .distantPast) } }
    func openPreview(_ id: String, approve: Bool = false, edit: String? = nil) { previewEditName = edit;previewApprovalRequested = approve;previewPosting = posting(id) }
    func preview(_ id: String) async throws -> PreviewDocument {
        guard let client else { throw APIError.notPaired }
        return try await client.preview(id)
    }
    func comment(_ text: String, postingID: String, fieldName: String?) async throws {
        guard let client else { throw APIError.notPaired }
        _ = try await client.comment(text, postingID, fieldName)
        await refresh()
        dataGeneration += 1
    }
    func checkFresh() async {
        guard let client, !checkingFresh else { return }
        checkingFresh = true
        defer { checkingFresh = false }
        do {
            let version = try await client.stamp()
            update = AppUpdate.available(build:version.build,install:version.install,ownBuild:ownBuild,
                                         dismissedBuild:UserDefaults.standard.integer(forKey:updateKey))
            guard version.stamp != lastStamp else { return }
            async let p: Void = refresh()
            async let q: Void = refreshQuestions()
            async let b: Void = refreshBatch()
            async let c: Void = refreshChat()
            _ = await (p,q,b,c)
            if loadState == .loaded && questionsState == .loaded && batchState == .loaded { lastStamp = version.stamp }
            dataGeneration += 1
        } catch { /* AuthGate stops invalid-token retries; foreground polling checks transport recovery. */ }
    }

    var questions: [Question] = []
    var questionsState: LoadState = .idle
    /// Set by a `careerapp://questions/<id>` link; QuestionsView pushes it and clears it.
    var pendingQuestion: String?
    var openQuestionCount: Int {
        let represented = Set(postings.filter{$0.application == nil}.flatMap{$0.reviewSummary?.questions ?? []})
        return questions.filter{$0.isOpen && !represented.contains($0.id)}.count + postings.filter { $0.application == nil && ["answer","submit"].contains($0.reviewSummary?.action ?? "") }.count }
    var lastRefreshed: Date?
    var toast: Toast?

    /// A pairing that arrived via `careerapp://pair` and should prefill the Pairing screen.
    var incomingPairing: Pairing?
    var showPairing = false

    /// Set when the server rejected the token (401) or the network is rate-limited (429). Every token-checked request
    /// stops until the phone pairs again (or Retry-After passes); the Pairing screen says why.
    var authProblem: AuthGate.State?

    init() {
        pairing = PairingStore.load()
        client = pairing.map { makeClient($0) }
    }

    /// The main client, with a gate that remembers a rejected token across launches.
    private func makeClient(_ p: Pairing) -> APIClient {
        let gate = AuthGate(persistFor: p) { [weak self] state in
            Task { @MainActor in self?.authChanged(state) }
        }
        if gate.state != .open { authProblem = gate.state; showPairing = true }
        return .live(p, gate: gate)
    }

    private func authChanged(_ state: AuthGate.State) {
        authProblem = state == .open ? nil : state
        if state != .open, pairing != nil { showPairing = true }
    }

    // MARK: pairing

    func pair(_ p: Pairing) {
        if !PairingStore.save(p) {
            flash(.error, "Keychain refused the token; you will have to pair again after the next launch.")
        }
        AuthGate.forget()
        authProblem = nil
        pairing = p
        tab = .today
        client = makeClient(p)
        previewPosting = nil
        postings = []
        chatSeenContext = nil;chatSeen = 0
        chatMessages = [];chatError = nil;notificationIssues = [];notificationStatus = nil
        batch = nil
        batchState = .idle
        update = nil
        lastStamp = nil
        loadState = .idle
        questions = []
        questionsState = .idle
        showPairing = false
        // The inbox's .task already ran against the previous pairing (or none); fetch again now
        // so a re-pair shows the new server's postings without a relaunch or pull-to-refresh.
        Task {
            async let a: Void = refresh()
            async let b: Void = refreshQuestions()
            _ = await (a, b)
        }
    }

    func unpair() {
        PairingStore.clear()
        AuthGate.forget()
        authProblem = nil
        pairing = nil
        client = nil
        postings = []
        chatSeenContext = nil;chatSeen = 0
        chatMessages = [];chatError = nil;notificationIssues = [];notificationStatus = nil
        batch = nil
        batchState = .idle
        update = nil
        lastStamp = nil
        loadState = .idle
        questions = []
        questionsState = .idle
    }

    /// One probe with a throwaway gate (it never trips the main client). A 429 here still blocks the screen.
    func testConnection(_ p: Pairing) async -> Result<Health, APIError> {
        if case .rateLimited(let until)? = authProblem, until > .now, p.host == pairing?.host {
            return .failure(.rateLimited(until: until))
        }
        do { return .success(try await APIClient.live(p).health()) }
        catch APIError.rateLimited(let until) {
            if p.host == pairing?.host { authProblem = .rateLimited(until: until) }
            return .failure(.rateLimited(until: until))
        }
        catch let e as APIError { return .failure(e) }
        catch { return .failure(.transport(error.localizedDescription)) }
    }

    func handle(url: URL) {
        if url.scheme == "careerapp", url.host() == "pair",
           let items = URLComponents(url:url,resolvingAgainstBaseURL:false)?.queryItems,
           let host = items.first(where:{$0.name == "host"})?.value,
           let code = items.first(where:{$0.name == "code"})?.value,
           let base = Pairing(host:host,token:"").baseURL {
            Task {
                do {
                    var request = URLRequest(url:base.appending(path:"pair"))
                    request.httpMethod = "POST"
                    request.setValue("application/json",forHTTPHeaderField:"Content-Type")
                    request.httpBody = try JSONSerialization.data(withJSONObject:["code":code])
                    let (data,response) = try await URLSession.shared.data(for:request)
                    guard (response as? HTTPURLResponse)?.statusCode == 200,
                          let payload = try JSONSerialization.jsonObject(with:data) as? [String:String],
                          let token = payload["token"], !token.isEmpty else { throw APIError.decoding("Pairing link expired") }
                    incomingPairing = Pairing(host:host,token:token)
                    showPairing = true
                } catch { flash(.error,"Could not redeem this pairing code. Ask your agent for another link.") }
            }
            return
        }
        // careerapp://questions[/<id>] opens the Questions tab (and that question).
        if url.scheme == "careerapp", url.host() == "questions" {
            tab = .questions
            let id = url.pathComponents.dropFirst().first
            if let id, !id.isEmpty { pendingQuestion = id }
            Task { await refreshQuestions() }
            return
        }
        guard let p = Pairing(pairURL: url) else {
            flash(.error, "Unrecognised link: \(url.absoluteString.prefix(60))")
            return
        }
        incomingPairing = p
        showPairing = true
    }

    // MARK: data

    func posting(_ id: String) -> Posting? { postings.first { $0.id == id } ?? batch?.items.first { $0.id == id }?.record }

    func refresh() async {
        guard let client else { loadState = .failed(APIError.notPaired.localizedDescription); return }
        if postings.isEmpty { loadState = .loading }
        do {
            postings = try await client.list()
            loadState = .loaded
            lastRefreshed = .now
        } catch {
            loadState = .failed(error.localizedDescription)
            if !postings.isEmpty { flash(.error, error.localizedDescription) }
        }
    }

    /// Optimistic: the row flips immediately, rolls back with a toast on failure.
    func rule(_ id: String, _ decision: Decision, reason: String?) async {
        guard let client, let idx = postings.firstIndex(where: { $0.id == id }) else { return }
        let backup = postings[idx]
        var optimistic = backup
        optimistic.status = decision.rawValue
        optimistic.ruling = Ruling(decision: decision.rawValue, reason: reason, decidedAt: nil, by: "phone")
        postings[idx] = optimistic
        do {
            let updated = try await client.rule(id, decision, reason)
            replace(updated)
            flash(.info, decision == .approved ? "Selection saved. Coordinator delivery is recorded locally." : "Skipped.")
        } catch {
            replace(backup)
            flash(.error, error.localizedDescription)
        }
    }

    func confirmOutcome(_ id: String) async {
        guard let client else { return }
        do { replace(try await client.confirmOutcome(id));flash(.info,"Positive confirmation saved.") }
        catch { flash(.error,error.localizedDescription) }
    }
    func resolveUncertain(_ id: String, reason: String) async {
        guard let client else { return }
        do { replace(try await client.resolveUncertain(id, reason)); flash(.info, "Kept unconfirmed. The form slot is released.") }
        catch { flash(.error, error.localizedDescription) }
    }

    func reviewBoxes(_ id: String) async throws -> BoxReview {
        guard let client else { throw APIError.notPaired }
        return try await client.reviewBoxes(id)
    }

    func changeBox(_ id: String, name: String, decision: String, value: String) async throws -> BoxReview {
        guard let client else { throw APIError.notPaired }
        let review = try await client.changeBox(id, name, decision, value)
        await refresh()
        return review
    }

    func savedAnswers() async throws -> [SavedAnswer] {
        guard let client else { throw APIError.notPaired }
        return try await client.savedAnswers()
    }

    func changeSavedAnswer(_ id: String, value: String) async throws {
        guard let client else { throw APIError.notPaired }
        _ = try await client.changeSavedAnswer(id, value)
    }

    var roleSettings: RoleSettings?
    func loadRoles() async {
        guard let client else { return }
        do { roleSettings = try await client.roleSettings() } catch { flash(.error,error.localizedDescription) }
    }
    func modelChoices() async throws -> ModelCatalog {
        guard let client else { throw APIError.notPaired };return try await client.modelChoices()
    }
    func saveRole(_ role: String, _ choice: ModelOption) async -> Bool {
        guard let client else { return false }
        do { try await client.saveRole(role,choice);await loadRoles();return true } catch { flash(.error,error.localizedDescription);return false }
    }
    var chatMessages: [ChatMessage] = []
    var chatError: String?
    var notificationIssues: [String] = []
    var notificationStatus: NotificationStatus?
    private var chatSeen = 0
    private var chatSeenContext: String?
    private var refreshingChat = false
    private var chatSeenKey: String { "career.chat.seen."+(pairing?.host ?? "")+"."+(pairing?.token.suffix(12) ?? "") }
    var chatUnread: Int { chatMessages.filter { !$0.isMine && $0.n > chatSeen }.count }
    func markChatSeen() {
        chatSeen = chatMessages.filter { !$0.isMine }.map(\.n).max() ?? 0
        UserDefaults.standard.set(chatSeen,forKey:chatSeenKey)
    }
    func refreshChat() async {
        guard let client, !refreshingChat else { return }
        refreshingChat = true
        defer { refreshingChat = false }
        if chatSeenContext != chatSeenKey { chatSeenContext = chatSeenKey;chatSeen = UserDefaults.standard.integer(forKey:chatSeenKey) }
        do {
            chatMessages = try await client.chatMessages()
            notificationStatus = try await client.notifications()
            notificationIssues = notificationStatus?.issues ?? []
            chatError = nil
        } catch { chatError = error.localizedDescription }
    }
    func sendChat(_ text: String, postingID: String? = nil) async -> Bool {
        guard let client else { return false }
        do { _ = try await client.sendChat(text,postingID);await refreshChat();return true }
        catch { chatError = error.localizedDescription;return false }
    }
    func setNotifications(_ enabled: Bool) async {
        guard let client else { return }
        do {
            notificationStatus = try await client.setNotifications(enabled)
            notificationIssues = notificationStatus?.issues ?? []
        } catch { flash(.error,error.localizedDescription) }
    }

    // MARK: questions

    /// By id, or by an old follow-up id that was merged into a thread.
    func question(_ id: String) -> Question? {
        questions.first { $0.id == id } ?? questions.first { $0.mergedFrom?.contains(id) == true }
    }

    func refreshQuestions() async {
        guard let client else { questionsState = .failed(APIError.notPaired.localizedDescription); return }
        if questions.isEmpty { questionsState = .loading }
        do {
            questions = try await client.questions()
            questionsState = .loaded
        } catch {
            questionsState = .failed(error.localizedDescription)
            if !questions.isEmpty { flash(.error, error.localizedDescription) }
        }
    }

    /// Not optimistic: the server validates the answer and applies it, so the question only changes once it
    /// says yes. Returns true when the answer was stored.
    @discardableResult
    func answer(_ id: String, _ answer: String, note: String? = nil) async -> Bool {
        guard let client else { return false }
        do {
            let q = try await client.answerQuestion(id, answer, note)
            replaceQuestion(q)
            if let err = q.applyError {
                flash(.error, "Saved, but the career agent could not apply it: \(err)")
            } else if q.appliesTo?.ruling == "approve", q.answer == "Yes" || q.answer == "Confirmed" {
                flash(.info, "Answered · posting approved.")
            } else {
                flash(.info, "Answered.")
            }
            // A ruling or a form answer changed the posting record; fetch it so the Inbox and detail agree.
            if q.postingId != nil || q.appliesTo?.postingId != nil { await refresh() }
            return true
        } catch {
            flash(.error, error.localizedDescription)
            return false
        }
    }

    /// A comment without an answer: the question keeps its status.
    @discardableResult
    func comment(_ id: String, _ note: String) async -> Bool {
        guard let client else { return false }
        do {
            let q = try await client.answerQuestion(id, nil, note)
            let wasAnswered = question(id).map { !$0.isOpen && !$0.isDismissed } ?? false
            replaceQuestion(q)
            flash(.info, q.answeredByComment ? "Answered with a comment." : (wasAnswered ? "Comment added." : "Answered."))
            return true
        } catch {
            flash(.error, error.localizedDescription)
            return false
        }
    }

    func dismissQuestion(_ id: String) async {
        guard let client else { return }
        do {
            replaceQuestion(try await client.dismissQuestion(id))
            flash(.info, "Dismissed.")
        } catch {
            flash(.error, error.localizedDescription)
        }
    }

    private func replaceQuestion(_ q: Question) {
        if let i = questions.firstIndex(where: { $0.id == q.id }) { questions[i] = q } else { questions.append(q) }
    }

    // MARK: apply stage

    func fill(_ id: String) async throws -> FormFill? {
        guard let client else { throw APIError.notPaired }
        return try await client.fill(id)
    }

    func submitGate(_ id: String) async throws -> SubmitGate {
        guard let client else { throw APIError.notPaired }
        return try await client.submitGate(id)
    }

    func data(_ rel: String) async throws -> Data {
        guard let client else { throw APIError.notPaired }
        return try await client.fetchData(rel)
    }

    /// Not optimistic: the server re-checks the gate, so the record only changes once it says yes.
    /// Returns true when the approval was stored.
    @discardableResult
    func approveSubmit(_ id: String, fillDigest: String, note: String? = nil) async -> Bool {
        guard let client else { return false }
        do {
            replace(try await client.approveSubmit(id, note, fillDigest))
            flash(.info, "Submit approval saved. Coordinator delivery is recorded locally.")
            return true
        } catch {
            flash(.error, error.localizedDescription)
            return false
        }
    }

    func download(_ rel: String) async throws -> URL {
        guard let client else { throw APIError.notPaired }
        return try await client.download(rel)
    }

    func image(_ rel: String, maxPixel: Int) async throws -> UIImage {
        guard let client else { throw APIError.notPaired }
        return try await client.fetchImage(rel, maxPixel)
    }

    // MARK: helpers

    private func replace(_ p: Posting) {
        if let i = postings.firstIndex(where: { $0.id == p.id }) { postings[i] = p } else { postings.append(p) }
    }

    private var toastTask: Task<Void, Never>?
    func flash(_ kind: Toast.Kind, _ text: String) {
        toast = Toast(kind: kind, text: text)
        toastTask?.cancel()
        toastTask = Task { [weak self] in
            try? await Task.sleep(for: .seconds(kind == .error ? 5 : 2.5))
            if !Task.isCancelled { self?.toast = nil }
        }
    }
}
