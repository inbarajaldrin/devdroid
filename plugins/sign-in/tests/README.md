# Browser test dependencies

Plain runs discover Google Chrome in Applications on macOS, the usual Google
Chrome application directories on Windows, or on PATH on Linux. Each browser
test creates a fresh disposable profile. No personal profiles or installed
sign-in runtimes are used.

Tests that need OpenCLI install the version in `browser/versions.json` with npm
into their own temporary home. Install scripts are disabled; npm configuration
and cache files also stay there. Career's pytest browser fixture uses the same
resolver and one disposable dependency install per test session.

`SIGN_IN_TEST_CHROME` and `CAREER_TEST_CHROME` override the browser executable.
`SIGN_IN_TEST_OPENCLI` and `CAREER_TEST_OPENCLI` override the OpenCLI package
directory (the directory containing its `package.json`). The override must
contain the pinned version and its dependencies; both nested and hoisted npm
layouts work. Use a disposable install for these overrides.

Missing Chrome, npm, or an unavailable pinned package causes only the dependent
tests to skip, with the reason in the test output, including plain `pytest -q`.
npm installation failures print their error code and save a diagnostic log in
the disposable install directory. Failures after dependencies are available
remain test failures.

## Linux saved-sign-in regressions

`protection.test.mjs` runs on every platform and exercises the common launcher
with synthetic SQLite profiles. The desktop/ssh preservation and other-key
refusal cases were also run against the old launcher and failed there.

`protection-browser.test.mjs` additionally exercises installed Chrome, an owned
Xvfb, and conversion in both directions. It requires Linux with `Xvfb`,
`xdpyinfo`, `dbus-run-session` and `gnome-keyring-daemon`. Run it only with a
private D-Bus and disposable keyring, never the desktop's bus. For example,
from this checkout (the test password below is invented, not a real password):

```sh
signin_test_repo="$PWD"
signin_test_root="$(mktemp -d)"
mkdir -p "$signin_test_root/config" "$signin_test_root/data" "$signin_test_root/cache" "$signin_test_root/run"
chmod 700 "$signin_test_root" "$signin_test_root/run"
env HOME="$signin_test_root" XDG_CONFIG_HOME="$signin_test_root/config" \
  XDG_DATA_HOME="$signin_test_root/data" XDG_CACHE_HOME="$signin_test_root/cache" \
  XDG_RUNTIME_DIR="$signin_test_root/run" XDG_CURRENT_DESKTOP=GNOME \
  SIGN_IN_TEST_REPO="$signin_test_repo" dbus-run-session -- sh -eu -c '
    printf %s synthetic-test-password | gnome-keyring-daemon --unlock --components=secrets >/dev/null
    export SIGN_IN_TEST_PRIVATE_BUS="$DBUS_SESSION_BUS_ADDRESS"
    cd "$SIGN_IN_TEST_REPO"
    node --test plugins/sign-in/tests/protection-browser.test.mjs
  '
rm -rf "$signin_test_root"
```

The plain suite skips these two Linux integration cases when no private test
bus is supplied; it still runs the portable regressions. Browser fixtures block
site access and use invented cookies. Reports contain counts and protection
metadata, never cookie values. No installed login or real keyring is opened.
