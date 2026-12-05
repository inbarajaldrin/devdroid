import Foundation

/// Contains no device token. Begin synchronously in APNs callback order, before scheduling async work.
struct PhonePushRegistrationIntent: Sendable {
    private let local: PhonePushLocalState
    private let revision: Int

    @MainActor
    static func begin(state: PhonePushLocalState?, fingerprint: String, revision: Int,
                      persist: (PhonePushLocalState) throws -> Void) throws -> Self {
        guard var local = state, local.optedIn, local.pairingFingerprint == fingerprint else {
            throw PhonePushError.stale
        }
        try local.advance()
        local.enrollmentID = nil
        try persist(local)
        return Self(local: local, revision: revision)
    }

    @MainActor
    func isCurrent(state: PhonePushLocalState?, revision: Int) -> Bool {
        self.revision == revision && state == local
    }

    @MainActor
    func finish(state: () -> PhonePushLocalState?, revision: () -> Int,
                authorization: () async throws -> String,
                enroll: (PhonePushLocalState, String) async throws -> PhonePushEnrollmentReceipt,
                persist: (PhonePushLocalState) throws -> Void) async throws {
        guard isCurrent(state: state(), revision: revision()) else { throw PhonePushError.stale }
        let authorization = try await authorization()
        guard isCurrent(state: state(), revision: revision()) else { throw PhonePushError.stale }
        guard ["authorized", "provisional"].contains(authorization) else { throw PhonePushError.permission }
        let receipt = try await enroll(local, authorization)
        guard isCurrent(state: state(), revision: revision()) else { throw PhonePushError.stale }
        guard receipt.version == 1, receipt.state == "enrolled", receipt.installationID == local.installationID,
              receipt.generation == local.generation,
              receipt.enrollmentID.range(of: "^[a-f0-9]{48}$", options: .regularExpression) != nil else {
            throw PhonePushError.enrollment
        }
        var confirmed = local
        confirmed.enrollmentID = receipt.enrollmentID
        try persist(confirmed)
    }
}
