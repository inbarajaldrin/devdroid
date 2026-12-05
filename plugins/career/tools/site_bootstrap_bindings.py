"""Observed application opener data; opening belongs to the explicit fill journey."""
from __future__ import annotations

import ast
import hashlib
import json

from site_schema_reads import _fingerprint

_HASHES={
    'OPEN_FORM':'31abdb5ef16d35501ce4af0887c0496678436a8350e7e35cbbf307ac28d28a69',
    'BambooPage':'dc12952f90a4a6f906c1b30b4f9afd5809794f214b879b7d7b6933c77f530355',
    'open_form':'f66310979fddccf1b417790e6d5f00938c7b9dd3c14168ff20e368eed65852f6',
}


def render_bootstrap(source,site):
    """Match source AST, then extend existing native control metadata without IO."""
    result=dict(files={},reader_extension=None,source_modules=[],proof=[],replacements={},pending=[])
    if site!='bamboohr':return result
    try:tree=source.module('bamboohr_page')['tree']
    except FileNotFoundError:return result
    nodes={}
    for node in tree.body:
        names=[node.name] if isinstance(node,(ast.FunctionDef,ast.ClassDef)) else [target.id for target in node.targets if isinstance(target,ast.Name)] if isinstance(node,ast.Assign) else []
        for name in names:
            if name in _HASHES:nodes.setdefault(name,[]).append(node)
    if not nodes:return result
    try:recognized=all(len(nodes.get(name,[]))==1 and _fingerprint(nodes[name][0])==expected for name,expected in _HASHES.items())
    except (TypeError,ValueError):recognized=False
    if not recognized:
        result['pending']=[dict(source='bamboohr_page.py',definitions=['BambooPage','open_form'],code='ADAPTER_BOOTSTRAP_PORT_REQUIRED',
            reason='The application opener or read-causes-open class differs from its recognized source AST.')]
        return result
    hashes={name:hashlib.sha256(ast.unparse(values[0]).encode()).hexdigest() for name,values in nodes.items()}
    evidence='bamboohr_page.py:open_form sha256:'+hashes['open_form']+'; OPEN_FORM sha256:'+hashes['OPEN_FORM']+'; observed opener only, explicit owned engine advance'
    result.update(source_modules=['bamboohr_page.py'],reader_extension=_READER.replace('__BOOTSTRAP_EVIDENCE__',json.dumps(evidence)),
        proof=[dict(source='bamboohr_page.py',symbol=name,source_sha256=hashes[name],status='verified',
            subset='Read-only native opener data; no whole class or helper replacement.',
            proof=['test_site_bootstrap_bindings.py::test_bamboo_explicit_fill_opens_once_and_reads_native_fields']) for name in ('BambooPage','open_form')],
        pending=[dict(source='bamboohr_page.py',definitions=['BambooPage','open_form'],code='ADAPTER_BOOTSTRAP_PARTIAL',
            reason='Explicit native application opener data is ported. Menu methods and unsupported source target types are not retired.')])
    result['files']['application-bootstrap-notes.md']=_NOTES
    return result


_READER=r'''((page,observation)=>{
  const hold=(code,reason)=>{throw Object.assign(new Error(reason),{code});};
  const state=observation?.state;
  if(state?.on_form===true||state?.closed===true)return page;
  if(state?.on_form!==false)return hold('ADAPTER_BOOTSTRAP_STATE_REQUIRED','Observe whether the source application form is present.');
  if(!Array.isArray(page.fields)||!Array.isArray(page.controls))return hold('ADAPTER_BOOTSTRAP_NATIVE_REQUIRED','The existing core native field and control inventory is required.');
  if(page.fields.length)return page;
  const candidates=page.controls.filter(control=>['button','a'].includes(control.tag)&&/^apply for this job$/i.test(control.visible_name||''));
  if(candidates.length!==1)return hold('ADAPTER_BOOTSTRAP_TARGET_REQUIRED','Observe exactly one source-named Apply for This Job control.');
  const control=candidates[0];
  if(!control.selector||control.enabled!==true)return hold('ADAPTER_BOOTSTRAP_TARGET_CHANGED','The application opener is disabled or lacks a native locator.');
  if(String(control.accessible_name||'').toLowerCase()!==String(control.visible_name).toLowerCase()||String(control.name||'').toLowerCase()!==String(control.visible_name).toLowerCase())return hold('ADAPTER_BOOTSTRAP_TEXT_CHANGED','The application opener native labels disagree.');
  if(!(control.tag==='button'&&control.type==='button'||control.tag==='a'&&typeof control.href==='string'&&control.href&&control.in_form===false))return hold('ADAPTER_BOOTSTRAP_UNSUPPORTED','Use a source-known native type=button or an observed application link outside the form.');
  if(page.apply_control&&JSON.stringify(page.apply_control.selector)!==JSON.stringify(control.selector))return hold('ADAPTER_BOOTSTRAP_CONFLICT','Another observed application opener already owns navigation.');
  const result={...page,apply_control:{...control,non_submitting:true,evidence:__BOOTSTRAP_EVIDENCE__}};
  if(page.submit_control&&JSON.stringify(page.submit_control.selector)===JSON.stringify(control.selector))result.submit_control=null;
  return result;
})'''

_NOTES='''# Explicit application bootstrap

The source Bamboo reader opened the application during state observation. This
reader only exposes the current native Apply for This Job control. Reading never
opens a form. An explicit requested fill uses the existing owned journey advance
and site write permission, then observes the newly visible native fields.

The control must have the exact source label and matching native accessible name.
Only a native type=button or an observed link outside a form is supported. Hidden,
disabled, ambiguous, submitting or unobserved controls hold. No selector or type
is inferred, and all native fields, unknown widgets, blocking and Q6 inventories
remain intact. The same control's generic final-control fallback is cleared only
when the recognized source proves this non-final opener. Other final controls
remain untouched. Changed source ASTs need a new port.

Bamboo menu widgets and whole class/helper replacement remain pending. The
converted reader has no remembered opened flag and performs no browser actions.
'''
