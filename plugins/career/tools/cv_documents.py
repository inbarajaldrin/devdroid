"""CV source snapshots and reviewed guidance; never changes profile or settings.

extract(source, *, destination, toolchain=None, run=None) supports UTF-8, PDF,
Word (.docx) and LaTeX. PDF needs toolchain.pdf; LaTeX also needs toolchain.latex and an
explicit files mapping {snapshot-relative-name: original-path}. Each tool is a
pinned argv recipe. No binary, model, strategy, or execution effort is selected
by extraction. verify_extraction only reads bytes; it never runs a tool.

propose_profile(workflow, extraction) uses the existing configured drafter and
returns source-backed proposals for a separate personal confirmation/apply step.
guided_choices returns an application_materials settings proposal, never saves it.
"""
from __future__ import annotations

import copy
import functools
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import string
import subprocess
import tempfile

from roles import RoleCatalog
from runtime import Refused, assert_writable, write_json, write_text

MAX_BYTES = 32 * 1024 * 1024


def _typed(operation):
    @functools.wraps(operation)
    def checked(*args, **kwargs):
        try:
            return operation(*args, **kwargs)
        except (OSError, UnicodeError, ValueError, TypeError, KeyError) as error:
            raise Refused('CV_DOCUMENT', 'The selected document input or toolchain is unavailable or malformed.') from error
    return checked


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                     ensure_ascii=False, allow_nan=False, default=str).encode()).hexdigest()


def file_hash(path):
    return hashlib.sha256(read_bytes(path)).hexdigest()


def read_bytes(path):
    path = Path(path)
    if not path.is_file() or not 0 < path.stat().st_size <= MAX_BYTES:
        raise Refused('CV_SOURCE', 'Choose a nonempty regular source of at most 32 MiB.')
    return path.read_bytes()


@_typed
def validate_recipe(config, *, output_format='pdf'):
    if not isinstance(config, dict):
        raise Refused('MATERIAL_TOOLCHAIN', 'Choose a declared pinned document toolchain.')
    recipe = copy.deepcopy(config)
    formats = ('pdf',) if output_format == 'text' else ('text', 'latex')
    if recipe.get('source_format') not in formats:
        raise Refused('MATERIAL_TOOLCHAIN_UNSUPPORTED', 'Choose a PDF extractor or a text/LaTeX renderer for the selected operation.')
    argv, timeout, output = recipe.get('argv'), recipe.get('timeout_seconds'), recipe.get('output_name')
    suffix = '.txt' if output_format == 'text' else '.pdf'
    if (not isinstance(argv, list) or not argv or any(not isinstance(arg, str) or '\0' in arg for arg in argv)
            or type(timeout) is not int or not 1 <= timeout <= 120 or not isinstance(output, str)
            or Path(output).name != output or not output.endswith(suffix)):
        raise Refused('MATERIAL_TOOLCHAIN', 'Declare argv, a 1–120 second timeout and a plain document output filename.')
    executable = Path(argv[0])
    if (not executable.is_absolute() or not executable.is_file() or not os.access(executable, os.X_OK)
            or executable.name.lower() in ('sh', 'bash', 'zsh', 'fish', 'cmd', 'powershell')):
        raise Refused('MATERIAL_TOOLCHAIN', 'Choose an absolute document executable, not a shell.')
    if any(arg.lower().split('=', 1)[0] in ('-c', '-e', '-m', '--eval', '--shell-escape', '-shell-escape', '--enable-write18')
           for arg in argv[1:]):
        raise Refused('MATERIAL_TOOLCHAIN', 'A document recipe cannot evaluate commands or enable shell escape.')
    dependencies = recipe.get('dependencies', {})
    if not isinstance(dependencies, dict):
        raise Refused('MATERIAL_TOOLCHAIN', 'Toolchain dependencies must map absolute files to SHA256.')
    pins = dict(dependencies)
    pins[str(executable)] = recipe.get('executable_sha256')
    if re.fullmatch(r'python(?:\d+(?:\.\d+)*)?|node|ruby|perl|lua|luajit', executable.name.lower()):
        if len(argv) < 2 or argv[1] not in dependencies or argv[1] == str(executable):
            raise Refused('MATERIAL_TOOLCHAIN', 'An interpreter needs a separately pinned static script, never generated input as its program.')
        if any(arg.startswith(('-c', '-e')) and len(arg) > 2 for arg in argv[1:]):
            raise Refused('MATERIAL_TOOLCHAIN', 'A renderer cannot evaluate inline source.')
    for path, expected in pins.items():
        if (not isinstance(path, str) or not Path(path).is_absolute() or not isinstance(expected, str)
                or not re.fullmatch(r'[0-9a-f]{64}', expected) or file_hash(path) != expected):
            raise Refused('MATERIAL_TOOLCHAIN_CHANGED', 'A selected document tool or dependency differs from its pinned bytes.')
    fields = []
    try:
        for arg in argv:
            for _, field, spec, conversion in string.Formatter().parse(arg):
                if field is not None:
                    if field not in ('source', 'output', 'workdir') or spec or conversion:
                        raise ValueError()
                    fields.append(field)
    except ValueError as error:
        raise Refused('MATERIAL_TOOLCHAIN', 'Use only literal source, output and workdir argv placeholders.') from error
    if 'source' not in fields or not {'output', 'workdir'}.intersection(fields):
        raise Refused('MATERIAL_TOOLCHAIN', 'The recipe must consume source and declare its output location.')
    if recipe['source_format'] == 'latex':
        required = {'-no-shell-escape', '-halt-on-error', '-interaction=nonstopmode', '-recorder', '-output-directory={workdir}'}
        if (executable.name not in ('pdflatex', 'xelatex', 'lualatex') or not required.issubset(argv[1:])
                or set(argv[1:]) - required - {'{source}'} or output != 'source.pdf'):
            raise Refused('CV_LATEX_TOOLCHAIN', 'Choose pdflatex/xelatex/lualatex with no shell escape, bounded noninteractive errors, recorder and scratch output.')
        roots = recipe.get('resource_roots')
        if (not isinstance(roots, list) or not roots or any(not isinstance(p, str) or not Path(p).is_absolute()
                or not Path(p).is_dir() or Path(p).resolve() in (Path('/'), Path.home().resolve()) for p in roots)):
            raise Refused('CV_LATEX_TOOLCHAIN', 'Declare the installed TeX resource roots separately from supplied source files.')
        if recipe.get('template') is not None:
            template = recipe['template']
            if (not isinstance(template, dict) or not isinstance(template.get('path'), str)
                    or not Path(template['path']).is_absolute() or file_hash(template['path']) != template.get('sha256')):
                raise Refused('MATERIAL_TOOLCHAIN_CHANGED', 'The selected LaTeX template changed.')
            if read_bytes(template['path']).decode('utf-8').count('%%CAREER_BODY%%') != 1:
                raise Refused('CV_TEMPLATE', 'Choose a template with exactly one literal %%CAREER_BODY%% marker.')
    return recipe


def _private_directory(path):
    path = Path(path).absolute()
    assert_writable(path)
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise Refused('CV_PATH', 'Document scratch paths cannot follow symbolic links.')
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def _environment(work, recipe):
    env = {key:value for key,value in os.environ.items() if not key.startswith(('TEX', 'BIB', 'BST', 'MIKTEX'))}
    env.update(PYTHONDONTWRITEBYTECODE='1', PYTHONNOUSERSITE='1')
    if recipe['source_format'] == 'latex':
        inputs = []
        for value in recipe['resource_roots']:
            root = Path(value)
            directory = root/'texmf-dist/tex' if (root/'texmf-dist/tex').is_dir() else root/'tex' if (root/'tex').is_dir() else root
            inputs.append('!!'+str(directory)+'//')
        env.update(openin_any='p', openout_any='p', shell_escape='f', TEXMFOUTPUT=str(work),
                   TEXMFHOME=str(work/'tex-home'), TEXMFCONFIG=str(work/'tex-config'), TEXMFVAR=str(work/'tex-var'),
                   TEXMFCACHE=str(work/'tex-cache'), TEXINPUTS=str(work)+'//:'+':'.join(inputs),
                   SOURCE_DATE_EPOCH='946684800', FORCE_SOURCE_DATE='1', MKTEXPK='0', MKTEXTFM='0', MKTEXFMT='0')
    return env


def verify_files(files):
    if not isinstance(files, dict):
        raise Refused('CV_RECEIPT', 'Document evidence must contain file fingerprints.')
    for path, expected in files.items():
        if not isinstance(path, str) or not Path(path).is_absolute() or file_hash(path) != expected:
            raise Refused('CV_SOURCE_CHANGED', 'A document source, template or used toolchain file changed.')


def verify_build(build):
    verify_files(build['files'])
    verify_files(build.get('inputs', {}))


@_typed
def run_recipe(recipe, source, work, *, run=None):
    """Run only the selected pinned program, retaining logs and actual input hashes."""
    recipe = validate_recipe(recipe, output_format='text' if recipe.get('source_format') == 'pdf' else 'pdf')
    work = _private_directory(work)
    source = Path(source).resolve()
    if not source.is_relative_to(work.resolve()):
        raise Refused('CV_PATH', 'Copy supplied source into its isolated scratch directory before building.')
    output = work/recipe['output_name']
    if output.exists() or output.is_symlink():
        raise Refused('CV_COLLISION', 'A document build needs a fresh output path.')
    supplied = {str(path):file_hash(path) for path in work.rglob('*') if path.is_file()}
    names = dict(source=str(source), output=str(output), workdir=str(work))
    if recipe['source_format'] == 'latex':
        # TeX's paranoid file rules refuse any absolute path through a hidden folder
        # (for example ~/.devdroid/career), so the compiler runs on names inside its scratch.
        names = dict(source=source.relative_to(work.resolve()).as_posix(), output=output.name, workdir='.')
    argv = [arg.format_map(names) for arg in recipe['argv']]
    with (work/'build.log').open('wb') as log:
        try:
            result = (run or subprocess.run)(argv, cwd=work, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                timeout=recipe['timeout_seconds'], check=False, env=_environment(work, recipe))
        except (OSError, subprocess.TimeoutExpired) as error:
            raise Refused('CV_BUILD', 'The selected document tool did not finish; inspect its retained scratch log.') from error
    if result.returncode or output.is_symlink() or not output.is_file():
        raise Refused('CV_BUILD', 'The selected document tool produced no successful regular output; inspect build.log.')
    data = read_bytes(output)
    files = {path:sha for path,sha in recipe.get('dependencies', {}).items()}
    files[recipe['argv'][0]] = recipe['executable_sha256']
    if recipe['source_format'] == 'latex':
        recorder = work/'source.fls'
        if not recorder.is_file():
            raise Refused('CV_BUILD', 'The compiler must record its actual file inputs.')
        roots = [Path(p).resolve() for p in recipe['resource_roots']]
        for line in recorder.read_text().splitlines():
            if not line.startswith('INPUT '):
                continue
            path = Path(line[6:])
            path = (work/path).resolve() if not path.is_absolute() else path.resolve()
            if path.is_relative_to(work.resolve()):
                continue
            if not any(path.is_relative_to(root) for root in roots):
                raise Refused('CV_INPUT', 'The compiler read outside its supplied snapshot and declared TeX resources.')
            if path.is_file():
                files[str(path)] = file_hash(path)
        if not data.startswith(b'%PDF-') or not data.rstrip().endswith(b'%%EOF'):
            raise Refused('CV_BUILD', 'The compiler produced no complete PDF.')
    validate_recipe(recipe, output_format='text' if recipe['source_format']=='pdf' else 'pdf')
    verify_files(supplied)
    verify_files(files)
    return output, dict(argv=argv, cwd=str(work), files=files, inputs=supplied, output_sha256=hashlib.sha256(data).hexdigest())


def latex_document(text, recipe):
    recipe = validate_recipe(recipe)
    template = recipe.get('template')
    if recipe['source_format'] != 'latex' or not template:
        raise Refused('CV_TEMPLATE', 'Choose a pinned LaTeX template for literal drafted text.')
    escapes = {'\\':r'\textbackslash{}', '{':r'\{', '}':r'\}', '$':r'\$', '&':r'\&', '#':r'\#',
               '%':r'\%', '_':r'\_', '~':r'\textasciitilde{}', '^':r'\textasciicircum{}'}
    body = '\n\n'.join(''.join(escapes.get(char, char) for char in line) for line in text.splitlines())
    return read_bytes(template['path']).decode('utf-8').replace('%%CAREER_BODY%%', body)


W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'


def docx_text(raw):
    """Paragraph text of a Word .docx, read with the standard library (tabs kept)."""
    import io
    import xml.etree.ElementTree as ET
    import zipfile
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        info = archive.getinfo('word/document.xml')
        if info.file_size > MAX_BYTES:
            raise Refused('CV_SOURCE', 'The Word document is too large to read.')
        root = ET.fromstring(archive.read(info))
    lines = []
    for paragraph in root.iter(W + 'p'):
        parts = []
        for node in paragraph.iter():
            if node.tag == W + 't' and node.text:
                parts.append(node.text)
            elif node.tag == W + 'tab':
                parts.append('\t')
            elif node.tag in (W + 'br', W + 'cr'):
                parts.append('\n')
        lines.append(''.join(parts))
    return '\n'.join(lines)


def source_format(path, raw):
    if raw.startswith(b'%PDF-'):
        return 'pdf'
    suffix = Path(path).suffix.lower()
    if suffix in ('.tex', '.latex'):
        return 'latex'
    if suffix == '.docx' and raw.startswith(b'PK'):
        return 'docx'
    return 'text'


@_typed
def verify_source_files(toolchain):
    """Read-only validation of declared snapshot names and optional original pins.

    Raw legacy ``files`` maps remain supported. Technical proposals also carry
    ``source_files`` pins binding each selected alias, resolved path and bytes.
    """
    if not isinstance(toolchain, dict):
        raise Refused('CV_INPUT', 'Supply a document toolchain object.')
    files = toolchain.get('files', {})
    if not isinstance(files, dict):
        raise Refused('CV_INPUT', 'Supply LaTeX dependencies as an explicit relative-path snapshot.')
    reserved = {'source.tex', 'source.pdf', 'build.log', 'source.fls', 'source.aux',
                'source.log', 'pdf-text', 'receipt.json'}
    for relative, original in files.items():
        if (not isinstance(relative, str) or not relative or '\\' in relative or '\0' in relative
                or Path(relative).is_absolute() or Path(relative).as_posix() != relative
                or any(part in ('.', '..') for part in relative.split('/'))
                or relative.split('/')[0] in reserved
                or not isinstance(original, str) or not original or '\0' in original):
            raise Refused('CV_INPUT', 'Snapshot files need distinct safe relative names and explicit source paths.')
    if any(other.startswith(relative+'/') for relative in files for other in files if other != relative):
        raise Refused('CV_INPUT', 'A snapshot file cannot also be a dependency directory.')
    if 'source_files' not in toolchain:
        return copy.deepcopy(files)
    pins = toolchain['source_files']
    if not isinstance(pins, dict) or set(pins) != set(files):
        raise Refused('CV_INPUT', 'Each declared dependency needs its selected path, resolved path and SHA256 pin.')
    for relative, original in files.items():
        pin = pins[relative]
        if (not Path(original).is_absolute() or not isinstance(pin, dict)
                or pin.get('selected_path') != original or not isinstance(pin.get('path'), str)
                or not isinstance(pin.get('sha256'), str) or not re.fullmatch('[0-9a-f]{64}', pin['sha256'])):
            raise Refused('CV_INPUT', 'Dependency pins must describe the exact absolute selected source.')
        path = Path(original)
        if (not path.is_file() or str(path.resolve()) != pin['path']
                or file_hash(path) != pin['sha256']):
            raise Refused('CV_SOURCE_CHANGED', 'A selected document dependency path or its bytes changed.')
    return copy.deepcopy(files)


@_typed
def extract(source, *, destination, toolchain=None, run=None):
    """Extract an immutable text snapshot without executing any original module."""
    selected_source = Path(source).expanduser().absolute()
    source = selected_source.resolve()
    raw = read_bytes(source)
    kind = source_format(source, raw)
    tools = copy.deepcopy(toolchain or {})
    if not isinstance(tools, dict):
        raise Refused('CV_TOOLCHAIN', 'Choose an extraction toolchain object.')
    supplied = verify_source_files(tools)
    files = {str(source):hashlib.sha256(raw).hexdigest()}
    source_choices = {str(selected_source):str(source)}
    work = Path(tempfile.mkdtemp(prefix='extract-', dir=_private_directory(destination)))
    evidence = []
    if kind == 'text':
        text = raw.decode('utf-8')
    elif kind == 'docx':
        text = docx_text(raw)
    else:
        pdf_recipe = validate_recipe(tools.get('pdf'), output_format='text')
        pdf = work/'source.pdf'
        if kind == 'pdf':
            pdf.write_bytes(raw)
        else:
            recipe = validate_recipe(tools.get('latex'))
            for relative, original in supplied.items():
                target = work/relative
                if not target.resolve().is_relative_to(work.resolve()):
                    raise Refused('CV_INPUT', 'Snapshot files need distinct safe relative paths.')
                origin = Path(original).expanduser().resolve()
                source_choices[str(Path(original).expanduser().absolute())] = str(origin)
                value = read_bytes(origin)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(value)
                files[str(origin)] = hashlib.sha256(value).hexdigest()
                if 'source_files' in tools and files[str(origin)] != tools['source_files'][relative]['sha256']:
                    raise Refused('CV_SOURCE_CHANGED', 'A selected document dependency changed while copying its snapshot.')
            verify_source_files(tools)
            tex = work/'source.tex'; tex.write_bytes(raw)
            pdf, built = run_recipe(recipe, tex, work, run=run)
            evidence.append(built)
        extract_work = _private_directory(work/'pdf-text')
        copied = extract_work/'source.pdf'; copied.write_bytes(read_bytes(pdf))
        output, built = run_recipe(pdf_recipe, copied, extract_work, run=run)
        evidence.append(built)
        text = read_bytes(output).decode('utf-8')
    if not text.strip() or '\0' in text or len(text.encode()) > MAX_BYTES:
        raise Refused('CV_TEXT', 'The chosen source contains no usable text; select an OCR/text source explicitly.')
    verify_files(files)
    verify_source_files(tools)
    from application_materials import _publish
    identity = digest(dict(source_files=files, source_choices=source_choices, text_sha256=hashlib.sha256(text.encode()).hexdigest(), toolchain=tools,
                           toolchain_files=[built['files'] for built in evidence]))
    path = _publish(Path(destination).absolute(), work, 'text', identity, 'source.txt', text.encode())
    for built in evidence:
        verify_files(built['files'])
    receipt = dict(version=1, source=dict(path=str(source), sha256=files[str(source)], format=kind),
                   text=dict(path=str(path), sha256=file_hash(path)), source_files=files, source_choices=source_choices,
                   toolchain=tools, builds=evidence,
                   material=dict(complete=True, texts={'source.txt':text}, files={'source.txt':{'sha256':file_hash(path)}}))
    if kind in ('pdf','latex'):
        artifact = source if kind=='pdf' else _publish(Path(destination).absolute(), work, 'pdf', identity, 'source.pdf', read_bytes(pdf))
        receipt['pdf'] = dict(path=str(artifact),sha256=file_hash(artifact))
    write_json(work/'receipt.json', receipt)
    return receipt


@_typed
def verify_extraction(receipt):
    """Read-only freshness validation, including originals and used compiler files."""
    if not isinstance(receipt, dict) or receipt.get('version') != 1:
        raise Refused('CV_RECEIPT', 'Use the extraction receipt for the selected source.')
    verify_files(receipt.get('source_files'))
    for selected, resolved in receipt.get('source_choices', {}).items():
        if not Path(selected).is_file() or str(Path(selected).resolve()) != resolved:
            raise Refused('CV_SOURCE_CHANGED', 'A selected original source path now refers to a different file.')
    source, text = receipt['source'], receipt['text']
    if file_hash(source['path']) != source['sha256'] or file_hash(text['path']) != text['sha256']:
        raise Refused('CV_SOURCE_CHANGED', 'The extracted text or its original source changed.')
    if receipt.get('pdf') and file_hash(receipt['pdf']['path']) != receipt['pdf']['sha256']:
        raise Refused('CV_SOURCE_CHANGED', 'The source PDF rendition changed.')
    value = read_bytes(text['path']).decode('utf-8')
    expected = dict(complete=True, texts={'source.txt':value}, files={'source.txt':{'sha256':text['sha256']}})
    if receipt.get('material') != expected:
        raise Refused('CV_RECEIPT', 'The material snapshot does not match its extracted bytes.')
    tools = receipt.get('toolchain', {})
    verify_source_files(tools)
    for name in ('pdf', 'latex'):
        if name in tools:
            validate_recipe(tools[name], output_format='text' if name=='pdf' else 'pdf')
    for built in receipt.get('builds', []):
        verify_build(built)
    return copy.deepcopy(receipt['material'])


@_typed
def propose_profile(workflow, extraction):
    material = verify_extraction(extraction)
    selected = RoleCatalog(workflow.root).get('drafter', require_ready=True)
    result = workflow.agents.task('drafter', dict(operation='cv-profile', material=material,
        source=extraction['source'], output_contract={'proposals':[{'path':'profile dotted key', 'value':'JSON fact',
            'evidence':[{'quote':'Exact source excerpt', 'source_sha256':extraction['source']['sha256']}]}]}))
    if digest(selected) != digest(RoleCatalog(workflow.root).get('drafter', require_ready=True)):
        raise Refused('MATERIAL_ROLE_CHANGED', 'Drafter choices changed while proposing profile facts.')
    verify_extraction(extraction)
    proposals = result.get('proposals') if isinstance(result, dict) else None
    text = material['texts']['source.txt']
    if not isinstance(proposals, list) or not proposals:
        raise Refused('CV_PROFILE', 'The drafter must return reviewable source-backed profile proposals.')
    paths = set()
    for row in proposals:
        if (not isinstance(row, dict) or not isinstance(row.get('path'), str)
                or not re.fullmatch(r'[a-zA-Z_][a-zA-Z_0-9]*(?:\.(?:[a-zA-Z_][a-zA-Z_0-9]*|[0-9]+))*', row['path'])
                or row['path'] in paths or 'value' not in row):
            raise Refused('CV_PROFILE', 'Each proposed fact needs a unique explicit profile path and value.')
        json.dumps(row['value'], allow_nan=False)
        proofs = row.get('evidence')
        if not isinstance(proofs, list) or not proofs or any(not isinstance(p, dict) or not isinstance(p.get('quote'), str)
                or not p['quote'].strip() or p['quote'] not in text or p.get('source_sha256') != extraction['source']['sha256'] for p in proofs):
            raise Refused('CV_PROFILE', 'Each proposed fact needs exact extracted-source quotes and the original source hash.')
        paths.add(row['path'])
    return dict(proposals=copy.deepcopy(proposals), source_sha256=extraction['source']['sha256'],
                requires_confirmation=True, role={key:selected[key] for key in ('name','app','model','reasoning_effort')})


def _source_binding(source, extraction):
    verify_extraction(extraction)
    selected = Path(source).expanduser().absolute()
    original = extraction['source']
    resolved = Path(original['path'])
    aliases = {str(resolved)} | {alias for alias, target in extraction.get('source_choices', {}).items()
                               if target == str(resolved)}
    if (str(selected) not in aliases or selected.resolve() != resolved
            or file_hash(selected) != original['sha256']):
        raise Refused('CV_SOURCE_MISMATCH', 'Use the extraction for the exact selected original CV path and bytes.')


@_typed
def guided_choices(*, strategy, source, recipe=None, extraction=None, instructions='', role_key=None, role_context=None,
                   update_resume=False, convert_latex=False):
    """Propose saved choices; never selects a model, strategy or recipe silently."""
    if not isinstance(strategy, str) or not strategy.strip() or not isinstance(instructions, str):
        raise Refused('CV_CHOICE', 'Choose a nonempty strategy and explicit text instructions.')
    if type(update_resume) is not bool or type(convert_latex) is not bool:
        raise Refused('CV_CHOICE', 'Update and LaTeX conversion choices must be explicit booleans.')
    needed = []
    choice = dict(mode='ready' if strategy=='as-is' and not instructions else 'generate', source=str(Path(source).expanduser().resolve()))
    if strategy != 'as-is' or update_resume or convert_latex:
        choice['mode'] = 'generate'
    if extraction is not None:
        _source_binding(source, extraction)
        if choice['mode']=='ready' and extraction.get('pdf'):
            choice.update(source=extraction['pdf']['path'],extraction=copy.deepcopy(extraction))
        elif choice['mode']=='generate' or not read_bytes(choice['source']).startswith(b'%PDF-'):
            choice.update(source=extraction['text']['path'], extraction=copy.deepcopy(extraction))
    if instructions:
        choice['instructions'] = instructions
    recipes = {}
    if choice['mode'] == 'generate':
        choice['scope'] = 'source' if strategy in ('as-is','latex') else 'master' if strategy=='master' else 'per-role' if strategy=='per-role' else 'per-application'
        if strategy == 'per-role':
            if not isinstance(role_key, str) or not role_key.strip() or not isinstance(role_context, dict):
                needed.append('role_key_and_context')
            else:
                choice.update(role_key=role_key, role_context=copy.deepcopy(role_context))
        if recipe is None:
            needed.append('renderer_recipe')
        else:
            recipes['chosen-cv'] = validate_recipe(recipe)
            choice['recipe'] = 'chosen-cv'
        if (strategy == 'latex' or convert_latex) and recipe is not None and recipe.get('source_format') != 'latex':
            raise Refused('CV_CHOICE', 'A chosen LaTeX strategy needs a LaTeX build recipe.')
    elif not read_bytes(choice['source']).startswith(b'%PDF-'):
        needed.append('renderer_recipe')
        choice['mode'] = 'generate'
        choice['scope'] = 'source'
        if recipe is not None:
            recipes['chosen-cv'] = validate_recipe(recipe); choice['recipe'] = 'chosen-cv'; needed.clear()
    if choice['mode']=='generate' and not extraction and (read_bytes(choice['source']).startswith(b'%PDF-') or Path(choice['source']).suffix.lower() in ('.tex','.latex')):
        needed.append('source_extraction')
    settings = {'resume_mode':strategy, 'resume_strategy':{'strategy':strategy, 'instructions':instructions,
                'update_resume':update_resume,'convert_latex':convert_latex},
                'application_materials':{'resume':choice, **({'recipes':recipes} if recipes else {})}}
    json.dumps(settings, allow_nan=False)
    return dict(settings=settings, needed_choices=needed, requires_confirmation=True)


@_typed
def toolchain_proposal(*, pdf_extractor=None, latex_compiler=None, resource_roots=None, template=None,
                       source_files=None, discover=False):
    """Inspect explicit tools, or offer available paths when discovery is requested.

    Nothing is installed or executed, and no personal selection is written.
    TeX resource roots, a rendering template and any source closure are explicit
    choices. source_files maps snapshot-relative names to absolute originals.
    """
    if discover:
        pdf_extractor = pdf_extractor or shutil.which('pdftotext')
        latex_compiler = latex_compiler or shutil.which('pdflatex')
        if latex_compiler and not resource_roots:
            # The distribution that holds the compiler, found by path only (nothing runs).
            installed = next((parent for parent in Path(latex_compiler).resolve().parents
                              if (parent/'texmf-dist').is_dir()), None)
            resource_roots = [str(installed)] if installed else None
    tools, needed = {}, []
    if source_files is not None:
        verify_source_files({'files':source_files})
        if any(not Path(original).expanduser().is_absolute() for original in source_files.values()):
            raise Refused('CV_INPUT', 'Choose an absolute original path for every document dependency.')
        tools['files'] = {relative:str(Path(original).expanduser().absolute())
                          for relative, original in source_files.items()}
        tools['source_files'] = {relative:dict(selected_path=original, path=str(Path(original).resolve()),
                                             sha256=file_hash(original))
                                 for relative, original in tools['files'].items()}
    if pdf_extractor:
        program = str(Path(pdf_extractor).expanduser().absolute())
        tools['pdf'] = validate_recipe(dict(source_format='pdf',argv=[program,'-enc','UTF-8','-nopgbrk','{source}','{output}'],
            executable_sha256=file_hash(program),dependencies={},timeout_seconds=30,output_name='extracted.txt'),output_format='text')
    else:
        needed.append('pdf_extractor')
    if latex_compiler and resource_roots:
        program = str(Path(latex_compiler).expanduser().absolute())
        compiler = dict(source_format='latex',argv=[program,'-no-shell-escape','-halt-on-error','-interaction=nonstopmode',
            '-recorder','-output-directory={workdir}','{source}'],executable_sha256=file_hash(program),dependencies={},
            timeout_seconds=60,output_name='source.pdf',resource_roots=copy.deepcopy(resource_roots))
        if template:
            path = str(Path(template).expanduser().resolve())
            compiler['template'] = dict(path=path,sha256=file_hash(path))
        tools['latex'] = validate_recipe(compiler)
    else:
        needed.append('latex_compiler_and_resource_roots')
    if not template:
        needed.append('latex_render_template')
    verify_source_files(tools)
    return dict(toolchain=tools,needed_choices=needed,requires_confirmation=True)
