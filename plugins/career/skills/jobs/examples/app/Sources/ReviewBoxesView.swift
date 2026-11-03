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
    var section: String?
    var fileLink: String?
    var id: String { name }
    var needsAttention: Bool { state != "approved" || needsApply || !flags.isEmpty }

    enum CodingKeys: String, CodingKey { case name,label,value,editValue,state,needsApply,flags,type,required,options,intentionalEmpty,humanCompleted,stepId,section,fileLink }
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
        section = try c.decodeIfPresent(String.self,forKey:.section)
        fileLink = try c.decodeIfPresent(String.self,forKey:.fileLink)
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
    var gate: [String]
    var action: String
    var statusLine: String
    var groups: [FieldGroup] {
        var result: [FieldGroup] = []
        for box in boxes {
            let title = box.section.flatMap{$0.isEmpty ? nil : $0} ?? box.stepId ?? "Application"
            if result.last?.title == title { result[result.count-1].boxes.append(box) }
            else { result.append(FieldGroup(id:result.count,title:title,boxes:[box])) }
        }
        return result
    }
    struct FieldGroup: Identifiable { var id: Int;var title: String;var boxes: [ReviewBox] }
    var openComments: [ChatMessage]
    var warnings: [String]
    var infoNotes: [InfoNote]
    var screenshots: [Screenshot]
    struct InfoNote: Decodable { var label: String;var text: String }
    struct Screenshot: Decodable, Identifiable { var file: String;var caption: String;var id: String { file } }
}

struct ApplicationPreviewView: View {
    @Environment(AppStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    @State private var document: PreviewItem?
    @State private var screenshot: PreviewItem?
    let posting: Posting
    var confirmOnLoad = false
    var editOnLoad: String?
    @State private var doc: PreviewDocument?
    @State private var editing: ReviewBox?
    @State private var commenting: CommentTarget?
    @State private var error: String?
    @State private var busy = false
    @State private var confirm = false
    @State private var resolving = false
    @State private var confirmingOutcome = false
    @State private var resolutionReason = ""
    private var currentPosting: Posting { store.posting(posting.id) ?? posting }
    struct CommentTarget: Identifiable { var name: String?; var id: String { name ?? "application" } }

    var body: some View {
        List {
            Section {
                HStack { CompanyLogoView(logo:currentPosting.logo,company:currentPosting.company,size:28,cornerRadius:6);Text(currentPosting.company).font(.headline) }
                Text(currentPosting.title)
                if let website = currentPosting.companyInfo?.website, let url = URL(string:website),
                   ["http","https"].contains(url.scheme ?? "") { Link(website,destination:url) }
                CopyRefButton(text:currentPosting.ref)
                if let pay = currentPosting.posting?.payNormalized { Text(pay.label) }
                if let error { Text(error).foregroundStyle(.red) }
                if let doc { Text(doc.statusLine).foregroundStyle(doc.submitted ? .green : doc.action == "hold" ? .orange : .secondary) }
            }
            if let doc {
                if !doc.warnings.isEmpty { Section("Read before you submit") { ForEach(doc.warnings,id:\.self) { Text($0).foregroundStyle(.orange) } } }
                if doc.boxes.isEmpty { Text("Nothing was filled for this posting yet.").foregroundStyle(.secondary) }
                Button("Comment on this application",systemImage:"text.bubble") { commenting = CommentTarget() }
                ForEach(doc.destinations,id:\.url) { destination in
                    Section(destination.heading) { Text(destination.url).font(.caption).textSelection(.enabled) }
                }
                ForEach(doc.groups) { group in
                    Section(group.title) {
                        ForEach(group.boxes) { box in
                        VStack(alignment:.leading,spacing:8) {
                        Text(box.label + (box.required ? " *" : "")).font(.footnote.weight(.semibold))
                        PreviewFieldValue(box:box) { path in
                            Task { do { document = PreviewItem(url:try await store.download(path),title:box.label) } catch { self.error = error.localizedDescription } }
                        }
                        ForEach(doc.openComments.filter{$0.fieldName == box.name}) { note in Text("Your note: "+note.text).font(.caption).foregroundStyle(.secondary) }
                        ForEach(box.flags,id:\.self) { flag in Text(flag.text).font(.caption).foregroundStyle(flag.severity == "block" ? .red : .orange) }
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
                                    Button(!box.required && box.value.isEmpty ? "Leave it empty" : "Approve reply") { Task { await save(box,"approve",box.editValue ?? box.value) } }
                                        .disabled(box.needsApply || busy)
                                }
                            }.buttonStyle(.bordered)
                        }
                        }
                        }
                    }
                }
                if !doc.infoNotes.isEmpty { DisclosureGroup("Reviewer notes (\(doc.infoNotes.count))") { ForEach(Array(doc.infoNotes.enumerated()),id:\.offset) { _,note in Text(note.label+": "+note.text).font(.caption) } } }
                if !doc.screenshots.isEmpty {
                    Section("Screenshots of the filled form") {
                        ScrollView(.horizontal) {
                            HStack {
                                ForEach(doc.screenshots) { shot in
                                    PreviewScreenshot(shot:shot) {
                                        Task { do { screenshot = PreviewItem(url:try await store.download(shot.file),title:shot.caption) } catch { self.error = error.localizedDescription } }
                                    }
                                }
                            }
                        }
                    }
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
                        Text("You have reached the end of the application.").font(.caption).foregroundStyle(.secondary)
                        if !doc.canSubmit && doc.action != "submitting" { ForEach(doc.gate,id:\.self) { Text($0).font(.caption).foregroundStyle(.orange) } }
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
                    Button("Comment on this application",systemImage:"text.bubble") { commenting = CommentTarget() }
                }
                if currentPosting.status == "submission_unconfirmed", currentPosting.submission?.resolvedAt == nil {
                    Section("Recover the uncertain attempt") {
                        Button("Confirm applied") { confirmingOutcome = true }
                            .confirmationDialog("Confirm the application was sent?",isPresented:$confirmingOutcome) {
                                Button("Confirm applied") { Task { await store.confirmOutcome(posting.id);await load() } }
                            } message: { Text("Your agent checks positive confirmation in the existing tab and never clicks Submit again.") }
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
            } else if error != nil { Button("Retry") { Task { await load() } } }
            else { ProgressView("Loading the application…") }
        }
        .chatButton()
        .toolbar { Button("Done") { dismiss() } }
        .sheet(item:$document) { item in QuickLookSheet(url:item.url,title:item.title) }
        .fullScreenCover(item:$screenshot) { item in QuickLookSheet(url:item.url,title:item.title) }
        .navigationTitle(doc?.submitted == true ? "What was sent" : "Application preview")
        .task { await load();if let editOnLoad { editing = doc?.boxes.first{$0.name == editOnLoad} };if confirmOnLoad && doc?.canSubmit == true { confirm = true } }
        .onChange(of:store.dataGeneration) { if editing == nil && commenting == nil && !confirm && !busy { Task { await load() } } }
        .onChange(of:confirm) { if !confirm && !busy { Task { await load() } } }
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
    @State private var ticks: Set<String> = []
    @State private var busy = false
    private var result: String { box.type == "multiselect" ? box.options.filter(ticks.contains).joined(separator:"; ") : text }
    var body: some View {
        Form {
            if box.type == "multiselect" {
                ForEach(box.options,id:\.self) { option in Toggle(option,isOn:Binding(get:{ticks.contains(option)},set:{if $0 { ticks.insert(option) } else { ticks.remove(option) }})) }
            } else if box.options.isEmpty {
                TextField(box.label,text:$text,axis:.vertical).lineLimit(3...15).returnSends { Task { await submit() } }
            } else {
                Picker(box.label,selection:$text) {
                    if !box.required { Text("Leave empty").tag("") }
                    ForEach(box.options,id:\.self) { Text($0).tag($0) }
                }
            }
            Text("Your agent applies your exact text and reads it back before submission.").font(.caption)
            Button("Use my text") { Task { await submit() } }.disabled(busy || (box.required && result.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty))
        }
        .navigationTitle("Edit answer")
        .onAppear { text = box.editValue ?? box.value;ticks = Set(text.components(separatedBy:"; ")) }
        .toolbar { Button("Cancel") { dismiss() } }
    }
    private func submit() async {
        guard !busy, !box.required || !result.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty else { return }
        busy = true
        if await save(result) { dismiss() }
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

private struct PreviewFieldValue: View {
    let box: ReviewBox
    let open: (String) -> Void
    var body: some View {
        Group {
            if box.type == "file", let path = box.fileLink {
                Button(box.value,systemImage:"paperclip") { open(path) }.buttonStyle(.bordered)
            } else if box.type == "checkbox" {
                Label(box.label,systemImage:box.value == "Yes" ? "checkmark.square.fill" : "square")
            } else if box.type == "multiselect" || box.type == "radio" {
                ForEach(box.options,id:\.self) { option in
                    let selected = box.type == "radio" ? box.value == option : box.value.components(separatedBy:"; ").contains(option)
                    Label(option,systemImage:box.type == "radio" ? (selected ? "largecircle.fill.circle" : "circle") : (selected ? "checkmark.square.fill" : "square"))
                        .foregroundStyle(selected ? .primary : .secondary)
                }
            } else {
                HStack {
                    Text(box.value.isEmpty ? (box.intentionalEmpty == true ? "Left empty on purpose" : "Empty") : box.value).textSelection(.enabled).fixedSize(horizontal:false,vertical:true)
                    if box.type == "select" { Spacer();Image(systemName:"chevron.up.chevron.down").foregroundStyle(.secondary) }
                }.frame(maxWidth:.infinity,minHeight:box.type == "textarea" ? 70 : nil,alignment:.topLeading)
                    .padding(10).background(Color(.tertiarySystemFill),in:RoundedRectangle(cornerRadius:8))
            }
        }
    }
}

private struct PreviewScreenshot: View {
    @Environment(AppStore.self) private var store
    let shot: PreviewDocument.Screenshot
    let open: () -> Void
    @State private var image: UIImage?
    var body: some View {
        Button(action:open) {
            VStack(alignment:.leading) {
                ZStack {
                    Color(.tertiarySystemFill)
                    if let image { Image(uiImage:image).resizable().scaledToFill() }
                }.frame(width:150,height:110,alignment:.top).clipped().clipShape(RoundedRectangle(cornerRadius:8))
                Text(shot.caption).font(.caption).lineLimit(1)
            }.frame(width:150)
        }.buttonStyle(.plain).accessibilityLabel("Open "+shot.caption)
            .task { image = try? await store.image(shot.file,maxPixel:600) }
    }
}
