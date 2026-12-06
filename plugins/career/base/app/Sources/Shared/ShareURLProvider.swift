import Foundation

enum ShareURLProvider {
    static func load(_ providers: [NSItemProvider]) async throws -> String {
        let candidates = providers.filter { $0.canLoadObject(ofClass: URL.self) }
        guard candidates.count == 1 else { throw ShareError.invalidURL }
        let value: URL = try await withCheckedThrowingContinuation { continuation in
            _ = candidates[0].loadObject(ofClass: URL.self) { url, error in
                if let error { continuation.resume(throwing: error) }
                else if let url { continuation.resume(returning: url) }
                else { continuation.resume(throwing: ShareError.invalidURL) }
            }
        }
        try ShareInbox.validate(value.absoluteString)
        return value.absoluteString
    }
}
