import Foundation
import Combine
import CryptoKit

@MainActor final class IncomingLinks: ObservableObject {
    @Published var notice = ""
    @Published var showNotice = false
    @Published private(set) var imported = 0
    private let delivery = IncomingLinkDelivery()

    private static func identity(_ pairing: Pairing?) -> String? {
        pairing.map { value in SHA256.hash(data: Data((value.host + "\n" + value.token).utf8))
            .map { String(format: "%02x", $0) }.joined() }
    }

    func receive(pairing: Pairing?, send: (String) async throws -> Data) async {
        guard let group = Bundle.main.object(forInfoDictionaryKey: "CareerShareAppGroup") as? String,
              !group.isEmpty else { return } // A host-only build has no group selection.
        do {
            guard let container = FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: group) else {
                throw ShareError.unavailable
            }
            let directory = try FileManager.default.url(for: .applicationSupportDirectory, in: .userDomainMask,
                                                        appropriateFor: nil, create: true)
                .appendingPathComponent("IncomingLinks")
            let count = try await delivery.drain(inbox: ShareInbox(directory: container.appendingPathComponent("IncomingLinks")),
                privateDirectory: directory, pairing: Self.identity(pairing), revision: PairingStore.revision,
                current: { (Self.identity(PairingStore.load()), PairingStore.revision) }, send: send)
            if count > 0 {
                imported += count
                notice = "Imported \(count) shared link\(count == 1 ? "" : "s") into Listings."
                showNotice = true
            }
        } catch { notice = error.localizedDescription; showNotice = true }
    }
}
