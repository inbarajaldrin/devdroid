import Foundation
import CoreFoundation

/// Version-one navigation only. Notification content never carries an approval or action URL.
enum PhoneRoute: String, Codable, Sendable {
    case today, questions, applied
    var fragment: String { "#/" + rawValue }
}

struct PhonePushEnvelope: Equatable, Sendable {
    let route: PhoneRoute
    let enrollmentID: String

    init?(_ userInfo: [AnyHashable: Any]) {
        guard let value = userInfo["career"] as? [String: Any],
              Set(value.keys) == ["version", "route", "enrollment_id"],
              let version = value["version"] as? NSNumber,
              CFGetTypeID(version) != CFBooleanGetTypeID(), version == 1,
              let raw = value["route"] as? String, let route = PhoneRoute(rawValue: raw),
              let enrollment = value["enrollment_id"] as? String,
              enrollment.range(of: "^[a-f0-9]{48}$", options: .regularExpression) != nil else { return nil }
        self.route = route; enrollmentID = enrollment
    }
}

struct PhonePushConfiguration: Decodable, Sendable {
    let version: Int
    let enabled: Bool
    let state: String
    let topic: String?
    let environment: String?
    let sound: Bool?
    let kinds: [String]?
    let routes: [String]

    func validate(topic expectedTopic: String, environment expectedEnvironment: String) throws {
        guard version == 1, enabled, state == "ready", topic == expectedTopic,
              environment == expectedEnvironment, ["development", "production"].contains(expectedEnvironment),
              sound != nil, let kinds, !kinds.isEmpty, Set(routes) == Set(["today", "questions", "applied"]) else {
            throw PhonePushError.configuration
        }
    }
}

struct PhonePushEnrollment: Encodable, Sendable {
    let version = 1
    let installationID: String
    let generation: Int64
    let deviceToken: String
    let topic: String
    let environment: String
    let authorization: String
    enum CodingKeys: String, CodingKey {
        case version, generation, topic, environment, authorization
        case installationID = "installation_id", deviceToken = "device_token"
    }
}

struct PhonePushDisable: Encodable, Sendable {
    let version = 1
    let installationID: String
    let generation: Int64
    enum CodingKeys: String, CodingKey { case version, generation; case installationID = "installation_id" }
}

struct PhonePushEnrollmentReceipt: Decodable, Sendable {
    let version: Int
    let state: String
    let installationID: String
    let enrollmentID: String
    let generation: Int64
    enum CodingKeys: String, CodingKey {
        case version, state, generation
        case installationID = "installation_id", enrollmentID = "enrollment_id"
    }
}

struct PhonePushLocalState: Codable, Equatable, Sendable {
    var installationID: String
    var generation: Int64
    var pairingFingerprint: String?
    var optedIn: Bool
    var enrollmentID: String?

    static func fresh() -> Self {
        Self(installationID: UUID().uuidString.lowercased(), generation: 0,
             pairingFingerprint: nil, optedIn: false, enrollmentID: nil)
    }
    mutating func advance() throws {
        guard generation >= 0, generation < 9_007_199_254_740_991 else { throw PhonePushError.state }
        generation += 1
    }
    func accepts(_ envelope: PhonePushEnvelope, fingerprint: String) -> Bool {
        optedIn && pairingFingerprint == fingerprint && enrollmentID == envelope.enrollmentID
    }
}

enum PhonePushError: LocalizedError {
    case configuration, secureServer, permission, enrollment, state, identity, stale
    var errorDescription: String? {
        switch self {
        case .configuration: "Phone push needs an explicit server preference and matching APNs signing configuration. Ask your agent to check it."
        case .secureServer: "Phone push enrollment requires an HTTPS pairing address. Pair with your server's HTTPS address first."
        case .permission: "Notifications are off for Job Search. You can change that in iPhone Settings."
        case .enrollment: "Device registration is unconfirmed. Open Job Search later to retry registration; notification delivery is not yet confirmed."
        case .state: "Job Search could not retain its notification preference securely."
        case .identity: "This shell has no configured APNs environment or app identity. A reviewed shell update is required."
        case .stale: "Pairing or notification preference changed while registration was in progress."
        }
    }
}
