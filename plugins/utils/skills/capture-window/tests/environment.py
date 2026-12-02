"""Loaded by unittest discovery and direct test modules before capture imports."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[5] / 'test-support'))
import isolated_home
