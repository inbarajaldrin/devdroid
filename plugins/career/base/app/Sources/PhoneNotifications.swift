import Foundation
import SwiftUI
import UIKit
@preconcurrency import UserNotifications
import CryptoKit

@MainActor
final class PhoneNotifications: ObservableObject {
    static let shared = PhoneNotifications()
    @Published var notice = ""
    @Published var pendingRoute: PhoneRoute?
    private var pairing: Pairing?
    private var state: PhonePushLocalState?
    private var configuration: PhonePushConfiguration?
    private var revision = 0
    private var reportRegistration = false
    private let session = URLSession(configuration: .ephemeral, delegate: PhonePushRedirectDelegate(), delegateQueue: nil)

    private var service: String? { Bundle.main.bundleIdentifier.map { $0 + ".push" } }
    private func fingerprint(_ pairing: Pairing) -> String {
        SHA256.hash(data: Data((pairing.host + "\n" + pairing.token).utf8)).map { String(format: "%02x", $0) }.joined()
    }
    private func load() throws -> PhonePushLocalState {
        guard let service else { throw PhonePushError.identity }
        guard let raw = Keychain.read(service: service, account: "state") else { return .fresh() }
        guard let data = raw.data(using: .utf8), let value = try? JSONDecoder().decode(PhonePushLocalState.self, from: data),
              UUID(uuidString: value.installationID) != nil, value.generation >= 0,
              value.generation <= 9_007_199_254_740_991 else { throw PhonePushError.state }
        return value
    }
    private func save(_ value: PhonePushLocalState) throws {
        guard let service, let raw = String(data: try JSONEncoder().encode(value), encoding: .utf8),
              Keychain.write(service: service, account: "state", value: raw) == errSecSuccess else { throw PhonePushError.state }
        state = value
    }
    func attach(_ value: Pairing?) {
        guard pairing != value else { return }
        revision += 1; pairing = value; configuration = nil; pendingRoute = nil
        state = try? load()
    }
    private func request(_ path: String, pairing: Pairing) throws -> URLRequest {
        guard pairing.serverURL?.scheme == "https" else { throw PhonePushError.secureServer }
        var value = try pairing.request("phone/push/" + path)
        value.cachePolicy = .reloadIgnoringLocalCacheData
        return value
    }
    private func config(_ pairing: Pairing) async throws -> PhonePushConfiguration {
        let (data, response) = try await session.data(for: request("config", pairing: pairing))
        guard (response as? HTTPURLResponse)?.statusCode == 200 else { throw PhonePushError.configuration }
        let value = try JSONDecoder().decode(PhonePushConfiguration.self, from: data)
        guard let topic = Bundle.main.bundleIdentifier,
              let environment = Bundle.main.object(forInfoDictionaryKey: "CareerAPNSEnvironment") as? String else { throw PhonePushError.identity }
        try value.validate(topic: topic, environment: environment)
        return value
    }
    private func eligible(_ status: UNAuthorizationStatus) -> Bool { status == .authorized || status == .provisional }

    /// Only this explicit menu action may prompt for OS permission or create an opt-in.
    func enable() async {
        guard let pairing else { notice = ShellError.rejected.localizedDescription; return }
        let current = revision
        do {
            let policy = try await config(pairing)
            guard current == revision else { throw PhonePushError.stale }
            let options: UNAuthorizationOptions = policy.sound == true ? [.alert, .sound] : [.alert]
            guard try await UNUserNotificationCenter.current().requestAuthorization(options: options) else { throw PhonePushError.permission }
            guard current == revision else { throw PhonePushError.stale }
            var local = try load(); try local.advance()
            local.optedIn = true; local.pairingFingerprint = fingerprint(pairing)
            try save(local); configuration = policy; reportRegistration = true
            notice = "Waiting for Apple device registration."
            UIApplication.shared.registerForRemoteNotifications()
        } catch { notice = error.localizedDescription }
    }

    /// Renew current tokens after launch; an earlier local-only permission is not a push opt-in.
    func refresh() async {
        guard let pairing, let local = state, local.optedIn, local.pairingFingerprint == fingerprint(pairing) else { return }
        let current = revision
        let settings = await UNUserNotificationCenter.current().notificationSettings()
        guard current == revision else { return }
        if !eligible(settings.authorizationStatus) { await disable(); return }
        do {
            let policy = try await config(pairing)
            guard current == revision else { return }
            configuration = policy
            UIApplication.shared.registerForRemoteNotifications()
        } catch { /* Opening the paired server remains possible while registration is unavailable. */ }
    }

    func registered(_ token: Data) async {
        guard !token.isEmpty, token.count <= 512, let pairing, let policy = configuration,
              let initial = state, initial.optedIn, initial.pairingFingerprint == fingerprint(pairing) else { return }
        let current = revision
        var sentGeneration: Int64?
        do {
            let settings = await UNUserNotificationCenter.current().notificationSettings()
            guard current == revision, eligible(settings.authorizationStatus), var local = state,
                  local.optedIn, local.pairingFingerprint == fingerprint(pairing) else { throw PhonePushError.stale }
            try local.advance(); sentGeneration = local.generation; try save(local) // Ordered before this enrollment can reach the server.
            let body = PhonePushEnrollment(installationID: local.installationID, generation: local.generation,
                deviceToken: token.map { String(format: "%02x", $0) }.joined(), topic: policy.topic!, environment: policy.environment!,
                authorization: settings.authorizationStatus == .provisional ? "provisional" : "authorized")
            var call = try request("enroll", pairing: pairing); call.httpMethod = "POST"
            call.setValue("application/json", forHTTPHeaderField: "Content-Type"); call.httpBody = try JSONEncoder().encode(body)
            let (data, response) = try await session.data(for: call)
            guard current == revision, state?.generation == local.generation else { throw PhonePushError.stale }
            guard (response as? HTTPURLResponse)?.statusCode == 200 else { throw PhonePushError.enrollment }
            let receipt = try JSONDecoder().decode(PhonePushEnrollmentReceipt.self, from: data)
            guard receipt.version == 1, receipt.state == "enrolled", receipt.installationID == local.installationID,
                  receipt.generation == local.generation,
                  receipt.enrollmentID.range(of: "^[a-f0-9]{48}$", options: .regularExpression) != nil else { throw PhonePushError.enrollment }
            local.enrollmentID = receipt.enrollmentID; try save(local)
            if reportRegistration { notice = "Phone notifications are registered. Delivery depends on Apple and your notification settings." }
        } catch {
            guard current == revision, sentGeneration == nil || state?.generation == sentGeneration else { return }
            if reportRegistration { notice = error.localizedDescription }
        }
        if current == revision, sentGeneration == nil || state?.generation == sentGeneration { reportRegistration = false }
    }

    func registrationFailed() {
        if reportRegistration { notice = PhonePushError.enrollment.localizedDescription }
        reportRegistration = false
    }

    /// Local disable is retained even if the old server cannot acknowledge revocation.
    func disable() async {
        revision += 1; configuration = nil; reportRegistration = false; pendingRoute = nil
        let current = revision
        state = nil // Suppress renewal in this session even if secure preference storage fails.
        UIApplication.shared.unregisterForRemoteNotifications()
        UNUserNotificationCenter.current().removeAllDeliveredNotifications()
        UNUserNotificationCenter.current().removeAllPendingNotificationRequests()
        guard let pairing else { return }
        do {
            var local = try load(); try local.advance()
            local.optedIn = false; local.enrollmentID = nil; try save(local)
            var call = try request("disable", pairing: pairing); call.httpMethod = "POST"
            call.setValue("application/json", forHTTPHeaderField: "Content-Type")
            call.httpBody = try JSONEncoder().encode(PhonePushDisable(installationID: local.installationID, generation: local.generation))
            let (_, response) = try await session.data(for: call)
            guard (response as? HTTPURLResponse)?.statusCode == 200 else { throw PhonePushError.enrollment }
        } catch PhonePushError.state {
            if current == revision { notice = "Notifications are stopped for this session, but the phone could not retain that preference securely. Turn them off in iPhone Settings before reopening Career." }
        } catch {
            if current == revision { notice = "Notifications are off on this phone; revocation on the old server is unconfirmed." }
        }
    }

    func accepts(_ envelope: PhonePushEnvelope) -> Bool {
        guard let pairing, let local = state else { return false }
        return local.accepts(envelope, fingerprint: fingerprint(pairing))
    }
    func consumeRoute() { pendingRoute = nil }
    func receiveTap(_ envelope: PhonePushEnvelope) {
        if accepts(envelope) { pendingRoute = envelope.route }
    }
}

final class PhoneNotificationDelegate: NSObject, UNUserNotificationCenterDelegate {
    func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse) async {
        guard response.actionIdentifier == UNNotificationDefaultActionIdentifier,
              let value = PhonePushEnvelope(response.notification.request.content.userInfo) else { return }
        await PhoneNotifications.shared.receiveTap(value)
    }
    func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification) async -> UNNotificationPresentationOptions {
        guard let value = PhonePushEnvelope(notification.request.content.userInfo),
              await PhoneNotifications.shared.accepts(value) else { return [] }
        return notification.request.content.sound == nil ? [.banner, .list] : [.banner, .list, .sound]
    }
}

@MainActor
final class PhoneApplicationDelegate: NSObject, UIApplicationDelegate {
    private let notifications = PhoneNotificationDelegate()
    func application(_ application: UIApplication, didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]? = nil) -> Bool {
        UNUserNotificationCenter.current().delegate = notifications
        PhoneNotifications.shared.attach(PairingStore.load())
        return true
    }
    func application(_ application: UIApplication, didRegisterForRemoteNotificationsWithDeviceToken deviceToken: Data) {
        Task { await PhoneNotifications.shared.registered(deviceToken) }
    }
    func application(_ application: UIApplication, didFailToRegisterForRemoteNotificationsWithError error: Error) {
        PhoneNotifications.shared.registrationFailed()
    }
}


final class PhonePushRedirectDelegate: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil) // A paired endpoint cannot forward tokens or bearer headers to another route.
    }
}
