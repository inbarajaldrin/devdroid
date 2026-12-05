import SwiftUI
import WebKit
import UserNotifications

@main
struct CareerApp: App {
    var body: some Scene { WindowGroup { ShellView() } }
}

enum ShellError: LocalizedError {
    case invalidServer, rejected, incompatible, keychain
    var errorDescription: String? {
        switch self {
        case .invalidServer: "Use an HTTP or HTTPS server address with an optional /api prefix."
        case .rejected: "Pairing expired or the server refused the request. Ask for a new pairing link."
        case .incompatible: "The server and phone screen protocol differ. Wait for the joint app update."
        case .keychain: "The phone could not save its pairing in the Keychain."
        }
    }
}

extension Pairing {
    var serverURL: URL? {
        guard let url = baseURL, ["https", "http"].contains(url.scheme), url.host != nil,
              url.user == nil, url.password == nil, url.query == nil, url.fragment == nil,
              ["", "/", "/api", "/web/api"].contains(url.path) else { return nil }
        return url
    }
    var webURL: URL? {
        guard let url = serverURL, var parts = URLComponents(url: url, resolvingAgainstBaseURL: false) else { return nil }
        parts.path = "/web/"; parts.query = nil; parts.fragment = nil
        return parts.url
    }
    func request(_ path: String) throws -> URLRequest {
        guard let base = serverURL else { throw ShellError.invalidServer }
        var request = URLRequest(url: base.appendingPathComponent(path))
        request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        request.timeoutInterval = 15
        return request
    }
    func checkProtocol() async throws {
        let (data, response) = try await URLSession.shared.data(for: request("screens"))
        guard (response as? HTTPURLResponse)?.statusCode == 200 else { throw ShellError.rejected }
        let doc = try JSONSerialization.jsonObject(with: data) as? [String: Any]
        guard doc?["protocol"] as? Int == 1 else { throw ShellError.incompatible }
    }
}

struct ShellView: View {
    @State private var pairing = PairingStore.load()
    @State private var link = ""
    @State private var error = ""
    @State private var ready = false
    @State private var busy = false
    @State private var fragment = "#/today"
    @State private var sharing = false
    @Environment(\.scenePhase) private var phase

    var body: some View {
        NavigationStack {
            Group {
                if let pairing, ready, let url = pairing.webURL {
                    ServerWebView(pairing: pairing, url: url, fragment: fragment) { message in error = message; ready = false }
                } else {
                    Form {
                        Section("Pair with your server") {
                            TextField("careerapp://pair?host=…&code=…", text: $link)
                                .textInputAutocapitalization(.never).autocorrectionDisabled()
                            Button("Use pairing link") { Task { await pair(link) } }.disabled(busy)
                            if pairing != nil { Button("Retry connection") { Task { await connect() } }.disabled(busy) }
                            if !error.isEmpty { Text(error).foregroundStyle(.red) }
                            Text("Ask your agent for a one-time link. The token stays in the Keychain.")
                        }
                    }
                }
            }
            .navigationTitle("Career").navigationBarTitleDisplayMode(.inline)
            .toolbar {
                if ready {
                    ToolbarItemGroup(placement: .topBarTrailing) {
                        Button { sharing = true } label: { Image(systemName: "square.and.arrow.up") }
                            .accessibilityLabel("Share app link")
                        Menu {
                            Button("Enable notifications") {
                                Task {
                                    do { _ = try await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound, .badge]) }
                                    catch { self.error = error.localizedDescription }
                                }
                            }
                            Button("Pair another server") { ready = false }
                            Button("Forget pairing", role: .destructive) { PairingStore.clear(); pairing = nil; ready = false }
                        } label: { Image(systemName: "gearshape") }
                    }
                }
            }
            .sheet(isPresented: $sharing) {
                if let url = pairing?.webURL { ShareSheet(url: url) }
            }
        }
        .task { await connect() }
        .task(id: phase) {
            // Native local reminders while active; scheduled reminders use the server's configured channels.
            guard phase == .active else { return }
            while !Task.isCancelled {
                await notifyQuestions()
                do { try await Task.sleep(for: .seconds(60)) } catch { return }
            }
        }
        .onOpenURL { url in
            if url.host == "pair" { link = url.absoluteString; Task { await pair(link) } }
            else if ["questions", "today", "applied"].contains(url.host ?? "") {
                fragment = "#/" + (url.host ?? "today")
                if let id = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems?.first(where: { $0.name == "id" })?.value {
                    fragment += "/" + id.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed)!
                }
            }
        }
    }

    @MainActor private func connect() async {
        guard let pairing else { return }
        busy = true; defer { busy = false }
        do { try await pairing.checkProtocol(); ready = true; error = "" }
        catch { ready = false; self.error = error.localizedDescription }
    }

    @MainActor private func pair(_ value: String) async {
        guard let parts = URLComponents(string: value), parts.scheme == "careerapp", parts.host == "pair",
              let host = parts.queryItems?.first(where: { $0.name == "host" })?.value,
              let code = parts.queryItems?.first(where: { $0.name == "code" })?.value,
              let base = Pairing(host: host, token: "").serverURL, !code.isEmpty else {
            error = "Use the complete one-time pairing link."; return
        }
        busy = true; defer { busy = false }
        do {
            var request = URLRequest(url: base.appendingPathComponent("pair"))
            request.httpMethod = "POST"; request.timeoutInterval = 15
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try JSONSerialization.data(withJSONObject: ["code": code])
            let (data, response) = try await URLSession.shared.data(for: request)
            guard (response as? HTTPURLResponse)?.statusCode == 200,
                  let doc = try JSONSerialization.jsonObject(with: data) as? [String: Any],
                  let token = doc["token"] as? String, !token.isEmpty else { throw ShellError.rejected }
            let saved = Pairing(host: host, token: token)
            try await saved.checkProtocol()
            guard PairingStore.save(saved) else { throw ShellError.keychain }
            pairing = saved; ready = true; link = ""; error = ""
        } catch { self.error = error.localizedDescription }
    }

    @MainActor private func notifyQuestions() async {
        guard ready, let pairing else { return }
        let center = UNUserNotificationCenter.current()
        guard await center.notificationSettings().authorizationStatus == .authorized else { return }
        do {
            let (data, response) = try await URLSession.shared.data(for: pairing.request("questions"))
            if [401, 429].contains((response as? HTTPURLResponse)?.statusCode ?? 0) {
                ready = false; error = ShellError.rejected.localizedDescription; return
            }
            guard (response as? HTTPURLResponse)?.statusCode == 200,
                  let rows = try JSONSerialization.jsonObject(with: data) as? [[String: Any]] else { return }
            let ids = rows.filter { $0["status"] as? String == "open" }.compactMap { $0["id"] as? String }
            let key = "questions.notified." + pairing.host
            let seen = Set(UserDefaults.standard.stringArray(forKey: key) ?? [])
            if ids.contains(where: { !seen.contains($0) }) {
                let content = UNMutableNotificationContent()
                content.title = "Career"; content.body = "Your agent has questions for you."; content.sound = .default
                try await center.add(UNNotificationRequest(identifier: "career.questions", content: content, trigger: nil))
            }
            UserDefaults.standard.set(ids, forKey: key)
        } catch { /* A failed reminder does not prevent server-driven screens from loading. */ }
    }
}

struct ServerWebView: UIViewRepresentable {
    let pairing: Pairing
    let url: URL
    let fragment: String
    let onFailure: (String) -> Void
    func makeCoordinator() -> Coordinator { Coordinator(origin: url, onFailure: onFailure) }
    func makeUIView(context: Context) -> WKWebView {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        let values = try! JSONSerialization.data(withJSONObject: [url.absoluteString, pairing.token])
        let script = """
        (() => { const [base, token] = \(String(decoding: values, as: UTF8.self));
          if (location.origin === new URL(base).origin && location.pathname.startsWith('/web/')) {
            localStorage.setItem('careerapp.token', token); window.__careerClient = 'phone';
          }
        })();
        """
        config.userContentController.addUserScript(WKUserScript(source: script, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        let web = WKWebView(frame: .zero, configuration: config)
        web.navigationDelegate = context.coordinator
        var destination = URLComponents(url: url, resolvingAgainstBaseURL: false)!
        destination.fragment = String(fragment.dropFirst())
        web.load(URLRequest(url: destination.url!))
        context.coordinator.fragment = fragment
        return web
    }
    func updateUIView(_ web: WKWebView, context: Context) {
        if context.coordinator.fragment != fragment {
            context.coordinator.fragment = fragment
            let encoded = try! JSONSerialization.data(withJSONObject: [fragment])
            web.evaluateJavaScript("location.hash = \(String(decoding: encoded, as: UTF8.self))[0]")
        }
    }
    @MainActor final class Coordinator: NSObject, WKNavigationDelegate {
        let origin: URL
        let onFailure: (String) -> Void
        var fragment = ""
        init(origin: URL, onFailure: @escaping (String) -> Void) { self.origin = origin; self.onFailure = onFailure }
        func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
            onFailure(error.localizedDescription)
        }
        func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                     decisionHandler: @escaping @MainActor @Sendable (WKNavigationActionPolicy) -> Void) {
            guard let target = action.request.url else { decisionHandler(.cancel); return }
            let sameOrigin = target.scheme == origin.scheme && target.host == origin.host && target.port == origin.port
            if sameOrigin && target.path.hasPrefix("/web/") { decisionHandler(.allow); return }
            if target.scheme == "blob", let embedded = URL(string: String(target.absoluteString.dropFirst(5))),
               embedded.scheme == origin.scheme, embedded.host == origin.host, embedded.port == origin.port {
                decisionHandler(.allow); return
            }
            decisionHandler(.cancel)
            if action.navigationType == .linkActivated, ["https", "http", "mailto", "itms-services"].contains(target.scheme ?? "") {
                UIApplication.shared.open(target)
            }
        }
    }
}

struct ShareSheet: UIViewControllerRepresentable {
    let url: URL
    func makeUIViewController(context: Context) -> UIActivityViewController {
        UIActivityViewController(activityItems: [url], applicationActivities: nil)
    }
    func updateUIViewController(_ controller: UIActivityViewController, context: Context) {}
}
