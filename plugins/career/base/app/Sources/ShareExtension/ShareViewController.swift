import UIKit

@MainActor final class ShareViewController: UIViewController {
    private var sharedURL: String?
    private let message = UILabel()
    private let post = UIButton(type: .system)
    private var loading: Task<Void, Never>?

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .systemBackground
        message.numberOfLines = 0
        post.setTitle("Post", for: .normal)
        post.isEnabled = false
        post.addTarget(self, action: #selector(save), for: .touchUpInside)
        let cancel = UIButton(type: .system)
        cancel.setTitle("Cancel", for: .normal)
        cancel.addTarget(self, action: #selector(cancelShare), for: .touchUpInside)
        let content = UIStackView(arrangedSubviews: [message, post, cancel])
        content.axis = .vertical; content.spacing = 16
        let scroll = UIScrollView()
        scroll.translatesAutoresizingMaskIntoConstraints = false
        content.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(scroll)
        scroll.addSubview(content)
        NSLayoutConstraint.activate([
            scroll.leadingAnchor.constraint(equalTo: view.layoutMarginsGuide.leadingAnchor),
            scroll.trailingAnchor.constraint(equalTo: view.layoutMarginsGuide.trailingAnchor),
            scroll.topAnchor.constraint(equalTo: view.safeAreaLayoutGuide.topAnchor),
            scroll.bottomAnchor.constraint(equalTo: view.safeAreaLayoutGuide.bottomAnchor),
            content.leadingAnchor.constraint(equalTo: scroll.contentLayoutGuide.leadingAnchor),
            content.trailingAnchor.constraint(equalTo: scroll.contentLayoutGuide.trailingAnchor),
            content.widthAnchor.constraint(equalTo: scroll.frameLayoutGuide.widthAnchor),
            content.topAnchor.constraint(equalTo: scroll.contentLayoutGuide.topAnchor, constant: 20),
            content.bottomAnchor.constraint(equalTo: scroll.contentLayoutGuide.bottomAnchor, constant: -20)
        ])
        let providers = (extensionContext?.inputItems as? [NSExtensionItem] ?? []).flatMap { $0.attachments ?? [] }
        loading = Task {
            do {
                let url = try await ShareURLProvider.load(providers)
                guard !Task.isCancelled else { return }
                sharedURL = url
                message.text = url + "\n\nSaved links are imported when you next open Job Search."
                post.isEnabled = true
            } catch { message.text = error.localizedDescription }
        }
    }

    @objc private func save() {
        post.isEnabled = false
        do {
            guard let sharedURL, let group = Bundle.main.object(forInfoDictionaryKey: "CareerShareAppGroup") as? String,
                  let container = FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: group) else {
                throw ShareError.unavailable
            }
            _ = try ShareInbox(directory: container.appendingPathComponent("IncomingLinks")).enqueue(sharedURL)
            extensionContext?.completeRequest(returningItems: nil)
        } catch { message.text = error.localizedDescription; post.isEnabled = sharedURL != nil }
    }

    @objc private func cancelShare() {
        loading?.cancel()
        extensionContext?.cancelRequest(withError: NSError(domain: NSCocoaErrorDomain, code: NSUserCancelledError))
    }
}
