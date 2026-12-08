"""Recognized LinkedIn saved-file observations/actions emitted as OpenCLI code.

Source is AST data only. Whole account/selection orchestration stays pending:
the engine owns upload receipts, browser context and the current request guard.
"""
from __future__ import annotations

import ast
import hashlib
import json

from site_adapters import identifier


_HASHES = {
    'LI_JS': '79e5415e2d29f33352a1c98338572707302f8b7ef0b044a8762b67aa2038886d',
    'STATE': '85b6d3a0f97e8c524891909c5dc941a7faeaae2828edf6fdb6e0100f7b011dd7',
    'SETTINGS_URL': '4d19f5512602a8b05db68a621f1ba6a9b499ef74b60eda1eaf904f049e092df7',
    'SETTINGS_CARDS': 'af0b40b9748773769c1758af05d80bac35b79ebcf878b5f80a12eb0f2346c993',
    'SETTINGS_INPUT': 'cfa483f02629e41a1befdd2122a06cfb5941c3666b4835c1bc00b23aba00108f',
    'load_registry': '952f88afa21bd4e9f084bb941d73e46154c9aa3035bd4b15f0b71fe20f4bce62',
    'save_registry': '735b9fdc199b6b4518076850b26041c1440e1203c384597d5d9530c0c3b8896a',
    '_sha': '21c0d26a40f6407b2efa85106c08f2bada88e3e00c46dc18c5c7425116c4631a',
    'select_card': '78c038ca6bfd1a333c4791fb44e7aa86015b6a97ff684055fc66cf880e02f5f5',
    'ensure_account_resume': '691b73df55da2a678558e0c68e1db21b68236243219dfb9a00ca6b34ff59a25d',
    'choose_resume': '43793755bab556d789b93fbb3abfed3c1090cb8fbc2f8b61d6c2fcd6787147eb',
}


def _shape(node):
    if isinstance(node, ast.AST):
        return [type(node).__name__, {key: _shape(value) for key, value in ast.iter_fields(node)
                                     if value is not None and value != []}]
    if isinstance(node, list):
        return [_shape(value) for value in node]
    return node


def _fingerprint(node):
    return hashlib.sha256(json.dumps(_shape(node), sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def render_stored_files(source, site):
    """Return checked browser commands; never import or execute original modules."""
    identifier(site)
    result = dict(files={}, commands={}, source_modules=[], proof=[], replacements={}, pending=[])
    if site != 'linkedin':
        return result
    try:
        tree = source.module('linkedin_page')['tree']
    except FileNotFoundError:
        result['pending'].append(dict(source='linkedin_page.py', definitions=list(_HASHES),
                                      reason='Saved-file source is missing.'))
        return result
    definitions = {}
    for node in tree.body:
        name = node.name if isinstance(node, ast.FunctionDef) else None
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
        if name in _HASHES:
            if name in definitions:
                definitions[name] = None
            else:
                definitions[name] = node
    for name, expected in _HASHES.items():
        try:
            recognized = definitions.get(name) is not None and _fingerprint(definitions[name]) == expected
        except (TypeError, ValueError):
            recognized = False
        if not recognized:
            result['pending'].append(dict(source='linkedin_page.py', definitions=[name],
                                          reason='Saved-file source differs from its tested AST fingerprint.'))
    if result['pending']:
        return result
    result['source_modules'] = ['linkedin_page.py']
    config = {name: ast.literal_eval(definitions[name].value) for name in ['SETTINGS_URL', 'SETTINGS_INPUT']}
    from root_actions import root_source
    descriptor = dict(version=1, site=site, domain='www.linkedin.com', origin='https://www.linkedin.com',
                      config=config, observer=dict(source=_OBSERVER, sha256=hashlib.sha256(_OBSERVER.encode()).hexdigest()))
    descriptor['sha256'] = hashlib.sha256(json.dumps(descriptor, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    result['observer_descriptor'] = descriptor
    result['stored_file_binding'] = dict(version=1, enabled=True, material_role='resume', name='Resume',
                                         observer_sha256=descriptor['observer']['sha256'])
    result['files']['stored-file-observer.json'] = json.dumps(descriptor, sort_keys=True, separators=(',', ':')) + '\n'
    result['files']['stored-file-runtime.mjs'] = ('const CONFIG = ' + json.dumps(config) + ';\nconst readCards = ' +
        _OBSERVER + ';\nconst DOM_ROOTS = ' + root_source() + ';\n' + _RUNTIME)
    for key, name, access in [('form', 'stored-file-state', 'read'), ('formfill', 'stored-file-action', 'write')]:
        metadata = dict(site=site, name=name, domain='www.linkedin.com', browser=True, access=access,
                        navigateBefore=False, description=(
                            'Observe saved resume cards without changing the page.' if key == 'form' else
                            'Select an exact observed resume or upload once on account settings; requires sign-in permission.'),
                        args=[dict(name='scope', type='string', default='dialog', help='dialog or account')])
        if key == 'formfill':
            metadata['args'] += [dict(name='action', type='string', required=True, help='select or upload'),
                dict(name='card', type='string', default='{}', help='Exact card from the current saved-file-state observation'),
                dict(name='path', type='string', help='Explicit local material for an account upload')]
        call = ('observe(page,args.scope)' if key == 'form' else
                'act(page,args.scope,args.action,JSON.parse(args.card),args.path)')
        result['files'][name + '.js'] = ("import {cli} from '@jackwener/opencli/registry';\n"
            "import {observe,act} from './stored-file-runtime.mjs';\ncli({..." + json.dumps(metadata) +
            ',func:async(page,args)=>' + call + '});\n')
        result['commands'][key] = dict(name=name, site=site, domain=metadata['domain'], browser=True, transport='sign-in',
                                       access=access, help=metadata['description'])
    proofs = {
        'load_registry': ['test_site_stored_files.py::test_detached_legacy_primitive_parity'],
        'save_registry': ['test_site_stored_files.py::test_detached_legacy_primitive_parity'],
        '_sha': ['test_site_stored_files.py::test_detached_legacy_primitive_parity'],
        'select_card': ['test_site_stored_files.py::test_local_chrome_opencli_upload_and_exact_card_selection'],
    }
    for name, proof in proofs.items():
        result['proof'].append(dict(source='linkedin_page.py', symbol=name, status='verified',
            source_sha256=hashlib.sha256(ast.unparse(definitions[name]).encode()).hexdigest(), proof=proof,
            target=('stored_files.' + name if name != 'select_card' else 'stored-file-action select')))
    result['proof'].append(dict(source='linkedin_page.py', symbol='choose_resume', status='verified',
        source_sha256=hashlib.sha256(ast.unparse(definitions['choose_resume']).encode()).hexdigest(),
        subset='Mutable resume material-role data only; no whole choose_resume replacement.',
        proof=['test_site_stored_files.py::test_renderer_publishes_executable_browser_commands_and_keeps_whole_effects_pending']))
    result['replacements'] = {'linkedin_page.py': list(proofs)}
    result['pending'] = [dict(source='linkedin_page.py', definitions=['ensure_account_resume', 'choose_resume'],
        reason='Whole source effects are not retired: engine integration, current exact-file guard, live stable server asset identity, hidden-list expansion, preview and dialog-only upload branches need explicit proof. Filename/date/DOM id never verify saved bytes.')]
    result['files']['stored-files-notes.md'] = _NOTES
    result['notes'] = ['stored-files-notes.md']
    return result


_NOTES = '''# Saved resumes

Run `stored-file-state --scope dialog|account` through sign-in to observe cards.
Run `stored-file-action --action select --scope dialog --card JSON` using an
exact current observed card, or `--action upload --scope account --path PATH`
on the account settings page. The engine opens that page separately through
sign-in. Native click/check/upload methods require sign-in's normal permissions.
The read command never opens a chooser, expands a list or navigates.

Use the career StoredFiles engine to create and verify owned upload receipts.
Command results alone are observations, never upload ownership, approval,
authentication context or permission to submit. The engine supplies the current
site/account/proof and rechecks it around mutations and readback.

An immutable server asset id must be exposed by `data-file-id` on the card.
This capability is proved by local fixtures only; legacy snapshots lacking it
return null identity. Neither a radio DOM id nor filename/date is a replacement.
Uploading once returns native input SHA-256 plus exactly one uniquely new asset;
an unclear result refuses without retry. A missing asset identity, removed file
input, more than one new card or truncated list requires a typed hold/manual
inspection. No card is deleted. Dialog uploads are unsupported for LinkedIn,
because discarding a dialog can discard that uploaded asset.

The manifest's stored_file_binding is editable user knowledge: its initial
Resume label and resume material role preserve the recognized choose_resume
intent. The observer_sha256 binds the observation source only; the engine
independently validates the complete observer descriptor and owns byte receipts.
The binding grants no upload, browser or submission authority. Disable it or
choose another explicit material role/label through the adapter manifest.

Whole ensure_account_resume and choose_resume effects remain pending. Indeed
preview hashes, employer-question attachments, dynamic chooser interception,
hidden-list expansion and final exact-file/current-request integration are not
implemented by these LinkedIn commands. Use the engine's native-file path when
available; otherwise report the unsupported case.
'''


_OBSERVER = r'''(scope,config,dom)=>{
  const text=e=>(e?.innerText||'').replace(/\s+/g,' ').trim();
  const shown=e=>{if(!e)return false;const r=e.getBoundingClientRect(),s=getComputedStyle(e);return r.width>0&&r.height>0&&s.display!=='none'&&s.visibility!=='hidden'&&Number(s.opacity)!==0;};
  const filename=s=>/[^\s\/\\]+\.(pdf|docx?|rtf|txt)\b/i.test(s||'');
  const asset=e=>e?.getAttribute('data-file-id')||e?.closest('[data-file-id]')?.getAttribute('data-file-id')||null;
  const selector=e=>e?.id?'#'+CSS.escape(e.id):null;
  const ref=e=>e&&selector(e)&&document.querySelectorAll(selector(e)).length===1?{selector:selector(e),tag:e.tagName.toLowerCase()}:null;
  const more=e=>!!e&&e.getAttribute('aria-expanded')!=='true';
  const locationProof = {
    challenge: /^\/checkpoint\//.test(location.pathname)||!!document.querySelector('iframe[src*="captcha" i],iframe[title*="captcha" i],iframe[src*="arkose" i],iframe[title*="challenge" i]'),
    signed_out: /^\/(login|authwall|signup|uas\/login)/.test(location.pathname)
  };
  if(scope==='account'){
    const cards=[...document.querySelectorAll('h3.jobs-resume-card__filedata')].filter(shown).map(h=>{
      const c=h.closest('.jobs-resume-card__container')||h.parentElement;
      const container=c.closest('[data-file-id]')||c;
      return {id:asset(c),name:text(h),when:text(c).replace(text(h),'').replace(/Show options for.*$/s,'').trim(),selected:false,ref:null,
        control:null,container:dom.locator(container)};
    });
    const button=[...document.querySelectorAll('button')].find(b=>shown(b)&&/show more resumes/i.test(b.getAttribute('aria-label')||''));
    const inputs=document.querySelectorAll(config.SETTINGS_INPUT);
    const input=inputs.length===1&&inputs[0].type==='file'?inputs[0]:null;
    const main=input?.closest('main')||document.body;
    const surface=main?{kind:'account',locator:dom.locator(main),form:input?.form?dom.locator(input.form):null}:null;
    return {scope,cards,surface,truncated:more(button),upload:input?{...ref(input),locator:dom.locator(input),type:'file'}:null,url:location.href,...locationProof};
  }
  const dialogs=[...document.querySelectorAll('dialog,[role="dialog"]')].filter(d=>(d.open||d.getAttribute('role')==='dialog')&&shown(d));
  const dialog=dialogs.find(d=>d.querySelector('[data-sdui-screen*="easyapply" i],.jobs-easy-apply-content')||/^apply to\b/i.test(text(d.querySelector('#dialog-header,header,h2'))));
  const cards=[];
  if(dialog)for(const radio of dialog.querySelectorAll('input[type="radio"],[role="radio"]')){
    let card=radio;
    for(let n=0;n<6&&card&&card!==document.body;n++,card=card.parentElement)if(filename(text(card)))break;
    if(!card||card===document.body||!filename(text(card)))continue;
    const leaf=[...card.querySelectorAll('h3,h4,p,span,div')].find(e=>filename(text(e))&&!e.querySelector('*'));
    const name=leaf?text(leaf):(text(card).match(/\S+\.(pdf|docx?|rtf|txt)\b/i)||[''])[0];
    const label=radio.id?document.querySelector('label[for="'+CSS.escape(radio.id)+'"]'):null;
    const container=card.closest('[data-file-id]')||card;
    cards.push({id:asset(card),name,when:text(card).replace(name,'').replace(/^\s*(PDF|DOCX?)\b/i,'').trim().slice(0,60),
      selected:radio.checked===true||radio.getAttribute('aria-checked')==='true',ref:ref(shown(radio)?radio:shown(label)&&ref(label)?label:radio),
      control:radio.tagName==='INPUT'&&radio.type==='radio'?{locator:dom.locator(radio),tag:'input',type:'radio'}:null,
      container:dom.locator(container)});
  }
  const button=dialog?[...dialog.querySelectorAll('button,[role="button"]')].find(b=>shown(b)&&(/^(show )?\+?\s*(\d+ )?more resumes?$/i.test(text(b))||/^show (\d+ )?more resumes?$/i.test(b.getAttribute('aria-label')||''))):null;
  const forms=dialog?[...new Set([...dialog.querySelectorAll('input[type="radio"]')].map(r=>r.form))]:[];
  const surface=dialog&&forms.length<=1?{kind:'dialog',locator:dom.locator(dialog),form:forms[0]?dom.locator(forms[0]):null}:null;
  return {scope,cards,surface,truncated:more(button),upload:null,url:location.href,...locationProof};
}'''


_RUNTIME = r'''
const fail=(code,message)=>{throw Object.assign(Error(message),{code:'STORED_FILE_'+code});};
const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b);

export async function observe(page,scope='dialog'){
  if(!['dialog','account'].includes(scope))fail('SCOPE','Use dialog or account');
  return page.evaluate('('+readCards.toString()+')('+JSON.stringify(scope)+','+JSON.stringify(CONFIG)+',('+DOM_ROOTS.toString()+')())');
}

export async function act(page,scope,action,card,path){
  if(!['select','upload'].includes(action))fail('ACTION','Only select or upload is supported');
  const before=await observe(page,scope);
  if(before.truncated)fail('LIST_TRUNCATED','Expand saved resumes explicitly through the engine before choosing or uploading');
  if(action==='select'){
    if(scope!=='dialog'||!card||typeof card.id!=='string'||!card.id)fail('REUPLOAD_REQUIRED','Selection needs an immutable uploaded asset id');
    const found=before.cards.filter(c=>c.id===card.id);
    if(found.length!==1||!same(found[0],card)||!card.ref?.selector)fail('CARD_CHANGED','Supply the exact freshly observed saved card');
    if(!card.selected){
      if(card.ref.tag==='label')await page.click(card.ref.selector);
      else await page.setChecked(card.ref.selector,true);
    }
    const after=await observe(page,scope),selected=after.cards.filter(c=>c.selected);
    if(selected.length!==1||selected[0].id!==card.id||selected[0].name!==card.name||selected[0].when!==card.when)fail('SELECTION_MISMATCH','The exact requested asset was not selected');
    return {card:selected[0]};
  }
  if(scope!=='account'||!before.upload||typeof path!=='string'||!path)fail('UPLOAD_UNSUPPORTED','Upload only through the observed account settings file input');
  if(new URL(before.url).pathname!==new URL(CONFIG.SETTINGS_URL).pathname)fail('UPLOAD_UNSUPPORTED','Open account application settings through the engine first');
  const result=await page.uploadFiles(before.upload.selector,[path]);
  if(result?.uploaded!==true||result.files!==1)fail('UPLOAD_UNVERIFIED','Native upload was not confirmed; never retry automatically');
  const native=await page.evaluate('(async()=>{const inputs=document.querySelectorAll('+JSON.stringify(before.upload.selector)+');if(inputs.length!==1)return null;const files=inputs[0].files;if(!files||files.length!==1)return null;const f=files[0];if(f.size<1||f.size>33554432)return null;return {name:f.name,size:f.size,sha256:Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",await f.arrayBuffer()))).map(b=>b.toString(16).padStart(2,"0")).join("")};})()');
  if(!native)fail('UPLOAD_UNVERIFIED','No retained native input byte readback; verify or reupload explicitly');
  // Poll observations only. The upload operation is never repeated.
  let after,newCards=[];
  for(let n=0;n<20;n++){
    after=await observe(page,scope);
    newCards=after.cards.filter(c=>c.id&&!before.cards.some(old=>old.id===c.id));
    if(newCards.length||after.cards.length>before.cards.length)break;
    await new Promise(resolve=>setTimeout(resolve,50));
  }
  if(after.truncated||newCards.length!==1||newCards[0].name!==native.name||after.cards.filter(c=>c.id===newCards[0].id).length!==1)fail('UPLOAD_UNVERIFIED','No uniquely new immutable asset; filename/date cannot verify bytes');
  return {native,card_id:newCards[0].id,card:newCards[0]};
}
'''
