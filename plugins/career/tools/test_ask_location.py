"""Career ships its own synchronized reader, without another plugin import."""
from pathlib import Path


def test_ask_reader_matches_shared_source():
    reader = Path(__file__).with_name('ask_location.py')
    assert reader.read_bytes() == (reader.parents[3] / 'shared/ask_location.py').read_bytes()
