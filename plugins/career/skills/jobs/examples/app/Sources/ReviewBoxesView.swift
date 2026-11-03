import SwiftUI

struct BoxReview: Decodable {
    var boxes: [ReviewBox]
    var fillDigest: String
    var submissionTerms: String?
    var destinations: [ReviewDestination]?
}
struct ReviewDestination: Decodable { var url: String; var heading: String }
struct ReviewFlag: Decodable, Hashable { var severity: String; var text: String }
struct ReviewBox: Decodable, Identifiable {
    var name: String
    var label: String
    var value: String
    var editValue: String?
    var state: String
    var needsApply: Bool
    var flags: [ReviewFlag]
    var type: String
    var required: Bool
    var options: [String]
    var intentionalEmpty: Bool?
    var humanCompleted: Bool?
    var stepId: String?
    var id: String { name }
    var needsAttention: Bool { state != "approved" || needsApply || !flags.isEmpty }

    enum CodingKeys: String, CodingKey { case name,label,value,editValue,state,needsApply,flags,type,required,options,intentionalEmpty,humanCompleted,stepId }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy:CodingKeys.self)
        name = try c.decode(String.self,forKey:.name)
        label = try c.decode(String.self,forKey:.label)
        value = (try? c.decode(String.self,forKey:.value)) ?? ""
        editValue = try c.decodeIfPresent(String.self,forKey:.editValue)
        state = (try? c.decode(String.self,forKey:.state)) ?? "pending"
        needsApply = (try? c.decode(Bool.self,forKey:.needsApply)) ?? false
        flags = (try? c.decode([ReviewFlag].self,forKey:.flags)) ?? []
        type = (try? c.decode(String.self,forKey:.type)) ?? "text"
        required = (try? c.decode(Bool.self,forKey:.required)) ?? false
        options = (try? c.decode([String].self,forKey:.options)) ?? []
        intentionalEmpty = try c.decodeIfPresent(Bool.self,forKey:.intentionalEmpty)
        humanCompleted = try c.decodeIfPresent(Bool.self,forKey:.humanCompleted)
        stepId = try c.decodeIfPresent(String.self,forKey:.stepId)
    }
}
struct PreviewDocument: Decodable {
    var boxes: [ReviewBox]
    var fillDigest: String
    var destinations: [ReviewDestination]
    var submissionTerms: String?
    var canSubmit: Bool
    var submitted: Bool
    var readOnly: Bool
    var action: String
    var statusLine: String
    var openComments: [ChatMessage]
}

struct ApplicationPreviewView: View {
    @Environment(AppStore.self) private var store
    let posting: Posting
    var confirmOnLoad = false
    @State private var doc: PreviewDocument?
    @State private var editing: ReviewBox?
    @State private var commenting: CommentTarget?
    @State private var error: String?
    @State private var busy = false
    @State private var confirm = false
    @State private var resolving = false
    @State private var resolutionReason = ""
    private var currentPosting: Posting { store.posting(posting.id) ?? posting }
    struct CommentTarget: Identifiable { var name: String?; var id: String { name ?? "application" } }

    var body: some View {
        List {
            Section {
                Text(currentPosting.company).font(.headline)
                Text(currentPosting.title)
                if let website = currentPosting.companyInfo?.website, let url = URL(string:website),
                   ["http","https"].contains(url.scheme ?? "") { Link(website,destination:url) }
                CopyRefButton(text:currentPosting.ref)
                if let pay = currentPosting.posting?.payNormalized { Text(pay.label) }
                if let error { Text(error).foregroundStyle(.red) }
                if let doc { Text(doc.statusLine).foregroundStyle(doc.action == "hold" ? .orange : .secondary) }
            }
            if let doc {
                ForEach(doc.destinations,id:\.url) { destination in
                    Section(destination.heading) { Text(destination.url).font(.caption).textSelection(.enabled) }
                }
                ForEach(doc.boxes) { box in
                    Section {
                        Text(box.value.isEmpty ? (box.intentionalEmpty == true ? "Left empty on purpose" : "Empty") : box.value)
                            .textSelection(.enabled)
                            .frame(maxWidth:.infinity,alignment:.leading)
                            .padding(10)
                            .background(Color(.tertiarySystemFill),in:RoundedRectangle(cornerRadius:8))
                        ForEach(box.flags,id:\.self) { flag in Text(flag.text).font(.caption).foregroundStyle(.orange) }
                        if box.needsApply { Text("Your agent is applying your text. The value above is the current read-back.").font(.caption).foregroundStyle(.secondary) }
                        if !doc.readOnly {
                            HStack {
                                if !["file","password","checkbox"].contains(box.type), box.humanCompleted != true {
                                    Button("Edit") { editing = box }.accessibilityLabel("Edit "+box.label)
                                }
                                Button { commenting = CommentTarget(name:box.name) } label: {
                                    Label("Comment",systemImage:"text.bubble")
                                }.accessibilityLabel("Comment on "+box.label)
                                if box.state != "approved" {
                                    Button("Approve reply") { Task { await save(box,"approve",box.editValue ?? box.value) } }
                                        .disabled(box.needsApply || busy)
                                }
                            }.buttonStyle(.bordered)
                        }
                    } header: { Text(box.label + (box.required ? " *" : "")) }
                }
                if let terms = doc.submissionTerms, !terms.isEmpty { Section("Submission terms") { Text(terms) } }
                if !doc.openComments.isEmpty {
                    Section("Your comment: being fixed") {
                        ForEach(doc.openComments) { message in Text(message.text) }
                    }
                }
                if !doc.readOnly {
                    Section {
                        Button { commenting = CommentTarget() } label: {
                            Label("Comment on this application",systemImage:"text.bubble")
                        }
                        ForEach(doc.canSubmit ? [] : doc.action == "submitting" ? [] : [doc.statusLine],id:\.self) { Text($0).font(.caption).foregroundStyle(.secondary) }
                        Button("Approve submit") { confirm = true }.disabled(!doc.canSubmit || busy)
                            .confirmationDialog("Submit the application to \(posting.company)?",isPresented:$confirm) {
                                Button("Approve submit") {
                                    Task {
                                        busy = true
                                        await store.approveSubmit(posting.id,fillDigest:doc.fillDigest)
                                        await load()
                                        busy = false
                                    }
                                }
                            } message: { Text("Your agent will submit this application and save the confirmation.") }
                    }
                } else if let application = store.posting(posting.id)?.application {
                    Section("Application") { ApplicationTimelineCard(application:application) }
                }
                if currentPosting.status == "submission_unconfirmed", currentPosting.submission?.resolvedAt == nil {
                    Section("Recover the uncertain attempt") {
                        Button("Release uncertain form") { resolving = true }
                            .alert("Release the uncertain form?",isPresented:$resolving) {
                                TextField("What did you verify?",text:$resolutionReason)
                                Button("Keep unconfirmed and release") {
                                    Task { await store.resolveUncertain(posting.id,reason:resolutionReason);await load() }
                                }.disabled(resolutionReason.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty)
                                Button("Cancel",role:.cancel) {}
                            } message: {
                                Text("Inspect the existing tab first. Only if you verify nothing was sent may you submit manually there and ask your agent to confirm. Releasing keeps the attempt unconfirmed and never re-enables Submit.")
                            }
                    }
                }
            } else { ProgressView("Loading the application…") }
        }
        .navigationTitle(doc?.submitted == true ? "What was sent" : "Application preview")
        .task { await load();if confirmOnLoad && doc?.canSubmit == true { confirm = true } }
        .onChange(of:store.dataGeneration) { if editing == nil && commenting == nil && !confirm && !busy { Task { await load() } } }
        .refreshable { if editing == nil && commenting == nil && !confirm && !busy { await load() } }
        .sheet(item:$editing,onDismiss:{Task{await load()}}) { box in
            NavigationStack {
                FieldEditSheet(box:box) { text in await save(box,"edit",text) }
            }
        }
        .sheet(item:$commenting,onDismiss:{Task{await load()}}) { target in
            NavigationStack {
                ApplicationCommentSheet(label:target.name ?? "this application") { text in
                    do { try await store.comment(text,postingID:posting.id,fieldName:target.name);await load();return true }
                    catch { self.error = error.localizedDescription;return false }
                }
            }
        }
    }
    private func load() async {
        do { doc = try await store.preview(posting.id);error = nil }
        catch { self.error = error.localizedDescription }
    }
    private func save(_ box: ReviewBox, _ decision: String, _ value: String) async -> Bool {
        busy = true
        defer { busy = false }
        do { _ = try await store.changeBox(posting.id,name:box.name,decision:decision,value:value);await load();return true }
        catch { self.error = error.localizedDescription;return false }
    }
}
private struct FieldEditSheet: View {
    @Environment(\.dismiss) private var dismiss
    let box: ReviewBox
    let save: (String) async -> Bool
    @State private var text = ""
    @State private var busy = false
    var body: some View {
        Form {
            if box.options.isEmpty {
                TextField(box.label,text:$text,axis:.vertical).lineLimit(3...15).returnSends { Task { await submit() } }
            } else {
                Picker(box.label,selection:$text) {
                    if !box.required { Text("Leave empty").tag("") }
                    ForEach(box.options,id:\.self) { Text($0).tag($0) }
                }
            }
            Text("Your agent applies your exact text and reads it back before submission.").font(.caption)
            Button("Use my text") { Task { await submit() } }.disabled(busy || (box.required && text.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty))
        }
        .navigationTitle("Edit answer")
        .onAppear { text = box.editValue ?? box.value }
        .toolbar { Button("Cancel") { dismiss() } }
    }
    private func submit() async {
        guard !busy, !box.required || !text.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty else { return }
        busy = true
        if await save(text) { dismiss() }
        busy = false
    }
}
private struct ApplicationCommentSheet: View {
    @Environment(\.dismiss) private var dismiss
    let label: String
    let save: (String) async -> Bool
    @State private var text = ""
    @State private var busy = false
    var body: some View {
        Form {
            TextField("Comment on "+label,text:$text,axis:.vertical).lineLimit(3...12).returnSends { Task { await submit() } }
            Text("This holds submission until your agent resolves the comment.").font(.caption)
            Button("Send") { Task { await submit() } }.disabled(busy || text.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty)
        }.navigationTitle("Comment").toolbar { Button("Cancel") { dismiss() } }
    }
    private func submit() async {
        guard !busy,!text.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty else { return }
        busy = true
        if await save(text) { dismiss() }
        busy = false
    }
}
