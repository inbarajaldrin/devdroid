"""Prepare explicitly selected application files; never fills, approves or submits.

prepare(workflow, rec, *, choices=None, roles=None, run=None) returns a JSON receipt.
roles is an explicit nonempty list of resume/portfolio/cover_letter; None keeps
the default of all three. Only requested roles produce files or holds. choices
defaults to settings.application_materials (an optional object):
  resume/portfolio/cover_letter: {mode: ready|generate, source?, recipe?,
                                instructions?, evidence?: {sha256, policy_digest}}
  resume/portfolio: {mode: source-policy, inputs?: {resume_arg?, generic?, resume?}}
  resume/portfolio/cover_letter: {mode: source-stage, plan: {path, sha256},
                                 operation, inputs: {adir, ...source_inputs}}
  source_policy: explicit reviewed adapter descriptor plus pinned private binding
  recipes: {name: {source_format: text|latex, template?, resource_roots?, executable_sha256, dependencies: {path: sha},
                  argv: [absolute_executable, ...{source}...{output}...],
                  timeout_seconds: 1..120, output_name: filename.pdf}}
  policies: {role: {enabled: bool, distinct_from: [resume|resume_pdf|resume_source],
                   reject_names: [case-insensitive filename], source?: JSON}}

Policies are explicit user/source data, not immutable portfolio restrictions.
The old portfolio rule is expressible with all three distinct_from references
and its exact CV submission filename. No legacy source is imported or retired.
Record materials.evidence[role] may carry a prior receipt file's sha256 and
policy_digest. Historical files do not prove a newly selected generation policy.
For ready files, an explicit record.materials.<role>_pdf wins over a ready
choice.source and the global resume_pdf. source_origin records that precedence.
For generation, choice.source selects the drafting text independently of the
global resume text. Only the semantic target projection enters the drafter input
and policy fingerprint; application ledger and material evidence do not.
verify(workflow, rec, receipt, *, roles=None) only reads current inputs and returns
{role: validated_file_entry}; it never prepares, drafts or builds. None verifies
the receipt's selected files; explicit roles require those files. Engine reuse
requires record.materials.<role>_pdf to select the exact prepared path. Explicit
choice snapshots remain valid only while no settings configuration overrides
them. Settings-origin receipts bind configuration presence and relevant values.
Current materials.prepared[role] provenance is used only when its path, policy
and actual byte proof match the record selection. Ready copies retain logical
source aliases; generated text inputs are not aliases for their resulting PDFs.
Source-policy selection uses SourceMaterials' public selector and verified bytes;
its own submission name enters the same immutable publisher. The receipt binds
the minimal original record and complete source evidence into its policy path.
Only that exact receipt can restore an input replaced by a prepared copy.

Generation consumes UTF-8 text or an explicit cv_documents extraction snapshot.
Pinned text renderers or LaTeX compilers render literal drafted text. LaTeX uses
a chosen pinned template, no shell escape and a supplied scratch snapshot.
Generated commands never run; models and execution effort are explicit choices.
The receipt proves file bytes and preparation steps, not factual correctness,
document quality, upload success, personal approval or submission authority.
Attempt directories retain logs. Final files live at immutable role/policy/byte
addresses under materials/prepared; repeated preparation preserves upload paths.
"""
from __future__ import annotations

import contextlib

import copy
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import uuid
import stat

from answer_fields import draft_supported
from roles import RoleCatalog
from runtime import Refused, assert_writable, read_json, slug, write_json, write_text

ROLES = ('resume', 'portfolio', 'cover_letter')
MAX_BYTES = 32 * 1024 * 1024


def _digest(value):
    def scalar(value):
        if isinstance(value, (datetime.date, datetime.datetime)):
            return value.isoformat()
        raise Refused('MATERIAL_CONTEXT', 'Material context must contain JSON data or date scalars.')
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False,
                                    allow_nan=False, default=scalar).encode()).hexdigest()


def _object(value, label):
    if not isinstance(value, dict):
        raise Refused('MATERIAL_CONFIG', label + ' must be an object.')
    return value


def _source(root, value):
    if not isinstance(value, str) or not value or '\0' in value:
        raise Refused('MATERIAL_SOURCE_REQUIRED', 'Choose an existing source file explicitly.')
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = root / ('data/' + value if value.startswith('applications/') else value)
    return path.resolve()


def _bytes(path):
    if not path.is_file() or not 0 < path.stat().st_size <= MAX_BYTES:
        raise Refused('MATERIAL_SOURCE_REQUIRED', 'Choose a nonempty regular file of at most 32 MiB.')
    return path.read_bytes()


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _pdf(data):
    if not data.startswith(b'%PDF-') or not data.rstrip().endswith(b'%%EOF'):
        raise Refused('MATERIAL_PDF', 'The chosen file has no complete PDF envelope.')


def _strategy(root, settings):
    saved = _object(read_json(root / 'resume/selection.json', {}), 'resume/selection.json')
    policy = _object(settings.get('resume_strategy', {}), 'resume_strategy')
    name = settings.get('resume_mode') or policy.get('strategy') or saved.get('strategy')
    for other in (policy.get('strategy'), saved.get('strategy')):
        if other and name != other:
            raise Refused('MATERIAL_STRATEGY_CONFLICT', 'The saved CV strategy choices disagree; confirm the current choice.')
    instructions = policy.get('instructions', saved.get('instructions', ''))
    if not isinstance(instructions, str):
        raise Refused('MATERIAL_CONFIG', 'CV instructions must be text.')
    flags = {key:policy.get(key, saved.get(key, False)) for key in ('update_resume','convert_latex')}
    if any(type(value) is not bool for value in flags.values()):
        raise Refused('MATERIAL_CONFIG', 'CV update and conversion choices must be boolean.')
    return dict(name=name, instructions=instructions, **flags,
                source_selection={key:saved[key] for key in ('path','sha256','sha') if key in saved})


def _prepared_record(root, role, path, rec):
    material = _object(rec.get('materials') or {}, 'Record materials')
    prepared = _object(material.get('prepared') or {}, 'Prepared material metadata').get(role)
    current = material.get(role+'_pdf')
    if not isinstance(prepared, dict) or not current or not prepared.get('path'):
        return None
    if path != _source(root, current) or path != _source(root, prepared['path']):
        return None
    proof = _object(material.get('evidence') or {}, 'Record evidence').get(role)
    actual = _sha(_bytes(path))
    if (not isinstance(proof, dict) or prepared.get('sha256') != actual or proof.get('sha256') != actual
            or not isinstance(prepared.get('policy_digest'), str) or proof.get('policy_digest') != prepared['policy_digest']):
        raise Refused('MATERIAL_PROVENANCE', 'Current prepared source metadata does not match its record byte proof.')
    if (not path.is_relative_to(root/'data/applications') or
            list(path.parts[-6:-1]) != ['materials','prepared',role,prepared['policy_digest'],actual]):
        raise Refused('MATERIAL_PROVENANCE', 'Prepared source metadata does not have its immutable identity path.')
    return prepared


def _recorded_source(value):
    if not isinstance(value, str) or '\0' in value or not Path(value).is_absolute() or '..' in Path(value).parts:
        raise Refused('MATERIAL_PROVENANCE', 'Source provenance needs its originally resolved absolute path.')
    return Path(value)  # Do not resolve a historical path through newly changed links.


def _source_alias(root, role, path, rec):
    prepared = _prepared_record(root, role, path, rec)
    if not prepared or 'generation' in prepared:
        return None
    if prepared.get('source_origin') == SOURCE_POLICY_ORIGIN:
        entry = _source_copy_entry(root,rec,role,prepared,path.parents[5])
        return _recorded_source(entry['source_path']), entry['source_sha256']
    if prepared.get('source_origin') == SOURCE_STAGE_ORIGIN:
        return _stage_origin_alias(root,rec,role,prepared,path)
    allowed = {'record.materials.'+role+'_pdf','choices.'+role+'.source',
               'settings.application_materials.'+role+'.source'} | ({'settings.resume_pdf'} if role=='resume' else set())
    if prepared.get('source_origin') not in allowed or prepared.get('source_sha256') != prepared['sha256']:
        raise Refused('MATERIAL_PROVENANCE', 'A ready-copy source alias needs exact source and prepared byte identity.')
    return _recorded_source(prepared.get('source_path')), prepared['source_sha256']


def _constraints(root, role, selected, rec, all_files, policy):
    if not policy:
        return
    policy = _object(policy, 'Material policy')
    if type(policy.get('enabled')) is not bool:
        raise Refused('MATERIAL_POLICY', 'Explicitly enable or disable the selected source policy.')
    if not policy['enabled']:
        return
    references, names = policy.get('distinct_from', []), policy.get('reject_names', [])
    if (not isinstance(references, list) or any(ref not in ('resume', 'resume_pdf', 'resume_source') for ref in references)
            or not isinstance(names, list) or any(not isinstance(name, str) for name in names)):
        raise Refused('MATERIAL_POLICY', 'Use explicit material references and excluded filenames.')
    alias = _source_alias(root, role, selected, rec)
    for ref in references:
        value = all_files.get('resume') if ref == 'resume' else (rec.get('materials') or {}).get(ref)
        if value:
            other = _source(root, value)
            if other.is_file() and selected == other:
                raise Refused('MATERIAL_POLICY', role + ' conflicts with a source-owned distinct-file rule.')
            other_alias = _source_alias(root, 'resume', other, rec)
            same_source = (alias and other_alias and alias == other_alias or
                           alias and alias[0] == other and other.is_file() and _sha(_bytes(other)) == alias[1] or
                           other_alias and other_alias[0] == selected and _sha(_bytes(selected)) == other_alias[1])
            if same_source:
                raise Refused('MATERIAL_POLICY', role + ' aliases a file excluded by the selected source policy.')
    if selected.name.casefold() in {name.casefold() for name in names}:
        raise Refused('MATERIAL_POLICY', role + ' has a filename excluded by the selected source policy.')


def _recipe(config):
    from cv_documents import validate_recipe
    return validate_recipe(config)


def _generation_scope(role, choice, strategy):
    if 'scope' in choice:
        scope = choice['scope']
    else:
        name = (strategy or {}).get('name') if role=='resume' else None
        scope = {'as-is':'source','latex':'source','master':'master','per-role':'per-role'}.get(name if isinstance(name,str) else '', 'per-application')
    if scope not in ('source', 'master', 'per-role', 'per-application'):
        raise Refused('MATERIAL_SCOPE', 'Choose source conversion, master, per-role or per-application scope explicitly.')
    return scope


def _generation_material(workflow, rec, role, choice, strategy):
    from cv_documents import verify_extraction
    source = _source(Path(workflow.root).resolve(), choice.get('source'))
    raw = _bytes(source)
    if choice.get('extraction') is not None:
        snapshot = verify_extraction(choice['extraction'])
        if source != Path(choice['extraction']['text']['path']) or _sha(raw) != choice['extraction']['text']['sha256']:
            raise Refused('CV_SOURCE_CHANGED', 'Use the exact extracted text associated with the selected original source.')
    else:
        try:
            text = raw.decode('utf-8')
        except UnicodeDecodeError as error:
            raise Refused('MATERIAL_SOURCE_TEXT', 'Extract the selected PDF/LaTeX into its reviewed text snapshot first.') from error
        if source.suffix.lower() in ('.tex','.latex') or raw.startswith(b'%PDF-'):
            raise Refused('MATERIAL_SOURCE_TEXT', 'Extract the selected PDF/LaTeX into its reviewed text snapshot first.')
        snapshot = {'complete':True,'texts':{'source.txt':text},'files':{'source.txt':{'sha256':_sha(raw)}}}
    scope = _generation_scope(role, choice, strategy)
    target = _target(workflow, rec)
    if scope in ('source','master'):
        target = {}
    if scope == 'per-role':
        if not isinstance(choice.get('role_key'),str) or not choice['role_key'].strip() or not isinstance(choice.get('role_context'),dict):
            raise Refused('MATERIAL_SCOPE', 'A per-role version requires its chosen role key and role facts.')
        target = {'role_key':choice['role_key'],'role_context':copy.deepcopy(choice['role_context'])}
    material = dict(workflow.material(rec, resume_source=source), posting=target)
    # Employer-specific adapter data is not part of a reusable master/role document.
    if scope != 'per-application':
        material.pop('site_knowledge', None)
    return source, raw, snapshot, material


def _generate(workflow, rec, role, choice, recipe, strategy, work, run):
    from cv_documents import latex_document, run_recipe, verify_build
    from runtime import locked
    root = Path(workflow.root).resolve()
    recipe = _recipe(recipe)
    if role == 'resume' and (strategy['name'] == 'latex' or strategy['convert_latex']) and recipe['source_format'] != 'latex':
        raise Refused('MATERIAL_TOOLCHAIN_UNSUPPORTED', 'Use the selected LaTeX compiler and template to perform LaTeX conversion.')
    if recipe['source_format'] == 'latex' and not recipe.get('template'):
        raise Refused('CV_TEMPLATE', 'Choose a pinned template before drafting LaTeX output.')
    try:
        source, raw, snapshot, material = _generation_material(workflow, rec, role, choice, strategy)
        text = raw.decode('utf-8')
    except UnicodeDecodeError as error:
        raise Refused('MATERIAL_SOURCE_TEXT', 'Extract the chosen PDF/LaTeX source before drafting document text.') from error
    selected = RoleCatalog(root).get('drafter', require_ready=True)
    scope = _generation_scope(role, choice, strategy)
    context = dict(material, operation='application-material', material_role=role, strategy=strategy if role=='resume' else None,
                   document_scope=scope,
                   instructions=choice.get('instructions', ''), source={'text':text, 'format':'text', 'sha256':_sha(raw)},
                   output_contract={'value':'Complete literal UTF-8 document text, never code or commands.',
                                    'evidence':['Exact personal excerpts supporting the document.']}, material=snapshot)
    scoped = scope in ('source','master','per-role')
    key = _digest({'context':context,'role':selected,'recipe':recipe,'choice':_choice_semantics(choice)})
    cache = root/'resume/generation-cache'/key
    if any(path.is_symlink() for path in (cache,*cache.parents)):
        raise Refused('MATERIAL_PATH', 'Reusable document caches cannot follow symbolic links.')
    # Shared-scope caches serialize only their exact complete generation context.
    lock = locked(cache) if scoped else contextlib.nullcontext()
    with lock:
        cached = read_json(cache/'receipt.json',{}) if scoped else {}
        if cached:
            path = Path(cached['path'])
            if (cached.get('context_digest') != key or not path.resolve().is_relative_to((root/'resume/prepared').resolve())
                    or _sha(_bytes(path)) != cached.get('sha256')):
                raise Refused('MATERIAL_COLLISION', 'The reusable document cache no longer matches its byte identity.')
            verify_build(cached['details']['build'])
            return path, copy.deepcopy(cached['details'])
        draft = workflow.agents.task('drafter', context)
        after = RoleCatalog(root).get('drafter', require_ready=True)
        if _digest(selected) != _digest(after):
            raise Refused('MATERIAL_ROLE_CHANGED', 'Drafter choices changed during preparation.')
        if (not isinstance(draft, dict) or not isinstance(draft.get('value'), str) or not draft['value'].strip()
                or len(draft['value'].encode()) > MAX_BYTES or not draft_supported(draft, material, {'name':role})):
            raise Refused('MATERIAL_DRAFT', 'The drafter returned no supported document text and personal evidence.')
        if (role=='resume' and strategy['name'] in ('as-is','latex') and not strategy['instructions'] and not strategy['update_resume']
                and not choice.get('instructions') and draft['value'] != text):
            raise Refused('MATERIAL_AS_IS', 'A source conversion must preserve its exact text; confirm revisions before rewriting.')
        _recipe(recipe)
        generated = work / ('source.tex' if recipe['source_format']=='latex' else 'source.txt')
        write_text(generated, latex_document(draft['value'], recipe) if recipe['source_format']=='latex' else draft['value'])
        output, build = run_recipe(recipe, generated, work, run=run)
        data = _bytes(output); _pdf(data)
        if source.read_bytes() != raw:
            raise Refused('MATERIAL_SOURCE_CHANGED', 'Source material changed during preparation.')
        details = dict(source_path=str(source), source_sha256=_sha(raw), draft_sha256=_sha(draft['value'].encode()),
            draft_evidence=copy.deepcopy(draft.get('claims', draft.get('evidence'))),
            role={key:selected[key] for key in ('name','app','model','reasoning_effort')},
            role_prompt_sha256=_sha(selected['prompt'].encode()), recipe=recipe,
            build_argv=build['argv'], build=build, content_review_required=True,
            document_scope=scope, generation_context_digest=key)
        if recipe['source_format']=='latex':
            details['latex_source'] = {'path':str(generated),'sha256':_sha(_bytes(generated))}
        if scoped:
            output = _publish(root/'resume', work, role, key, output.name, data)
            write_json(cache/'receipt.json',dict(context_digest=key,path=str(output),sha256=_sha(data),details=details))
        return output, details


def _target(workflow, rec):
    """One projection using the actual registered site before engine normalization."""
    posting = _object(rec.get('posting') or {}, 'Posting facts')
    proof_site = workflow.proof_site(rec) if callable(getattr(workflow, 'proof_site', None)) else rec.get('proof_site', rec.get('login', rec.get('site')))
    return {**{key:copy.deepcopy(rec.get(key)) for key in ('id','company','title','posting','site','job_key','application_id',
                'description','company_info','summary_ai','location','country','department','employment_type','requirements')},
            'url':posting.get('apply_url') or rec.get('url'),
            'site':proof_site or rec.get('site'), 'proof_site':proof_site}


def _choice_semantics(choice):
    result = {k:copy.deepcopy(v) for k,v in choice.items() if k!='evidence'}
    if isinstance(result.get('extraction'),dict):
        extraction = result['extraction']
        result['extraction'] = {key:extraction.get(key) for key in ('version','source','text','pdf','source_files','source_choices','toolchain')}
        result['extraction']['toolchain_files'] = [build.get('files') for build in extraction.get('builds',[])]
    return result


def _prior_generation(workflow, rec, role, previous, path):
    if not previous or 'generation' not in previous:
        return {}
    details = copy.deepcopy(_object(previous['generation'], 'Originating generation evidence'))
    reference = previous.get('receipt')
    if reference is not None:
        directory = Path(workflow.adir(rec['id'])).resolve()
        if not isinstance(reference,str) or Path(reference).is_absolute():
            raise Refused('MATERIAL_PROVENANCE', 'Originating generation receipts must stay inside this application.')
        receipt = directory/reference
        if not receipt.resolve().is_relative_to(directory) or any(p.is_symlink() for p in (receipt,*receipt.parents)):
            raise Refused('MATERIAL_PROVENANCE', 'Originating generation receipts must stay inside this application.')
        original = read_json(receipt,{})
        entry = original.get('files',{}).get(role,{})
        if (entry.get('path') != str(path) or entry.get('sha256') != _sha(_bytes(path))
                or entry.get('policy_digest') != previous.get('policy_digest')):
            raise Refused('MATERIAL_PROVENANCE', 'Originating generation receipt does not match the selected immutable file.')
        keys = ('source_path','source_sha256','draft_sha256','draft_evidence','role','role_prompt_sha256',
                'recipe','build_argv','build','latex_source','document_scope','generation_context_digest')
        details.update({key:copy.deepcopy(entry[key]) for key in keys if key in entry})
    if details.get('build'):
        from cv_documents import verify_build
        verify_build(details['build'])
    return {**details,'content_review_required':True}


def semantic_choices(config):
    """Stable choices for caller digests, excluding attempt argv and proof fields."""
    result = copy.deepcopy(_object(config, 'Material choices'))
    for role in ROLES:
        if role in result:
            result[role] = _choice_semantics(_object(result[role], role+' choice'))
    return result


SOURCE_POLICY_ORIGIN = 'settings.application_materials.source_policy'


def _source_owner(workflow, config):
    from source_materials import SourceMaterials
    from site_adapters import SiteAdapters
    return SourceMaterials(workflow.root, config.get('source_policy'), adapters=SiteAdapters())


def _stored_source_context(entry, role, pid):
    context = _object(entry.get('source_context'), 'Source material context')
    if set(context) != {'record','evidence','policy'}:
        raise Refused('MATERIAL_PROVENANCE', 'The prepared source needs its complete selection context.')
    fingerprint = _object(context['policy'], 'Source policy fingerprint')
    record = _object(context['record'], 'Original source record')
    evidence = _object(context['evidence'], 'Source selection evidence')
    target = _object(fingerprint.get('target'), 'Source policy target')
    selection = dict(record=context['record'], evidence=context['evidence'])
    if (fingerprint.get('role') != role or target.get('id') != pid or
            fingerprint.get('source_selection') != selection or _digest(fingerprint) != entry.get('policy_digest') or
            record.get('id') != pid):
        raise Refused('MATERIAL_PROVENANCE', 'The prepared source context differs from its immutable policy identity.')
    selected = _object(evidence.get('selected'), 'Selected source')
    current = _object(selected.get('current'), 'Selected source byte proof')
    result = _object(evidence.get('result'), 'Source result')
    if (entry.get('source_origin') != SOURCE_POLICY_ORIGIN or result.get('status') != 'selected' or
            entry.get('source_sha256') != entry.get('sha256') or
            current.get('sha256') != entry.get('sha256') or
            result.get('submission_name') != entry.get('name')):
        raise Refused('MATERIAL_PROVENANCE', 'The source receipt does not describe these prepared bytes and name.')
    return context


def _source_copy_entry(root, rec, role, previous, directory):
    reference = previous.get('receipt')
    if not isinstance(reference,str) or Path(reference).is_absolute():
        raise Refused('MATERIAL_RECEIPT', 'The source copy needs its owned preparation receipt.')
    path = directory/reference
    if not path.resolve().is_relative_to(directory) or any(p.is_symlink() for p in (path,*path.parents)):
        raise Refused('MATERIAL_RECEIPT', 'Source preparation receipts must stay inside the application.')
    receipt = read_json(path,{})
    if receipt.get('posting_id') != rec['id'] or receipt.get('prepared_directory') != str(directory/'materials/prepared'):
        raise Refused('MATERIAL_RECEIPT', 'The source copy receipt belongs to another application.')
    entry = choose(receipt,role)
    if any(entry.get(key) != previous.get(key) for key in ('path','sha256','policy_digest','source_origin','source_path','source_sha256')):
        raise Refused('MATERIAL_PROVENANCE', 'Source copy metadata differs from its owned receipt.')
    _stored_source_context(entry,role,rec['id'])
    if Path(entry['source_path']) != root/entry['source_context']['evidence']['selected']['logical_path']:
        raise Refused('MATERIAL_PROVENANCE', 'The source copy path differs from its admitted logical origin.')
    return entry


def _source_record(workflow, rec, role, owner, demanded=()):
    """Restore source inputs only through a byte- and policy-bound prepared receipt."""
    root = Path(workflow.root).resolve()
    projected = owner.record_input(rec, role)
    fields = projected.get('materials', {})
    material = _object(rec.get('materials') or {}, 'Record materials')
    prepared = _object(material.get('prepared') or {}, 'Prepared material metadata')
    deferred = []
    for previous_role in ('resume','portfolio'):
        field = previous_role+'_pdf'
        old = prepared.get(previous_role)
        if field not in fields or not isinstance(old,dict) or old.get('source_origin') != SOURCE_POLICY_ORIGIN:
            continue
        if material.get(field) != old.get('path'):
            continue
        if material[field] not in demanded:
            deferred.append(material[field])
            continue
        context_role = previous_role
        target = prepared.get(role)
        if (isinstance(target,dict) and target.get('source_origin') == SOURCE_POLICY_ORIGIN and
                material.get(role+'_pdf') == target.get('path')):
            context_role = role
        previous = _prepared_record(root, context_role, _source(root, material[context_role+'_pdf']), rec)
        directory = Path(workflow.adir(rec['id'])).resolve()
        entry = _source_copy_entry(root,rec,context_role,previous,directory)
        context = _stored_source_context(entry,context_role,rec['id'])
        original = context['record'].get('materials', {})
        if field in original:
            fields[field] = copy.deepcopy(original[field])
        else:
            if 'record.materials' not in context['evidence']['result'].get('record_reads',[]):
                raise Refused('MATERIAL_PROVENANCE','The prior source never read this fallback; explicitly select its original reference before using it.')
            fields.pop(field,None)
    if not fields:projected.pop('materials',None)
    return projected, deferred


def _select_source(workflow, rec, role, choice, config, *, previous=None):
    if set(choice)-{'mode','inputs','evidence'} or not isinstance(choice.get('inputs',{}),dict):
        raise Refused('MATERIAL_CONFIG', 'Source selection accepts only its explicit inputs; drafting choices need a generation recipe.')
    owner = _source_owner(workflow,config)
    inputs = copy.deepcopy(choice.get('inputs',{}))
    if role == 'portfolio':
        resume_choice = _object(config.get('resume',{}), 'Resume choice')
        if resume_choice.get('mode') != 'source-policy':
            raise Refused('MATERIAL_SOURCE_REQUIRED', 'Portfolio source selection needs the current resume selected through this source policy.')
        resume, _ = _select_source(workflow,rec,'resume',resume_choice,config)
        resume.read_verified()
        actual = resume.evidence['selected']
        if inputs.get('resume') is not None:
            compared = owner.select(owner.record_input(rec,'resume'),'resume',{'resume_arg':inputs['resume']})
            compared.read_verified()
            if compared.evidence['selected']['origin'] != actual['origin']:
                raise Refused('MATERIAL_SOURCE_CHANGED', 'The portfolio comparison input differs from the resume actually selected for upload.')
        inputs['resume'] = actual['virtual_path']
    from source_materials import SourceInputRequired
    demanded = []
    for _ in range(3):
        record, deferred = _source_record(workflow,rec,role,owner,demanded)
        try:
            bound = owner.select(record,role,inputs,deferred_paths=deferred)
            used = owner.record_input(record,role,observed=bound.evidence)
            if used != record or previous is not None:
                bound = owner.select(used,role,inputs,previous=previous)
                record = used
            return bound, dict(record=record,evidence=bound.evidence)
        except SourceInputRequired as request:
            if request.path not in deferred or request.path in demanded:
                raise Refused('MATERIAL_PROVENANCE','The source requested an unresolved record projection.') from request
            demanded.append(request.path)
    raise Refused('MATERIAL_PROVENANCE','The source record projection did not settle.')


def _policy_input(workflow, rec, role, strategy, choice, policy, config, *, source_selection=None):
    if choice.get('extraction') is not None:
        from cv_documents import verify_extraction
        verify_extraction(choice['extraction'])
    fingerprint = dict(role=role, strategy=strategy if role=='resume' else None,
        choice=_choice_semantics(choice), policy=policy,
        target=_target(workflow, rec))
    if choice.get('mode') == 'source-policy':
        if source_selection is None:
            _, source_selection = _select_source(workflow,rec,role,choice,config)
        fingerprint.update(source_policy=copy.deepcopy(config.get('source_policy')),
                           source_selection=copy.deepcopy(source_selection))
    if choice.get('mode') == 'generate':
        source = _source(Path(workflow.root).resolve(), choice.get('source'))
        _, _, _, generation_material = _generation_material(workflow, rec, role, choice, strategy)
        facts = {k:v for k,v in generation_material.items() if k != 'posting'}
        fingerprint['generation'] = dict(source_sha256=_sha(_bytes(source)), facts=facts,
            scope=_generation_scope(role, choice, strategy),
            recipe=config.get('recipes', {}).get(choice.get('recipe')), drafter=RoleCatalog(workflow.root).get('drafter'))
    return fingerprint


def _policy_digest(workflow, rec, role, strategy, choice, policy, config, **kwargs):
    return _digest(_policy_input(workflow,rec,role,strategy,choice,policy,config,**kwargs))


def _publish(parent, attempt, role, policy_digest, name, data,*,stage=None):
    """Publish without replacing a prior object, including a concurrent publisher."""
    base = parent / 'prepared'
    if any(part.is_symlink() for part in (parent, *parent.parents)):
        raise Refused('MATERIAL_COLLISION', 'Prepared material directories cannot traverse symbolic links.')
    target = base / role / policy_digest / _sha(data) / name
    if stage is not None:stage.guard()
    for directory in (base, base/role, base/role/policy_digest, target.parent):
        if directory.is_symlink() or directory.exists() and not directory.is_dir():
            raise Refused('MATERIAL_COLLISION', 'An immutable material destination is not a regular directory.')
        directory.mkdir(exist_ok=True, mode=0o700)
    def verify():
        if target.is_symlink() or not target.is_file() or target.stat().st_size != len(data) or target.read_bytes() != data:
            raise Refused('MATERIAL_COLLISION', 'Existing prepared bytes differ; retain and reconcile the collision.')
    if stage is None and (target.exists() or target.is_symlink()):
        verify()
        return target
    fd, temporary = tempfile.mkstemp(dir=attempt, prefix='.publish-')
    published_fd=None;published_parent=None;linked=False
    try:
        with os.fdopen(fd, 'w+b',closefd=False) as stream:
            stream.write(data)
            stream.flush()
            if stage is not None:
                stream.seek(0)
                if stream.read()!=data:raise Refused('MATERIAL_CHANGED','The new stage FD bytes differ.')
                stage.decorate(fd)
            os.fsync(stream.fileno())
        if stage is None:
            try:os.link(temporary,target)
            except FileExistsError:pass
            verify()
        else:
            root=stage.owner._root
            source_dir=root.directory(str(Path(temporary).parent.relative_to(root.path)))
            target_dir=root.directory(str(target.parent.relative_to(root.path)))
            try:
                parent_stat=os.fstat(target_dir);published_parent=(parent_stat.st_dev,parent_stat.st_ino)
                expected=os.fstat(fd);named=os.stat(Path(temporary).name,dir_fd=source_dir,follow_symlinks=False)
                if (expected.st_dev,expected.st_ino)!=(named.st_dev,named.st_ino):raise Refused('MATERIAL_CHANGED','The new stage FD lost its temporary name.')
                stage.guard()
                try:os.link(Path(temporary).name,target.name,src_dir_fd=source_dir,dst_dir_fd=target_dir,follow_symlinks=False)
                except FileExistsError:
                    existing=os.open(target.name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=target_dir)
                    try:
                        before=os.fstat(existing);metadata=stage.publication()['metadata']
                        if (not stat.S_ISREG(before.st_mode) or
                                (stat.S_IMODE(before.st_mode),before.st_atime_ns,before.st_mtime_ns,getattr(before,'st_flags',None))!=
                                (metadata['mode'],metadata['atime_ns'],metadata['mtime_ns'],0)):
                            raise Refused('MATERIAL_COLLISION','Existing stage metadata differs; it was not modified.')
                        chunks=[]
                        while True:
                            block=os.read(existing,1024*1024)
                            if not block:break
                            chunks.append(block)
                        if b''.join(chunks)!=data:raise Refused('MATERIAL_COLLISION','Existing stage bytes differ.')
                        expected=os.fstat(existing)
                        published_fd=os.dup(existing)
                    finally:os.close(existing)
                named=os.stat(target.name,dir_fd=target_dir,follow_symlinks=False)
                if (named.st_dev,named.st_ino)!=(expected.st_dev,expected.st_ino):raise Refused('MATERIAL_CHANGED','Published stage name differs from its held inode.')
                stage.guard()
                linked=True
            finally:os.close(source_dir);os.close(target_dir)
    finally:
        try:
            if stage is None:Path(temporary).unlink(missing_ok=True)
            else:
                directory=stage.owner._root.directory(str(Path(temporary).parent.relative_to(stage.owner._root.path)))
                try:
                    try:named=os.stat(Path(temporary).name,dir_fd=directory,follow_symlinks=False)
                    except FileNotFoundError:named=None
                    held=os.fstat(fd)
                    if named is not None and (named.st_dev,named.st_ino)==(held.st_dev,held.st_ino):
                        os.unlink(Path(temporary).name,dir_fd=directory)
                finally:os.close(directory)
            if stage is not None and linked:
                stage.retain_publication(fd if published_fd is None else published_fd,
                    str(target.relative_to(stage.owner._root.path)),published_parent)
        finally:
            if published_fd is not None:os.close(published_fd)
            os.close(fd)
    return target


def _prepare_source(workflow, rec, role, strategy, choice, policy, config, parent, directory):
    if role == 'resume' and (not strategy or strategy.get('name') != 'as-is' or
            strategy['instructions'] or strategy['update_resume'] or strategy['convert_latex']):
        raise Refused('MATERIAL_POLICY_UNPROVEN', 'Source selection copies an existing PDF; rewriting or conversion needs the selected generation recipe.')
    bound, selection = _select_source(workflow,rec,role,choice,config)
    data = bound.read_verified()
    _pdf(data)
    result = selection['evidence']['result']
    name = result['submission_name']
    if (not isinstance(name,str) or not name or Path(name).name != name or name in ('.','..') or
            any(c in name for c in ('\\','\0'))):
        raise Refused('MATERIAL_PATH', 'The source must return one local submission filename.')
    path = Path(workflow.root).resolve()/selection['evidence']['selected']['logical_path']
    material = rec.get('materials') or {}
    _constraints(Path(workflow.root).resolve(),role,path,rec,
                 {name:material.get(name+'_pdf') for name in ROLES},policy)
    fingerprint = _policy_input(workflow,rec,role,strategy,choice,policy,config,source_selection=selection)
    policy_digest = _digest(fingerprint)
    work = directory/role
    work.mkdir(mode=0o700)
    staged = _publish(parent,work,role,policy_digest,name,data)
    bound.read_verified()
    return dict(path=str(staged),name=name,sha256=_sha(data),policy_digest=policy_digest,
        source_origin=SOURCE_POLICY_ORIGIN,mode='source-policy',source_path=str(path),source_sha256=_sha(data),
        policy=copy.deepcopy(policy),source_context=dict(**selection,policy=fingerprint))


def prepare(workflow, rec, *, choices=None, roles=None, run=None):
    """Stage exact per-application bytes or return explicit holds; no record mutation."""
    root = Path(workflow.root).resolve()
    assert_writable(root)
    if roles is not None and (not isinstance(roles, list) or not roles or
            any(not isinstance(role, str) or role not in ROLES for role in roles) or len(set(roles)) != len(roles)):
        raise Refused('MATERIAL_ROLE', 'Request a nonempty list of distinct resume, portfolio or cover_letter roles.')
    requested = list(ROLES if roles is None else roles)
    rec = copy.deepcopy(rec)
    pid = slug(rec.get('id'))
    settings = read_json(root / 'settings.json', workflow.settings)
    config = copy.deepcopy(_object(settings.get('application_materials', {}) if choices is None else choices, 'Material choices'))
    try:
        json.dumps(config, allow_nan=False)
    except (TypeError, ValueError) as error:
        raise Refused('MATERIAL_CONFIG', 'Material choices must be finite JSON data.') from error
    for name in ('recipes','policies'):
        _object(config.get(name, {}), name)
    material = copy.deepcopy(_object(rec.get('materials', {}), 'Record materials'))
    adir = Path(workflow.adir(pid)).resolve()
    if not adir.is_relative_to(root / 'data/applications'):
        raise Refused('MATERIAL_PATH', 'Preparation belongs inside this workspace application directory.')
    parent = adir / 'materials'
    if parent.is_symlink() or not parent.resolve().is_relative_to(adir):
        raise Refused('MATERIAL_PATH', 'Material staging cannot follow links outside the application.')
    directory = parent / uuid.uuid4().hex
    directory.mkdir(parents=True, mode=0o700)
    receipt = dict(version=1, posting_id=pid, state='held', directory=str(directory), roles=requested,
                   choices_origin='settings' if choices is None else 'explicit',
                   choices_configured='application_materials' in settings,
                   prepared_directory=str(parent/'prepared'), files={}, holds=[], choices=config)
    strategy = None
    if 'resume' in requested:
        try:
            strategy = _strategy(root, settings)
        except Refused as error:
            receipt['holds'].append(dict(role='resume', code=error.code, message=str(error)))
    receipt['strategy'] = strategy
    selected = {role:material.get(role+'_pdf') for role in ROLES}
    for role in ROLES:
        reference = config.get(role, {})
        if not selected[role] and isinstance(reference, dict) and reference.get('mode') == 'ready':
            selected[role] = reference.get('source')
    if not selected['resume']:
        selected['resume'] = settings.get('resume_pdf')
    for role in requested:
        choice = copy.deepcopy(_object(config.get(role, {}), role+' choice'))
        policy = config.get('policies', {}).get(role)
        try:
            if choice.get('mode') == 'source-policy':
                receipt['files'][role] = _prepare_source(workflow,rec,role,strategy,choice,policy,config,parent,directory)
                continue
            if choice.get('mode') == 'source-stage':
                receipt['files'][role] = _prepare_stage(workflow,rec,role,strategy,choice,policy,config,parent,directory)
                continue
            policy_digest = _policy_digest(workflow, rec, role, strategy, choice, policy, config)
            if choice.get('mode') not in (None, 'ready', 'generate'):
                raise Refused('MATERIAL_CHOICE', 'Choose ready or generate explicitly.')
            if role == 'resume' and (not strategy or not isinstance(strategy['name'], str) or not strategy['name'].strip()):
                raise Refused('MATERIAL_STRATEGY_REQUIRED', 'Confirm the CV strategy before preparing its file.')
            needs_work = choice.get('mode') == 'generate' or bool(choice.get('instructions')) or (role == 'resume' and
                (strategy['name'] != 'as-is' or strategy['instructions'] or strategy['update_resume'] or strategy['convert_latex']))
            path = _source(root, selected[role]) if selected[role] else None
            evidence = choice.get('evidence') or (material.get('evidence') or {}).get(role, {})
            proven = path and isinstance(evidence, dict) and evidence.get('policy_digest') == policy_digest and evidence.get('sha256') == _sha(_bytes(path))
            if not path and not choice and role != 'resume':
                if roles is None:
                    continue
                raise Refused('MATERIAL_SOURCE_REQUIRED', 'Choose a file or generation recipe for this requested role.')
            work = directory / role
            work.mkdir(mode=0o700)
            mode, details = 'ready', {}
            if needs_work and not proven:
                if choice.get('mode') != 'generate':
                    raise Refused('MATERIAL_POLICY_UNPROVEN', 'This file has no evidence for the current strategy/instructions; choose a generation recipe or matching preparation evidence.')
                recipes = _object(config.get('recipes', {}), 'Material recipes')
                recipe = recipes.get(choice.get('recipe'))
                if not isinstance(recipe, dict):
                    raise Refused('MATERIAL_RECIPE_REQUIRED', 'Choose an explicit source and build recipe for this material.')
                path, details = _generate(workflow, rec, role, choice, recipe, strategy, work, run or subprocess.run)
                mode = 'generated'
            if path is None:
                raise Refused('MATERIAL_SOURCE_REQUIRED', 'Choose the file for this application material.')
            _constraints(root, role, path, rec, selected, policy)
            data = _bytes(path)
            if _policy_digest(workflow, rec, role, strategy, choice, policy, config) != policy_digest:
                raise Refused('MATERIAL_POLICY_CHANGED', 'Material inputs or selected preparation policy changed during the operation.')
            selection = (strategy or {}).get('source_selection', {}) if role == 'resume' else {}
            expected = selection.get('sha256', selection.get('sha'))
            if selection.get('path') and expected and path == _source(root, selection['path']) and _sha(data) != expected:
                raise Refused('MATERIAL_SOURCE_CHANGED', 'The saved resume selection no longer matches its chosen bytes.')
            _pdf(data)
            staged = _publish(parent, work, role, policy_digest, path.name, data)
            origin = ('choices.'+role+'.source' if choices is not None else 'settings.application_materials.'+role+'.source')
            if mode != 'generated':
                origin = 'record.materials.'+role+'_pdf' if material.get(role+'_pdf') else origin if choice.get('mode') == 'ready' and choice.get('source') else 'settings.resume_pdf'
            receipt['files'][role] = dict(path=str(staged), name=staged.name, sha256=_sha(data), policy_digest=policy_digest,
                source_origin=origin,
                mode=mode, source_path=str(path), source_sha256=_sha(data), policy=copy.deepcopy(policy))
            receipt['files'][role].update(details)
            previous = _prepared_record(root, role, path, rec) if mode=='ready' else None
            if previous and 'generation' not in previous:
                _source_alias(root, role, path, rec)
                receipt['files'][role].update({key:previous[key] for key in ('source_origin','source_path','source_sha256')})
                receipt['files'][role]['selected_source_path'] = str(path)
            elif previous:
                receipt['files'][role].update(_prior_generation(workflow, rec, role, previous, path))
                if choice.get('mode')=='generate':
                    receipt['files'][role]['source_origin'] = previous.get('source_origin', origin)
            selected[role] = str(path)
        except (Refused, OSError) as error:
            receipt['holds'].append(dict(role=role, code=getattr(error, 'code', 'MATERIAL_IO'), message=str(error)))
    current = read_json(root / 'settings.json', workflow.settings)
    try:
        changed = 'resume' in requested and _strategy(root, current) != strategy
        if changed:
            receipt['holds'].append(dict(role='resume', code='MATERIAL_POLICY_CHANGED',
                                        message='Material choices changed during preparation; prepare the current choices again.'))
        if choices is None:
            current_config = _object(current.get('application_materials', {}), 'Material choices')
            for role in requested:
                old_choice, new_choice = config.get(role, {}), current_config.get(role, {})
                recipe = old_choice.get('recipe') if isinstance(old_choice, dict) else None
                if (old_choice != new_choice or config.get('policies', {}).get(role) != current_config.get('policies', {}).get(role)
                        or recipe and config.get('recipes', {}).get(recipe) != current_config.get('recipes', {}).get(recipe)
                        or old_choice.get('mode') in ('source-policy','source-stage') and config.get('source_policy') != current_config.get('source_policy')):
                    receipt['holds'].append(dict(role=role, code='MATERIAL_POLICY_CHANGED',
                                                message='Requested material choices changed during preparation.'))
    except Refused as error:
        receipt['holds'].append(dict(role='resume' if 'resume' in requested else requested[0], code=error.code, message=str(error)))
    receipt['state'] = 'held' if receipt['holds'] else 'ready'
    write_json(directory / 'receipt.json', receipt)
    return receipt


def choose(receipt, field_role):
    """Select by explicit semantic role, never by site or a guessed field label."""
    if field_role not in ROLES:
        raise Refused('MATERIAL_ROLE', 'Choose resume, portfolio or cover_letter explicitly.')
    if field_role not in receipt.get('roles', ROLES):
        raise Refused('MATERIAL_ROLE', 'This material role was not requested for preparation.')
    if receipt.get('version') != 1 or receipt.get('state') != 'ready':
        raise Refused('MATERIALS_HELD', 'Resolve the material preparation holds before choosing upload bytes.')
    entry = receipt.get('files', {}).get(field_role)
    if not isinstance(entry, dict):
        raise Refused('MATERIAL_SOURCE_REQUIRED', 'No file was selected for '+field_role+'.')
    path = Path(entry['path'])
    base_value = receipt.get('prepared_directory') or receipt.get('directory')
    if not isinstance(base_value, str):
        raise Refused('MATERIAL_RECEIPT', 'Prepared material has no containment directory.')
    base = Path(base_value)
    if (any(part.is_symlink() for part in (path, *path.parents)) or
            not path.resolve().is_relative_to(base.resolve()) or _sha(_bytes(path)) != entry.get('sha256')):
        raise Refused('MATERIAL_CHANGED', 'Prepared material bytes changed; prepare and review them again.')
    return copy.deepcopy(entry)


def _relevant_config(config, role):
    choice = _object(config.get(role, {}), role+' choice')
    policies = _object(config.get('policies', {}), 'Material policies')
    recipes = _object(config.get('recipes', {}), 'Material recipes')
    result = dict(choice={key:value for key,value in choice.items() if key!='evidence'},
                policy=policies.get(role), recipe=recipes.get(choice.get('recipe')) if choice.get('mode')=='generate' else None)
    if choice.get('mode') in ('source-policy','source-stage'):result['source_policy'] = config.get('source_policy')
    return result


def _verify_ready_source(root, role, choice, settings, entry, rec):
    if choice.get('mode') == 'generate':
        return
    source = _prepared_record(root, role, Path(entry['path']), rec) or entry
    origin = source.get('source_origin')
    if origin == 'settings.resume_pdf' and role == 'resume':
        value = settings.get('resume_pdf')
    elif origin in ('choices.'+role+'.source','settings.application_materials.'+role+'.source'):
        if choice.get('mode') != 'ready':
            raise Refused('MATERIAL_SOURCE_CHANGED', 'The logical ready-file choice no longer exists.')
        value = choice.get('source')
    elif origin == 'record.materials.'+role+'_pdf':
        return
    else:
        raise Refused('MATERIAL_PROVENANCE', 'The selected file has no recognized source origin.')
    path = _source(root, value)
    if (path != _recorded_source(source.get('source_path')) or source.get('source_sha256') != entry['sha256']
            or _sha(_bytes(path)) != source.get('source_sha256')):
        raise Refused('MATERIAL_SOURCE_CHANGED', 'The logical ready source path or bytes changed after preparation.')


def _selected_paths(material, config, settings):
    selected_paths = {role:material.get(role+'_pdf') for role in ROLES}
    for role in ROLES:
        choice = config.get(role, {})
        if not selected_paths[role] and isinstance(choice, dict) and choice.get('mode') == 'ready':
            selected_paths[role] = choice.get('source')
    if not selected_paths['resume']:
        selected_paths['resume'] = settings.get('resume_pdf')
    return selected_paths


def _stage_policy_view(owner,binding,index,rec,selected_paths,policy,projection):
    """Bind declared policy inputs without changing source selection or records."""
    from source_materials import _under,_NativeStageFile
    view=copy.deepcopy(rec);paths=copy.deepcopy(selected_paths);raw={};checks=[]
    if policy:
        policy=_object(policy,'Material policy')
        if type(policy.get('enabled')) is not bool:
            raise Refused('MATERIAL_POLICY','Explicitly enable or disable the selected source policy.')
    refs=policy.get('distinct_from',[]) if policy and policy['enabled'] else []
    if not isinstance(refs,list) or any(ref not in ('resume','resume_pdf','resume_source') for ref in refs):
        raise Refused('MATERIAL_POLICY','Use explicit material references and excluded filenames.')
    def observed_path(value):
        rows=[row for row in projection.before['entries'].values() if value==row['virtual_destination'] or
              value==(row.get('object') or {}).get('file',{}).get('path')]
        if rows:
            if len(rows)!=1:raise Refused('SOURCE_MATERIAL_SCOPE','The declared policy reference has ambiguous owned projections.')
            row=rows[0]
            obj,logical,proof,_=_owned_stage_object(owner._root,rec['id'],row['role'],projection.relative,projection.app,row)
            return dict(entry=dict(path=value,canonical=row['virtual_destination'],logical_path=logical,
                mtime=proof['mtime_ns']/1e9,size=proof['size'],sha256=proof['sha256']),
                proof=dict(owned_object=True,logical_path=logical,current=proof))
        observed=projection.observe(value) if projection.contains(value) else None
        return observed if observed is not None else owner._lookup(binding,index,value)
    for ref in refs:
        value=selected_paths['resume'] if ref=='resume' else (rec.get('materials') or {}).get(ref)
        raw[ref]=copy.deepcopy(value)
        if not value or not isinstance(value,str):continue
        field='materials.'+('resume_pdf' if ref=='resume' else ref)
        links=[item for row in binding['record_links'] if row['posting_id']==rec.get('id') for item in row['fields']
               if item['field']==field and item['active_value']==value and
               (ref!='resume' or (rec.get('materials') or {}).get('resume_pdf')==value)]
        if links:
            if len(links)!=1 or links[0]['origin_id'] is None:
                raise Refused('SOURCE_MATERIAL_SCOPE','The declared policy alias has no proved source origin.')
            literal=links[0]['source_literal']
            if not isinstance(literal,str) or not literal.startswith('/'):
                raise Refused('SOURCE_MATERIAL_CHANGED','The policy alias needs an admitted absolute source-literal association; relative resolution is unproved.')
            resolved=owner._lookup(binding,index,literal)
            if not isinstance(resolved.get('proof',{}).get('canonical_origin'),str):
                raise Refused('SOURCE_MATERIAL_CHANGED','The policy literal has no resolved admitted origin.')
            owner._check_record_link(binding,rec,field,resolved['proof'])
            origin=next(item for item in binding['origins'] if item['id']==links[0]['origin_id'])
            entry,proof,_=owner._origin(binding,origin);expected=(entry,proof)
            def check_origin(origin=origin,expected=expected,literal=literal,resolved=resolved,field=field):
                current=owner._lookup(binding,index,literal)
                if current!=resolved:
                    raise Refused('SOURCE_STAGE_CHANGED','The policy source literal changed during verification.')
                owner._check_record_link(binding,rec,field,current['proof'])
                if owner._origin(binding,origin)[:2]!=expected:
                    raise Refused('SOURCE_STAGE_CHANGED','A bound policy origin changed during verification.')
            checks.append(check_origin);mapped=str(owner._root.path/entry['logical_path'])
        elif projection.contains(value) or any(_under(value,row['namespace']) for row in binding['roots'].values()):
            observed=observed_path(value)
            logical=(observed.get('entry') or observed.get('proof') or {}).get('logical_path')
            if not isinstance(logical,str):
                raise Refused('SOURCE_MATERIAL_SCOPE','The declared virtual policy reference has no admitted path.')
            def check_path(value=value,observed=observed):
                if observed_path(value)!=observed:
                    raise Refused('SOURCE_STAGE_CHANGED','A bound policy reference changed during verification.')
            checks.append(check_path);mapped=str(owner._root.path/logical)
        else:
            # Preserve the existing physical resolver; observe only this
            # declared reference, including its missing/nonfile predicate.
            def physical(value=value):
                try:
                    path=_source(owner._root.path,value)
                    try:node=path.stat()
                    except (FileNotFoundError,NotADirectoryError):node=None
                    return str(path),_NativeStageFile._stable(node) if node is not None else None
                except (OSError,RuntimeError) as error:
                    raise Refused('SOURCE_MATERIAL_CHANGED','A physical policy reference cannot be observed.') from error
            expected=physical()
            def check_physical(read=physical,expected=expected):
                if read()!=expected:
                    raise Refused('SOURCE_STAGE_CHANGED','A physical policy reference changed during verification.')
            checks.append(check_physical)
            continue
        if ref=='resume':paths['resume']=mapped
        else:view.setdefault('materials',{})[ref]=mapped
    def guard():
        for check in checks:check()
    return view,paths,raw,guard


def verify(workflow, rec, receipt, *, roles=None):
    """Validate stored preparation for exact reuse, with no writes or generation.

An unavailable or stale dependency is a typed refusal, never an invitation to
rerender during approved restoration. Receipt/proof fields are data, not grants.
"""
    try:
        root = Path(workflow.root).resolve()
        receipt = _object(receipt, 'Material receipt')
        pid = slug(rec.get('id'))
        if type(receipt.get('version')) is not int or receipt['version'] != 1 or receipt.get('posting_id') != pid:
            raise Refused('MATERIAL_RECEIPT', 'Use the preparation receipt for this exact posting.')
        declared = receipt.get('roles')
        files = _object(receipt.get('files'), 'Prepared files')
        requested = list(files) if roles is None else roles
        for selected in (declared, requested):
            if (not isinstance(selected, list) or not selected or
                    any(not isinstance(role, str) or role not in ROLES for role in selected) or len(set(selected)) != len(selected)):
                raise Refused('MATERIAL_ROLE', 'Receipt and requested roles must be nonempty lists of distinct material roles.')
        if any(role not in declared for role in files) or any(role not in declared for role in requested):
            raise Refused('MATERIAL_ROLE', 'Requested files must belong to the receipt role scope.')
        adir = Path(workflow.adir(pid)).resolve()
        base = adir / 'materials/prepared'
        if (not adir.is_relative_to(root / 'data/applications') or
                not isinstance(receipt.get('prepared_directory'), str) or Path(receipt['prepared_directory']) != base):
            raise Refused('MATERIAL_RECEIPT', 'Prepared files must belong to this canonical application directory.')
        settings = _object(read_json(root/'settings.json', workflow.settings), 'Settings')
        reviewed = _object(receipt.get('choices'), 'Reviewed material choices')
        origin = receipt.get('choices_origin')
        if origin not in ('settings','explicit'):
            raise Refused('MATERIAL_RECEIPT', 'Preparation choices have no validated origin.')
        if origin == 'settings' and (type(receipt.get('choices_configured')) is not bool or
                                    receipt['choices_configured'] != ('application_materials' in settings)):
            raise Refused('MATERIAL_POLICY_CHANGED', 'Material configuration was added or removed after preparation.')
        config = _object(settings.get('application_materials', reviewed if origin=='explicit' else {}), 'Current material choices')
        strategy = _strategy(root, settings) if 'resume' in requested else None
        material = _object(rec.get('materials'), 'Record materials')
        evidence = _object(material.get('evidence') or {}, 'Record material evidence')
        selected_paths = _selected_paths(material, config, settings)
        validated = {}
        for role in requested:
            source_selection = None
            if _relevant_config(config, role) != _relevant_config(reviewed, role):
                raise Refused('MATERIAL_POLICY_CHANGED', 'Current material choices differ from the reviewed preparation.')
            entry = choose(receipt, role)
            policy_digest = entry.get('policy_digest')
            if not isinstance(policy_digest, str) or not re.fullmatch(r'[0-9a-f]{64}', policy_digest):
                raise Refused('MATERIAL_RECEIPT', 'Prepared material has no policy fingerprint.')
            name = entry.get('name')
            if (not isinstance(name, str) or Path(name).name != name or
                    Path(entry['path']) != base/role/policy_digest/entry['sha256']/name):
                raise Refused('MATERIAL_RECEIPT', 'Prepared material does not have its immutable identity path.')
            if not material.get(role+'_pdf') or _source(root, material[role+'_pdf']) != Path(entry['path']):
                raise Refused('MATERIAL_SELECTION_CHANGED', 'The record no longer selects the exact prepared '+role+' file.')
            choice = _object(config.get(role, {}), role+' choice')
            if choice.get('mode')=='source-stage':
                verify_source_stage(workflow,rec,role,entry,config=config)
                _constraints(root,role,Path(entry['path']),rec,selected_paths,config.get('policies',{}).get(role))
                validated[role]=entry
                continue
            if choice.get('mode') == 'source-policy':
                context = _stored_source_context(entry,role,pid)
                bound, selection = _select_source(workflow,rec,role,choice,config,previous=context['evidence'])
                if selection['record'] != context['record'] or _sha(bound.read_verified()) != entry['sha256']:
                    raise Refused('MATERIAL_SOURCE_CHANGED', 'Current source selection differs from the prepared copy.')
                source_selection = selection
            else:
                _verify_ready_source(root, role, choice, settings, entry, rec)
            if entry.get('build'):
                from cv_documents import verify_build
                verify_build(entry['build'])
            prepared_metadata = (material.get('prepared') or {}).get(role, {})
            generation = prepared_metadata.get('generation') if isinstance(prepared_metadata,dict) else None
            if isinstance(generation,dict) and generation.get('build'):
                from cv_documents import verify_build
                verify_build(generation['build'])
            if choice.get('mode') == 'generate':
                _recipe(_object(config.get('recipes', {}).get(choice.get('recipe')), 'Build recipe'))
            if _policy_digest(workflow, rec, role, strategy, choice, config.get('policies', {}).get(role), config,
                              source_selection=source_selection) != policy_digest:
                raise Refused('MATERIAL_POLICY_CHANGED', 'Current material inputs do not match the prepared policy evidence.')
            _constraints(root, role, Path(entry['path']), rec, selected_paths, config.get('policies', {}).get(role))
            proof = evidence.get(role)
            if proof is not None and (not isinstance(proof, dict) or proof.get('sha256') != entry['sha256'] or proof.get('policy_digest') != policy_digest):
                raise Refused('MATERIAL_POLICY_CHANGED', 'Record evidence disagrees with the prepared identity.')
            validated[role] = entry
        return validated
    except (OSError, ValueError, TypeError, KeyError) as error:
        raise Refused('MATERIAL_VERIFY', 'Stored material preparation cannot be verified without fresh preparation.') from error


_STAGE_MARKER = object()
SOURCE_STAGE_ORIGIN = 'settings.application_materials.source_stage'


def _owned_stage_object(root,pid,role,relative,app,row):
    reference=row.get('object')
    if not isinstance(reference,dict):raise Refused('SOURCE_STAGE_UNPREPARED','A no-copy destination needs its actual owned immutable object.')
    path=reference.get('receipt')
    if not isinstance(path,str) or not path.startswith(relative+'/materials/'):
        raise Refused('SOURCE_STAGE_PROJECTION','The immutable origin receipt belongs to this application.')
    raw,_=root.read(path)
    if _sha(raw)!=reference.get('receipt_sha256'):raise Refused('SOURCE_STAGE_CHANGED','The immutable origin receipt changed.')
    try:receipt=json.loads(raw)
    except ValueError as error:raise Refused('SOURCE_STAGE_PROJECTION','The owned object receipt is malformed.') from error
    if not isinstance(receipt,dict) or not isinstance(receipt.get('object'),dict):
        raise Refused('SOURCE_STAGE_PROJECTION','The owned object receipt needs exact file data.')
    obj=receipt['object']
    if (receipt.get('version')!=1 or receipt.get('application_id')!=pid or receipt.get('role')!=role or
            receipt.get('virtual_destination')!=row.get('virtual_destination') or obj!=reference.get('file') or
            _digest(receipt.get('policy'))!=obj.get('policy_digest')):
        raise Refused('SOURCE_STAGE_PROJECTION','The projection does not match its durable immutable origin.')
    target=Path(obj.get('path',''))
    expected=app/'materials/prepared'/role/obj.get('policy_digest','')/obj.get('sha256','')/obj.get('name','')
    if target!=expected or Path(obj.get('name','')).name!=obj.get('name'):
        raise Refused('SOURCE_STAGE_PROJECTION','An immutable object has no canonical identity path.')
    logical=str(target.relative_to(root.path));data,proof=root.read(logical);node=root.node(logical)
    metadata=obj.get('metadata',{})
    if (_sha(data)!=obj.get('sha256') or len(data)!=obj.get('size') or
            (stat.S_IMODE(node.st_mode),node.st_mtime_ns,getattr(node,'st_flags',None))!=
            (metadata.get('mode'),metadata.get('mtime_ns'),metadata.get('flags'))):
        raise Refused('SOURCE_STAGE_CHANGED','The owned stage object bytes or stable metadata changed.')
    return obj,logical,proof,receipt


def _stage_ledger(root,path,pid):
    try:raw,_=root.read(path)
    except Refused:
        try:root.node(path)
        except FileNotFoundError:return dict(version=1,application_id=pid,entries={}),None
        raise
    try:value=json.loads(raw)
    except ValueError as error:raise Refused('SOURCE_STAGE_PROJECTION','The projection ledger is not JSON.') from error
    if (not isinstance(value,dict) or set(value)!={'version','application_id','entries'} or
            type(value['version']) is not int or value['version']!=1 or value['application_id']!=pid or
            not isinstance(value['entries'],dict)):
        raise Refused('SOURCE_STAGE_PROJECTION','The stage projection ledger is malformed.')
    for row in value['entries'].values():
        if (not isinstance(row,dict) or set(row)!={'version','application_id','role','virtual_directory','virtual_destination','revision','object','stage_policy_digest'} or
                type(row.get('version')) is not int or row['version']!=1 or row['application_id']!=pid or row['role'] not in ROLES or
                not isinstance(row['virtual_directory'],str) or not isinstance(row['virtual_destination'],str) or
                Path(row['virtual_destination']).parent.as_posix()!=row['virtual_directory'] or
                type(row['revision']) is not int or row['revision']<1 or not isinstance(row['object'],dict) or
                not isinstance(row['stage_policy_digest'],str) or not re.fullmatch('[0-9a-f]{64}',row['stage_policy_digest'])):
            raise Refused('SOURCE_STAGE_PROJECTION','A projection entry has no exact native revision and object scope.')
    return value,_sha(raw)


def _stage_origin_alias(root,rec,role,prepared,path):
    """Validate immutable object lineage, independently of a new stage choice."""
    from source_materials import _Root
    owner=_Root(root);app=path.parents[5];relative=str(app.relative_to(owner.path))
    reference=prepared.get('receipt')
    if (not isinstance(reference,str) or Path(reference).is_absolute() or '..' in Path(reference).parts):
        raise Refused('MATERIAL_PROVENANCE','Stage lineage needs its exact application receipt.')
    raw,_=owner.read(relative+'/'+reference)
    receipt=json.loads(raw);entry=choose(receipt,role)
    context=_object(entry.get('stage_context'),'Stage origin context')
    if (entry.get('source_origin')!=SOURCE_STAGE_ORIGIN or
            any(entry.get(key)!=prepared.get(key) for key in ('path','sha256','policy_digest')) or
            _digest(context.get('policy'))!=context.get('stage_policy_digest') or
            context.get('object_receipt')!=context.get('projection_after',{}).get('object')):
        raise Refused('MATERIAL_PROVENANCE','Stage lineage differs from its saved decision and object.')
    ledger,_=_stage_ledger(owner,relative+'/materials/stage-projections.json',rec['id'])
    saved=context['projection_after']
    key=_digest(dict(role=role,destination=saved['virtual_destination']))
    row=ledger['entries'].get(key)
    if (not isinstance(row,dict) or row.get('object')!=context['object_receipt'] or
            row.get('virtual_destination')!=saved['virtual_destination']):
        raise Refused('MATERIAL_PROVENANCE','The historical object no longer has its owned projection.')
    obj,_,_,origin=_owned_stage_object(owner,rec['id'],role,relative,app,row)
    if (obj['path'],obj['sha256'],obj['policy_digest'])!=(str(path),entry['sha256'],entry['policy_digest']):
        raise Refused('MATERIAL_PROVENANCE','The stage alias does not select that immutable object.')
    evidence=origin['policy']['stage'];copies=[effect for effect in evidence['plan']['effects'] if effect['op']=='copy2']
    if len(copies)!=1:raise Refused('MATERIAL_PROVENANCE','The immutable stage origin needs its actual copy source.')
    source=evidence['lookups'].get(copies[0]['src'],{}).get('entry',{})
    if (source.get('sha256'),source.get('size'))!=(obj['sha256'],obj['size']):
        raise Refused('MATERIAL_PROVENANCE','The immutable copy origin lacks exact source bytes.')
    # Historical association remains valid when the user edits/removes that
    # source. Current decision freshness belongs to BoundStage/the verifier.
    return owner.path/source['logical_path'],obj['sha256']


class _OwnedStageProjection:
    """Private preparer-owned namespace capability, not an adapter receipt."""
    def __init__(self,workflow,rec,role,choice,*,readonly=False):
        from source_materials import _Root,_virtual
        self.marker=_STAGE_MARKER;self.root=_Root(workflow.root);self.pid=rec['id'];self.role=role;self.readonly=readonly
        self.app=Path(workflow.adir(self.pid)).resolve();self.relative=str(self.app.relative_to(self.root.path))
        if not self.relative.startswith('data/applications/'):
            raise Refused('SOURCE_STAGE_PROJECTION','Stage publication belongs to its canonical application.')
        self.virtual_directory=choice.get('inputs',{}).get('adir');self.plan_ref=copy.deepcopy(choice.get('plan'))
        if (not isinstance(self.virtual_directory,str) or _virtual(self.virtual_directory)!=self.virtual_directory or
                self.virtual_directory=='/'):
            raise Refused('SOURCE_STAGE_EXPLICIT_DIRECTORY_REQUIRED','Native staging requires an explicit virtual application directory.')
        self.ledger_path=self.relative+'/materials/stage-projections.json';self.lock_fd=None;self.owner=None
        self.aliases={};prepared=(rec.get('materials') or {}).get('prepared') or {}
        for old in prepared.values():
            if isinstance(old,dict) and old.get('source_origin')==SOURCE_STAGE_ORIGIN and isinstance(old.get('path'),str):
                self.aliases[old['path']]=old
        self.observed_objects={};self.destination=None

    def enter(self,owner):
        import fcntl
        from source_materials import _join,_under
        if owner._root.path!=self.root.path:raise Refused('SOURCE_STAGE_PROJECTION','The stage owner and application root differ.')
        self.owner=owner;binding,index,_,_=owner._load()
        matches=[m for m in binding['mounts'] if _under(self.virtual_directory,m['virtual_prefix']) and
            _join(m['logical_prefix'],self.virtual_directory[len(m['virtual_prefix']):].lstrip('/'))==self.relative]
        if len(matches)!=1:raise Refused('SOURCE_STAGE_PROJECTION','The virtual directory needs its exact reviewed forward application mapping.')
        owner._checked_virtual(binding,index,self.virtual_directory)
        self.app_fd=self.root.directory(self.relative);self.app_identity=os.fstat(self.app_fd)
        self.material_fd=self.root.directory(self.relative+'/materials');self.material_identity=os.fstat(self.material_fd)
        self.lock_fd=os.open('stage-projections.lock',os.O_RDONLY|os.O_NOFOLLOW if self.readonly else os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600,dir_fd=self.material_fd)
        fcntl.flock(self.lock_fd,fcntl.LOCK_SH if self.readonly else fcntl.LOCK_EX)
        self.before,self.ledger_sha=self._read_ledger();self.guard()

    def _read_ledger(self):
        return _stage_ledger(self.root,self.ledger_path,self.pid)

    def guard(self):
        if self.lock_fd is None:raise Refused('SOURCE_STAGE_PROJECTION','Stage projection is closed.')
        current=self.root.node(self.relative)
        if (current.st_dev,current.st_ino)!=(self.app_identity.st_dev,self.app_identity.st_ino):
            raise Refused('SOURCE_STAGE_CHANGED','The named application directory changed.')
        current=self.root.node(self.relative+'/materials')
        if (current.st_dev,current.st_ino)!=(self.material_identity.st_dev,self.material_identity.st_ino):
            raise Refused('SOURCE_STAGE_CHANGED','The named material directory changed.')
        _,digest=self._read_ledger()
        if digest!=self.ledger_sha:raise Refused('SOURCE_STAGE_CHANGED','The stage projection CAS revision changed.')

    def contains(self,path):
        return path==self.virtual_directory or Path(path).parent.as_posix()==self.virtual_directory or path in self.aliases or path in self.observed_objects
    def is_destination(self,path):return isinstance(path,str) and Path(path).parent.as_posix()==self.virtual_directory
    def _key(self,path):return _digest(dict(role=self.role,destination=path))

    def _owned(self,row):
        return _owned_stage_object(self.root,self.pid,self.role,self.relative,self.app,row)[:3]

    def observe(self,path):
        from source_materials import _join
        if path==self.virtual_directory:
            return dict(lookup=dict(path=path,kind='directory'),proof=dict(application_id=self.pid,logical_path=self.relative,kind='directory'))
        if path in self.aliases:
            old=self.aliases[path]
            matches=[row for row in self.before['entries'].values() if (row.get('object') or {}).get('file',{}).get('path')==path]
            if len(matches)!=1:raise Refused('SOURCE_STAGE_PROJECTION','The prepared alias has no exact owned virtual destination.')
            row=matches[0];obj,logical,proof=self._owned(row)
            if old.get('policy_digest')!=obj['policy_digest'] or old.get('sha256')!=obj['sha256']:
                raise Refused('SOURCE_STAGE_PROJECTION','The record alias differs from its owned object.')
            self.observed_objects[row['virtual_destination']]=row
        else:row=self.observed_objects.get(path) or self.before['entries'].get(self._key(path))
        if row is None:return None
        obj,logical,proof=self._owned(row)
        return dict(entry=dict(path=path,canonical=row['virtual_destination'],logical_path=logical,
            mtime=proof['mtime_ns']/1e9,size=proof['size'],sha256=proof['sha256']),proof=dict(owned_object=True,logical_path=logical,current=proof))

    def snapshot(self):
        row=self.before['entries'].get(self._key(self.destination)) if self.destination else None
        return dict(version=1,application_id=self.pid,role=self.role,virtual_directory=self.virtual_directory,
            virtual_destination=self.destination,revision=row.get('revision',0) if row else 0,object=copy.deepcopy(row.get('object')) if row else None)

    def bind(self,path):
        if not self.is_destination(path):raise Refused('SOURCE_STAGE_PROJECTION','The returned path is not one direct child of its owned directory.')
        self.destination=path

    def commit(self,object_reference,stage_digest):
        if self.readonly:raise Refused('SOURCE_STAGE_PROJECTION','A read-only projection cannot commit.')
        self.guard();before=self.snapshot();after=dict(before,revision=before['revision']+1,object=copy.deepcopy(object_reference),stage_policy_digest=stage_digest)
        self.before['entries'][self._key(self.destination)]=after
        raw=json.dumps(self.before,sort_keys=True,separators=(',',':'),allow_nan=False).encode();temporary='.stage-'+uuid.uuid4().hex
        fd=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=self.material_fd)
        try:
            with os.fdopen(fd,'wb') as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
            os.replace(temporary,'stage-projections.json',src_dir_fd=self.material_fd,dst_dir_fd=self.material_fd)
        finally:
            try:os.unlink(temporary,dir_fd=self.material_fd)
            except FileNotFoundError:pass
        self.ledger_sha=_sha(raw);self.guard()
        return after

    def realize_mkdir(self):
        self.guard();parent=str(Path(self.relative).parent);directory=self.root.directory(parent)
        try:
            try:os.mkdir(Path(self.relative).name,mode=0o700,dir_fd=directory)
            except FileExistsError:pass
        finally:os.close(directory)
        self.guard()

    def close(self):
        import fcntl
        if self.lock_fd is not None:
            fcntl.flock(self.lock_fd,fcntl.LOCK_UN);os.close(self.lock_fd);self.lock_fd=None
        if hasattr(self,'app_fd'):os.close(self.app_fd);del self.app_fd
        if hasattr(self,'material_fd'):os.close(self.material_fd);del self.material_fd


def _stage_choice(choice,role):
    if (role not in ROLES or set(choice)!={'mode','plan','operation','inputs'} or choice['mode']!='source-stage' or
            choice['operation'] not in ('stage_for_submission','pick_submission_resume') or
            not isinstance(choice['inputs'],dict) or not isinstance(choice['inputs'].get('adir'),str)):
        raise Refused('MATERIAL_CONFIG','Source staging requires its explicit plan, operation and directory inputs.')
    if choice['operation']=='pick_submission_resume' and role!='resume':
        raise Refused('MATERIAL_ROLE','pick_submission_resume belongs only to the resume role.')
    if choice['operation']=='stage_for_submission' and choice['inputs'].get('kind','resume')!=role:
        raise Refused('MATERIAL_ROLE','The source stage kind must equal its explicit role.')


def _stage_record(owner,rec,capability):
    result={key:copy.deepcopy(rec[key]) for key in ('id','company') if key in rec}
    values=rec.get('materials') or {};materials={}
    for ref in capability['readset']['record_fields']:
        if ref.startswith('materials.') and ref.split('.')[1] in values:materials[ref.split('.')[1]]=copy.deepcopy(values[ref.split('.')[1]])
    if materials:result['materials']=materials
    return result


def _write_stage_object(directory,body,root):
    from source_materials import _Root
    path=directory/'stage-object.json';raw=json.dumps(body,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
    owner=_Root(root);parent=owner.directory(str(directory.relative_to(root)))
    try:fd=os.open('stage-object.json',os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=parent)
    finally:os.close(parent)
    try:
        with os.fdopen(fd,'wb') as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
    except BaseException:raise
    return dict(receipt=str(path.relative_to(root)),receipt_sha256=_sha(raw),file=copy.deepcopy(body['object']))


def _prepare_stage(workflow,rec,role,strategy,choice,policy,config,parent,directory):
    _stage_choice(choice,role)
    if role=='resume' and (not strategy or strategy.get('name')!='as-is' or strategy['instructions'] or strategy['update_resume'] or strategy['convert_latex']):
        raise Refused('MATERIAL_POLICY_UNPROVEN','Source staging preserves existing bytes; generation requires its own strategy.')
    owner=_source_owner(workflow,config);cap=owner.stage_capability(choice['plan'])
    record=_stage_record(owner,rec,cap);projection=_OwnedStageProjection(workflow,rec,role,choice)
    with owner.capture_stage(record,choice['operation'],choice['inputs'],projection=projection) as stage:
        publication=stage.publication();result=stage.plan['result'];name=Path(result['path']).name
        if not name or name in ('.','..') or any(c in name for c in ('\\','\0')):
            raise Refused('MATERIAL_PATH','The source must return one local submission filename.')
        source=stage.source_path()
        selected_paths=_selected_paths(rec.get('materials') or {},config,read_json(owner._root.path/'settings.json',workflow.settings))
        policy_record,policy_paths,_,policy_guard=_stage_policy_view(owner,stage.binding,stage.index,rec,selected_paths,policy,projection)
        _constraints(owner._root.path,role,source,policy_record,policy_paths,policy)
        policy_guard();stage.guard()
        stage_input=dict(role=role,strategy=strategy if role=='resume' else None,choice=_choice_semantics(choice),
            policy=copy.deepcopy(policy),target=_target(workflow,rec),source_policy=copy.deepcopy(config['source_policy']),
            stage=stage.evidence)
        stage_digest=_digest(stage_input);work=directory/role;work.mkdir(mode=0o700)
        for effect in stage.plan['effects']:
            if effect['op']=='mkdir':
                if effect['path']!=choice['inputs']['adir']:raise Refused('SOURCE_STAGE_SCOPE','A mkdir effect exceeded its application directory.')
                projection.realize_mkdir()
        if publication is None:
            row=projection.before['entries'].get(projection._key(stage.destination))
            if row is None:raise Refused('SOURCE_STAGE_UNPREPARED','A no-copy result has no prior owned immutable projection.')
            obj,logical,_=projection._owned(row);object_ref=copy.deepcopy(row['object']);path=owner._root.path/logical
            data=owner._root.read(logical)[0]
        else:
            data=publication['data'];_pdf(data)
            path=_publish(parent,work,role,stage_digest,name,data,stage=stage)
            stage.guard();metadata=publication['metadata']
            obj=dict(path=str(path),name=name,sha256=_sha(data),size=len(data),policy_digest=stage_digest,
                metadata=copy.deepcopy(metadata))
            body=dict(version=1,application_id=rec['id'],role=role,virtual_destination=stage.destination,object=obj,
                stage_policy_digest=stage_digest,plan_digest=_digest(stage.evidence),policy=stage_input)
            object_ref=_write_stage_object(directory,body,owner._root.path)
        _pdf(data);_constraints(owner._root.path,role,path,policy_record,policy_paths,policy);policy_guard();stage.guard()
        after=stage.commit_projection(object_ref,stage_digest)
        policy_guard();stage.guard()
        context=dict(version=1,operation=choice['operation'],record=copy.deepcopy(stage.record),inputs=copy.deepcopy(choice['inputs']),
            evidence=stage.evidence,policy=stage_input,stage_policy_digest=stage_digest,
            projection_before=stage.evidence['projection_before'],projection_after=after,object_receipt=object_ref)
        return dict(path=str(path),name=obj['name'],sha256=obj['sha256'],policy_digest=obj['policy_digest'],
            object_policy_digest=obj['policy_digest'],stage_policy_digest=stage_digest,source_origin=SOURCE_STAGE_ORIGIN,
            source_path=str(path) if publication is None else str(owner._root.path/publication['source_logical']),
            source_sha256=obj['sha256'],mode='source-stage',policy=copy.deepcopy(policy),stage_context=context)


def verify_source_stage(workflow,rec,role,entry,*,config=None):
    """Read-only verification/fingerprint of a consumed native stage decision.

    Supports resume, portfolio and cover_letter; pick_submission_resume is
    resume-only. Verify the saved decision and current owned after-projection,
    without replaying the plan or publishing. Workflow can hash this proof.
    """
    from source_materials import _NativeStageFile
    from site_material_stage import valid_tracking
    root=Path(workflow.root).resolve()
    if (rec.get('materials') or {}).get(role+'_pdf')!=entry.get('path'):
        raise Refused('MATERIAL_SELECTION_CHANGED','The record no longer selects this owned stage object.')
    if config is None:config=_object(read_json(root/'settings.json',workflow.settings).get('application_materials',{}),'Material choices')
    choice=_object(config.get(role),role+' choice');_stage_choice(choice,role)
    context=_object(entry.get('stage_context'),'Native stage context');evidence=_object(context.get('evidence'),'Stage observations')
    policy=_object(context.get('policy'),'Stage decision policy')
    settings=read_json(root/'settings.json',workflow.settings)
    if (context.get('version')!=1 or _digest(policy)!=context.get('stage_policy_digest') or
            context.get('stage_policy_digest')!=entry.get('stage_policy_digest') or policy.get('stage')!=evidence or
            policy.get('choice')!=_choice_semantics(choice) or policy.get('source_policy')!=config.get('source_policy') or
            policy.get('target')!=_target(workflow,rec) or context.get('inputs')!=choice['inputs'] or
            policy.get('policy')!=config.get('policies',{}).get(role) or
            role=='resume' and policy.get('strategy')!=_strategy(root,settings) or
            entry.get('source_origin')!=SOURCE_STAGE_ORIGIN or entry.get('object_policy_digest')!=entry.get('policy_digest')):
        raise Refused('MATERIAL_PROVENANCE','The native stage decision context changed.')
    owner=_source_owner(workflow,config);binding,index,_,identity=owner._load()
    if identity!=evidence.get('identity'):raise Refused('SOURCE_STAGE_CHANGED','The source stage policy or binding changed.')
    cap=owner.stage_capability(choice['plan']);current=_stage_record(owner,rec,cap)
    fields=current.get('materials',{});key=role+'_pdf'
    if fields.get(key)==entry.get('path'):
        original=context['record'].get('materials') or {}
        if key in original:fields[key]=copy.deepcopy(original[key])
        else:fields.pop(key,None)
    if not fields:current.pop('materials',None)
    current=owner._project(binding,current)
    reads=evidence.get('plan',{}).get('record_reads')
    negatives=evidence.get('plan',{}).get('record_negative_reads')
    if (not isinstance(reads,list) or not isinstance(negatives,list) or not valid_tracking(evidence.get('tracking')) or evidence.get('tracking')!=cap['tracking'] or
            type(evidence.get('plan',{}).get('tracking_version')) is not int or evidence['plan']['tracking_version']!=1 or
            not isinstance(evidence['plan'].get('stage_source'),str) or
            any(ref not in ['record.'+field for field in cap['readset']['record_fields']] for ref in negatives)):
        raise Refused('MATERIAL_PROVENANCE','The stage record provenance contract is missing.')
    used={key:value for key,value in (current.get('materials') or {}).items() if 'record.materials.'+key in reads+negatives}
    current.pop('materials',None)
    if used:current['materials']=used
    if current!=evidence.get('record'):raise Refused('SOURCE_STAGE_CHANGED','The current stage input record changed.')
    directory=choice['inputs']['adir'];lookups=evidence.get('lookups',{})
    if not isinstance(lookups,dict):raise Refused('MATERIAL_PROVENANCE','Stage lookup evidence is malformed.')
    def recheck_sources():
        source_proofs=[]
        for path,observed in lookups.items():
            if path==directory or path==context['projection_after']['virtual_destination'] or observed.get('entry',{}).get('canonical')==context['projection_after']['virtual_destination']:
                continue
            fresh=owner._lookup(binding,index,path)
            if fresh!=observed:raise Refused('SOURCE_STAGE_CHANGED','A native stage source or negative lookup changed.')
        for file in evidence.get('files',[]):
            paths=[path for path,observed in lookups.items() if observed.get('entry',{}).get('logical_path')==file.get('logical_path') and
                observed['entry']['canonical']!=context['projection_after']['virtual_destination']]
            if not paths:continue
            row=owner._lookup(binding,index,paths[0])
            if row.get('entry',{}).get('logical_path')!=file.get('logical_path'):
                raise Refused('MATERIAL_PROVENANCE','The stage source lost its private origin mapping.')
            native=owner._root.node(file['logical_path'])
            if list(_NativeStageFile._stable(native))!=file.get('stable'):
                raise Refused('SOURCE_STAGE_CHANGED','Stable stage source metadata or identity changed.')
            source_proofs.append(dict(path=paths[0],sha256=file['sha256'],size=file['size'],stable=file['stable']))
        for observation in evidence.get('observations',[]):
            request=observation['request']
            if request['op']=='rglob' and owner._glob(binding,index,request['path'],request['pattern'])!=observation['result']:
                raise Refused('SOURCE_STAGE_CHANGED','The complete source query changed.')
        return source_proofs
    recheck_sources()
    projection=_OwnedStageProjection(workflow,rec,role,choice,readonly=True)
    try:
        projection.enter(owner);projection.bind(context['projection_after']['virtual_destination'])
        row=projection.before['entries'].get(projection._key(projection.destination))
        if row!=context['projection_after'] or row.get('object')!=context.get('object_receipt'):
            raise Refused('SOURCE_STAGE_CHANGED','The owned stage projection advanced or changed.')
        obj,_,_=projection._owned(row)
        if (obj.get('path'),obj.get('sha256'),obj.get('policy_digest'))!=(entry.get('path'),entry.get('sha256'),entry.get('policy_digest')):
            raise Refused('MATERIAL_PROVENANCE','The stage receipt no longer selects its owned object.')
        material=_object(rec.get('materials') or {},'Record materials')
        selected_paths=_selected_paths(material,config,settings)
        current_policy=config.get('policies',{}).get(role)
        policy_record,policy_paths,policy_references,policy_guard=_stage_policy_view(owner,binding,index,rec,selected_paths,current_policy,projection)
        _constraints(root,role,Path(entry['path']),policy_record,policy_paths,current_policy)
        if current_policy and current_policy.get('enabled'):
            observed=lookups.get(evidence['plan']['stage_source'],{})
            source=observed.get('entry',{})
            if (source.get('canonical')==projection.destination and source.get('logical_path')==str(Path(obj['path']).relative_to(root)) and
                    (source.get('sha256'),source.get('size'))==(obj['sha256'],obj['size'])):
                chosen_input=Path(obj['path'])
            else:
                fresh=owner._lookup(binding,index,evidence['plan']['stage_source'])
                if fresh!=observed or not isinstance(fresh.get('entry'),dict):
                    raise Refused('SOURCE_STAGE_CHANGED','The full-body stage input lost its admitted source association.')
                chosen_input=root/fresh['entry']['logical_path']
            _constraints(root,role,chosen_input,policy_record,policy_paths,current_policy)
        policy_guard()
        projection.guard()
        if owner._load()[3]!=identity:raise Refused('SOURCE_STAGE_CHANGED','The stage policy changed during owned-object verification.')
        source_proofs=recheck_sources()
    finally:projection.close()
    fingerprint=dict(version=1,stage_policy_digest=context['stage_policy_digest'],object_policy_digest=entry['policy_digest'],
        projection=copy.deepcopy(context['projection_after']),sources=source_proofs,identity=identity)
    if policy_references:fingerprint['policy_references']=policy_references
    return fingerprint


def stage_fingerprint(workflow,rec,role):
    """Fingerprint one explicit source-stage role, without preparing it.

    An unprepared result describes configuration/target intent only and proves
    no current source bytes, destination or ready material. An owned entry uses
    verify_source_stage for the saved decision's current proof. This entrance
    does not change ordinary source-policy selection or fingerprinting.
    """
    config=_object(read_json(Path(workflow.root)/'settings.json',workflow.settings).get('application_materials',{}),'Material choices')
    choice=_object(config.get(role),role+' choice');_stage_choice(choice,role)
    old=((rec.get('materials') or {}).get('prepared') or {}).get(role)
    if not isinstance(old,dict) or old.get('source_origin')!=SOURCE_STAGE_ORIGIN:
        return dict(version=1,state='unprepared',choice=_choice_semantics(choice),source_policy=config.get('source_policy'),target=_target(workflow,rec))
    reference=old.get('receipt');directory=Path(workflow.adir(rec['id'])).resolve()
    if not isinstance(reference,str) or Path(reference).is_absolute():raise Refused('MATERIAL_PROVENANCE','Stage preparation needs its exact receipt.')
    path=directory/reference
    if not path.resolve().is_relative_to(directory):raise Refused('MATERIAL_PROVENANCE','Stage receipt belongs to its application.')
    receipt=read_json(path,{});entry=choose(receipt,role)
    if any(old.get(key)!=entry.get(key) for key in ('path','sha256','policy_digest')):
        raise Refused('MATERIAL_PROVENANCE','Stage record metadata differs from its receipt.')
    return verify_source_stage(workflow,rec,role,entry,config=config)
