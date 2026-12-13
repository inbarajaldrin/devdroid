import SwiftUI
import WebKit
import UserNotifications

@main
struct CareerApp: App {
    @UIApplicationDelegateAdaptor(PhoneApplicationDelegate.self) private var applicationDelegate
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
    @State private var fragment = "#/home"
    @State private var navigation = 0
    @State private var sharing = false
    @State private var phoneOptions = false
    @StateObject private var notifications = PhoneNotifications.shared
    @State private var notificationAlert = false
    @StateObject private var incoming = IncomingLinks()
    @Environment(\.scenePhase) private var phase

    var body: some View {
        NavigationStack {
            Group {
                if let pairing, ready, let url = pairing.webURL {
                    ServerWebView(pairing: pairing, url: url, fragment: fragment, navigation: navigation,
                                  onPhoneOptions: { phoneOptions = true }) { message in error = message; ready = false }
                } else {
                    Form {
                        Section {
                            Text("Your search, wherever you are.").font(.title2).fontWeight(.semibold)
                            Text("Pair once to see your jobs, answer questions and review applications.")
                                .foregroundStyle(.secondary)
                        }
                        Section("Connect your iPhone") {
                            TextField("careerapp://pair?host=…&code=…", text: $link)
                                .textInputAutocapitalization(.never).autocorrectionDisabled()
                            Button("Use pairing link") { Task { await pair(link) } }.disabled(busy)
                            if pairing != nil { Button("Retry connection") { Task { await connect() } }.disabled(busy) }
                            if !error.isEmpty { Text(error).foregroundStyle(.red) }
                            Text("Ask your agent for a one-time pairing link. Your connection is saved securely on this phone.")
                        }
                    }
                }
            }
            .navigationTitle(ready ? "" : "Job Search").navigationBarTitleDisplayMode(.large)
            .toolbar(ready ? .hidden : .visible, for: .navigationBar)
            .toolbar {
                if pairing != nil {
                    ToolbarItemGroup(placement: .topBarTrailing) {
                        if ready {
                            Button { sharing = true } label: { Image(systemName: "square.and.arrow.up") }
                                .accessibilityLabel("Share app link")
                        }
                        Menu {
                            Button("Enable notifications") {
                                Task { await notifications.enable() }
                            }
                            Button("Pair another server") { ready = false }
                            Button("Disable notifications") { Task { await notifications.disable() } }
                            Button("Forget pairing", role: .destructive) {
                                Task {
                                    await notifications.disable()
                                    PairingStore.clear(); pairing = nil; ready = false
                                    notifications.attach(nil)
                                }
                            }
                        } label: { Image(systemName: "gearshape") }
                    }
                }
            }
            .sheet(isPresented: $sharing) {
                if let url = pairing?.webURL { ShareSheet(url: url) }
            }
            .sheet(isPresented: $phoneOptions) {
                NavigationStack {
                    Form {
                        Section("Connection") {
                            Text("iPhone connected").foregroundStyle(.green)
                            if let host = pairing?.serverURL?.host { Text(host).foregroundStyle(.secondary) }
                            Button("Share app link") { phoneOptions = false; sharing = true }
                            Button("Pair another server") { phoneOptions = false; ready = false }
                        }
                        Section("Notifications") {
                            Button("Enable notifications") { Task { await notifications.enable() } }
                            Button("Disable notifications") { Task { await notifications.disable() } }
                        }
                        Section {
                            Button("Forget pairing", role: .destructive) {
                                Task {
                                    await notifications.disable()
                                    PairingStore.clear(); pairing = nil; ready = false
                                    notifications.attach(nil); phoneOptions = false
                                }
                            }
                        }
                    }
                    .navigationTitle("Connection").navigationBarTitleDisplayMode(.inline)
                    .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { phoneOptions = false } } }
                }
            }
        }
        .task { await connect() }
        .task(id: phase) {
            if phase == .active { await notifications.refresh(); await importSharedLinks() }
        }
        .alert("Shared links", isPresented: $incoming.showNotice) {
            Button("OK", role: .cancel) {}
        } message: { Text(incoming.notice) }
        .onChange(of: incoming.imported) { _, _ in show("#/jobs") }
        .onChange(of: notifications.notice) { _, message in
            if !message.isEmpty { notificationAlert = true }
        }
        .alert("Notifications", isPresented: $notificationAlert) {
            Button("OK", role: .cancel) {}
        } message: { Text(notifications.notice) }
        .onChange(of: notifications.pendingRoute) { _, route in
            if ready, let route { show(route.fragment); notifications.consumeRoute() }
        }
        .onOpenURL { url in
            if url.host == "pair" { link = url.absoluteString; Task { await pair(link) } }
            else if ["questions", "today", "home", "jobs", "applied", "settings", "you"].contains(url.host ?? "") {
                var value = "#/" + (url.host ?? "today")
                if let id = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems?.first(where: { $0.name == "id" })?.value {
                    value += "/" + id.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed)!
                }
                show(value)
            }
        }
    }

    /// Every request navigates, even to the route shown last: the person may have moved on inside the web view.
    @MainActor private func show(_ value: String) { fragment = value; navigation &+= 1 }

    @MainActor private func importSharedLinks() async {
        await incoming.receive(pairing: pairing) { url in
            guard ready, let pairing else { throw ShareError.server("Connect to your server to import the saved link.") }
            return try await IncomingLinkHTTP.post(url, request: pairing.request("intake"))
        }
    }

    @MainActor private func connect() async {
        notifications.attach(pairing)
        guard let pairing else { await importSharedLinks(); return }
        busy = true; defer { busy = false }
        do {
            try await pairing.checkProtocol()
            guard self.pairing == pairing else { return }
            ready = true; error = ""
            await importSharedLinks()
            if let route = notifications.pendingRoute { show(route.fragment); notifications.consumeRoute() }
        }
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
            if pairing != nil { await notifications.disable() }
            guard PairingStore.save(saved) else { throw ShellError.keychain }
            notifications.attach(saved)
            pairing = saved; ready = true; link = ""; error = ""
            await importSharedLinks()
        } catch { self.error = error.localizedDescription }
    }


}

struct ServerWebView: UIViewRepresentable {
    let pairing: Pairing
    let url: URL
    let fragment: String
    let navigation: Int
    let onPhoneOptions: () -> Void
    let onFailure: (String) -> Void
    func makeCoordinator() -> Coordinator { Coordinator(origin: url, onPhoneOptions: onPhoneOptions, onFailure: onFailure) }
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
        web.uiDelegate = context.coordinator
        var destination = URLComponents(url: url, resolvingAgainstBaseURL: false)!
        destination.fragment = String(fragment.dropFirst())
        web.load(URLRequest(url: destination.url!))
        context.coordinator.fragment = fragment
        context.coordinator.navigation = navigation
        return web
    }
    func updateUIView(_ web: WKWebView, context: Context) {
        if context.coordinator.fragment != fragment || context.coordinator.navigation != navigation {
            context.coordinator.fragment = fragment
            context.coordinator.navigation = navigation
            let encoded = try! JSONSerialization.data(withJSONObject: [fragment])
            web.evaluateJavaScript("location.hash = \(String(decoding: encoded, as: UTF8.self))[0]")
        }
    }
    @MainActor final class Coordinator: NSObject, WKNavigationDelegate, WKUIDelegate {
        let origin: URL
        let onPhoneOptions: () -> Void
        let onFailure: (String) -> Void
        var fragment = ""
        var navigation = 0
        init(origin: URL, onPhoneOptions: @escaping () -> Void, onFailure: @escaping (String) -> Void) {
            self.origin = origin; self.onPhoneOptions = onPhoneOptions; self.onFailure = onFailure
        }
        func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
            onFailure(error.localizedDescription)
        }
        func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                     decisionHandler: @escaping @MainActor @Sendable (WKNavigationActionPolicy) -> Void) {
            guard let target = action.request.url else { decisionHandler(.cancel); return }
            if target.absoluteString == "careerapp://phone-options", action.navigationType == .linkActivated,
               action.sourceFrame.isMainFrame, let source = action.sourceFrame.request.url,
               source.scheme == origin.scheme, source.host == origin.host, source.port == origin.port,
               (source.path == "/web" || source.path.hasPrefix("/web/")) {
                decisionHandler(.cancel); onPhoneOptions(); return
            }
            let sameOrigin = target.scheme == origin.scheme && target.host == origin.host && target.port == origin.port
            if sameOrigin && (target.path == "/web" || target.path.hasPrefix("/web/")) { decisionHandler(.allow); return }
            if target.scheme == "blob", let embedded = URL(string: String(target.absoluteString.dropFirst(5))),
               embedded.scheme == origin.scheme, embedded.host == origin.host, embedded.port == origin.port {
                decisionHandler(.allow); return
            }
            decisionHandler(.cancel)
            // A link off the app opens in the system browser: a tapped link, a target="_blank" link (no target frame), or
            // the page itself moving to another site. A frame inside the page never leaves it.
            let leavesPage = action.navigationType == .linkActivated || action.targetFrame == nil || action.targetFrame?.isMainFrame == true
            if leavesPage, Self.external(target) { UIApplication.shared.open(target) }
        }
        // window.open (the company site on a job row, links opened by script) asks for a new web view: the system
        // browser gets the link instead, and no second web view is made.
        func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration, for action: WKNavigationAction,
                     windowFeatures: WKWindowFeatures) -> WKWebView? {
            if let target = action.request.url, Self.external(target) { UIApplication.shared.open(target) }
            return nil
        }
        static func external(_ url: URL) -> Bool { ["https", "http", "mailto", "itms-services"].contains(url.scheme?.lowercased() ?? "") }
    }
}

struct ShareSheet: UIViewControllerRepresentable {
    let url: URL
    func makeUIViewController(context: Context) -> UIActivityViewController {
        UIActivityViewController(activityItems: [url], applicationActivities: nil)
    }
    func updateUIViewController(_ controller: UIActivityViewController, context: Context) {}
}
