"""Python subprocesses inherit the test guard without replacing fixture homes."""
import os

if os.environ.get("DEVDROID_TEST_ROOT"):
    import isolated_home
