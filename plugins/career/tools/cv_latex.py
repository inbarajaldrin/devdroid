"""Convert a CV (PDF, Word .docx or plain text) into an editable LaTeX source.

convert(source, *, workdir, toolchain) reads the document's layout, writes a
complete .tex built from the shipped template, and compiles it with the
selected pinned LaTeX recipe. Text from the CV is always escaped; only this
module's own fixed macros are TeX commands. Nothing is installed or downloaded.

PDF layout comes from Poppler's pdftohtml (fonts, positions, links) and
pdftoppm (to see rules under headings), found beside the pinned pdftotext.
"""
from __future__ import annotations

from collections import Counter
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import unicodedata
import xml.etree.ElementTree as ET
import zipfile

import cv_documents as cv
from runtime import CODE, Refused

TEMPLATE = CODE / 'base/cv/converted-template.tex'
PX = 1.5  # pdftohtml's default zoom: page pixels per PDF point.
BULLETS = ('- ', '• ', '– ', '◦ ', '* ', '▪ ', '● ', '· ')
KEEP = set('‘’“”–—…•·€£¥°µ×±§©®™')
TEX = {'\\': r'\textbackslash{}', '{': r'\{', '}': r'\}', '$': r'\$', '&': r'\&', '#': r'\#', '%': r'\%',
       '_': r'\_', '~': r'\textasciitilde{}', '^': r'\textasciicircum{}', '<': r'\textless{}', '>': r'\textgreater{}',
       '|': r'\textbar{}', '"': "''", 'µ': r'\textmu{}', '·': r'\textperiodcentered{}', '•': r'\textbullet{}',
       '…': r'\ldots{}', '€': r'\texteuro{}', '°': r'\textdegree{}', '×': r'\texttimes{}', '±': r'\textpm{}',
       '™': r'\texttrademark{}'}


def escape(text):
    out = []
    for char in text:
        if char in TEX:
            out.append(TEX[char])
        elif char == '\t':
            out.append(' ')
        elif 32 <= ord(char) < 127 or (' ' <= char <= 'ÿ') or char in KEEP:
            out.append(' ' if char == ' ' else char)
        else:
            plain = unicodedata.normalize('NFKD', char).encode('ascii', 'ignore').decode()
            out.append(''.join(TEX.get(c, c) for c in plain if 32 <= ord(c) < 127))
    return ''.join(out)


def _url(value):
    if not re.match(r'(?i)^(https?://|mailto:)', value or ''):
        return None
    safe = ''.join(c if re.match(r"[A-Za-z0-9:/?=.@_+\-,;!*'()]", c) else '%%%02X' % b
                   for c in value for b in ([ord(c)] if ord(c) < 128 else c.encode()))
    return safe.replace('%', r'\%')


def _run(text, style, base):
    if style.get('space'):
        return r'\hspace{%.1fpt}' % style['space'] if style['space'] >= base * 0.6 else ' '
    lead, trail = text[:len(text) - len(text.lstrip())], text[len(text.rstrip()):]
    body = escape(text.strip())
    if not body:
        return ' ' if text else ''
    if style.get('bold'):
        body = r'\textbf{' + body + '}'
    if style.get('italic'):
        body = r'\textit{' + body + '}'
    size = style.get('size')
    if size and base and abs(size - base) >= 0.6:
        body = r'{\fontsize{%.1f}{%.1f}\selectfont %s}' % (size, size * 1.2, body)
    color = style.get('color')
    if color and color.lower() not in ('#000000', '#000'):
        body = r'\textcolor[HTML]{%s}{%s}' % (color.lstrip('#').upper(), body)
    link = _url(style.get('href'))
    if link:
        body = r'\href{%s}{%s}' % (link, body)
    return (' ' if lead else '') + body + (' ' if trail else '')


def runs_tex(runs, base):
    return ''.join(_run(text, style, base) for text, style in runs).strip()


def _join(runs, more):
    """Join a wrapped line onto the previous runs, undoing hyphenation where it split a word."""
    if not runs:
        return list(more)
    if not more:
        return runs
    last, style = runs[-1]
    first = more[0][0]
    if style.get('space') or more[0][1].get('space'):
        return runs + list(more)
    if re.search(r'[a-z]-$', last) and re.match(r'[a-z]', first) and '-' not in last.split()[-1][:-1]:
        runs[-1] = (last[:-1], style)
    elif not last.endswith((' ', '-', '/')):
        runs[-1] = (last + ' ', style)
    return runs + list(more)


# ---------- reading layouts ----------

def _tool(name, near):
    """The Poppler tool beside the pinned pdftotext, pinned by its own hash."""
    path = Path(near).parent / name
    found = path if path.is_file() and os.access(path, os.X_OK) else shutil.which(name)
    if not found:
        return None
    found = str(Path(found).absolute())
    return dict(path=found, sha256=cv.file_hash(found))


def _exec(tool, argv, work, timeout=60):
    if cv.file_hash(tool['path']) != tool['sha256']:
        raise Refused('MATERIAL_TOOLCHAIN_CHANGED', 'A document tool changed while converting.')
    env = {key: value for key, value in os.environ.items() if key in ('PATH', 'LANG', 'LC_ALL', 'HOME', 'TMPDIR')}
    with (work / (Path(tool['path']).name + '.log')).open('wb') as log:
        try:
            result = subprocess.run([tool['path'], *argv], cwd=work, stdin=subprocess.DEVNULL, stdout=log,
                                    stderr=subprocess.STDOUT, timeout=timeout, check=False, env=env)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise Refused('CV_CONVERT', 'Reading the CV layout did not finish; see the log in its scratch folder.') from error
    if result.returncode:
        raise Refused('CV_CONVERT', 'Reading the CV layout failed; see the log in its scratch folder.')
    return dict(argv=[tool['path'], *argv], sha256=tool['sha256'])


def _font(spec):
    family = spec.get('family', '').split('+')[-1]
    return dict(size=round(float(spec.get('size', 0)) / PX, 1), color=spec.get('color', '#000000'),
                bold=bool(re.search(r'(?i)bold|black|heavy|semibold|demi|cmbx|-bx', family)),
                italic=bool(re.search(r'(?i)italic|oblique|cmti|cmsl|cmbxti|-it', family)))


def pdf_layout(xml):
    """Lines of styled segments with positions from pdftohtml -xml output."""
    root = ET.fromstring(xml)
    fonts, lines, pages = {}, [], []
    for page in root.iter('page'):
        number = int(page.get('number'))
        pages.append(dict(number=number, width=float(page.get('width')), height=float(page.get('height'))))
        for node in page:
            if node.tag == 'fontspec':
                fonts[node.get('id')] = _font(node)
            elif node.tag == 'text':
                text = ''.join(node.itertext())
                if not text.strip():
                    continue
                style = dict(fonts.get(node.get('font'), {}))
                if node.find('.//b') is not None:
                    style['bold'] = True
                if node.find('.//i') is not None:
                    style['italic'] = True
                link = node.find('.//a')
                if link is not None and link.get('href'):
                    style['href'] = link.get('href')
                segment = dict(left=float(node.get('left')), width=float(node.get('width')),
                               top=float(node.get('top')), height=float(node.get('height')), text=text, style=style)
                line = lines[-1] if lines and lines[-1]['page'] == number and abs(lines[-1]['top'] - segment['top']) <= 3 else None
                if line is None:
                    line = dict(page=number, top=segment['top'], segments=[])
                    lines.append(line)
                line['segments'].append(segment)
    for line in lines:
        line['segments'].sort(key=lambda s: s['left'])
    lines.sort(key=lambda l: (l['page'], l['top'], l['segments'][0]['left']))
    return dict(pages=pages, lines=lines)


def _rules(png_dir, layout, headings):
    """True for headings with a drawn horizontal rule just below them."""
    from PIL import Image
    found = set()
    for index in headings:
        line = layout['lines'][index]
        page = next(p for p in layout['pages'] if p['number'] == line['page'])
        images = sorted(png_dir.glob('page-*%d.png' % line['page']))
        if not images:
            continue
        with Image.open(images[-1]) as image:
            gray = image.convert('L')
            scale = gray.width / page['width']
            left = int(min(s['left'] for s in line['segments']) * scale)
            right = int(max(s['left'] + s['width'] for s in layout['lines'][index]['segments']) * scale)
            width = int(page['width'] * scale)
            start = int((line['top'] + line['segments'][0]['height']) * scale)
            for row in range(start, min(gray.height, start + int(14 * scale))):
                dark = sum(1 for x in range(left, width - left, 2) if gray.getpixel((x, row)) < 140)
                if dark * 2 > (width - 2 * left) * 0.6 and dark * 2 > (right - left) * 1.5:
                    found.add(index)
                    break
    return found


def pdf_blocks(layout, rules=frozenset()):
    lines = layout['lines']
    if not lines:
        raise Refused('CV_CONVERT', 'No text was found in the CV to convert.')
    chars = Counter()
    for line in lines:
        for s in line['segments']:
            chars[s['style'].get('size')] += len(s['text'])
    base = chars.most_common(1)[0][0] or 10
    width = layout['pages'][0]['width']
    margin = min(s['left'] for l in lines for s in l['segments'])
    edge = max(s['left'] + s['width'] for l in lines for s in l['segments'])
    name_size = max(s['style'].get('size', 0) for s in lines[0]['segments'])
    pitch = Counter(round(b['top'] - a['top']) for a, b in zip(lines, lines[1:]) if a['page'] == b['page'] and b['top'] > a['top'])
    normal = pitch.most_common(1)[0][0] if pitch else base * 1.2 * PX
    blocks, current, seen_heading, columns = [], None, False, []
    previous = None
    for index, line in enumerate(lines):
        segs = line['segments']
        left, right = segs[0]['left'], max(s['left'] + s['width'] for s in segs)
        size = max(s['style'].get('size', 0) for s in segs)
        text = ''.join(s['text'] for s in segs).strip()
        if re.fullmatch(r'\d{1,2}', text) and line['top'] > layout['pages'][0]['height'] * 0.9:
            continue
        gap = 0
        if previous is not None and previous['page'] == line['page']:
            gap = line['top'] - previous['top'] - normal
        if previous is not None and previous['page'] != line['page']:
            gap = 0
            blocks.append(dict(kind='page', space=0))
            current = None
        # Split a line into cells at wide gaps.
        cells, cell = [], [segs[0]]
        for a, b in zip(segs, segs[1:]):
            if b['left'] - (a['left'] + a['width']) > 2.5 * base * PX:
                cells.append(cell)
                cell = [b]
            else:
                cell.append(b)
        cells.append(cell)
        if len(cells) == 1 and columns:
            for at, seg in enumerate(segs[1:], start=1):
                if any(abs(seg['left'] - c) < 3 for c in columns) and seg['left'] - (segs[at - 1]['left'] + segs[at - 1]['width']) > 0.3 * base * PX:
                    cells = [segs[:at], segs[at:]]
                    break

        def runs(cell):
            out = []
            for a, b in zip([None, *cell], cell):
                text = b['text']
                if a is not None:
                    gap = b['left'] - (a['left'] + a['width'])
                    if gap > 0.6 * base * PX:
                        out.append(('', dict(space=round(gap / PX, 1))))
                    elif gap > 0.15 * base * PX and not out[-1][0].endswith(' ') and not text.startswith(' '):
                        text = ' ' + text
                out.append((text, b['style']))
            return out

        centred = abs((left + right) / 2 - width / 2) < width * 0.02 and (left > margin + width * 0.08 or not seen_heading)
        space = round(gap / PX, 1) if gap > 1.5 else 0
        if index == 0 and size >= name_size:
            blocks.append(dict(kind='name', runs=runs(segs), centred=centred, space=0))
            current = None
        elif (len(cells) == 1 and size > base + 0.6 and size < name_size + 0.1 and len(text) <= 60) or (
                len(cells) == 1 and all(s['style'].get('bold') for s in segs) and size > base + 0.6):
            blocks.append(dict(kind='heading', runs=runs(segs), rule=index in rules, space=space))
            seen_heading, current, columns = True, None, []
        elif not seen_heading:
            blocks.append(dict(kind='center' if centred else 'line', runs=runs(segs), indent=0, space=space,
                               gaps=[runs(c) for c in cells]))
            current = None
        elif text.startswith(BULLETS) or re.match(r'^[-•–◦*▪●·]\s', text):
            first = segs[0]['text']
            marker = first.lstrip()[0]
            body = [(first.lstrip()[1:].lstrip(), segs[0]['style'])] + runs(segs)[1:]
            current = dict(kind='item', marker=marker, runs=body, indent=round((left - margin) / PX, 1),
                           hang=None, space=space, right=right, left_px=left, hang_px=None)
            blocks.append(current)
        elif len(cells) > 1 and cells[-1][0]['left'] > margin + (edge - margin) * 0.5:
            left_runs = [r for c in cells[:-1] for r in runs(c)]
            current = dict(kind='right', runs=left_runs, right_runs=runs(cells[-1]),
                           indent=round((left - margin) / PX, 1), space=space, right=edge)
            blocks.append(current)
        elif len(cells) > 1:
            column = cells[1][0]['left']
            current = dict(kind='pair', runs=runs(cells[0]), text=[r for c in cells[1:] for r in runs(c)],
                           label_width=round((column - left) / PX, 1), column=column, space=space, right=right)
            columns.append(column)
            blocks.append(current)
        elif current and current['kind'] == 'pair' and abs(left - current['column']) < 3 and space < 2:
            current['text'] = _join(current['text'], runs(segs))
            current['right'] = right
        elif (current and current['kind'] == 'item' and space < 2 and left > current['left_px'] + 2
              and (current['hang_px'] is None or abs(left - current['hang_px']) < 3)
              and current.get('right', 0) > edge - base * PX * 6 and not centred):
            if current['hang'] is None:
                current['hang'], current['hang_px'] = round((left - margin) / PX, 1), left
            current['runs'] = _join(current['runs'], runs(segs))
            current['right'] = right
        elif (current and current['kind'] == 'line' and space < 2 and abs(left - current['left_px']) < 3
              and current.get('right', 0) > edge - base * PX * 6 and not centred):
            current['runs'] = _join(current['runs'], runs(segs))
            current['right'] = right
        else:
            current = dict(kind='center' if centred else 'line', runs=runs(segs), indent=round((left - margin) / PX, 1),
                           space=space, right=right, left_px=left)
            blocks.append(current)
        previous = line
    page = layout['pages'][0]
    first = min(l['top'] for l in lines if l['page'] == lines[0]['page'])
    geometry = dict(paperwidth=round(page['width'] / PX, 1), paperheight=round(page['height'] / PX, 1),
                    left=round(margin / PX, 1), right=round((page['width'] - edge) / PX, 1),
                    top=max(round(first / PX - 2, 1), 10), bottom=max(round(first / PX - 2, 1), 10))
    return dict(blocks=blocks, base=base, skip=round(normal / PX, 1), geometry=geometry, pages=len(layout['pages']))


W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'


def docx_blocks(path):
    """Paragraph blocks from a Word .docx (styles, bold/italic runs, tabs, list items)."""
    with zipfile.ZipFile(path) as archive:
        info = archive.getinfo('word/document.xml')
        if info.file_size > cv.MAX_BYTES:
            raise Refused('CV_SOURCE', 'The Word document is too large to read.')
        root = ET.fromstring(archive.read(info))
    blocks, sizes = [], Counter()
    paragraphs = list(root.iter(W + 'p'))
    for paragraph in paragraphs:
        props = paragraph.find(W + 'pPr')
        style = props.find(W + 'pStyle').get(W + 'val') if props is not None and props.find(W + 'pStyle') is not None else ''
        listed = props is not None and props.find(W + 'numPr') is not None
        cells, runs = [], []
        for run in paragraph.iter(W + 'r'):
            rp = run.find(W + 'rPr')
            look = dict(bold=rp is not None and rp.find(W + 'b') is not None and rp.find(W + 'b').get(W + 'val') not in ('0', 'false'),
                        italic=rp is not None and rp.find(W + 'i') is not None and rp.find(W + 'i').get(W + 'val') not in ('0', 'false'))
            if rp is not None and rp.find(W + 'sz') is not None:
                look['size'] = float(rp.find(W + 'sz').get(W + 'val')) / 2
            for child in run:
                if child.tag == W + 't' and child.text:
                    runs.append((child.text, look))
                    sizes[look.get('size')] += len(child.text)
                elif child.tag == W + 'tab':
                    cells.append(runs)
                    runs = []
                elif child.tag in (W + 'br', W + 'cr'):
                    runs.append((' ', look))
        cells.append(runs)
        cells = [c for c in cells if ''.join(t for t, _ in c).strip()]
        if not cells:
            blocks.append(dict(kind='space', space=4))
            continue
        text = ''.join(t for c in cells for t, _ in c).strip()
        strong = lambda runs, size: [(t, dict(look, bold=True, size=size)) for t, look in runs]
        if re.match(r'(?i)^(title|heading1|heading 1)$', style) and not blocks:
            blocks.append(dict(kind='name', runs=strong(cells[0], 16), centred=True, space=0))
        elif re.match(r'(?i)^(title|heading\s?\d)$', style) or (len(text) <= 40 and text.isupper()):
            blocks.append(dict(kind='heading', runs=strong([r for c in cells for r in c], 12), rule=True, space=6))
        elif listed or 'list' in style.lower() or text.startswith(BULLETS):
            first = [r for c in cells for r in c]
            if text.startswith(BULLETS):
                first[0] = (first[0][0].lstrip()[1:].lstrip(), first[0][1])
            blocks.append(dict(kind='item', marker='•', runs=first, indent=6, hang=None, space=0))
        elif len(cells) == 2 and len(''.join(t for t, _ in cells[1])) > 40:
            blocks.append(dict(kind='pair', runs=strong(cells[0], None), text=cells[1], label_width=112, space=0))
        elif len(cells) > 1:
            blocks.append(dict(kind='right', runs=[r for c in cells[:-1] for r in c], right_runs=cells[-1], indent=0, space=0))
        else:
            blocks.append(dict(kind='line', runs=cells[0], indent=0, space=0))
    if blocks and blocks[0]['kind'] != 'name' and blocks[0]['kind'] == 'line':
        blocks[0] = dict(kind='name', runs=[(t, dict(s, bold=True, size=16)) for t, s in blocks[0]['runs']], centred=True, space=0)
    base = (sizes.most_common(1)[0][0] if sizes and sizes.most_common(1)[0][0] else 10.5)
    return dict(blocks=blocks, base=base, geometry=dict(paperwidth=612, paperheight=792, left=54, right=54, top=48, bottom=48), pages=None)


def text_blocks(text):
    """Blocks from plain text: wide gaps make right-aligned cells; short capitalised lines are headings."""
    import cv_reader
    blocks = []
    for number, line in enumerate(text.splitlines()):
        if not line.strip():
            blocks.append(dict(kind='space', space=4))
            continue
        cells = [c.strip() for c in re.split(r'\t+| {3,}', line.strip()) if c.strip()]
        plain = {}
        stripped = line.strip()
        if not any(b['kind'] != 'space' for b in blocks):
            blocks.append(dict(kind='name', runs=[(stripped, dict(bold=True, size=16))], centred=True, space=0))
        elif cv_reader._heading(stripped) and (stripped.lower() in cv_reader.KNOWN_HEADINGS or stripped.isupper()
                                              or cv_reader.EDUCATION.match(stripped) or cv_reader.EXPERIENCE.match(stripped)):
            blocks.append(dict(kind='heading', runs=[(stripped, dict(bold=True))], rule=True, space=6))
        elif stripped.startswith(BULLETS):
            blocks.append(dict(kind='item', marker='•', runs=[(stripped[2:].strip(), plain)], indent=6, hang=None, space=0))
        elif len(cells) > 1:
            blocks.append(dict(kind='right', runs=[(' '.join(cells[:-1]), dict(bold=True))], right_runs=[(cells[-1], plain)], indent=0, space=0))
        else:
            blocks.append(dict(kind='line', runs=[(stripped, plain)], indent=0, space=0))
    return dict(blocks=blocks, base=10.5, geometry=dict(paperwidth=612, paperheight=792, left=54, right=54, top=48, bottom=48), pages=None)


# ---------- writing LaTeX ----------

def body(document):
    base, g = document['base'], document['geometry']
    # PDF measurements are big points (bp), 1/72 inch.
    out = [r'\geometry{paperwidth=%.1fbp,paperheight=%.1fbp,left=%.1fbp,right=%.1fbp,top=%.1fbp,bottom=%.1fbp}'
           % (g['paperwidth'], g['paperheight'], g['left'], g['right'], g['top'], g['bottom']),
           r'\cvbasesize{%.1f}{%.1f}' % (base, document.get('skip') or base * 1.2), r'\begin{document}', '']
    for block in document['blocks']:
        space = block.get('space') or 0
        if space >= 0.5 and block['kind'] != 'space':
            out.append(r'\cvspace{%.1fpt}' % space)
        kind = block['kind']
        if kind == 'page':
            out.append(r'\newpage')
        elif kind == 'space':
            out.append(r'\cvspace{%.1fpt}' % block['space'])
        elif kind == 'name':
            out.append((r'\cvcenter{%s}' if block['centred'] else r'\cvline{0pt}{%s}') % runs_tex(block['runs'], base))
        elif kind == 'heading':
            out.append((r'\cvheadingrule{%s}' if block['rule'] else r'\cvheading{%s}') % runs_tex(block['runs'], base))
        elif kind == 'center':
            if block.get('gaps') and len(block['gaps']) > 1:
                out.append(r'\cvcenter{%s}' % r'\quad '.join(runs_tex(r, base) for r in block['gaps']))
            else:
                out.append(r'\cvcenter{%s}' % runs_tex(block['runs'], base))
        elif kind == 'line':
            if block.get('gaps') and len(block['gaps']) > 1:
                out.append(r'\cvline{%.1fpt}{%s}' % (block['indent'], r'\quad '.join(runs_tex(r, base) for r in block['gaps'])))
            else:
                out.append(r'\cvline{%.1fpt}{%s}' % (block['indent'], runs_tex(block['runs'], base)))
        elif kind == 'right':
            out.append(r'\cvright{%.1fpt}{%s}{%s}' % (block['indent'], runs_tex(block['runs'], base), runs_tex(block['right_runs'], base)))
        elif kind == 'item':
            hang = block['hang'] if block['hang'] is not None else block['indent'] + base * 0.9
            out.append(r'\cvitem{%.1fpt}{%.1fpt}{%s}{%s}' % (block['indent'], max(hang - block['indent'], 4),
                                                           escape(block['marker']), runs_tex(block['runs'], base)))
        elif kind == 'pair':
            out.append(r'\cvpair{%.1fpt}{%s}{%s}' % (block['label_width'], runs_tex(block['runs'], base), runs_tex(block['text'], base)))
    out.append('')
    return '\n'.join(out)


def document_tex(document):
    template = TEMPLATE.read_text(encoding='utf-8')
    if template.count('%%CAREER_BODY%%') != 1:
        raise Refused('CV_TEMPLATE', 'The shipped CV template must contain exactly one body marker.')
    return template.replace('%%CAREER_BODY%%', body(document))


def read_layout(source, kind, work, toolchain):
    """Return (document, evidence) for a PDF, .docx or text CV."""
    evidence = []
    if kind == 'pdf':
        recipe = cv.validate_recipe(toolchain.get('pdf'), output_format='text')
        html = _tool('pdftohtml', recipe['argv'][0])
        if html is None:
            raise Refused('CV_TOOL_MISSING', 'Converting a PDF CV needs pdftohtml, part of Poppler. Install Poppler, then try again.')
        copied = work / 'layout.pdf'
        copied.write_bytes(cv.read_bytes(source))
        evidence.append(_exec(html, ['-xml', '-i', '-nodrm', '-q', str(copied), str(work / 'layout')], work))
        layout = pdf_layout((work / 'layout.xml').read_bytes())
        headings = [i for i, line in enumerate(layout['lines']) if len(line['segments']) == 1]
        rules = set()
        ppm = _tool('pdftoppm', recipe['argv'][0])
        if ppm is not None:
            evidence.append(_exec(ppm, ['-png', '-r', '72', str(copied), str(work / 'page')], work))
            rules = _rules(work, layout, headings)
        return pdf_blocks(layout, rules), evidence
    if kind == 'docx':
        return docx_blocks(source), evidence
    if kind == 'text':
        return text_blocks(cv.read_bytes(source).decode('utf-8')), evidence
    raise Refused('CV_CONVERT_LATEX', 'This CV is already LaTeX. Use it as it is.')


def source_kind(path):
    return cv.source_format(path, cv.read_bytes(path))


def convert(source, *, workdir, toolchain):
    """Write source.tex and compile source.pdf in a fresh scratch folder."""
    work = cv._private_directory(Path(workdir).expanduser().resolve())
    kind = source_kind(source)
    latex = cv.validate_recipe(toolchain.get('latex'))
    document, evidence = read_layout(Path(source), kind, work, toolchain)
    tex = document_tex(document)
    build = work / 'build'
    build.mkdir(mode=0o700)
    (build / 'source.tex').write_text(tex, encoding='utf-8')
    pdf, built = cv.run_recipe(latex, build / 'source.tex', build)
    return dict(kind=kind, tex=tex, tex_sha256=hashlib.sha256(tex.encode()).hexdigest(), pdf=pdf,
                pdf_sha256=cv.file_hash(pdf), pages=document.get('pages'), layout=evidence, build=built,
                template=dict(path=str(TEMPLATE), sha256=cv.file_hash(TEMPLATE)))
