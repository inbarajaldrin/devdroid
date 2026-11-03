import SwiftUI

struct BoxReview: Decodable {
    var boxes: [ReviewBox]
    var fillDigest: String
    var submissionTerms: String?
    var destinations: [ReviewDestination]?
}

struct ReviewDestination: Decodable {
    var url: String
    var heading: String
}

struct ReviewBox: Decodable, Identifiable {
    var name: String
    var label: String
    var value: String
    var state: String
    var needsApply: Bool
    var flags: [ReviewFlag]
    var id: String { name }
    var needsAttention: Bool { state != "approved" || needsApply || !flags.isEmpty }

    enum CodingKeys: String, CodingKey { case name, label, value, state, needsApply, flags }
    init(from decoder: Decoder) throws {
        let values = try decoder.container(keyedBy: CodingKeys.self)
        name = try values.decode(String.self, forKey: .name)
        label = try values.decode(String.self, forKey: .label)
        state = try values.decode(String.self, forKey: .state)
        needsApply = try values.decode(Bool.self, forKey: .needsApply)
        flags = try values.decode([ReviewFlag].self, forKey: .flags)
        if let text = try? values.decode(String.self, forKey: .value) { value = text }
        else if let number = try? values.decode(Double.self, forKey: .value) { value = String(number) }
        else if let boolean = try? values.decode(Bool.self, forKey: .value) { value = boolean ? "Yes" : "No" }
        else { value = "" }
    }
}

struct ReviewFlag: Decodable, Hashable {
    var severity: String
    var text: String
}

struct ReviewBoxesView: View {
    @Environment(AppStore.self) private var store
    let posting: Posting
    @State private var review: BoxReview?
    @State private var gate: SubmitGate?
    @State private var error: String?
    @State private var confirming = false
    @State private var busy = false

    var body: some View {
        List {
            if let error { Text(error).foregroundStyle(.red).accessibilityLabel("Error: " + error) }
            if let review {
                Section("Application destination") {
                    ForEach(review.destinations ?? [], id: \.url) { destination in
                        Text(destination.heading)
                        Text(destination.url).font(.caption)
                    }
                    if let terms = review.submissionTerms, !terms.isEmpty { Text(terms) }
                }
                Section("Your replies") {
                    ForEach(review.boxes.filter(\.needsAttention)) { box in row(box) }
                    if !review.boxes.contains(where: \.needsAttention) {
                        Text("Replies reviewed. Standard fields were approved automatically.")
                    }
                }
                Section("Approved fields") {
                    ForEach(review.boxes.filter { !$0.needsAttention }) { box in row(box) }
                }
            } else { ProgressView("Loading replies") }
            Section {
                ForEach(gate?.missing ?? [], id: \.self) { Text($0).font(.caption).foregroundStyle(.secondary) }
                Button("Approve this application for submission") { confirming = true }
                    .disabled(gate?.allowed != true || busy)
                    .confirmationDialog("Submit the application to \(posting.company)?", isPresented: $confirming) {
                        Button("Approve submit") {
                            Task {
                                busy = true
                                await store.approveSubmit(posting.id, fillDigest: review?.fillDigest ?? "")
                                await load()
                                busy = false
                            }
                        }
                    } message: { Text("Your agent will submit the approved application and save its confirmation.") }
            }
        }
        .navigationTitle("Review replies")
        .task { await load() }
        .refreshable { await load() }
    }

    private func row(_ box: ReviewBox) -> some View {
        BoxEditor(box: box, busy: busy) { decision, value in
            busy = true
            defer { busy = false }
            do {
                review = try await store.changeBox(posting.id, name: box.name, decision: decision, value: value)
                gate = try await store.submitGate(posting.id)
                error = nil
            } catch { self.error = error.localizedDescription }
        }
    }

    private func load() async {
        do {
            review = try await store.reviewBoxes(posting.id)
            gate = try await store.submitGate(posting.id)
            error = nil
        } catch {
            gate = nil
            self.error = error.localizedDescription
        }
    }
}

private struct BoxEditor: View {
    let box: ReviewBox
    let busy: Bool
    let save: (String, String) async -> Void
    @State private var text = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(box.label).font(.headline)
            ForEach(box.flags, id: \.self) { flag in
                Text("\(flag.severity): \(flag.text)").font(.caption).foregroundStyle(.orange)
            }
            TextEditor(text: $text).frame(minHeight: 100).accessibilityLabel(box.label)
            if box.needsApply {
                Text("Your agent must apply this edit and read it back.").font(.caption).foregroundStyle(.secondary)
            }
            HStack {
                Button("Use my edit") { Task { await save("edit", text) } }
                Button("Approve reply") { Task { await save("approve", text) } }.disabled(box.needsApply)
            }
            .buttonStyle(.bordered)
            .disabled(busy)
        }
        .onAppear { text = box.value }
        .onChange(of: box.value) { _, value in text = value }
    }
}
