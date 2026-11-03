import SwiftUI

/// Everything the "Review application" card shows, loaded together for a `ready` (or `applied`) record:
/// the Apply stage's form_fill.json (`/postings/<id>/fill`), the submit gate (`/postings/<id>/approve-submit`),
/// and the confirmation text after submission.
struct ApplicationReview: Equatable {
    var fill: FormFill?
    var gate: SubmitGate?
    var confirmationText: String?
    var reviewText: String?
    var error: String?

    static func load(_ p: Posting, store: AppStore) async -> ApplicationReview {
        var r = ApplicationReview()
        let m = p.materials ?? Materials()
        if p.status == "ready" {
            do { r.fill = try await store.fill(p.id) } catch { r.error = error.localizedDescription }
            // The server owns the gate; fall back to what the phone can see when it cannot answer.
            r.gate = (try? await store.submitGate(p.id)) ?? localGate(p, fill: r.fill)
            if let rel = m.reviewTxt, let data = try? await store.data(rel) {
                r.reviewText = String(decoding: data, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
            }
        }
        if let rel = m.confirmationTxt, let data = try? await store.data(rel) {
            r.confirmationText = String(decoding: data, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
        }
        return r
    }

    static func localGate(_ p: Posting, fill: FormFill?) -> SubmitGate {
        SubmitGate(allowed: false, missing: ["The server gate is unavailable. Refresh before approval."])
    }

    /// Where the "Approve submit" button stands.
    enum Approval: Equatable {
        case loading
        case blocked(String)
        case approved(at: String, by: String?)
        case allowed
    }

    func approval(_ p: Posting) -> Approval {
        if let at = p.ruling?.submitApprovedAt, !at.isEmpty {
            // An approval older than the current fill does not cover it (career.py re-asks after a re-fill).
            if let filled = fill?.filledAt, at < filled {
                // fall through to the gate: the user approves the new fill
            } else {
                return .approved(at: at, by: p.ruling?.submitApprovedBy)
            }
        }
        guard let gate else { return .loading }
        if gate.allowed { return .allowed }
        return .blocked(gate.missing.first.map { first in
            gate.missing.count > 1 ? "\(first) (+\(gate.missing.count - 1) more)" : first
        } ?? "The server refused the approval.")
    }
}

/// The "Review application" card on a `ready` record, or the "Submitted" card once the career agent has
/// pressed Submit (`applied` with a confirmation).
struct ApplicationReviewCard: View {
    let posting: Posting
    let review: ApplicationReview?
    /// Opens `/files/<rel>` full screen.
    let onOpen: (_ rel: String, _ title: String) -> Void

    private var materials: Materials { posting.materials ?? Materials() }

    var body: some View {
        Card {
            if posting.status == "ready" {
                readyContent
            } else {
                submittedContent
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("review.card")
    }

    // MARK: ready

    @ViewBuilder
    private var readyContent: some View {
        Label("Review application", systemImage: "doc.text.magnifyingglass")
            .font(.headline)
        Text("The career agent filled the form and stopped before Submit. Check it, then approve the submit below.")
            .font(.footnote)
            .foregroundStyle(.secondary)
            .fixedSize(horizontal: false, vertical: true)
        approvalLine
        if let rel = materials.formScreenshot ?? review?.fill?.screenshot {
            ScreenshotThumb(rel: rel, caption: "Filled form — Submit not pressed") {
                onOpen(rel, "Filled form")
            }
            .accessibilityIdentifier("review.screenshot")
        }
        if let text = review?.reviewText, !text.isEmpty {
            ConfirmationText(text: text, title: "Review page text (what will be sent)")
                .accessibilityIdentifier("review.reviewText")
        }
        if let review {
            if let fill = review.fill {
                fillMeta(fill)
                FieldTable(rows: fill.rows)
                    .accessibilityIdentifier("review.fields")
            } else if let e = review.error {
                Text("Could not load the field list: \(e)").font(.footnote).foregroundStyle(.orange)
            } else {
                Text("No form_fill.json for this posting yet.").font(.footnote).foregroundStyle(.secondary)
            }
        } else {
            ProgressView().frame(maxWidth: .infinity)
        }
    }

    @ViewBuilder
    private var approvalLine: some View {
        if let at = posting.ruling?.submitApprovedAt, !at.isEmpty {
            Label {
                Text("Submit approved \(Self.short(at))" + (posting.ruling?.submitApprovedBy.map { " by \($0)" } ?? ""))
            } icon: {
                Image(systemName: "checkmark.seal.fill").foregroundStyle(.green)
            }
            .font(.subheadline.weight(.semibold))
            .accessibilityIdentifier("review.approvedAt")
        }
    }

    private func fillMeta(_ fill: FormFill) -> some View {
        let parts = [fill.filledAt.map { "filled \(Self.short($0))" },
                     fill.submitControl?.text.map { "stops before “\($0)”" }].compactMap { $0 }
        return VStack(alignment: .leading, spacing: 4) {
            if !parts.isEmpty {
                Text(parts.joined(separator: " · ")).font(.caption).foregroundStyle(.secondary)
            }

        }
    }

    // MARK: applied

    @ViewBuilder
    private var submittedContent: some View {
        Label("Application submitted", systemImage: "paperplane.fill")
            .font(.headline)
        if let s = posting.submission {
            let when = s.confirmedAt ?? s.submittedAt ?? s.clickedAt
            if let when {
                Text("Submitted by the career agent \(Self.short(when))").font(.caption).foregroundStyle(.secondary)
            }
            if let line = s.line {
                Text("“\(line)”").font(.callout.italic()).fixedSize(horizontal: false, vertical: true)
            }
        }
        if let rel = materials.confirmationPng {
            ScreenshotThumb(rel: rel, caption: "Confirmation page") { onOpen(rel, "Confirmation") }
                .accessibilityIdentifier("review.confirmation")
        }
        if let text = review?.confirmationText, !text.isEmpty {
            ConfirmationText(text: text)
        }
    }

    /// "2026-10-20T01:56:21Z" → "Oct 20, 6:56 PM" in the phone's time zone; the raw string if it does not parse.
    static func short(_ iso: String) -> String {
        guard let d = try? Date(iso, strategy: .iso8601) else { return iso }
        return d.formatted(.dateTime.month(.abbreviated).day().hour().minute())
    }
}

/// A tall full-page screenshot, cropped to its top and fetched uncached. Tap opens it full screen.
private struct ScreenshotThumb: View {
    @Environment(AppStore.self) private var store
    let rel: String
    let caption: String
    let onTap: () -> Void

    @State private var image: UIImage?
    @State private var failed = false

    var body: some View {
        Button(action: onTap) {
            VStack(alignment: .leading, spacing: 6) {
                Color(.tertiarySystemFill)
                    .frame(height: 260)
                    .overlay(alignment: .top) {
                        if let image {
                            Image(uiImage: image)
                                .resizable()
                                .aspectRatio(contentMode: .fill)
                                .frame(maxWidth: .infinity, alignment: .top)
                        } else if failed {
                            Label("Screenshot unavailable", systemImage: "photo").foregroundStyle(.tertiary)
                                .frame(maxHeight: .infinity)
                        } else {
                            ProgressView().frame(maxHeight: .infinity)
                        }
                    }
                    .overlay(alignment: .bottomTrailing) {
                        Label("Full screen", systemImage: "arrow.up.left.and.arrow.down.right")
                            .font(.caption.weight(.semibold))
                            .padding(.horizontal, 8)
                            .padding(.vertical, 4)
                            .background(.ultraThinMaterial, in: Capsule())
                            .padding(8)
                    }
                    .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
                    .overlay(RoundedRectangle(cornerRadius: 10, style: .continuous).strokeBorder(Color(.separator)))
                Text(caption).font(.footnote).foregroundStyle(.secondary)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(caption)
        .accessibilityHint("Opens full screen")
        .task(id: rel) {
            failed = false
            do {
                let data = try await store.data(rel)
                image = ImageCache.downsample(data, maxPixel: 1400)
                failed = image == nil
            } catch {
                if !Task.isCancelled { failed = true }
            }
        }
    }
}

/// form_fill.json as a table: label | value | source. Rows the career agent could not fill are orange.
private struct FieldTable: View {
    let rows: [FormFillRow]

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            let nu = rows.filter(\.needsUser).count
            HStack {
                Text("Fields").font(.subheadline.weight(.semibold))
                Spacer()
                Text(nu == 0 ? "\(rows.count) filled" : "\(nu) of \(rows.count) need you")
                    .font(.caption.weight(nu == 0 ? .regular : .semibold))
                    .foregroundStyle(nu == 0 ? AnyShapeStyle(.secondary) : AnyShapeStyle(.orange))
            }
            Grid(alignment: .topLeading, horizontalSpacing: 8, verticalSpacing: 7) {
                GridRow {
                    Text("Field")
                    Text("Value")
                    Text("Source")
                }
                .font(.caption2.weight(.semibold))
                .foregroundStyle(.secondary)
                .textCase(.uppercase)
                Divider().gridCellUnsizedAxes(.horizontal)
                ForEach(Array(rows.enumerated()), id: \.offset) { _, row in
                    GridRow {
                        Text(row.label ?? "—")
                            .font(.caption.weight(.medium))
                            .frame(minWidth: 0, maxWidth: .infinity, alignment: .leading)
                        valueCell(row)
                            .frame(minWidth: 0, maxWidth: .infinity, alignment: .leading)
                        Text(Self.source(row))
                            .font(.caption2)
                            .foregroundStyle(row.needsUser ? AnyShapeStyle(.orange) : AnyShapeStyle(.secondary))
                            .frame(width: 84, alignment: .leading)
                    }
                    .foregroundStyle(row.needsUser ? AnyShapeStyle(.orange) : AnyShapeStyle(.primary))
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityElement(children: .combine)
                    .accessibilityLabel(Self.a11y(row))
                }
            }
        }
    }

    @ViewBuilder
    private func valueCell(_ row: FormFillRow) -> some View {
        if row.needsUser {
            Label(row.value ?? "needs you", systemImage: "exclamationmark.circle.fill")
                .font(.caption.weight(.semibold))
                .labelStyle(TightLabel())
        } else if let v = row.value, !v.isEmpty {
            HStack(alignment: .firstTextBaseline, spacing: 3) {
                Text(row.type == "file" ? (v as NSString).lastPathComponent : v).font(.caption)
                if row.verified == true {
                    Image(systemName: "checkmark").font(.caption2.weight(.bold)).foregroundStyle(.green)
                        .accessibilityLabel("verified on the page")
                }
            }
        } else {
            Text("blank").font(.caption).foregroundStyle(.tertiary)
        }
    }

    /// "profile: answers.requires_sponsorship" → "profile · requires sponsorship" (wraps on spaces in the narrow
    /// column); a needs-user row says where to fix it.
    static func source(_ row: FormFillRow) -> String {
        if row.needsUser { return row.question == true ? "answer in Questions" : "needs user" }
        guard let s = row.source, !s.isEmpty else { return "—" }
        guard let colon = s.range(of: ": ") else { return s }
        let kind = s[..<colon.lowerBound]
        let key = s[colon.upperBound...].split(separator: ".").last.map(String.init) ?? ""
        return "\(kind) · " + key.replacingOccurrences(of: "_", with: " ")
    }

    static func a11y(_ row: FormFillRow) -> String {
        let v = row.needsUser ? "needs you" : (row.value ?? "blank")
        return "\(row.label ?? "Field"): \(v). Source \(row.needsUser ? source(row) : (row.source ?? "none"))."
    }
}

private struct TightLabel: LabelStyle {
    func makeBody(configuration: Configuration) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 3) { configuration.icon; configuration.title }
    }
}

private struct ConfirmationText: View {
    let text: String
    var title = "Confirmation page text"
    @State private var expanded = false

    var body: some View {
        DisclosureGroup(isExpanded: $expanded) {
            Text(text)
                .font(.caption.monospaced())
                .foregroundStyle(.secondary)
                .textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 6)
        } label: {
            Text(title).font(.subheadline.weight(.semibold))
        }
        .accessibilityIdentifier("review.confirmationText")
    }
}
