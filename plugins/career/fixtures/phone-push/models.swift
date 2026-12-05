import Foundation

@main struct ModelFixture {
    static func main() throws {
        let enrollment = String(repeating: "a", count: 48)
        func envelope(_ changes: [String: Any] = [:]) -> PhonePushEnvelope? {
            var value: [String: Any] = ["version": 1, "route": "questions", "enrollment_id": enrollment]
            changes.forEach { value[$0.key] = $0.value }
            return PhonePushEnvelope(["career": value])
        }
        let selected = envelope()!
        precondition(selected.route.fragment == "#/questions")
        for route in ["approve", "submit", "jobs", "https://other.invalid/", "questions/secret"] {
            precondition(envelope(["route": route]) == nil)
        }
        precondition(envelope(["version": true]) == nil)
        precondition(envelope(["version": "1"]) == nil)
        precondition(envelope(["action": "approve"]) == nil)
        precondition(envelope(["enrollment_id": "wrong"]) == nil)
        var local = PhonePushLocalState.fresh()
        precondition(!local.accepts(selected, fingerprint: "pairing-one"))
        local.optedIn = true; local.pairingFingerprint = "pairing-one"; local.enrollmentID = enrollment
        precondition(local.accepts(selected, fingerprint: "pairing-one"))
        precondition(!local.accepts(selected, fingerprint: "pairing-two"))
        precondition(!local.accepts(envelope(["enrollment_id": String(repeating: "b", count: 48)])!, fingerprint: "pairing-one"))
        try local.advance(); precondition(local.generation == 1)
        local.optedIn = false
        precondition(!local.accepts(selected, fingerprint: "pairing-one"))
        local.generation = 9_007_199_254_740_991
        do { try local.advance(); preconditionFailure("exhausted generation advanced") } catch PhonePushError.state {}
        let body = PhonePushEnrollment(installationID: local.installationID, generation: 3, deviceToken: "ab",
            topic: "org.fixture.careerapp", environment: "development", authorization: "authorized")
        let json = try JSONSerialization.jsonObject(with: JSONEncoder().encode(body)) as! [String: Any]
        precondition(Set(json.keys) == ["version", "installation_id", "generation", "device_token", "topic", "environment", "authorization"])
        let disable = PhonePushDisable(installationID: local.installationID, generation: 4)
        let disabled = try JSONSerialization.jsonObject(with: JSONEncoder().encode(disable)) as! [String: Any]
        precondition(Set(disabled.keys) == ["version", "installation_id", "generation"])
        let config = PhonePushConfiguration(version: 1, enabled: true, state: "ready", topic: "org.fixture.careerapp",
            environment: "development", sound: false, kinds: ["question"], routes: ["today", "questions", "applied"])
        try config.validate(topic: "org.fixture.careerapp", environment: "development")
        for pair in [("foreign.careerapp", "development"), ("org.fixture.careerapp", "production"), ("org.fixture.careerapp", "")] {
            do { try config.validate(topic: pair.0, environment: pair.1); preconditionFailure("identity mismatch accepted") }
            catch PhonePushError.configuration {}
        }
        print("navigation, pairing, preference generations and payload contracts passed")
    }
}
