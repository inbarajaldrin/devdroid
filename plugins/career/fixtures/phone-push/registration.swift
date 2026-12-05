import Foundation

@MainActor final class RegistrationFixture {
    var state: PhonePushLocalState?
    var revision = 7
    var saved: [PhonePushLocalState] = []
    var sent: [(String, Int64)] = []
    var authorization: [String: CheckedContinuation<String, Error>] = [:]
    var replies: [String: CheckedContinuation<PhonePushEnrollmentReceipt, Error>] = [:]
    let oldID = String(repeating: "a", count: 48)
    let newID = String(repeating: "b", count: 48)

    init() {
        var initial = PhonePushLocalState.fresh()
        initial.optedIn = true; initial.pairingFingerprint = "fixture-pairing"; initial.enrollmentID = oldID
        state = initial
    }
    func persist(_ value: PhonePushLocalState) { state = value; saved.append(value) }
    func begin(_ token: String) throws -> Task<Bool, Never> {
        let intent = try PhonePushRegistrationIntent.begin(state: state, fingerprint: "fixture-pairing",
            revision: revision, persist: persist)
        // Actual helper persisted the new intent before any async boundary is entered.
        precondition(state?.enrollmentID == nil && saved.last?.enrollmentID == nil)
        return Task {
            do {
                try await intent.finish(state: { self.state }, revision: { self.revision }, authorization: {
                    try await withCheckedThrowingContinuation { self.authorization[token] = $0 }
                }, enroll: { local, _ in
                    self.sent.append((token, local.generation))
                    return try await withCheckedThrowingContinuation { self.replies[token] = $0 }
                }, persist: self.persist)
                return true
            } catch { return false }
        }
    }
    func waitFor(_ ready: () -> Bool) async {
        for _ in 0..<10_000 { if ready() { return }; await Task.yield() }
        preconditionFailure("fixture continuation was not reached")
    }
    func receipt(_ generation: Int64) -> PhonePushEnrollmentReceipt {
        PhonePushEnrollmentReceipt(version: 1, state: "enrolled", installationID: state!.installationID,
            enrollmentID: newID, generation: generation)
    }
    func rejectsOldTap() {
        let old = PhonePushEnvelope(["career": ["version": 1, "route": "questions", "enrollment_id": oldID]])!
        precondition(state?.accepts(old, fingerprint: "fixture-pairing") == false)
    }
}

@main struct RegistrationRunner {
    @MainActor static func main() async throws {
        let mode = CommandLine.arguments[1]
        let fixture = RegistrationFixture()
        let old = try fixture.begin("old-token")
        await fixture.waitFor { fixture.authorization["old-token"] != nil }
        if mode == "authorization-order" {
            let new = try fixture.begin("new-token")
            await fixture.waitFor { fixture.authorization["new-token"] != nil }
            fixture.authorization.removeValue(forKey: "new-token")!.resume(returning: "authorized")
            await fixture.waitFor { fixture.replies["new-token"] != nil }
            fixture.replies.removeValue(forKey: "new-token")!.resume(returning: fixture.receipt(2))
            let newAccepted = await new.value; precondition(newAccepted)
            fixture.authorization.removeValue(forKey: "old-token")!.resume(returning: "authorized")
            let oldAccepted = await old.value; precondition(!oldAccepted)
            precondition(fixture.sent.count == 1 && fixture.sent[0].0 == "new-token" && fixture.sent[0].1 == 2)
            precondition(fixture.saved.map(\.generation) == [1, 2, 2])
            precondition(fixture.state?.enrollmentID == fixture.newID)
        } else {
            fixture.authorization.removeValue(forKey: "old-token")!.resume(returning: "authorized")
            await fixture.waitFor { fixture.replies["old-token"] != nil }
            if mode == "reply-order" {
                let new = try fixture.begin("new-token")
                await fixture.waitFor { fixture.authorization["new-token"] != nil }
                fixture.authorization.removeValue(forKey: "new-token")!.resume(returning: "authorized")
                await fixture.waitFor { fixture.replies["new-token"] != nil }
                fixture.replies.removeValue(forKey: "new-token")!.resume(returning: fixture.receipt(2))
                let newAccepted = await new.value; precondition(newAccepted)
                fixture.replies.removeValue(forKey: "old-token")!.resume(returning: fixture.receipt(1))
                let oldAccepted = await old.value; precondition(!oldAccepted)
                precondition(fixture.state?.generation == 2 && fixture.state?.enrollmentID == fixture.newID)
            } else {
                fixture.rejectsOldTap()
                if mode == "lost-reply" {
                    fixture.replies.removeValue(forKey: "old-token")!.resume(throwing: URLError(.networkConnectionLost))
                } else if mode == "malformed-reply" {
                    do {
                        _ = try JSONDecoder().decode(PhonePushEnrollmentReceipt.self, from: Data("{}".utf8))
                        preconditionFailure("bad response decoded")
                    } catch { fixture.replies.removeValue(forKey: "old-token")!.resume(throwing: error) }
                } else if mode == "wrong-generation" {
                    fixture.replies.removeValue(forKey: "old-token")!.resume(returning: fixture.receipt(2))
                } else { preconditionFailure("unknown mode") }
                let oldAccepted = await old.value; precondition(!oldAccepted)
                fixture.rejectsOldTap()
                precondition(fixture.state?.enrollmentID == nil && fixture.saved.count == 1)
                let durable = try JSONDecoder().decode(PhonePushLocalState.self, from: JSONEncoder().encode(fixture.saved[0]))
                precondition(durable.enrollmentID == nil && durable.generation == 1)
                precondition(fixture.sent.count == 1)
            }
        }
        let encoded = String(decoding: try JSONEncoder().encode(fixture.saved), as: UTF8.self)
        precondition(!encoded.contains("old-token") && !encoded.contains("new-token"))
        print("actual registration helper passed: " + mode)
    }
}
