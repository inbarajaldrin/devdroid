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
