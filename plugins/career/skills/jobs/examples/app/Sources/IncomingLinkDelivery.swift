import Foundation

/// Host-private delivery journal. A local ID never becomes server request authority.
@MainActor final class IncomingLinkDelivery {
    private struct Receipt: Codable {
        let link: SharedLink
        let pairing: String
        var postingID: String?
    }
    private var draining = false

    func drain(inbox: ShareInbox, privateDirectory: URL, pairing: String?, revision: Int,
               current: () -> (String?, Int), send: (String) async throws -> Data) async throws -> Int {
        guard !draining else { return 0 }
        draining = true
        defer { draining = false }
        let records = try inbox.pending()
        guard !records.isEmpty else { return 0 }
        guard let pairing else { throw ShareError.server("Open Career and pair with your server to import the saved link.") }
        try FileManager.default.createDirectory(at: privateDirectory, withIntermediateDirectories: true,
                                               attributes: [.posixPermissions: 0o700])
        var count = 0
        for record in records {
            guard current().0 == pairing, current().1 == revision else { throw ShareError.changedPairing }
            let path = privateDirectory.appendingPathComponent(record.id.uuidString + ".json")
            var receipt: Receipt
            if FileManager.default.fileExists(atPath: path.path) {
                guard try path.resourceValues(forKeys: [.isSymbolicLinkKey]).isSymbolicLink != true,
                      let saved = try? JSONDecoder().decode(Receipt.self, from: Data(contentsOf: path)),
                      saved.link == record else { throw ShareError.invalidRecord }
                receipt = saved
                guard receipt.pairing == pairing else { throw ShareError.changedPairing }
            } else {
                receipt = Receipt(link: record, pairing: pairing)
                try ShareInbox.write(receipt, to: path)
            }
            if receipt.postingID == nil {
                let data = try await send(record.url)
                guard current().0 == pairing, current().1 == revision else { throw ShareError.changedPairing }
                guard let value = try JSONSerialization.jsonObject(with: data) as? [String: Any],
                      let state = value["state"] as? String, ["accepted", "duplicate"].contains(state),
                      let pid = value["posting_id"] as? String, !pid.isEmpty else { throw ShareError.invalidReply }
                receipt.postingID = pid
                try ShareInbox.write(receipt, to: path)
            }
            try inbox.acknowledge(record)
            count += 1
        }
        return count
    }
}
