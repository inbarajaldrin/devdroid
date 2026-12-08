"""CV setup sidecar: technical receipts and existing onboarding answer data.

tools/extract/suggest/guidance write only their own receipts (and delegated CV
extraction artifacts). verify and attachment are pure and may run under the
parent's existing onboarding lock. They never apply choices, invoke a model or
compile a document. The existing onboarding answer/configure transaction owns
profile/settings writes and any derived state.cv_documents configuration step.
"""
from __future__ import annotations

import copy
import functools
import hashlib
import json
from pathlib import Path
import re
from uuid import uuid4

import yaml

import cv_documents as cv
import onboarding
from roles import RoleCatalog
from runtime import CODE, PERSON_BY, Refused, assert_writable, locked, now, read_json, write_json


def _typed(operation):
    @functools.wraps(operation)
    def call(*args, **kwargs):
        try:
            return operation(*args, **kwargs)
        except (OSError, ValueError, TypeError, KeyError, AttributeError, yaml.YAMLError) as error:
            raise Refused('CV_SETUP_DATA', 'Preserve and inspect the unavailable or malformed CV setup data.') from error
    return call


def _root(home):
    raw = Path(home).expanduser().absolute()
    if any(path.is_symlink() for path in (raw, *raw.parents)):
        raise Refused('CV_SETUP_PATH', 'CV setup must use the real workspace path without symbolic links.')
    root, _ = onboarding._path(raw)
    root = root.resolve()
    if root == CODE or root.is_relative_to(CODE) or CODE.is_relative_to(root):
        raise Refused('CV_SETUP_PATH', 'CV setup belongs in personal data, outside installed code.')
    return root


def _path(root, relative):
    path = root/relative
    if not path.resolve().is_relative_to(root) or any(p.is_symlink() for p in (path,*path.parents)):
        raise Refused('CV_SETUP_PATH', 'CV setup receipts and artifacts must stay inside their workspace without links.')
    return path


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)


def _digest(value):
    return hashlib.sha256(_json(value).encode()).hexdigest()


def _settings(root):
    result = read_json(_path(root,'settings.json'), {})
    if not isinstance(result,dict):
        raise Refused('CV_SETUP_SETTINGS', 'Settings must be an object.')
    return result


def _source(root, source=None, *, optional=False):
    chosen = _settings(root).get('resume_source') if source is None else source
    if chosen is None and optional:
        return None
    if not isinstance(chosen,str) or not chosen.strip():
        raise Refused('CV_SETUP_SOURCE', 'Apply the confirmed resume intake copy or choose the current source explicitly.')
    path = Path(chosen).expanduser()
    selected = path.absolute() if path.is_absolute() else (root/path).absolute()
    return dict(origin='settings.resume_source' if source is None else 'explicit',
                selected_path=str(selected),path=str(selected.resolve()),sha256=cv.file_hash(selected))


def _same_source(left,right):
    if left is None or right is None:
        return left == right
    return all(left.get(key)==right.get(key) for key in ('selected_path','path','sha256'))


def _profile(root):
    path = _path(root,'profile.yml')
    raw = path.read_bytes() if path.exists() else None
    value = yaml.safe_load(raw.decode()) if raw is not None else {}
    value = {} if value is None else value
    if not isinstance(value,dict):
        raise Refused('CV_SETUP_PROFILE', 'Preserve and repair the profile object before proposing facts.')
    # Dates are shown as text in the preview; raw bytes remain the freshness key.
    preview = json.loads(json.dumps(value, default=str, allow_nan=False))
    return dict(sha256=hashlib.sha256(raw).hexdigest() if raw is not None else None,value=preview,native=value)


def _role(root, *, ready=False):
    catalog = RoleCatalog(root)
    role = catalog.get('drafter',require_ready=ready)
    command = catalog.settings.get('agent_commands',{}).get(role.get('app'))
    if ready:
        from models import command as validate_command
        validate_command(catalog.settings,role,dict(root=str(root),role='drafter',output=str(root/'.private/cv-role-result')))
    return dict(role=role,command_digest=_digest(command))


def _runtime_choices(root):
    from application_materials import semantic_choices
    settings = _settings(root)
    return dict(resume_mode=settings.get('resume_mode'),resume_strategy=settings.get('resume_strategy'),
                application_materials=semantic_choices(settings.get('application_materials',{})))


def _choices(root):
    saved = onboarding.plan(root)['saved_answers']
    return {key:copy.deepcopy(saved[key]) for key in ('intake_resume','cv_curation') if key in saved}


def _receipt_path(root, receipt_id):
    if not isinstance(receipt_id,str) or not re.fullmatch(r'[a-f0-9]{32}',receipt_id):
        raise Refused('CV_SETUP_RECEIPT', 'Use a CV setup receipt id from this workspace.')
    return _path(root,'.private/cv-setup/receipts/'+receipt_id+'.json')


def _seal(receipt):
    receipt = copy.deepcopy(receipt)
    receipt.pop('seen',None)
    receipt['seen'] = _digest(receipt)
    return receipt


def _read(root, receipt_id):
    receipt = read_json(_receipt_path(root,receipt_id))
    if (not isinstance(receipt,dict) or receipt.get('version')!=1 or receipt.get('id')!=receipt_id
            or receipt.get('root')!=str(root) or receipt.get('kind') not in ('tools','extraction','suggestion','guidance','conversion')
            or receipt.get('state')!='complete' or receipt.get('seen')!=_seal(receipt)['seen']):
        raise Refused('CV_SETUP_RECEIPT', 'The CV setup receipt is incomplete, changed or belongs to another workspace.')
    return receipt


def _check_context(root, receipt, source):
    binding = receipt.get('source_binding')
    if binding is not None and not _same_source(binding,_source(root,source)):
        raise Refused('CV_SETUP_SOURCE_CHANGED', 'The currently selected CV path or bytes changed; use a fresh receipt.')
    context = receipt.get('context',{})
    if 'profile_sha256' in context and context['profile_sha256']!=_profile(root)['sha256']:
        raise Refused('CV_SETUP_PROFILE_CHANGED', 'Profile facts changed; inspect a fresh suggestion before confirming.')
    if 'role' in context and context['role']!=_role(root):
        raise Refused('CV_SETUP_ROLE_CHANGED', 'The chosen drafter, prompt or command changed; refresh the CV proposal.')
    if 'choices' in context and context['choices']!=_choices(root):
        raise Refused('CV_SETUP_CHOICES_CHANGED', 'The saved intake or CV strategy changed; refresh guidance.')
    if 'runtime_choices' in context and context['runtime_choices']!=_runtime_choices(root):
        raise Refused('CV_SETUP_CHOICES_CHANGED', 'Current CV settings changed; refresh the reviewed guidance.')


def _verify(root, receipt_id, source, stack):
    if receipt_id in stack:
        raise Refused('CV_SETUP_RECEIPT', 'CV setup receipt references must not form a cycle.')
    receipt = _read(root,receipt_id)
    _check_context(root,receipt,source)
    for kind, reference in receipt.get('references',{}).items():
        earlier = _verify(root,reference['id'],source,(*stack,receipt_id))
        if earlier['kind']!=kind or earlier['seen']!=reference['seen']:
            raise Refused('CV_SETUP_RECEIPT', 'A referenced CV setup receipt changed.')
    if receipt['kind']=='tools':
        cv.verify_source_files(receipt['result']['toolchain'])
        for name, recipe in receipt['result']['toolchain'].items():
            if name in ('pdf','latex'):
                cv.validate_recipe(recipe,output_format='text' if name=='pdf' else 'pdf')
    elif receipt['kind']=='extraction':
        cv.verify_extraction(receipt['result'])
    elif receipt['kind']=='guidance':
        for recipe in receipt['result'].get('settings',{}).get('application_materials',{}).get('recipes',{}).values():
            cv.validate_recipe(recipe)
    return receipt


@_typed
def verify(home, receipt_id, *, source=None):
    """Validate current receipt references and facts, with no writes or execution."""
    return copy.deepcopy(_verify(_root(home),receipt_id,source,()))


def _reference(receipt):
    return dict(id=receipt['id'],seen=receipt['seen'])


def _required(root, receipt_id, kind, source):
    receipt = _verify(root,receipt_id,source,())
    if receipt['kind']!=kind:
        raise Refused('CV_SETUP_RECEIPT', 'Choose the '+kind+' receipt for this operation.')
    return receipt


def _operate(root, kind, source, capture, action, *, optional_source=False):
    assert_writable(root)
    with locked(root):
        binding = _source(root,source,optional=optional_source)
        context, references, inputs = capture()
        receipt = dict(version=1,id=uuid4().hex,kind=kind,state='running',root=str(root),created_at=now(),
                       source_binding=binding,context=context,references=references)
        write_json(_receipt_path(root,receipt['id']),_seal(receipt))
    # The workspace lock is released during compilers and model transport.
    try:
        result = action(binding,inputs)
        _json(result)
        receipt['result'] = result
        with locked(root):
            _check_context(root,receipt,source)
            if kind=='tools':
                cv.verify_source_files(result['toolchain'])
            for ref_kind, ref in references.items():
                current = _required(root,ref['id'],ref_kind,source)
                if current['seen']!=ref['seen']:
                    raise Refused('CV_SETUP_RECEIPT', 'The selected technical or source receipt changed during preparation.')
            receipt.update(state='complete',result=result)
            receipt = _seal(receipt)
            write_json(_receipt_path(root,receipt['id']),receipt)
        return copy.deepcopy(receipt)
    except BaseException as error:
        with locked(root):
            receipt.update(state='failed',error=dict(code=getattr(error,'code','CV_SETUP_FAILED'),message=str(error)))
            write_json(_receipt_path(root,receipt['id']),_seal(receipt))
        raise


def _missing_tools(toolchain):
    """Plain words for each document tool that was not found, from dependencies.json."""
    import shutil
    declared = json.loads((CODE/'dependencies.json').read_text()).get('documentTools', [])
    present = {'pdftotext': 'pdf' in toolchain, 'pdflatex': 'latex' in toolchain,
               'pdftohtml': 'pdf' in toolchain and bool(
                   (Path(toolchain['pdf']['argv'][0]).parent/'pdftohtml').is_file() or shutil.which('pdftohtml'))}
    return [dict(row) for row in declared if not present.get(row['program'], True)]


@_typed
def tools(home, *, source=None, **options):
    """Offer pinned technical choices; invoking extract selects a tools receipt."""
    root = _root(home)
    def action(binding, inputs):
        result = cv.toolchain_proposal(**options)
        result['missing'] = _missing_tools(result['toolchain'])
        return result
    return _operate(root,'tools',source,lambda:({}, {}, None),action,optional_source=True)


@_typed
def extract(home, *, tools_id=None, source=None, run=None):
    root = _root(home)
    def capture():
        chosen = _required(root,tools_id,'tools',source) if tools_id is not None else None
        toolchain = chosen['result']['toolchain'] if chosen else {}
        selected = Path(_source(root,source)['path'])
        kind = cv.source_format(selected,cv.read_bytes(selected))
        if kind in ('pdf','latex') and 'pdf' not in toolchain:
            raise Refused('CV_TOOL_MISSING','Reading a PDF or LaTeX CV needs pdftotext. Install Poppler, then try again, or choose a Word or text copy of your CV.')
        if kind=='latex' and 'latex' not in toolchain:
            raise Refused('CV_TOOL_MISSING','Reading a LaTeX CV needs pdflatex. Install a TeX distribution such as MacTeX or TeX Live, then try again.')
        return {}, {'tools':_reference(chosen)} if chosen else {}, toolchain
    def action(binding,chosen):
        result = cv.extract(binding['selected_path'],destination=_path(root,'resume/extractions'),toolchain=chosen,run=run)
        if result['source']['path']!=binding['path'] or result['source']['sha256']!=binding['sha256']:
            raise Refused('CV_SETUP_SOURCE_CHANGED', 'The extraction did not read the selected source snapshot.')
        cv.verify_extraction(result)
        return result
    return _operate(root,'extraction',source,capture,action)


def _node(value,path):
    for part in path.split('.'):
        if isinstance(value,dict) and part in value:
            value = value[part]
        elif isinstance(value,list) and part.isdigit() and int(part)<len(value):
            value = value[int(part)]
        else:
            return False,None
    return True,copy.deepcopy(value)


@_typed
def suggest(workflow, *, extraction_id, source=None):
    root = _root(workflow.root)
    def capture():
        extracted = _required(root,extraction_id,'extraction',source)
        profile = _profile(root)
        role = _role(root,ready=True)
        return dict(profile_sha256=profile['sha256'],role=role), {'extraction':_reference(extracted)}, (extracted,profile)
    def action(binding,inputs):
        extracted, profile = inputs
        result = cv.propose_profile(workflow,extracted['result'])
        for row in result['proposals']:
            row['current_present'],row['current_value'] = _node(profile['value'],row['path'])
        return result
    return _operate(root,'suggestion',source,capture,action)


@_typed
def read(home, *, extraction_id, source=None):
    """Propose common profile facts from the extracted text, with no model.

    Rows have the drafter's suggestion shape, so the same profile confirmation
    accepts them. Nothing is written to the profile here.
    """
    import cv_reader
    root = _root(home)
    def capture():
        extracted = _required(root,extraction_id,'extraction',source)
        profile = _profile(root)
        return dict(profile_sha256=profile['sha256']), {'extraction':_reference(extracted)}, (extracted,profile)
    def action(binding,inputs):
        extracted, profile = inputs
        material = cv.verify_extraction(extracted['result'])
        proposals = cv_reader.read_facts(material['texts']['source.txt'],extracted['result']['source']['sha256'])
        for row in proposals:
            row['current_present'],row['current_value'] = _node(profile['value'],row['path'])
            row['matches_current'] = row['current_present'] and _same_fact(row['current_value'],row['value'])
        return dict(proposals=proposals,source_sha256=extracted['result']['source']['sha256'],
                    requires_confirmation=True,reader='career-cv-reader')
    return _operate(root,'suggestion',source,capture,action)


def _same_fact(current, proposed):
    if isinstance(current,dict) and 'value' in current:
        current = current['value']
    loose = lambda value: re.sub(r'^(https?://)?(www\.)?|/+$|\s+','',str(value).strip().lower()) if value is not None else None
    return current is not None and not isinstance(current,(dict,list)) and loose(current)==loose(proposed)


def _publish_copy(root, folder, name, data):
    """Write data under folder/name; never replace different bytes already there."""
    target = _path(root,folder+'/'+name)
    if target.exists() and target.read_bytes()!=data:
        stem, suffix = Path(name).stem, Path(name).suffix
        target = _path(root,folder+'/'+stem+'-'+hashlib.sha256(data).hexdigest()[:8]+suffix)
    if not target.exists():
        target.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        partial = target.with_name('.'+target.name+'.'+uuid4().hex)
        partial.write_bytes(data)
        partial.replace(target)
    return target


@_typed
def convert(home, *, extraction_id, tools_id, source=None):
    """Make an editable LaTeX copy of the selected CV and compile it to PDF.

    The .tex and .pdf go to resume/latex/ beside the original, which stays as it
    was. The person decides afterwards whether to use the LaTeX version.
    """
    import cv_latex
    root = _root(home)
    def capture():
        extracted = _required(root,extraction_id,'extraction',source)
        chosen = _required(root,tools_id,'tools',source)
        return {}, {'extraction':_reference(extracted),'tools':_reference(chosen)}, (extracted,chosen)
    def action(binding,inputs):
        extracted, chosen = inputs
        toolchain = chosen['result']['toolchain']
        if 'latex' not in toolchain:
            raise Refused('CV_TOOL_MISSING','Making a LaTeX CV needs pdflatex. Install a TeX distribution such as MacTeX or TeX Live, then try again.')
        original = Path(binding['selected_path'])
        work = _path(root,'resume/conversions/'+uuid4().hex)
        made = cv_latex.convert(original,workdir=work,toolchain=toolchain)
        stem = re.sub(r'^[0-9a-f]{64}-','',original.stem) or 'cv'
        tex = _publish_copy(root,'resume/latex',stem+'.tex',made['tex'].encode())
        pdf = _publish_copy(root,'resume/latex',tex.stem+'.pdf',cv.read_bytes(made['pdf']))
        return dict(kind=made['kind'],pages=made['pages'],template=made['template'],layout=made['layout'],build=made['build'],
                    tex=dict(path=str(tex),relative=tex.relative_to(root).as_posix(),sha256=cv.file_hash(tex)),
                    pdf=dict(path=str(pdf),relative=pdf.relative_to(root).as_posix(),sha256=cv.file_hash(pdf)),
                    scratch=str(work))
    return _operate(root,'conversion',source,capture,action)


UPLOAD_SUFFIXES = ('.pdf', '.docx', '.tex', '.latex', '.txt', '.md')


@_typed
def upload(home, *, name, data):
    """Keep an uploaded CV in resume/uploads/ and return its path for the intake answer."""
    root = _root(home)
    assert_writable(root)
    clean = re.sub(r'[^A-Za-z0-9 ._()-]+','',Path(str(name)).name).strip(' .') or 'cv'
    if Path(clean).suffix.lower() not in UPLOAD_SUFFIXES:
        raise Refused('CV_UPLOAD','Choose a PDF, Word (.docx), LaTeX (.tex) or text CV.')
    if not isinstance(data,bytes) or not 0 < len(data) <= cv.MAX_BYTES:
        raise Refused('CV_UPLOAD','Choose a nonempty CV of at most 32 MB.')
    if Path(clean).suffix.lower()=='.docx':
        cv.docx_text(data)
    with locked(root):
        target = _publish_copy(root,'resume/uploads',clean,data)
    return dict(path=str(target),relative=target.relative_to(root).as_posix(),name=target.name,
                sha256=hashlib.sha256(data).hexdigest())


@_typed
def candidates(home):
    """CV files already in the workspace's resume folder, newest first."""
    root = _root(home)
    folder = _path(root,'resume')
    skip = ('extractions','conversions','.private')
    rows = []
    for path in folder.rglob('*') if folder.is_dir() else ():
        relative = path.relative_to(root)
        if (path.is_file() and not path.is_symlink() and path.suffix.lower() in UPLOAD_SUFFIXES
                and not any(part in skip or part.startswith('.') for part in relative.parts[1:-1])
                and not path.name.startswith('.') and path.name not in ('selection.json',)
                and (path.suffix.lower() not in ('.tex','.latex') or b'\\documentclass' in path.read_bytes()[:65536])):
            rows.append(dict(path=str(path),relative=relative.as_posix(),name=path.name,
                             modified=path.stat().st_mtime,size=path.stat().st_size))
    return dict(files=sorted(rows,key=lambda row:-row['modified'])[:200])


@_typed
def status(home):
    """Newest complete receipts of each kind for the current intake CV (no writes)."""
    root = _root(home)
    current = _source(root,optional=True)
    found = {}
    folder = _path(root,'.private/cv-setup/receipts')
    for path in sorted(folder.glob('*.json'),key=lambda p:p.stat().st_mtime,reverse=True) if folder.is_dir() else ():
        try:
            receipt = _read(root,path.stem)
        except Refused:
            continue
        if receipt['kind'] in found or receipt['kind']=='guidance':
            continue
        if receipt['kind']!='tools' and not _same_source(receipt['source_binding'],current):
            continue
        try:
            _verify(root,receipt['id'],None,())
        except Refused:
            if receipt['kind'] in ('tools','extraction'):
                continue
            receipt = dict(receipt,stale=True)
        found[receipt['kind']] = receipt
    return dict(source=current,receipts=found)


@_typed
def guidance(home, *, extraction_id, tools_id=None, source=None, recipe=None, strategy=None, instructions=None,
             update_resume=None, convert_latex=None, role_key=None, role_context=None):
    root = _root(home)
    def capture():
        extracted = _required(root,extraction_id,'extraction',source)
        selected = _required(root,tools_id,'tools',source) if tools_id else None
        choices = _choices(root)
        refs = {'extraction':_reference(extracted), **({'tools':_reference(selected)} if selected else {})}
        role = _role(root)
        return dict(profile_sha256=_profile(root)['sha256'],role=role,choices=choices,runtime_choices=_runtime_choices(root)),refs,(extracted,selected,choices,_settings(root),role['role'])
    def action(binding,inputs):
        extracted, selected, choices, settings, role = inputs
        curation = choices.get('cv_curation',settings.get('resume_strategy',{}))
        intake = choices.get('intake_resume',settings.get('resume_strategy',{}))
        name = strategy if strategy is not None else curation.get('strategy',settings.get('resume_mode'))
        if name is None:
            return dict(settings={},needed_choices=['cv_curation.strategy'],requires_confirmation=True,ready=False)
        chosen_recipe = recipe if recipe is not None else selected['result']['toolchain'].get('latex') if selected else None
        result = cv.guided_choices(strategy=name,source=binding['selected_path'],extraction=extracted['result'],recipe=chosen_recipe,
            instructions=instructions if instructions is not None else curation.get('instructions',''),
            update_resume=update_resume if update_resume is not None else intake.get('update_resume',False),
            convert_latex=convert_latex if convert_latex is not None else intake.get('convert_latex',False),
            role_key=role_key,role_context=role_context)
        result['settings'].update(resume=extracted['result']['text']['path'],resume_source=extracted['result']['source']['path'])
        if result['settings']['application_materials']['resume'].get('mode')=='generate':
            if not role['enabled']:
                result['needed_choices'].append('drafter.enabled')
            result['needed_choices'].extend('drafter.'+key for key in role['missing'])
            if role['complete']:
                try:
                    from models import command
                    command(settings,role,dict(root=str(root),role='drafter',output=str(root/'.private/cv-role-result')))
                except Refused as error:
                    if error.code=='AGENT_CONFIG':
                        result['needed_choices'].append('drafter.agent_command')
                    else:
                        raise
            if chosen_recipe and chosen_recipe.get('source_format')=='latex' and not chosen_recipe.get('template'):
                result['needed_choices'].append('latex_render_template')
        result['ready'] = False  # This is configuration data, never a prepared CV.
        return result
    return _operate(root,'guidance',source,capture,action)


def _lossless_json_value(value, ancestors=frozenset()):
    if type(value) in (dict,list):
        if id(value) in ancestors:
            raise Refused('CV_SETUP_FACTS', 'The selected patch contains a native container JSON cannot preserve.')
        ancestors = ancestors | {id(value)}
        if type(value) is dict:
            if any(type(key) is not str for key in value):
                raise Refused('CV_SETUP_FACTS', 'The selected patch contains native mapping keys JSON would convert; review that container explicitly.')
            children = value.values()
        else:
            children = value
        for child in children:
            _lossless_json_value(child,ancestors)
    elif value is not None and type(value) not in (str,int,float,bool):
        raise Refused('CV_SETUP_FACTS', 'The selected patch contains native values JSON would convert; review that container explicitly.')


def _fact_patch(profile, proposals, accepted):
    rows = {row['path']:row['value'] for row in proposals}
    if (not isinstance(accepted,list) or any(not isinstance(path,str) or path not in rows for path in accepted)
            or len(set(accepted))!=len(accepted)):
        raise Refused('CV_SETUP_FACTS', 'Confirm an explicit list of distinct observed proposal paths.')
    ordered = sorted(accepted,key=lambda path:(len(path.split('.')),
        tuple((0,int(part)) if part.isdigit() else (1,part) for part in path.split('.'))))
    retained = []
    for path in ordered:
        for parent in retained:
            if path.startswith(parent+'.'):
                exists, value = _node(rows[parent],path[len(parent)+1:])
                if not exists or _digest(value)!=_digest(rows[path]):
                    raise Refused('CV_SETUP_FACTS', 'Selected profile paths conflict between a container and its descendant.')
                break
        else:
            retained.append(path)
    facts = {path.split('.')[0]:copy.deepcopy(profile[path.split('.')[0]]) for path in retained if path.split('.')[0] in profile}
    for path in retained:
        parts = path.split('.')
        node = facts
        for index, part in enumerate(parts):
            last = index==len(parts)-1
            replacement = copy.deepcopy(rows[path]) if last else [] if parts[index+1].isdigit() else {}
            if isinstance(node,dict):
                if last or part not in node:
                    node[part] = replacement
                node = node[part]
            elif isinstance(node,list) and part.isdigit() and int(part)<=len(node):
                position = int(part)
                if position==len(node):
                    node.append(replacement)
                elif last:
                    node[position] = replacement
                node = node[position]
            else:
                raise Refused('CV_SETUP_FACTS', 'The selected path conflicts with existing profile structure or skips list entries.')
    try:
        _lossless_json_value(facts)
        _json(facts)
    except (ValueError,TypeError) as error:
        raise Refused('CV_SETUP_FACTS', 'The selected patch cannot preserve an existing container through JSON profile answers; review that container explicitly.') from error
    return facts


@_typed
def attachment(home, *, accepted_paths, expected_revision, seen, by, suggestion_id=None, guidance_id=None, source=None):
    """Pure data for the existing personal profile-answer/configure action.

    Caller holds the existing onboarding root lock while saving the answer and
    derived cv_documents state. Call again inside configuration preview/apply to
    validate current references, before writing any runtime file.
    """
    root = _root(home)
    if by not in PERSON_BY:
        raise Refused('PERSON_APPROVAL', 'Confirm CV facts and settings through the existing personal setup action.')
    view = onboarding.plan(root)
    if type(expected_revision) is not int or expected_revision!=view['revision']:
        raise Refused('ONBOARDING_STALE', 'Use the exact current onboarding revision.')
    ids = {key:value for key,value in (('suggestion',suggestion_id),('guidance',guidance_id)) if value is not None}
    if not ids or not isinstance(seen,dict) or set(seen)!=set(ids):
        raise Refused('CV_SETUP_SEEN', 'Supply the exact seen map for every requested CV setup receipt.')
    receipts = {kind:_required(root,receipt_id,kind,source) for kind,receipt_id in ids.items()}
    if any(seen[kind]!=receipt['seen'] for kind,receipt in receipts.items()):
        raise Refused('CV_SETUP_SEEN', 'The CV proposal changed; inspect the current source quotes and choices.')
    if 'suggestion' not in receipts and accepted_paths!=[]:
        raise Refused('CV_SETUP_FACTS', 'Guidance-only setup cannot confirm unobserved profile facts.')
    bindings = [receipt['source_binding'] for receipt in receipts.values()]
    if any(not _same_source(bindings[0],binding) for binding in bindings[1:]):
        raise Refused('CV_SETUP_SOURCE_CHANGED', 'Fact and document proposals must name the same selected CV source.')
    selected = dict(version=1,receipts={kind:_reference(receipt) for kind,receipt in receipts.items()},
                    source_binding=copy.deepcopy(bindings[0]),accepted_paths=copy.deepcopy(accepted_paths))
    if 'guidance' in receipts:
        selected.update(settings=copy.deepcopy(receipts['guidance']['result']['settings']),
                        pending=copy.deepcopy(receipts['guidance']['result']['needed_choices']))
    else:
        selected.update(settings={},pending=[])
    result = dict(cv_documents=selected,submission_authority=False,services_started=False)
    if 'suggestion' in receipts:
        result['profile_answer'] = {'facts':_fact_patch(_profile(root)['native'],receipts['suggestion']['result']['proposals'],accepted_paths)}
    return result
