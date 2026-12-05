# Background phone notifications

The native shell registers with APNs and the server sends visible, generic alerts over HTTP/2. Delivery does not depend on an active WebView or foreground polling. Tapping an alert opens an existing screen; it never approves, submits or resumes an application. Current-request and final-action guards remain with the engine.

## Server entrance

The HTTP owner authenticates each request using its current pairing bearer token, then derives `principal = sha256(token.encode()).hexdigest()`. Never accept a principal from JSON. Import `PhonePush` from `tools/phone_push.py` and call:

| Authenticated route | Call |
| --- | --- |
| GET `phone/push/config` | `PhonePush(root).configuration()` |
| POST `phone/push/enroll` | `.enroll(body, principal=principal)` |
| POST `phone/push/disable` | `.disable(body['installation_id'], generation=body['generation'], principal=principal)` |

Enroll requires exactly `{version:1, installation_id:<lowercase UUID>, generation:<positive safe integer>, device_token:<hex>, topic, environment, authorization:'authorized'|'provisional'}`. Disable requires exactly `{version:1, installation_id, generation}`; the HTTP owner validates these keys before calling the method. The returned enrollment receipt is `{version:1,state:'enrolled',installation_id,generation,enrollment_id:<48 hex>}`. OS authorization is a client preference, not server-attested identity. Authentication still belongs to the bearer boundary.

Delivery calls `.deliver(event_id, kind, route, principal=principal)` with an opaque stable event ID (1–128 letters, digits, underscores or hyphens). It filters by the explicitly configured kinds and current principal. Routes are `today`, `questions`, `applied`; semantic `home` and `jobs` normalize to the existing `today` screen. There is no action URL or job ID in an alert.

This module supplies the provider and private enrollment storage. Public route wiring and Workflow notification dispatch are owned by the host integration. Installing the module alone does not schedule alerts.

## Explicit configuration and existing Apple identity

Reuse the user's existing `apple_team_id` and `bundle_id_prefix`, signing setup and app identity. Do not generate a new app identity or silently select an APNs environment. In `settings.json`, choose `phone_push` explicitly:

```json
{"phone_push":{"enabled":true,"kinds":["question","daily-summary"],"sound":false,"environment":"development","topic":"<existing bundle_id_prefix>.careerapp"}}
```

The topic must exactly match that existing prefix plus `.careerapp`. `production` is the other environment. Missing `phone_push` means `not-configured`; `enabled:false` means disabled. The existing WhatsApp notification setting remains independent. Changing kinds, sound or enabled status is a user preference, not an inferred default.

The owner-only `.private/apns.json` requires exactly `team_id`, `key_id` and an absolute `private_key_path`. Team must match `apple_team_id`; key/team IDs have Apple's ten-character format. The selected existing `.p8` must be an owner-only P-256 private key. No credential discovery, provisioning or Apple account changes run here. Node's built-in crypto/http2 implementation needs no additional package.

`base/app/push-contract.json` declares the build integration consumed by `tools/build_app.py`. An enabled push build requires explicit `phone_push.environment` and a topic matching the existing app identity. The builder validates the declared contract and substitutes the chosen environment into scratch copies of `Info.plist` and the entitlement. It passes `CAREER_APNS_ENVIRONMENT=development|production` and `CODE_SIGN_ENTITLEMENTS=Resources/Push.entitlements` to the archive command, retaining the existing team, bundle prefix and export team. Installed source templates stay unchanged. Missing/disabled push config selects no push entitlement; both ambient push settings are removed from the command environment. No environment is defaulted and no `UIBackgroundModes` entry is added. A provider `.p8` is not needed to plan or compile the shell. App building, installing, signing, provisioning and deployment are separate reviewed cutover steps.

### Read-only build plan and receipts

`build_app.plan(root)` reads the selected configuration and published build without changing files or running tools. It returns `{version:1,configuration,build_configuration_hash,requires_build}`. Configuration contains `version`, `shell_hash`, `apple_team_id`, `bundle_id` and `phone_push`. Enabled push data includes the environment, declared build setting names and entitlement path, plus raw contract/entitlement SHA-256 digests; disabled data is exactly `{enabled:false}`. The configuration hash covers these selected inputs. Delivery kind/sound changes do not rebuild the shell.

The same plan drives build reuse. Published OTA metadata receives `build_configuration_hash`; a different team, bundle, environment, selected artifact or native source requires another reviewed build. A legacy receipt missing that hash requires one reviewed build to establish it. Missing and explicitly disabled phone preferences share the same nonpush configuration. Unsupported contracts/templates hold before Xcode, and an archive's bundle/environment mismatch holds before export/publication. Failed builds retain their reserved build numbers.

`shell_hash` retains its source-only meaning and remains compatible with existing OTA/installer receipts. The configuration digest records selected build data, not an installed entitlement, actual provisioning, APNs connectivity or OS delivery. A new published build still requires its own installer receipt. Rebuild/health consumers can use `plan(root).requires_build` alongside the existing source/build installation checks; wiring that into health routes belongs to the host. Existing `screens.readiness` alone checks source and installed build, so it cannot detect a settings-only configuration change before the replacement is built. No health route or installer is changed by this integration.

The focused command-capture fixtures run with injected Xcode processes only:

```sh
/tmp/career-day-test-venv/bin/python -m pytest -q plugins/career/tools/test_build_app.py --tb=short
```

They inspect the real generated argv, scratch substitutions, source-template preservation, identity/export options, legacy/configuration invalidation and compatibility with installer receipts. They do not run Xcode, provision, install or contact Apple. The existing export/signing policy is preserved; a later actual cutover must inspect the resulting signed entitlements and provisioning profile before claiming either APNs environment works on a phone.

## Enrollment and navigation

Only the shell's **Enable notifications** menu prompts for permission and creates a push opt-in. It first checks the authenticated HTTPS configuration and actual bundle ID/environment. Launch/foreground refresh renews APNs registration only for an already opted-in pairing. The APNs device token is forwarded to the server and is never cached on the phone. Pairing bearer and local installation/preference state use the existing device-only Keychain.

A durable local generation advances before each enroll or disable request. The server retains disabled tombstones, rejects older generations and permits equal-generation enroll only when identical. Disable advances the generation before server revocation; a late older enrollment cannot re-enable it. A renewed token changes enrollment identity; identical-token renewal preserves it. Preferences and enrollment identity are bound to the pairing fingerprint. HTTPS enrollment rejects redirects, so a paired endpoint cannot forward the bearer or device token elsewhere.

The native APNs callback synchronously persists its generation and clears the previous enrollment ID before scheduling async OS or network work. The shared registration helper checks that exact intent before enrollment and after its response. An older callback cannot acquire a newer generation by returning from an OS settings read later. Only a matching successful response restores an enrollment ID; an unconfirmed rotation holds all notification taps until registration is acknowledged. Device tokens remain transient callback data.

The app delegate installs the notification delegate at launch, before notification responses arrive. A valid default tap is accepted only for the opted-in current pairing's enrollment ID and one of the fixed routes. The payload contains a generic visible alert and `{career:{version:1,route,enrollment_id}}`; there are no custom approval actions, background fetches, application fields, names, CV details, event IDs or approval digests. Foreground presentation respects payload sound. The former foreground questions poll/local-alert loop is removed.

**Disable notifications** stops registration locally, clears delivered/pending alerts and asks the authenticated server to revoke. An unavailable old server produces an explicit unconfirmed-revocation message. Forget/re-pair asks to revoke the old enrollment first. APNs alerts already queued before revocation can still appear; their text is generic, and a stale enrollment tap is refused. OS Focus, permissions, device connectivity and APNs delivery policy can delay or suppress alerts.

## Durable provider boundary

Private records live under `.private/phone-push`: an owner-only registry, per-event journals, lock and cached provider JWT. There are at most 64 installation records, 16 active devices per principal and 10,000 event journals; exhaustion requires explicit archival. Registry/token symlinks, unsafe ownership/modes and malformed private state hold without dispatch.

The service fsyncs an event's `attempting` rows before spawning the provider. A retained event is never automatically dispatched twice, including process timeout, crash, HTTP/2 reset or missing/mismatched APNs acknowledgment. Such outcomes are `unconfirmed`, not delivered. An accepted response requires HTTP 200 and the matching `apns-id`. Rejected tokens are retired only when their token hash still matches. Reusing an event ID with another route/kind holds. A new logical notification needs its own stable ID; callers must not manufacture retry IDs for an uncertain event.

The provider uses certificate-validated TLS and HTTP/2 to the fixed Apple sandbox or production host. It creates an ES256/P1363 JWT for the configured team/key, verifies a private cached token before reuse, and renews after 50 minutes. Up to four bounded streams dispatch concurrently; there are no automatic provider retries. Payload text is fixed, priority is 5 and expiration is one hour. Credentials and tokens travel via stdin, never argv or public delivery reports. APNs acceptance proves provider acceptance only, not delivery to a device.

## Fixture proof and limits

```sh
/tmp/career-day-test-venv/bin/python -m pytest -q plugins/career/tools/test_phone_push.py plugins/career/tools/test_phone_native.py --tb=short
```

`fixtures/phone-push/provider.mjs` substitutes only the transport connection with a synthetic local TLS HTTP/2 endpoint. It imports the actual provider, verifies the ES256 signature and observes the actual headers/body. Tests cover acceptance, multiple devices, token rotation, uncertain/lost replies, disabled tombstones, private-state refusal and no same-event replay. No Apple endpoint is contacted.

Native tests compile and run the shared Swift models and actual registration helper on the host, and strictly typecheck all iOS sources against the simulator SDK. Controlled async continuations cover reversed authorization returns, reversed enrollment replies, lost/malformed replies and mismatched reply generations. They do not build/sign an app, boot a simulator, install a shell or request OS permission. `generic.apns` is a synthetic payload fixture for a separately authorized installed-shell simulator check; its enrollment ID must match that fixture shell. Real OS background presentation, cold-launch response delivery, actual provisioning and physical-device APNs delivery remain unproved here. No live delivery or deployment is claimed.

## Apple references

- [Registering your app with APNs](https://developer.apple.com/documentation/usernotifications/registering-your-app-with-apns): fresh token registration, server forwarding and avoiding local token caching.
- [Setting up a remote notification server](https://developer.apple.com/documentation/usernotifications/setting-up-a-remote-notification-server): provider responsibilities.
- [Sending notification requests to APNs](https://developer.apple.com/documentation/usernotifications/sending-notification-requests-to-apns): HTTP/2 headers, environment, priority and response semantics.
- [Establishing a token-based connection to APNs](https://developer.apple.com/documentation/usernotifications/establishing-a-token-based-connection-to-apns): ES256 authentication and token lifetime.
- [UNUserNotificationCenterDelegate](https://developer.apple.com/documentation/usernotifications/unusernotificationcenterdelegate): notification presentation and user-response handling.
- [Build settings reference](https://developer.apple.com/documentation/xcode/build-settings-reference): `CODE_SIGN_ENTITLEMENTS` selects the entitlement file; `DEVELOPMENT_TEAM` selects the existing signing team.
