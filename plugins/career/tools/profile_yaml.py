"""Write a whole new profile.yml value while keeping the file's comments and order.

The user's profile.yml carries notes (header comments, inline `# confirmed ...` remarks)
that a plain `yaml.safe_dump` would erase. `rewrite` compares the stored value with the new
one and edits only the lines of the values that changed: a changed scalar keeps its line's
comment, a new key is added at the end of its mapping, a removed key loses only its own
lines. Anything the line editor cannot express (a list that grew, a value that changed
type, an anchor) is rewritten for that one key only. The result is always checked by
parsing it again; if it does not read back as exactly the new value, the whole file is
dumped plainly instead, so a save is never wrong, only less tidy.
"""
import json
import re

import yaml


class _Unsupported(Exception):
    pass


class _Dumper(yaml.SafeDumper):
    """Indent block sequences under their key, as profile.yml is written by hand."""

    def increase_indent(self, flow=False, indentless=False):
        return super().increase_indent(flow, False)


def _text_style(dumper, value):
    if '\n' in value:
        return dumper.represent_scalar('tag:yaml.org,2002:str', value, style='|')
    return dumper.represent_str(value)


_Dumper.add_representer(str, _text_style)


def dump(value, *, flow=False):
    return yaml.dump(value, Dumper=_Dumper, sort_keys=False, allow_unicode=True,
                     default_flow_style=flow, width=10 ** 9)


def _helpers():
    import questions
    return questions


def _trim(lines, start, end):
    """Drop trailing comment and blank lines: they introduce whatever follows."""
    q = _helpers()
    while end > start and not q._content(lines[end - 1]):
        end -= 1
    return end


def _span(lines, parts):
    """Where the value at `parts` sits: its line, the column its text starts at, and the
    following lines that belong to it."""
    q = _helpers()
    if not parts:
        raise _Unsupported()
    if parts[-1].isdigit():
        items = _items(lines, parts[:-1])
        k = int(parts[-1])
        if k >= len(items):
            raise _Unsupported()
        i, ind, end = items[k]
        return dict(line=i, indent=ind, item=True, col=ind + 2, start=i + 1, end=_trim(lines, i + 1, end))
    try:
        loc = q._locate(lines, parts)
    except q.AskError as error:
        raise _Unsupported() from error
    if loc[0] != 'found':
        raise _Unsupported()
    _, i, child, bstart, bend = loc
    found = q._key_at(lines[i])
    if not found or found[1] != parts[-1]:
        raise _Unsupported()
    return dict(line=i, indent=child, item=False, key=parts[-1], col=found[2], start=bstart, end=_trim(lines, bstart, bend))


def _items(lines, parts):
    """Block sequence items under `parts`: (line, dash column, end) each."""
    q = _helpers()
    if parts:
        where = _span(lines, parts)
        start, end = where['start'], where['end']
    else:
        start, end = 0, len(lines)
    first = next((i for i in range(start, end) if q._content(lines[i])), None)
    if first is None or not lines[first].lstrip().startswith('- '):
        raise _Unsupported()
    ind = len(lines[first]) - len(lines[first].lstrip(' '))
    rows = [i for i in range(start, end) if q._content(lines[i]) and lines[i].lstrip().startswith('- ')
            and len(lines[i]) - len(lines[i].lstrip(' ')) == ind]
    return [(row, ind, rows[n + 1] if n + 1 < len(rows) else end) for n, row in enumerate(rows)]


def _trailing(rest):
    """The comment after a value's text (with its spacing), and whether the value was flow style."""
    q = _helpers()
    body = rest.lstrip()
    lead = len(rest) - len(body)
    if not body or body.startswith('#'):
        return rest, False
    if body[0] in '&*!':
        raise _Unsupported()
    if body[0] in '{[':
        return rest[lead + q._scan_flow(body):], True
    m = re.match(r'[|>][-+0-9]*', body)
    if m:
        return rest[lead + m.end():], False
    return rest[lead + q._scan_scalar(body):], False


def _flow(value, quoted):
    """One-line `{...}` / `[...]` text, double-quoting strings when the file did."""
    if isinstance(value, dict):
        return '{' + ', '.join(_flow(k, False) + ': ' + _flow(v, quoted) for k, v in value.items()) + '}'
    if isinstance(value, list):
        return '[' + ', '.join(_flow(v, quoted) for v in value) + ']'
    if isinstance(value, str) and quoted:
        return json.dumps(value, ensure_ascii=False)
    return dump([value], flow=True).strip()[1:-1]


def _replace(lines, parts, value):
    where = _span(lines, parts)
    i = where['line']
    line = lines[i]
    trailing, flow = _trailing(line[where['col']:])
    flow = flow and isinstance(value, (dict, list)) and bool(value)
    quoted = '"' in line[where['col']:len(line) - len(trailing)]
    if where['item']:
        rendered = dump([value], flow=False).rstrip('\n').split('\n')
        if flow:
            rendered = ['- ' + _flow(value, quoted)]
        head, first = ' ' * where['indent'], rendered[0]
    else:
        key = where['key']
        rendered = dump({key: value}, flow=False).rstrip('\n').split('\n')
        if flow:
            rendered = [key + ': ' + _flow(value, quoted)]
        if not rendered[0].startswith(key + ':'):
            raise _Unsupported()
        head, first = line[:where['col']], rendered[0][len(key) + 1:]
    # Nested lines are dumped relative to the key (or dash) column.
    prefix = ' ' * where['indent']
    if trailing.strip() and first.strip():
        # Keep an aligned comment in its column where the new value leaves room.
        comment = trailing.lstrip()
        trailing = ' ' * max(1, len(line) - len(comment) - len(head + first)) + comment
    lines[i] = head + first + (trailing if trailing.strip() else '')
    lines[where['start']:where['end']] = [prefix + row if row else row for row in rendered[1:]]


def _delete(lines, parts):
    q = _helpers()
    where = _span(lines, parts)
    i = where['line']
    if where['item']:
        del lines[i:where['end']]
        return
    if lines[i].lstrip().startswith('- '):
        # The item's first key sits on the dash line: its next key takes the dash.
        after = next((j for j in range(where['end'], len(lines)) if q._content(lines[j])), None)
        found = q._key_at(lines[after]) if after is not None else None
        if not found or found[0] != where['indent'] or lines[after].lstrip().startswith('- '):
            raise _Unsupported()
        dash = len(lines[i]) - len(lines[i].lstrip(' '))
        lines[after] = ' ' * dash + '- ' + lines[after][where['indent']:]
        del lines[i:after]
        return
    del lines[i:where['end']]


def _append(lines, parts, value):
    items = _items(lines, parts)
    _, ind, end = items[-1]
    end = _trim(lines, items[-1][0] + 1, end)
    rendered = dump([value]).rstrip('\n').split('\n')
    lines[end:end] = [' ' * ind + row if row else row for row in rendered]


def _add(lines, parts, key, value):
    q = _helpers()
    if not re.fullmatch(r'[A-Za-z0-9_]+', str(key)) or str(key).isdigit():
        raise _Unsupported()
    if parts:
        where = _span(lines, parts)
        start, end = where['start'], where['end']
        if where['item']:
            # `- key: value` items carry their first key on the dash line.
            start = where['line']
            indent = where['col']
        else:
            first = next((j for j in range(start, end) if q._content(lines[j])), None)
            if first is None or q._key_at(lines[first]) is None:
                raise _Unsupported()
            indent = q._key_at(lines[first])[0]
    else:
        start, end, indent = 0, _trim(lines, 0, len(lines)), 0
    last = max((j for j in range(start, end) if q._content(lines[j])), default=None)
    if last is None:
        raise _Unsupported()
    rendered = dump({key: value}).rstrip('\n').split('\n')
    lines[last + 1:last + 1] = [' ' * indent + row if row else row for row in rendered]


def _changes(old, new, path):
    """Smallest edits from old to new: set, add (a key), append (an item) and del."""
    if old == new and type(old) is type(new):
        return []
    if isinstance(old, dict) and isinstance(new, dict) and old and new:
        out = [('del', path + [str(k)]) for k in old if k not in new]
        for key, value in new.items():
            if key in old:
                out += _changes(old[key], value, path + [str(key)])
        out += [('add', path, key, value) for key, value in new.items() if key not in old]
        return out
    if isinstance(old, list) and isinstance(new, list) and old and new:
        out = []
        for n, (a, b) in enumerate(zip(old, new)):
            out += _changes(a, b, path + [str(n)])
        # Trailing items go last to first, so earlier positions stay valid.
        out += [('del', path + [str(n)]) for n in range(len(old) - 1, len(new) - 1, -1)]
        out += [('append', path, value) for value in new[len(old):]]
        return out
    return [('set', path, new)]


def _at(data, parts):
    for part in parts:
        data = data[int(part)] if isinstance(data, list) else data[next(k for k in data if str(k) == part)]
    return data


def rewrite(text, new):
    """Text for profile.yml holding `new`, editing only what changed in `text`."""
    try:
        old = yaml.safe_load(text) if text and text.strip() else None
    except yaml.YAMLError:
        old = None
    if not isinstance(old, dict) or not isinstance(new, dict) or not old or not new:
        return dump(new)
    lines = text.split('\n')
    for change in _changes(old, new, []):
        try:
            if any(not re.fullmatch(r'[A-Za-z0-9_]+', part) for part in change[1]):
                raise _Unsupported()
            if change[0] == 'set':
                _replace(lines, change[1], change[2])
            elif change[0] == 'add':
                _add(lines, change[1], change[2], change[3])
            elif change[0] == 'append':
                _append(lines, change[1], change[2])
            else:
                _delete(lines, change[1])
            continue
        except (_Unsupported, ValueError, IndexError):
            pass
        # Rewrite the nearest enclosing key that the editor can address.
        parent = change[1] if change[0] in ('add', 'append') else change[1][:-1]
        done = False
        while parent:
            try:
                if any(not re.fullmatch(r'[A-Za-z0-9_]+', part) for part in parent):
                    raise _Unsupported()
                _replace(lines, parent, _at(new, parent))
                done = True
                break
            except (_Unsupported, ValueError, IndexError, StopIteration, KeyError):
                parent = parent[:-1]
        if not done:
            return dump(new)
    result = '\n'.join(lines)
    try:
        if yaml.safe_load(result) == new:
            return result
    except yaml.YAMLError:
        pass
    return dump(new)
