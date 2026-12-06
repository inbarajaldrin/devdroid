import Foundation

@main struct InboxFixture {
    static func check(_ value: @autoclosure () throws -> Bool) throws {
        let result = try value()
        precondition(result)
    }
    @MainActor static func main() async throws {
        let args = CommandLine.arguments
        let mode = args[1]
        let root = URL(fileURLWithPath: args[2])
        let inbox = ShareInbox(directory: root.appendingPathComponent("group/IncomingLinks"))
        let journal = root.appendingPathComponent("private")
        let url = args.count > 3 ? args[3] : "https://jobs.example.org/original?job=1"
        if mode == "enqueue" {
            do { print(try inbox.enqueue(url).id) } catch { print(error.localizedDescription); exit(2) }
            return
        }
        if mode == "provider" {
            let provider = NSItemProvider(object: URL(string: url)! as NSURL)
            let loaded = try await ShareURLProvider.load([provider])
            try check(loaded == url)
            for providers in [[], [provider, provider], [NSItemProvider(object: "Not a URL" as NSString)],
                              [NSItemProvider(object: URL(fileURLWithPath: "/tmp/not-a-job") as NSURL)]] {
                do { _ = try await ShareURLProvider.load(providers); fatalError("accepted unsupported provider") }
                catch {}
            }
            try check(try inbox.pending().isEmpty) // Loading a URL is not Post.
            print("provider passed"); return
        }
        if mode == "post-failure" {
            try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
            try Data("not a container".utf8).write(to: root.appendingPathComponent("group"))
            do { _ = try inbox.enqueue(url); fatalError("acknowledged failed Post") } catch {}
            print("post-failure passed"); return
        }
        if mode == "storage" {
            let first = try inbox.enqueue(url)
            try check(try inbox.enqueue(url) == first)
            let second = try inbox.enqueue(url + "&second=1")
            try inbox.acknowledge(first)
            try check(try inbox.pending() == [second])
            let invalid = inbox.directory.appendingPathComponent(second.id.uuidString + ".json")
            try Data("{}".utf8).write(to: invalid)
            do { _ = try inbox.pending(); fatalError("read corrupt queue") } catch {}
            print("storage passed"); return
        }
        let record = try inbox.enqueue(url)
        let delivery = IncomingLinkDelivery()
        var pairing: String? = mode == "unpaired" ? nil : "fixture-pairing-A"
        var revision = 1
        var sends = 0
        let current = { (pairing, revision) }
        if mode == "cleanup-retry" {
            do {
                _ = try await delivery.drain(inbox: inbox, privateDirectory: journal, pairing: pairing,
                    revision: revision, current: current) { _ in
                    sends += 1
                    try FileManager.default.setAttributes([.posixPermissions: 0o500], ofItemAtPath: inbox.directory.path)
                    return Data("{\"state\":\"accepted\",\"posting_id\":\"durable-ack\"}".utf8)
                }
                fatalError("removed unwritable queue")
            } catch {}
            try FileManager.default.setAttributes([.posixPermissions: 0o700], ofItemAtPath: inbox.directory.path)
            let count = try await delivery.drain(inbox: inbox, privateDirectory: journal, pairing: pairing,
                revision: revision, current: current) { _ in fatalError("resent confirmed delivery") }
            try check(count == 1 && sends == 1 && (try inbox.pending()).isEmpty)
            print("cleanup-retry passed"); return
        }
        if mode == "http" || mode == "http-lost" {
            var request = URLRequest(url: URL(string: args[4])!)
            request.setValue("Bearer " + args[5], forHTTPHeaderField: "Authorization")
            let captured = request
            do {
                let count = try await delivery.drain(inbox: inbox, privateDirectory: journal, pairing: pairing,
                    revision: revision, current: current) { original in
                    let data = try await IncomingLinkHTTP.post(original, request: captured)
                    if mode == "http-lost" { throw URLError(.networkConnectionLost) }
                    return data
                }
                try check(count == 1 && (try inbox.pending()).isEmpty)
                print("delivered")
            } catch { try check(try inbox.pending() == [record]); print("held: " + error.localizedDescription) }
            return
        }
        do {
            let count = try await delivery.drain(inbox: inbox, privateDirectory: journal, pairing: pairing,
                revision: revision, current: current) { original in
                try check(original == record.url)
                sends += 1
                if mode == "lost" { throw URLError(.networkConnectionLost) }
                if mode == "switch" { pairing = "fixture-pairing-B"; revision += 1 }
                if mode == "revision" { revision += 1 }
                if mode == "malformed" { return Data("{\"state\":\"accepted\"}".utf8) }
                return Data("{\"state\":\"duplicate\",\"posting_id\":\"fixture-job\"}".utf8)
            }
            try check(mode == "success" && count == 1 && (try inbox.pending()).isEmpty)
        } catch {
            try check(mode != "success")
            try check(try inbox.pending() == [record])
            if mode == "unpaired" { try check(sends == 0) }
            if mode == "switch" {
                do {
                    _ = try await delivery.drain(inbox: inbox, privateDirectory: journal, pairing: pairing,
                        revision: revision, current: current) { _ in sends += 1; fatalError("rerouted") }
                    fatalError("lost old pairing binding")
                } catch { try check(sends == 1) }
            }
        }
        print(mode + " passed")
    }
}
