# Background phone notifications

The native shell registers with APNs and the server sends visible, generic alerts over HTTP/2. Delivery does not depend on an active WebView or foreground polling. Tapping an alert opens an existing screen; it never approves, submits or resumes an application. Current-request and final-action guards remain with the engine.

## In plain words

The iPhone app is a thin shell around the server's web pages. When the app is in the background, closed, or the phone has restarted, the web pages are not running, so they cannot notice anything. Instead the server tells Apple, and Apple shows the alert on the phone. This is the only way an alert reliably reaches a phone whose app is not open.

What reaches the phone:

| Moment | Kind in `phone_push.kinds` | Tap opens | When it is sent |
| --- | --- | --- | --- |
| New questions are waiting on you | `question` | Questions | As soon as an application step leaves a new open question (a missing form fact, a login choice, a stop that needs your help), or when your agent asks one |
| An application is ready to send (two taps) | `application-review` | Questions (Ready to send sits at the top) | As soon as a filled application has been read back and reviewed |
| A company replied | `mail` | Applied | When the mail check records a reply whose category you chose to hear about straight away (`mail.immediate_categories`); other replies go in the daily summary |
| The daily summary | `daily-summary` | Home | Once a day, after the scheduled run |
| An application was sent | `submission` | Applied | After a confirmed submission |

Only the kinds listed in `phone_push.kinds` are sent; the rest stay in the local outbox. A reply reaches the phone only when both its category is in `mail.immediate_categories` and `mail` is in `phone_push.kinds`. It cannot arrive sooner than the next mail check, so with mail checked once a day, a reply alert arrives at most once a day.

Every alert is titled "Job Search" and says only what kind of update it is, never a company, job, name or answer:

| Kind | Alert text |
| --- | --- |
| `question` | A question is waiting. |
| `application-review` | An application is ready to send. |
| `submission` | An application was sent. |
| `mail` | A company replied. |
| `daily-summary` | Today's summary is ready. |
| `chat` | Your agent replied. |
| any other kind | Job Search has updates. |

The text is fixed in the provider (`phone-push.mjs`); only the kind and the screen to open reach it. Tapping an alert opens that screen and nothing else. It never approves, fills or sends anything. In one-tap mode, the ready-to-send alert can arrive just before the application is sent; leave `application-review` out of the kinds if you do not want it.

### Limits you should know

- iOS decides how alerts appear. Focus modes, Notification Summary, notifications turned off for Job Search, or a phone that is off or offline can delay, group or hide them. Alerts are sent at normal priority, so Low Power Mode may hold them for a while to save battery.
- If the phone is offline, Apple keeps only the latest alert, for up to one hour, then drops it.
- After a restart, alerts arrive once the phone has been unlocked once.
- Alerts still arrive if you swipe the app away. They stop if you tap Disable notifications, turn notifications off for Job Search, or delete the app.
- The server only knows that Apple accepted an alert, not that you saw it.

### Why server alerts and not the other iOS options

| Option | What it does | Why it is not used |
| --- | --- | --- |
| Visible alerts sent by the server through Apple (chosen) | Shown by iOS even when the app is closed or the phone restarted | This is the reliable path |
| Silent background pushes | Wake the app quietly so it can fetch something | iOS limits them to a few an hour, delays them in Low Power Mode, and never delivers them to an app you swiped away |
| Background refresh (`BGAppRefreshTask`) | iOS runs the app now and then | iOS picks the time, may skip days, and never runs it after you swipe the app away |
| Alerts scheduled on the phone ahead of time | Fire at a set time | Only works for times known in advance, and a question or reply is not |

So the shell needs no background mode. It registers for alerts, and that is all. No `UIBackgroundModes` entry is added.

### What the server needs

- To send an alert, the server makes an outgoing HTTPS connection to Apple. The phone does not need to reach the server for an alert to arrive. It can be on mobile data, away from home and off the tailnet.
- The phone does need to reach the server to turn alerts on (enrollment) and to show the screen after a tap. Enrollment only works over the server's HTTPS address, so the phone must be paired with that address, not a plain `http://` one.
- The server, the mail check and the daily run must be running for anything to be sent. If the Mac is asleep or off, nothing is sent until it is back.

### Steps that need your Apple account or your phone

None of these have been done by the code in this plugin. They need your Apple account or your phone.

1. In your Apple developer account, create an APNs authentication key (a `.p8` file) for the team in `apple_team_id`, and note its ten-character Key ID. The App ID `<bundle_id_prefix>.careerapp` needs the Push Notifications capability. Xcode's automatic signing should add it during the rebuild in step 4; if the rebuild fails on signing, turn it on for that App ID in the developer account and rebuild.
2. Save the `.p8` somewhere private (owner-only, mode 600) and write `.private/apns.json` in the workspace, also mode 600: `{"team_id":"<apple_team_id>","key_id":"<Key ID>","private_key_path":"<absolute path to the .p8>"}`.
3. Add `phone_push` to `settings.json`, for example `{"enabled":true,"kinds":["question","application-review","mail"],"sound":false,"environment":"development","topic":"<bundle_id_prefix>.careerapp"}`. Use `development`: the shell is exported for development (`debugging`), which signs it for Apple's sandbox alert service. Choose the kinds you want; see the table above.
4. Run the reviewed shell rebuild (`tools/build_app.py`). It adds the push entitlement for the chosen environment and publishes the new build. Install it on the phone through the existing OTA path (the install link or `tools/phone_deploy.py`), as for any other shell update.
5. On the phone, make sure the app is paired with the server's HTTPS address, then open the gear (or Settings, iPhone connected) and tap Enable notifications, and allow them when iOS asks.
6. Send one real test alert (for example by letting a question be created), lock the phone or swipe the app away, and check that the alert appears and that tapping it opens Questions.

## Server entrance

`serve.py` authenticates each request using its current pairing bearer token, then derives `principal = sha256(Handler.token.encode()).hexdigest()`. A principal, token path or grant cannot come from JSON. Both existing listeners expose these routes under `/api` and `/web/api`:

| Authenticated route | Call |
| --- | --- |
| GET `phone/push/config` | `PhonePush(root).configuration()` |
| POST `phone/push/enroll` | `.enroll(body, principal=principal)` |
| POST `phone/push/disable` | `.disable(body['installation_id'], generation=body['generation'], principal=principal)` |

Enroll requires exactly `{version:1, installation_id:<lowercase UUID>, generation:<positive safe integer>, device_token:<hex>, topic, environment, authorization:'authorized'|'provisional'}`. Disable requires exactly `{version:1, installation_id, generation}`; the HTTP owner validates these keys before calling the method. The returned enrollment receipt is `{version:1,state:'enrolled',installation_id,generation,enrollment_id:<48 hex>}`. OS authorization is a client preference, not server-attested identity. Authentication still belongs to the bearer boundary.

Delivery calls `.deliver(event_id, kind, route, principal=principal)` with an opaque stable event ID (1–128 letters, digits, underscores or hyphens). It filters by the explicitly configured kinds and current principal. Routes are `today`, `questions`, `applied`; semantic `home` and `jobs` normalize to the existing `today` screen. There is no action URL or job ID in an alert.

`Workflow.receipt` retains the notification in the existing outbox, then attempts phone and WhatsApp independently according to their separate settings. Installing the module does not enable either channel or create a new schedule. Existing question, application review, mail reply and submission events carry explicit kinds; the daily summary uses `daily-summary`. `notifications.KIND_ROUTES` fixes the route per kind: `question` and `application-review` (Ready to send) go to `questions`, `mail` replies and `submission` to `applied`, `daily-summary` to `today` (Home). Chat/notice kinds route to `today` if explicitly selected. `Workflow.dispatch` sends one `question` notice when an application action leaves new open questions for that application; stop questions send their own notice and are not counted twice, and a question that was already open is not announced again.

### Current pairing token and custom server paths

`api_token.py` owns path selection, read-only token reads and authenticated path binding. Delivery chooses explicit `CAREER_TOKEN_PATH` first; otherwise it uses `.private/phone-token-path.json` when present, then the canonical workspace `.private/api_token`. A selected missing, malformed or unsafe reference/target holds; it never falls back to another pairing. Every delivery re-reads the current file bytes before deriving the principal, so token rotation filters old enrollments. No delivery code creates a token, pairing or grant.

The reference is an owner-only JSON file with exactly `{version:1,path:<absolute server-selected path>}`. Successful authenticated enroll/disable calls bind it only after verifying that the actual `serve.TOKEN_PATH` file equals `Handler.token`. A body cannot choose that path. Invalid bodies and GET requests never bind it. The reference stores no token or principal. Target/reference files must be bounded owner-only regular files without symlinks; nonregular targets hold without blocking. Explicit environment selection must agree with the server path at binding.

Server startup retains its existing canonical default (or explicit `CAREER_TOKEN_PATH`) via `api_token.path(root, server=True)`. The server's existing pairing/token creation entrance is unchanged. Binding lets later standalone receipts find a custom legacy server path without copying its secret. An enrollment whose path binding is unconfirmed can be retried with the same generation and body; enrollment itself remains idempotent. Reconcile the running server and selected token path rather than creating a replacement token.

## Explicit configuration and existing Apple identity

Reuse the user's existing `apple_team_id` and `bundle_id_prefix`, signing setup and app identity. Do not generate a new app identity or silently select an APNs environment. In `settings.json`, choose `phone_push` explicitly:

```json
{"phone_push":{"enabled":true,"kinds":["question","daily-summary"],"sound":false,"environment":"development","topic":"<existing bundle_id_prefix>.careerapp"}}
```

The topic must exactly match that existing prefix plus `.careerapp`. `production` is the other environment. Missing `phone_push` means `not-configured`; `enabled:false` means disabled. The existing WhatsApp notification setting remains independent. Changing kinds, sound or enabled status is a user preference, not an inferred default.

The owner-only `.private/apns.json` requires exactly `team_id`, `key_id` and an absolute `private_key_path`. Team must match `apple_team_id`; key/team IDs have Apple's ten-character format. The selected existing `.p8` must be an owner-only P-256 private key. No credential discovery, provisioning or Apple account changes run here. Node's built-in crypto/http2 implementation needs no additional package.

`base/app/push-contract.json` declares the build integration consumed by `tools/build_app.py`. An enabled push build requires explicit `phone_push.environment` and a topic matching the existing app identity. The builder validates the declared contract and substitutes the chosen environment into scratch copies of `Info.plist` and the entitlement. It passes the explicit `CAREER_APNS_ENVIRONMENT` to the archive command and selects `Resources/Host.entitlements` on the host target in the scratch XcodeGen spec. That file composes the selected push entitlement and optional incoming-share App Group; the share extension receives only its own App Group entitlement. No archive-wide `CODE_SIGN_ENTITLEMENTS` override reaches other targets. The existing team, bundle prefix and export team are retained. Installed source templates stay unchanged. Missing/disabled push config selects no push entitlement; both ambient push settings are removed from the command environment. No environment is defaulted and no `UIBackgroundModes` entry is added. A provider `.p8` is not needed to plan or compile the shell. App building, installing, signing, provisioning and deployment are separate reviewed cutover steps.

### Read-only build plan and receipts

`build_app.plan(root)` reads the selected configuration and published build without changing files or running tools. It returns `{version:1,configuration,build_configuration_hash,requires_build}`. Configuration contains `version`, `shell_hash`, `apple_team_id`, `bundle_id`, `phone_push`, `phone_share`, `selected_targets`, and `target_entitlements`. Enabled sharing also binds the raw share contract, project include, Info.plist and entitlement template hashes. Enabled push data includes the environment, declared build setting names and entitlement path, plus raw contract/entitlement SHA-256 digests; disabled data is exactly `{enabled:false}`. The configuration hash covers these selected inputs. Delivery kind/sound changes do not rebuild the shell.

The same plan drives build reuse. Published OTA metadata receives `build_configuration_hash`; a different team, bundle, environment, selected artifact or native source requires another reviewed build. A legacy receipt missing that hash requires one reviewed build to establish it. Missing and explicitly disabled phone preferences share the same nonpush configuration. Unsupported contracts/templates hold before Xcode, and an archive's bundle/environment mismatch holds before export/publication. Failed builds retain their reserved build numbers.

`shell_hash` retains its source-only meaning and remains compatible with existing OTA/installer receipts. The configuration digest records selected build data, not an installed entitlement, actual provisioning, APNs connectivity or OS delivery. A new published build still requires its own installer receipt. Authenticated health and readiness expose the shared pure build-plan status; readiness holds the joint switch when the selected configuration requires a rebuild. Doctor reports the same selected-data mismatch without building. `screens.readiness` compares the selected pure build configuration with the published configuration hash before accepting the existing installed source/build receipt. Invalid selected native configuration holds phone readiness while web-only readiness remains valid. Unconfigured host-only legacy receipts retain their source/build compatibility. This comparison records selected data, not actual entitlement or provisioning proof. No installer behavior is changed.

The focused command-capture fixtures run with injected Xcode processes only:

```sh
/tmp/career-day-test-venv/bin/python -m pytest -q plugins/career/tools/test_build_app.py --tb=short
```

They inspect the real generated argv, scratch substitutions, source-template preservation, identity/export options, legacy/configuration invalidation and compatibility with installer receipts. They do not run Xcode, provision, install or contact Apple. The existing export/signing policy is preserved; a later actual cutover must inspect the resulting signed entitlements and provisioning profile before claiming either APNs environment works on a phone.

## Enrollment and navigation

Only the shell's **Enable notifications** menu prompts for permission and creates a push opt-in. It first checks the authenticated HTTPS configuration and actual bundle ID/environment. Launch/foreground refresh renews APNs registration only for an already opted-in pairing. The APNs device token is forwarded to the server and is never cached on the phone. Pairing bearer and local installation/preference state use the existing device-only Keychain.

A durable local generation advances before each enroll or disable request. The server retains disabled tombstones, rejects older generations and permits equal-generation enroll only when identical. Disable advances the generation before server revocation; a late older enrollment cannot re-enable it. A renewed token changes enrollment identity; identical-token renewal preserves it. Preferences and enrollment identity are bound to the pairing fingerprint. HTTPS enrollment rejects redirects, so a paired endpoint cannot forward the bearer or device token elsewhere.

The native APNs callback synchronously persists its generation and clears the previous enrollment ID before scheduling async OS or network work. The shared registration helper checks that exact intent before enrollment and after its response. An older callback cannot acquire a newer generation by returning from an OS settings read later. Only a matching successful response restores an enrollment ID; an unconfirmed rotation holds all notification taps until registration is acknowledged. Device tokens remain transient callback data.

The app delegate installs the notification delegate at launch, before notification responses arrive. A valid default tap is accepted only for the opted-in current pairing's enrollment ID and one of the fixed routes. Every tap navigates the web view, even when it names the screen opened last, because the person may have moved elsewhere inside the web view since. The payload contains a generic visible alert and `{career:{version:1,route,enrollment_id}}`; there are no custom approval actions, background fetches, application fields, names, CV details, event IDs or approval digests. Foreground presentation respects payload sound. The former foreground questions poll/local-alert loop is removed.

**Disable notifications** stops registration locally, clears delivered/pending alerts and asks the authenticated server to revoke. An unavailable old server produces an explicit unconfirmed-revocation message. Forget/re-pair asks to revoke the old enrollment first. APNs alerts already queued before revocation can still appear; their text is generic, and a stale enrollment tap is refused. OS Focus, permissions, device connectivity and APNs delivery policy can delay or suppress alerts.

## Durable provider boundary

Private records live under `.private/phone-push`: an owner-only registry, per-event journals, lock and cached provider JWT. There are at most 64 installation records, 16 active devices per principal and 10,000 event journals; exhaustion requires explicit archival. Registry/token symlinks, unsafe ownership/modes and malformed private state hold without dispatch.

The service fsyncs an event's `attempting` rows before spawning the provider. A retained event is never automatically dispatched twice, including process timeout, crash, HTTP/2 reset or missing/mismatched APNs acknowledgment. Such outcomes are `unconfirmed`, not delivered. An accepted response requires HTTP 200 and the matching `apns-id`. Rejected tokens are retired only when their token hash still matches. Reusing an event ID with another route/kind holds. A new logical notification needs its own stable ID; callers must not manufacture retry IDs for an uncertain event.

Before invoking this service, `Workflow.receipt` also fsyncs its existing outbox row with a stable random `phone_event_id` and an `attempting` phone outcome. The row's legacy `state` still describes WhatsApp; its separate `phone` object describes APNs acceptance, no devices, filtering, hold or uncertainty. The notification status API retains phone issues even when WhatsApp is disabled. Phone receives only event ID, kind and fixed navigation route from the row; the private message text stays in the authenticated local outbox. There is no automatic replay path for an uncertain row.

The provider uses certificate-validated TLS and HTTP/2 to the fixed Apple sandbox or production host. It creates an ES256/P1363 JWT for the configured team/key, verifies a private cached token before reuse, and renews after 50 minutes. Up to four bounded streams dispatch concurrently; there are no automatic provider retries. Payload text is fixed, priority is 5 and expiration is one hour. Credentials and tokens travel via stdin, never argv or public delivery reports. APNs acceptance proves provider acceptance only, not delivery to a device.

## Fixture proof and limits

```sh
/tmp/career-day-test-venv/bin/python -m pytest -q plugins/career/tools/test_phone_push.py plugins/career/tools/test_phone_native.py --tb=short
/tmp/career-day-test-venv/bin/python -m pytest -q plugins/career/tools/test_phone_delivery.py plugins/career/tools/test_notifications.py --tb=short
```

`fixtures/phone-push/provider.mjs` substitutes only the transport connection with a synthetic local TLS HTTP/2 endpoint. It imports the actual provider, verifies the ES256 signature and observes the actual headers/body. Tests cover acceptance, multiple devices, token rotation, uncertain/lost replies, disabled tombstones, private-state refusal and no same-event replay. No Apple endpoint is contacted.

Public-delivery fixtures run both actual loopback HTTP listeners and the existing outbox into that provider. They check auth before enrollment, strict body keys, read-only GETs (including file identity/mtime), canonical/custom/explicit token paths, disabled WhatsApp with enabled phone, independent channel outcomes, current-principal rotation, unsafe references/targets, fixed kind routes and uncertain-event no-replay. No real server/account or external notification service is used.

Native tests compile and run the shared Swift models and actual registration helper on the host, and strictly typecheck all iOS sources against the simulator SDK. Controlled async continuations cover reversed authorization returns, reversed enrollment replies, lost/malformed replies and mismatched reply generations. They do not build/sign an app, boot a simulator, install a shell or request OS permission. `generic.apns` is a synthetic payload fixture for a separately authorized installed-shell simulator check; its enrollment ID must match that fixture shell. Real OS background presentation, cold-launch response delivery, actual provisioning and physical-device APNs delivery remain unproved here. No live delivery or deployment is claimed.

## Apple references

- [Registering your app with APNs](https://developer.apple.com/documentation/usernotifications/registering-your-app-with-apns): fresh token registration, server forwarding and avoiding local token caching.
- [Setting up a remote notification server](https://developer.apple.com/documentation/usernotifications/setting-up-a-remote-notification-server): provider responsibilities.
- [Sending notification requests to APNs](https://developer.apple.com/documentation/usernotifications/sending-notification-requests-to-apns): HTTP/2 headers, environment, priority and response semantics.
- [Establishing a token-based connection to APNs](https://developer.apple.com/documentation/usernotifications/establishing-a-token-based-connection-to-apns): ES256 authentication and token lifetime.
- [UNUserNotificationCenterDelegate](https://developer.apple.com/documentation/usernotifications/unusernotificationcenterdelegate): notification presentation and user-response handling.
- [Build settings reference](https://developer.apple.com/documentation/xcode/build-settings-reference): `CODE_SIGN_ENTITLEMENTS` selects the entitlement file; `DEVELOPMENT_TEAM` selects the existing signing team.
