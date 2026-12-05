"""Only the third-party library boundary is replaced in public-runner tests."""
import json
import os
from pathlib import Path


def scrape_jobs(**kwargs):
    fixture = json.loads(Path(os.environ['JOBSPY_FIXTURE']).read_text())
    with Path(os.environ['JOBSPY_CALLS']).open('a') as log:
        log.write(json.dumps(kwargs) + '\n')
    if fixture.get('error'):
        raise RuntimeError(fixture['error'])
    print('Fixture library diagnostic; never part of the JSON response')
    class Frame:
        def to_json(self, **options):
            assert options == {'orient': 'records', 'date_format': 'iso'}
            return json.dumps(fixture.get('rows', []))
    return Frame()
