"""Keep history queries and subprocess caches in a disposable home."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[5] / 'test-support'))
import isolated_home
