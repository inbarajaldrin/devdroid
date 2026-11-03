import SwiftUI

struct ChatMessage: Decodable, Identifiable {
    var n: Int
    var text: String
    var from: String
    var postingId: String?
    var deliveryError: DeliveryError?
    var id: Int { n }
    struct DeliveryError: Decodable { var code: String; var error: String }
}

struct ChatView: View {
    @Environment(AppStore.self) private var store
    var postingID: String? = nil
    @State private var messages: [ChatMessage] = []
    @State private var text = ""
    @State private var error: String?
    @State private var busy = false

    var body: some View {
        List {
            ForEach(messages.filter { postingID == nil || $0.postingId == postingID }) { message in
                VStack(alignment: .leading, spacing: 5) {
                    Text(message.from == "user" ? "You" : "Your agent").font(.caption).foregroundStyle(.secondary)
                    Text(message.text).textSelection(.enabled)
                    if let failure = message.deliveryError {
                        Text("Saved; delivery failed: \(failure.error)").font(.caption).foregroundStyle(.orange)
                    }
                }
            }
            if let error { Text(error).foregroundStyle(.red) }
        }
        .navigationTitle("Chat")
        .safeAreaInset(edge: .bottom) {
            HStack {
                TextField("Message your agent", text: $text, axis: .vertical).textFieldStyle(.roundedBorder)
                    .returnSends { Task { await send() } }
                Button("Send") { Task { await send() } }.disabled(text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || busy)
            }.padding().background(.bar)
        }
        .task(id:store.dataGeneration) { await load() }
        .refreshable { await load() }
        .toolbar { Button("Refresh", systemImage: "arrow.clockwise") { Task { await load() } } }
    }

    private func load() async {
        do { messages = try await store.chatMessages(); error = nil }
        catch { self.error = error.localizedDescription }
    }

    private func send() async {
        guard !busy, !text.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty else { return }
        busy = true
        defer { busy = false }
        do { try await store.sendChat(text, postingID: postingID); text = ""; await load() }
        catch { self.error = error.localizedDescription }
    }
}
