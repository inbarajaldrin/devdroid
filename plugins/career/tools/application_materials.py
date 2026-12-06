"""Prepare explicitly selected application files; never fills, approves or submits.

prepare(workflow, rec, *, choices=None, roles=None, run=None) returns a JSON receipt.
roles is an explicit nonempty list of resume/portfolio/cover_letter; None keeps
the default of all three. Only requested roles produce files or holds. choices
defaults to settings.application_materials (an optional object):
  resume/portfolio/cover_letter: {mode: ready|generate, source?, recipe?,
                                instructions?, evidence?: {sha256, policy_digest}}
  resume/portfolio: {mode: source-policy, inputs?: {resume_arg?, generic?, resume?}}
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


def _publish(parent, attempt, role, policy_digest, name, data):
    """Publish without replacing a prior object, including a concurrent publisher."""
    base = parent / 'prepared'
    if any(part.is_symlink() for part in (parent, *parent.parents)):
        raise Refused('MATERIAL_COLLISION', 'Prepared material directories cannot traverse symbolic links.')
    target = base / role / policy_digest / _sha(data) / name
    for directory in (base, base/role, base/role/policy_digest, target.parent):
        if directory.is_symlink() or directory.exists() and not directory.is_dir():
            raise Refused('MATERIAL_COLLISION', 'An immutable material destination is not a regular directory.')
        directory.mkdir(exist_ok=True, mode=0o700)
    def verify():
        if target.is_symlink() or not target.is_file() or target.stat().st_size != len(data) or target.read_bytes() != data:
            raise Refused('MATERIAL_COLLISION', 'Existing prepared bytes differ; retain and reconcile the collision.')
    if target.exists() or target.is_symlink():
        verify()
        return target
    fd, temporary = tempfile.mkstemp(dir=attempt, prefix='.publish-')
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temporary, target)
        except FileExistsError:
            pass  # A concurrent publisher must have written exactly these bytes.
        verify()
    finally:
        Path(temporary).unlink(missing_ok=True)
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
                        or old_choice.get('mode') == 'source-policy' and config.get('source_policy') != current_config.get('source_policy')):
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
    if choice.get('mode') == 'source-policy':result['source_policy'] = config.get('source_policy')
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
        selected_paths = {role:material.get(role+'_pdf') for role in ROLES}
        for role in ROLES:
            choice = config.get(role, {})
            if not selected_paths[role] and isinstance(choice, dict) and choice.get('mode') == 'ready':
                selected_paths[role] = choice.get('source')
        if not selected_paths['resume']:
            selected_paths['resume'] = settings.get('resume_pdf')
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
