"""Read common profile facts from extracted CV text, with no model.

read_facts(text, source_sha256) returns the same proposal rows as the drafter's
cv-profile task: [{path, value, evidence: [{quote, source_sha256}]}]. Every quote
is an exact substring of the extracted text. The rows are suggestions only; the
person confirms them in setup's profile step. What a plain reading cannot settle
(descriptions, skills, work permission) is left to the person or their agent.
"""
from __future__ import annotations

import re

MONTHS = {name: index for index, names in enumerate((
    ('january', 'jan'), ('february', 'feb'), ('march', 'mar'), ('april', 'apr'), ('may',),
    ('june', 'jun'), ('july', 'jul'), ('august', 'aug'), ('september', 'sep', 'sept'),
    ('october', 'oct'), ('november', 'nov'), ('december', 'dec')), start=1) for name in names}
_MONTH = r'(?:' + '|'.join(sorted(MONTHS, key=len, reverse=True)) + r')\.?'
_POINT = r'(?:' + _MONTH + r'\s+\d{4}|\d{1,2}/\d{4}|\d{4}-\d{2}|\d{4})'
DATE_RANGE = re.compile(r'(?i)\b(' + _POINT + r')\s*(?:-|–|—|to)\s*(' + _POINT + r'|present|current|now|ongoing)\b')
EMAIL = re.compile(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}')
PHONE = re.compile(r'(?<![\w/])\+?\d[\d ().-]{7,}\d(?![\w/])')
GPA = re.compile(r'(?i)\b(?:c?gpa|cgpa|grade point average)\s*[:\-]?\s*(\d+(?:\.\d+)?)\s*(?:/|out of)\s*(\d+(?:\.\d+)?)')
LINKS = (('linkedin', re.compile(r'(?i)(?:https?://)?(?:[a-z]{2,3}\.)?linkedin\.com/in/[A-Za-z0-9_%-]+/?')),
         ('github', re.compile(r'(?i)(?:https?://)?(?:www\.)?github\.com/[A-Za-z0-9_-]+/?')))
WEBSITE = re.compile(r'(?i)(?:portfolio|website|web|homepage|site)\s*:\s*((?:https?://)?[a-z0-9.-]+\.[a-z]{2,}(?:/[^\s]*)?)')
DEGREE = re.compile(r'(?i)\b(ph\.?\s?d|doctor(?:ate)?|master|bachelor|m\.?\s?s\.?c?|b\.?\s?s\.?c?|b\.?\s?a|m\.?\s?a|mba|'
                    r'b\.?\s?tech|m\.?\s?tech|b\.?\s?e\.?|m\.?\s?eng|b\.?\s?eng|associate|diploma|certificate)\b')
SCHOOL = re.compile(r'(?i)\b(university|universit[äé]t|institute|college|school|academy|polytechnic|iit|mit)\b')
EDUCATION = re.compile(r'(?i)^(education|academic background|academics|qualifications)$')
EXPERIENCE = re.compile(r'(?i)^((professional|work|research|relevant|industry)\s+)?(experience|employment|work history|positions?)$')
HEADING = re.compile(r'^[A-Z][A-Za-z&/,\' -]{2,40}$')
LOCATION = re.compile(r'\b([A-Z][a-z]+(?: [A-Z][a-z]+)*),\s+([A-Z]{2})(?:\s+\d{5})?\b')


def _cells(text):
    """Split layout lines on tabs or wide gaps so dates and titles become separate cells."""
    rows = []
    for line in text.splitlines():
        for cell in re.split(r'\t+| {3,}', line):
            if cell.strip():
                rows.append(cell.strip())
    return rows


def _point(value, *, end=False):
    value = value.strip().lower().rstrip('.')
    if value in ('present', 'current', 'now', 'ongoing'):
        return None
    match = re.fullmatch(r'([a-z]+)\.?\s+(\d{4})', value)
    if match and match.group(1) in MONTHS:
        return f'{match.group(2)}-{MONTHS[match.group(1)]:02d}'
    match = re.fullmatch(r'(\d{1,2})/(\d{4})', value)
    if match and 1 <= int(match.group(1)) <= 12:
        return f'{match.group(2)}-{int(match.group(1)):02d}'
    match = re.fullmatch(r'(\d{4})-(\d{2})', value)
    if match:
        return value
    return value if re.fullmatch(r'\d{4}', value) else None


def _heading(cell):
    return bool(HEADING.match(cell)) and len(cell.split()) <= 4 and not DATE_RANGE.search(cell) and not cell.endswith('.')


def _sections(cells):
    """Map a recognised section name to its cells; unknown headings end a section."""
    sections, current = {}, None
    for cell in cells:
        if _heading(cell) and (EDUCATION.match(cell) or EXPERIENCE.match(cell)):
            current = 'education' if EDUCATION.match(cell) else 'experience'
            sections.setdefault(current, [])
            continue
        if current and _heading(cell) and (cell.lower() in KNOWN_HEADINGS or cell.lower().endswith(TRAILING_HEADINGS)):
            current = None
            continue
        if current:
            sections[current].append(cell)
    return sections


KNOWN_HEADINGS = {
    'skills', 'technical skills', 'professional skills', 'projects', 'publications', 'awards', 'honors',
    'honors and awards', 'certifications', 'leadership', 'activities', 'volunteering', 'volunteer experience',
    'interests', 'languages', 'summary', 'profile', 'objective', 'references', 'teaching', 'service',
    'research projects', 'robotics projects', 'earlier engineering projects', 'patents', 'courses', 'coursework',
}
TRAILING_HEADINGS = (' projects', ' skills', ' awards', ' publications', ' activities', ' certifications', ' interests')
ROLE_WORDS = re.compile(r'(?i)\b(assistant|engineer|intern|developer|manager|scientist|researcher|analyst|lead|'
                        r'director|consultant|fellow|associate|officer|designer|technician|specialist|teacher|'
                        r'instructor|coordinator|architect|founder|head|president|chair|volunteer)\b')


def _is_role(cell):
    return bool(ROLE_WORDS.search(cell))


def _row(rows, path, value, *quotes, source_sha256):
    if value in (None, '') or any(row['path'] == path for row in rows):
        return
    rows.append(dict(path=path, value=value, evidence=[dict(quote=quote, source_sha256=source_sha256)
                                                        for quote in dict.fromkeys(quotes) if quote]))


def _entries(cells):
    """Split a section's cells into entries anchored on date-range cells."""
    anchors = [index for index, cell in enumerate(cells) if DATE_RANGE.search(cell)]
    entries = []
    for number, index in enumerate(anchors):
        start = anchors[number - 1] + 1 if number else 0
        stop = anchors[number + 1] if number + 1 < len(anchors) else len(cells)
        entries.append((cells[index], cells[start:index], cells[index + 1:stop]))
    return entries


def _bullet(cell):
    return cell[:1] in ('-', '•', '–', '*', '◦', '▪', '●')


def read_facts(text, source_sha256):
    rows = []
    cells = _cells(text)
    head = []
    for cell in cells:
        if _heading(cell) and cell.lower() in KNOWN_HEADINGS | {'education', 'experience', 'work experience'}:
            break
        head.append(cell)
    joined = '\n'.join(text.splitlines()[:12])
    put = lambda path, value, *quotes: _row(rows, path, value, *quotes, source_sha256=source_sha256)
    # Name: the first short header cell made of words, before any contact detail.
    for cell in head[:3]:
        if (2 <= len(cell.split()) <= 5 and not EMAIL.search(cell) and not PHONE.search(cell)
                and ':' not in cell and re.fullmatch(r"[A-Za-zÀ-ÿ.' -]+", cell)):
            words = cell.split()
            put('name.full_name', cell, cell)
            put('name.first_name', words[0], cell)
            put('name.last_name', ' '.join(words[1:]), cell)
            break
    if match := EMAIL.search(joined):
        put('contact.email', match.group(0), match.group(0))
    for cell in head:
        match = PHONE.search(cell)
        if match and len(re.sub(r'\D', '', match.group(0))) >= 9 and not DATE_RANGE.search(cell):
            put('contact.phone', match.group(0).strip(), match.group(0).strip())
            break
    for name, pattern in LINKS:
        if match := pattern.search(joined):
            link = match.group(0).rstrip('/')
            put('contact.' + name, link if link.lower().startswith('http') else 'https://' + link, match.group(0))
    if match := WEBSITE.search(joined):
        link = match.group(1).rstrip('/.,;')
        put('contact.website', link if link.lower().startswith('http') else 'https://' + link, match.group(0))
    for cell in head[1:]:
        if match := LOCATION.search(cell):
            put('location.display', match.group(0), match.group(0))
            break
    sections = _sections(cells)
    for number, (dates, before, after) in enumerate(_entries(sections.get('education', []))):
        degree = next((cell for cell in reversed(before) if DEGREE.search(cell) and not _bullet(cell)), None)
        degree = degree or next((cell for cell in after[:2] if DEGREE.search(cell) and not _bullet(cell)), None)
        school = next((cell for cell in [*after[:3], *reversed(before)] if SCHOOL.search(cell) and not _bullet(cell)), None)
        found = DATE_RANGE.search(dates)
        base = f'education.{number}.'
        if school:
            put(base + 'school', school.split('  ')[0].strip(), school)
        if degree:
            title, _, field = degree.partition(' in ')
            put(base + 'degree', title.strip(), degree)
            if field.strip():
                put(base + 'field', field.strip(), degree)
        put(base + 'start', _point(found.group(1)), found.group(0))
        if (end := _point(found.group(2), end=True)) is not None:
            put(base + 'end', end, found.group(0))
        else:
            put(base + 'in_progress', True, found.group(0))
        for cell in [*after[:4], dates, *before[-2:]]:
            if match := GPA.search(cell):
                put(base + 'gpa', match.group(1), match.group(0))
                put(base + 'gpa_scale', match.group(2), match.group(0))
                break
    for number, (dates, before, after) in enumerate(_entries(sections.get('experience', []))):
        found = DATE_RANGE.search(dates)
        inline = DATE_RANGE.sub('', dates).strip(' ,|-–—')
        candidates = [cell for cell in ([inline] if inline else []) + list(reversed(before)) if not _bullet(cell)]
        title = next((cell for cell in candidates if _is_role(cell)), candidates[0] if candidates else None)
        employer = next((cell for cell in after[:2] if not _bullet(cell) and not DATE_RANGE.search(cell)), None)
        base = f'work_history.{number}.'
        if title:
            put(base + 'title', title, title)
        if employer and employer != title:
            put(base + 'employer', employer, employer)
        put(base + 'start', _point(found.group(1)), found.group(0))
        if (end := _point(found.group(2), end=True)) is not None:
            put(base + 'end', end, found.group(0))
        else:
            put(base + 'current', True, found.group(0))
    return [row for row in rows if row['evidence'] and all(proof['quote'] in text for proof in row['evidence'])]
