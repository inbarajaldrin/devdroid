import SwiftUI

/// Confirmation evidence for the posting detail card. Field review lives in ApplicationPreviewView.
struct ApplicationReview: Equatable {
    var confirmationText: String?

    static func load(_ p: Posting, store: AppStore) async -> ApplicationReview {
        var r = ApplicationReview()
        let m = p.materials ?? Materials()
        if let rel = m.confirmationTxt, let data = try? await store.data(rel) {
            r.confirmationText = String(decoding: data, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
        }
        return r
    }

}

/// The "Review application" card on a `ready` record, or the "Submitted" card once the career agent has
/// pressed Submit (`applied` with a confirmation).
struct ApplicationReviewCard: View {
    @Environment(AppStore.self) private var store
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

    private var readyContent: some View {
        VStack(alignment:.leading,spacing:8) {
            Text(posting.reviewSummary?.why ?? "Application preview").font(.subheadline)
            Button { store.openPreview(posting.id) } label: {
                Label("Open application preview",systemImage:"doc.text.magnifyingglass")
            }.buttonStyle(.bordered)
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

/// Readable confirmation evidence saved after submission.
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
