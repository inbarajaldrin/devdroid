# Incoming iPhone job links

Career’s incoming Share Extension accepts one URL supplied by an actual `NSItemProvider`. The person sees the URL and taps **Post**. Post writes a durable URL record into the App Group before completing the extension request. Cancel and merely loading a provider do not enqueue anything. The extension has no pairing, network client, token access, or host-launch mechanism. Open Career afterward to import saved links.

On connection and foreground entry, the host reads the outbox and sends the original URL through its existing authenticated client:

```json
{"url":"https://jobs.example.org/original?role=42","channel":"forwarded"}
```

The endpoint is the existing `POST /api/intake` (also mounted under `/web/api`). Only `accepted` or `duplicate` with a nonempty `posting_id` acknowledges delivery. Lost replies retain the original URL for retry; server URL deduplication resolves the same posting even if a later public redirect changes. The local UUID identifies a queue item, not an application request. No fill, approval or submit request is issued.

The `forwarded` channel must already be enabled. Offline delivery, absent pairing, rejected authentication, a disabled channel, and malformed acknowledgements leave the item saved and show a message in the existing host presentation. No channel is enabled automatically. A host-private journal binds each attempted item to its pairing before network I/O. Pairing identity and revision are checked again after the await; pending work is never silently reassigned to another server. Reconnect the original pairing to resolve such a hold. Confirmed delivery is journaled before the exact queue record is removed, so cleanup failures do not resend acknowledged work.

## Selected build data

Sharing is off when `phone_share` is absent or has `enabled:false`. Host-only builds need no group and generate no extension target or embed dependency. To select sharing, workspace settings must explicitly contain:

```json
{
  "apple_team_id":"YOURTEAMID",
  "bundle_id_prefix":"org.yourcompany",
  "phone_share":{
    "enabled":true,
    "app_group_id":"group.org.yourcompany.careerapp"
  }
}
```

This is a review packet, not a provisioning operation. Before a later authorized signed build, review the existing team, host `org.yourcompany.careerapp`, extension `org.yourcompany.careerapp.share`, and registered App Group membership for both App IDs. Selecting or deriving these strings does not establish an Apple account capability or container access.

The checked-in project remains host-only. The builder adds `Sources/ShareExtension/project.yml` as an XcodeGen include **only in detached scratch source and only when sharing is selected**. XcodeGen’s documented additive merge supplies the extension target and the host’s embedded target dependency together. The host target receives composed optional APNs plus App Group entitlements. The extension receives only its App Group entitlement, with extension-safe APIs enabled. Neither target gets a new Keychain access group. An archive-wide entitlement override is never used. Ambient entitlement and App Group variables are removed.

All extension, shared Swift and resource templates live under the existing shell hash roots. `shell_hash` remains source-only. `build_app.plan(root)` additionally binds selected targets, groups, entitlement data and raw template hashes into `build_configuration_hash`. The source templates are preserved. Base and example copies share these artifacts; their respective shell/client hooks retain their existing UI.

`screens.readiness(root, require_phone=...)` retains its public arguments and existing fields, and adds `build_configuration_hash`, `configuration_changed`, and `build_configuration_error`. With configured native identity or selected features, phone readiness requires the published configuration hash to match the pure plan, plus the existing matching installed source/build receipt. Enabling sharing with unchanged source therefore invalidates an installed host-only build immediately. Rebuilding alone is insufficient until the new build’s installer receipt matches. Invalid or partial native configuration holds only phone readiness; `require_phone=False` can still be ready for the web. Legacy host-only receipts without a configuration hash remain compatible only while no native identity or enabled feature is configured.

## Bounded verification

```sh
/tmp/career-day-test-venv/bin/python -m pytest -q \
  plugins/career/tools/test_incoming_share.py \
  plugins/career/tools/test_build_app.py \
  plugins/career/tools/test_screens.py \
  plugins/career/tools/test_phone_native.py \
  plugins/career/tools/test_phone_push.py \
  plugins/career/tools/test_phone_deploy.py \
  plugins/career/tools/test_phone_delivery.py --tb=short
```

The Swift fixture compiles and runs the actual Foundation queue/provider/delivery code. It exercises concurrent processes, URL validation, failed Post, pairing changes, lost replies and durable acknowledgement cleanup. Actual temporary HTTP listeners execute the production intake route with only public link fetching injected. Tests inspect conditional scratch specs, separate entitlements, configuration invalidation and legacy compatibility. iOS sources are SDK-typechecked with deployment target iOS 17, including `-application-extension` for extension sources. XcodeGen and Xcode build/export processes are replaced at their external process boundary; no actual generation, app build, signing, installation, provisioning, device access or Apple service is performed.

These proofs do not establish Share Sheet presentation, signed App Group access, installed extension discovery or a device import. Those require a separately authorized build/install and actual Safari Share Sheet → Post → next Career foreground → server Listings walkthrough, including offline and app-termination cases. No such OS or device claim follows from a configuration hash or SDK typecheck.

## Official references

- [Configuring App Groups](https://developer.apple.com/documentation/xcode/configuring-app-groups): registration and shared container access.
- [Share Extension setup](https://developer.apple.com/documentation/foundation/supporting-suggestions-in-your-app-s-share-extension): current setup reference links to Apple’s extension guide.
- [URL activation limit](https://developer.apple.com/documentation/bundleresources/information-property-list/nsextension/nsextensionattributes/nsextensionactivationrule/nsextensionactivationsupportsweburlwithmaxcount): URL-only activation rule.
- [Typed provider loading](https://developer.apple.com/documentation/foundation/nsitemprovider/loadobject(ofclass:completionhandler:)-6pysm): asynchronous URL object loading.
- [Extension completion](https://developer.apple.com/documentation/foundation/nsextensioncontext/completerequest(returningitems:completionhandler:)): complete after persistence, not before.
- [Extension URL opening](https://developer.apple.com/documentation/foundation/nsextensioncontext/open(_:completionhandler:)): extension-point support is limited; this implementation does not launch its host.
- [File coordination](https://developer.apple.com/documentation/foundation/nsfilecoordinator): coordinated cross-process file operations.
- [XcodeGen ProjectSpec](https://github.com/yonaskolb/XcodeGen/blob/master/Docs/ProjectSpec.md): includes, additive merging and embedded target dependencies. Build fixtures inspect this selected spec; actual generation remains unperformed.
