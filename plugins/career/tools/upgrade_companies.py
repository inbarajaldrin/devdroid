"""Convert company metadata once, preserving unresolved structure for your agent."""
import argparse
import copy
import json
from pathlib import Path

import yaml

from runtime import Refused, assert_writable, write_text


def convert(config, templates=None):
    result = copy.deepcopy(config)
    for company in result.get('companies', []):
        pending = company.get('feed_recipe')
        legacy = (pending.get('legacy') or {}) if isinstance(pending,dict) and pending.get('needs_mapping') else {}
        if 'ats' not in company and 'board' not in company and not legacy:
            continue
        legacy.update({key: company.pop(key) for key in ('ats', 'board') if key in company})
        company.setdefault('login', company.pop('sign_in_site', None))
        if 'feed_recipe' not in company or legacy and isinstance(pending,dict) and pending.get('needs_mapping'):
            recipe = company.pop('feed', None)
            template = (templates or {}).get(legacy.get('ats'))
            if template and not recipe:
                values = {**company, **legacy}
                for value in company.values():
                    if isinstance(value, dict):
                        values.update(value)
                def render(value):
                    if isinstance(value, str):
                        return value.format_map(values)
                    if isinstance(value, dict):
                        return {k: render(v) for k, v in value.items()}
                    if isinstance(value, list):
                        return [render(v) for v in value]
                    return value
                try:
                    recipe = render(template)
                except KeyError as error:
                    raise Refused('COMPANY_UPGRADE', 'A workspace recipe needs a value absent from this company.') from error
            company['feed_recipe'] = recipe or {'needs_mapping': True, 'legacy': legacy,
                'url': company.get('careers_url')}
        company.setdefault('page_script', None)
    return result


def upgrade(path, templates=None):
    path = Path(path)
    assert_writable(path)
    before = path.read_text()
    config = yaml.safe_load(before) or {}
    after = convert(config, templates)
    if after == config:
        return False
    backup = path.with_suffix(path.suffix + '.before-core')
    if not backup.exists():
        with backup.open('x') as stream:stream.write(before)
        backup.chmod(0o600)
    write_text(path, yaml.safe_dump(after, sort_keys=False))
    return True


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('companies', type=Path)
    parser.add_argument('--templates', type=Path)
    args = parser.parse_args()
    templates = json.loads(args.templates.read_text()) if args.templates else None
    print(json.dumps({'changed': upgrade(args.companies, templates)}))
