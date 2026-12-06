import Foundation

/// Paired credentials are never redirected, cached, or stored in a shared container.
final class PairedRedirectDelegate: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

enum IncomingLinkHTTP {
    static func session() -> URLSession {
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = 15
        config.httpShouldSetCookies = false
        return URLSession(configuration: config, delegate: PairedRedirectDelegate(), delegateQueue: nil)
    }

    static func post(_ url: String, request original: URLRequest) async throws -> Data {
        var request = original
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONSerialization.data(withJSONObject: ["url": url, "channel": "forwarded"])
        let session = session()
        defer { session.invalidateAndCancel() }
        let (data, response) = try await session.data(for: request)
        guard let response = response as? HTTPURLResponse, (200..<300).contains(response.statusCode) else {
            let value = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
            throw ShareError.server((value?["code"] as? String ?? value?["error"] as? String)
                                    ?? "Could not import the shared link. It remains saved for retry.")
        }
        return data
    }
}
