"""Read-only cookie action data from recognized user-owned adapter policy.

The core supplies native observations and performs permitted actions. These
partial v1 readers never click, solve a challenge or retire the whole source
helper, whose other native target types still need support.
"""
from __future__ import annotations

import ast
import hashlib
import json

from site_schema_reads import _fingerprint

_SITES={
    'lever':dict(module='lever_page',symbol='deny_cookies',state_key='cookie_deny',
        surface='.cc-window',control='.cc-window button.cc-deny, .cc-window .cc-deny',text='deny',
        helper_sha='399aa0526fd21d3a69ce2db7e6aaaa803dff74b1b7dc38574d15ea8eb4e54ff1',
        state_sha='237593eaa55bcfbe717d9cb501a663c7e8d5885ae5fc2420ec89f9ec0433e690'),
    'workable':dict(module='workable_page',symbol='decline_cookies',state_key='cookie_decline',
        surface='[data-ui="cookie-consent"]',control='[data-ui="cookie-consent-decline"]',text='decline all',
        helper_sha='4f1905e75ed336644fdf8e3bd9d9c7e0325ec369051a705ef7b9d946f0db14b9',
        state_sha='2a4da88ca313d7eda350318f998171f2a70f56e18def482c4f5e1db5cbca3189'),
}


def render_dismiss_controls(source,site):
    """Emit data-only reader extension; the caller composes it after normalization."""
    result=dict(files={},reader_extension=None,source_modules=[],policy=None,proof=[],replacements={},pending=[])
    if site not in _SITES:return result
    spec=_SITES[site];module=spec['module'];symbol=spec['symbol']
    try:tree=source.module(module)['tree']
    except FileNotFoundError:return result
    nodes=[node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name==symbol]
    if not nodes:return result
    states=[node for node in tree.body if isinstance(node,ast.Assign) and any(isinstance(target,ast.Name) and target.id=='STATE' for target in node.targets)]
    try:recognized=len(nodes)==1 and len(states)==1 and _fingerprint(nodes[0])==spec['helper_sha'] and _fingerprint(states[0])==spec['state_sha']
    except (TypeError,ValueError):recognized=False
    if not recognized:
        result['pending']=[dict(source=module+'.py',definitions=[symbol],code='ADAPTER_DISMISS_PORT_REQUIRED',
            reason='Cookie helper or observed selector state differs from its recognized source AST.')]
        return result
    source_sha=hashlib.sha256(ast.unparse(nodes[0]).encode()).hexdigest()
    policy=dict(enabled=True,choice='decline-optional',source=module+'.py',symbol=symbol,source_sha256=source_sha)
    config=dict(site=site,state_key=spec['state_key'],surface_selector=spec['surface'],control_selector=spec['control'],text=spec['text'],
        id=site+':cookies:decline-optional:'+source_sha[:16])
    result.update(source_modules=[module+'.py'],policy=policy,
        reader_extension=_READER.replace('__COOKIE_CONFIG__',json.dumps(config)).replace('__COOKIE_POLICY__',json.dumps(policy)),
        proof=[dict(source=module+'.py',symbol=symbol,source_sha256=source_sha,status='verified',
            subset='Read-only native button action data only; no whole-helper replacement.',
            proof=['test_site_dismiss_bindings.py::test_recognized_source_emits_only_observed_native_button_data'])],
        pending=[dict(source=module+'.py',definitions=[symbol],code='ADAPTER_DISMISS_PARTIAL',
            reason='Cookie action data supports native button/input type=button only. Other legacy target types remain pending; this helper is not retired.')])
    result['files']['cookie-policy-notes.md']=_NOTES
    return result


_READER=r'''((page,observation,helpers={})=>{
  const config=__COOKIE_CONFIG__;
  const policy=__COOKIE_POLICY__;
  const result={...page,dismiss_controls:[...(page.dismiss_controls||[])]};
  const hold=(code,reason)=>{throw Object.assign(new Error(reason),{code});};
  if(policy.enabled===false)return result;
  if(policy.enabled!==true||policy.choice!=='decline-optional')return hold('ADAPTER_DISMISS_POLICY_REQUIRED','Choose or disable the user-owned cookie policy explicitly.');
  const ref=observation?.state?.[config.state_key];
  if(!ref)return result;
  const normalize=value=>String(value||'').replace(/\s+/g,' ').trim().toLowerCase();
  if(normalize(ref.facts?.text)!==config.text)return hold('ADAPTER_DISMISS_TEXT_CHANGED','The cookie control text differs from its source policy.');
  if(typeof helpers.dismiss_observer!=='function')return hold('ADAPTER_DISMISS_OBSERVER_REQUIRED','The owned core dismiss observer is required.');
  const native=helpers.dismiss_observer({surface_selector:config.surface_selector,control_selector:config.control_selector});
  const surface=native?.surface,control=native?.control;
  if(!surface?.visible||!control?.visible||control.contained!==true||control.enabled!==true)return hold('ADAPTER_DISMISS_TARGET_CHANGED','The exact visible cookie surface/control is not observable.');
  if(!['button','input'].includes(control.tag)||control.type!=='button')return hold('ADAPTER_DISMISS_UNSUPPORTED','This cookie target needs a supported native type=button; no type is inferred.');
  if(normalize(control.visible_name)!==config.text)return hold('ADAPTER_DISMISS_TEXT_CHANGED','The native cookie control label differs from the source policy.');
  result.dismiss_controls.push({version:1,id:config.id,url:page.url,
    surface:{selector:surface.selector,tag:surface.tag,role:surface.role,text:surface.text,visible:true},
    control:{selector:control.selector,tag:control.tag,type:control.type,name:control.name,visible_name:control.visible_name,
      accessible_name:control.accessible_name,enabled:true,non_submitting:true,
      evidence:policy.source+':'+policy.symbol+' sha256:'+policy.source_sha256+'; user adapter policy '+policy.choice},
    completion:{visible:false,timeout_seconds:5}});
  return result;
})'''

_NOTES='''# Cookie policy data

The hashed page reader contains a configurable `policy` data value. Its initial
`decline-optional` choice preserves this user's original site helper; core has no
universal cookie choice. Set `enabled` to false to handle the surface manually,
then update the reader's manifest digest as with any user adapter edit.

Reading adds observed dismiss action data only. The engine performs a dismiss
only during an explicit fill/dismiss entrance under the native write grant.
No read clicks. The source's exact text and selectors must still match, and the
current core supplies the read-only native observer. Changed/unknown controls
hold; v1 supports native button/input `type=button`, without fabricating a type
from an absent attribute. Lever anchors and other native types remain pending.

After a surface is removed the reader emits no stale action. The core retains
its captured intent locally and verifies native disappearance without replaying
a lost click. Credentials, challenges, unrelated blockers, native fields and
unreadable controls remain governed by the unchanged core inventory. This partial
port does not retire the whole original cookie helper or handle native leave-page
dialogs.
'''
