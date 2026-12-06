import Foundation
import Darwin

enum ShareError: LocalizedError {
    case invalidURL, invalidRecord, unavailable, changedPairing, invalidReply, server(String)
    var errorDescription: String? {
        switch self {
        case .invalidURL: "Share one public HTTPS job link without credentials."
        case .invalidRecord: "The saved shared link could not be read safely."
        case .unavailable: "Shared link storage is unavailable."
        case .changedPairing: "This link is waiting for its original server pairing."
        case .invalidReply: "The server did not acknowledge the shared link. It remains saved."
        case .server(let message): message
        }
    }
}

struct SharedLink: Codable, Equatable, Sendable {
    let version: Int
    let id: UUID
    let url: String
    let createdAt: Date
}

/// Shared storage contains URL data only. Pairing and delivery receipts belong to the host.
struct ShareInbox: Sendable {
    let directory: URL

    static func validate(_ value: String) throws {
        guard value.utf8.count <= 16384, !value.contains("\\"),
              !value.unicodeScalars.contains(where: { CharacterSet.whitespacesAndNewlines.contains($0) }),
              let parts = URLComponents(string: value), parts.scheme?.lowercased() == "https",
              let host = parts.host?.lowercased(), !host.isEmpty, host != "localhost", !host.hasSuffix(".localhost"),
              parts.user == nil, parts.password == nil, parts.port == nil || parts.port == 443,
              !(parts.queryItems ?? []).contains(where: {
                  $0.name.range(of: "(?i)password|secret|token|credential|authorization|api[_-]?key",
                                options: .regularExpression) != nil
              }) else { throw ShareError.invalidURL }
    }

    private func coordinated<T>(_ operation: () throws -> T) throws -> T {
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        guard try directory.resourceValues(forKeys: [.isSymbolicLinkKey]).isSymbolicLink != true else {
            throw ShareError.invalidRecord
        }
        var coordinationError: NSError?
        var result: Result<T, Error>?
        NSFileCoordinator().coordinate(writingItemAt: directory, options: [], error: &coordinationError) { _ in
            result = Result { try operation() }
        }
        if let coordinationError { throw coordinationError }
        guard let result else { throw ShareError.unavailable }
        return try result.get()
    }

    static func write<T: Encodable>(_ value: T, to path: URL) throws {
        let bytes = try JSONEncoder().encode(value)
        try bytes.write(to: path, options: .atomic)
        let handle = try FileHandle(forWritingTo: path)
        defer { try? handle.close() }
        try handle.synchronize()
        try synchronizeDirectory(path.deletingLastPathComponent())
        try synchronizeDirectory(path.deletingLastPathComponent().deletingLastPathComponent())
    }

    private static func synchronizeDirectory(_ directory: URL) throws {
        let fd = Darwin.open(directory.path, O_RDONLY)
        guard fd >= 0 else { throw ShareError.unavailable }
        defer { Darwin.close(fd) }
        guard Darwin.fsync(fd) == 0 else { throw ShareError.unavailable }
    }

    private func records() throws -> [SharedLink] {
        try FileManager.default.contentsOfDirectory(at: directory, includingPropertiesForKeys: [.isSymbolicLinkKey])
            .filter { $0.pathExtension == "json" }.map { path in
                guard try path.resourceValues(forKeys: [.isSymbolicLinkKey]).isSymbolicLink != true,
                      let id = UUID(uuidString: path.deletingPathExtension().lastPathComponent),
                      let record = try? JSONDecoder().decode(SharedLink.self, from: Data(contentsOf: path)),
                      record.version == 1, record.id == id else { throw ShareError.invalidRecord }
                try Self.validate(record.url)
                return record
            }.sorted { $0.createdAt < $1.createdAt }
    }

    func pending() throws -> [SharedLink] { try coordinated { try records() } }

    func enqueue(_ url: String) throws -> SharedLink {
        try Self.validate(url)
        return try coordinated {
            if let existing = try records().first(where: { $0.url == url }) {
                try Self.write(existing, to: directory.appendingPathComponent(existing.id.uuidString + ".json"))
                return existing
            }
            let record = SharedLink(version: 1, id: UUID(), url: url, createdAt: .now)
            try Self.write(record, to: directory.appendingPathComponent(record.id.uuidString + ".json"))
            return record
        }
    }

    func acknowledge(_ record: SharedLink) throws {
        try coordinated {
            let path = directory.appendingPathComponent(record.id.uuidString + ".json")
            guard try !FileManager.default.fileExists(atPath: path.path) || records().contains(record) else {
                throw ShareError.invalidRecord
            }
            if FileManager.default.fileExists(atPath: path.path) { try FileManager.default.removeItem(at: path) }
        }
    }
}
