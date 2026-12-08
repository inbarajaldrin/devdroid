"""Statically convert harness site knowledge into user OpenCLI adapters.

Source modules are parsed, never imported. Remaining Python definitions and
their local dependency closure are retained as inert migration evidence, with
explicit pending entries; they are never presented as runnable adapters.
"""
from __future__ import annotations

import ast
import hashlib
import json
import re
import subprocess
import os
import tempfile
from pathlib import Path

from runtime import Refused, assert_writable
from site_adapters import OPENCLI_VERSION, identifier, inside, pending_site
from site_helper_port import port_helpers
from site_helper_extensions import helper_tree
from site_core_replacements import replacement
from site_adapter_rewrites import protected_csrf_get
from site_port_protocol import prepare_port, prepare_browser_port, javascript_knowledge as _javascript_knowledge
from site_public_search import render_public_search
from site_schema_reads import render_site_reads
from site_answer_bindings import render_answer_bindings, _module_binding
from site_binding_proofs import binding_contract,apply_catalog,binding_operable
from site_material_bindings import render_material_bindings
from site_material_policy import render_material_policy
from site_entry_bindings import render_entry_bindings
from site_stored_files import render_stored_files
from site_dismiss_bindings import render_dismiss_controls
from site_bootstrap_bindings import render_bootstrap

ARROW = re.compile(r'^\s*(?:async\s*)?(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*=>')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def _unported_notes(rows):
    """Notes for helpers kept as knowledge instead of commands (Q13b); the worker reads them with the adapter."""
    text = ('\n## Not ported from the harness\n\n'
            'These harness helpers did not become commands. Their original code is kept in the import\'s private backup '
            '(and as inert JSON in a `migration/` file of the adapter that read it). When an application needs one of these '
            'steps, do it in the form yourself, then add what you learned to this file or as a command.\n\n')
    for row in rows:
        reason = row.get('reason') or row.get('code') or 'Not ported'
        text += '- ' + row['source'] + ': ' + ', '.join(row['definitions']) + '. ' + reason.rstrip('.') + '.\n'
    return text


def _command_metadata(text):
    return _javascript_knowledge(text,'commands')



def _sources(root):
    files = set(root.glob('apply_*.py')) | set(root.glob('*_page.py'))
    files = {p for p in files if not p.name.startswith('test_')}
    if (root / 'apply.py').is_file():
        files.add(root / 'apply.py')
    files |= set((root / 'opencli_adapters').rglob('*.js'))
    return sorted(files)


def plan_import(source_tools):
    root = Path(source_tools).resolve()
    if not root.is_dir():
        raise Refused('ADAPTER_SOURCE', 'Choose an existing source tools directory.')
    files = []
    for file in _sources(root):
        relative = str(file.relative_to(root))
        inside(root, relative)
        files.append(dict(path=relative, sha256=digest(file.read_bytes()), kind='opencli' if file.suffix == '.js' else 'python'))
    # Site guides written beside the helpers (apply.md, apply_<site>.md) become adapter notes (Q13b).
    for file in sorted(root.glob('apply*.md')):
        files.append(dict(path=file.name, sha256=digest(file.read_bytes()), kind='notes'))
    source=Source(root)
    dependencies=set()
    js_dependencies={}
    for row in files:
        if row['kind']=='python':
            dependencies.update(source.closure(Path(row['path']).stem))
        elif row['kind']=='opencli':
            relative=Path(row['path'])
            if len(relative.parts)<3:
                raise Refused('ADAPTER_SOURCE','OpenCLI site modules must live in a site directory.')
            base=root/'opencli_adapters'/relative.parts[1]
            js_dependencies.update(_js_closure(base,relative.relative_to(Path('opencli_adapters')/relative.parts[1])))
    if (root/'session.py').is_file():
        dependencies.update(source.closure('session'))
    entries={row['path'] for row in files}
    return dict(version=1, opencli=OPENCLI_VERSION, files=files,
        dependencies=sorted([dict(path=name,sha256=digest(inside(root,name).read_bytes()),kind='python-dependency') for name in sorted(dependencies-entries)]+
            [dict(path=str(path.relative_to(root)),sha256=digest(raw),kind='opencli-dependency') for path,raw in js_dependencies.items()
             if str(path.relative_to(root)) not in entries],key=lambda row:row['path']))


def snapshot_import_source(source_tools, destination):
    """Copy only the planned tool closure as bytes into an isolated directory.

    No source module is imported or executed. A second static plan detects
    changed code, newly discovered dependencies and new entry points before
    publication. The returned receipt is copy provenance, not port proof.
    """
    root, target = Path(source_tools).resolve(), Path(destination).resolve()
    if root == target or root.is_relative_to(target) or target.is_relative_to(root):
        raise Refused('ADAPTER_DESTINATION', 'Copy source tools outside the original tool tree.')
    assert_writable(target)
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise Refused('ADAPTER_EXISTS', 'Preserve the existing destination and choose an empty code snapshot directory.')
    plan = plan_import(root)
    rows = plan['files'] + plan['dependencies']
    contents = {}
    for row in rows:
        raw = inside(root, row['path']).read_bytes()
        if digest(raw) != row['sha256']:
            raise Refused('ADAPTER_SOURCE_CHANGED', 'Source changed while reading the tool snapshot; no copy was published.')
        contents[row['path']] = raw
    if plan_import(root) != plan:
        raise Refused('ADAPTER_SOURCE_CHANGED', 'The source tool closure changed during the snapshot; no copy was published.')
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.' + target.name + '-', dir=target.parent) as private:
        stage = Path(private)
        for relative, raw in contents.items():
            path = inside(stage, relative)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
            path.chmod(0o600)
        os.replace(stage, target)
    return dict(version=1, source=plan, files={name:digest(raw) for name,raw in sorted(contents.items())},
                total_bytes=sum(map(len,contents.values())))


class Source:
    def __init__(self, root, expected=None):
        self.root, self.modules, self.stack, self.expected = root, {}, set(), expected or {}

    def module(self, name):
        if not isinstance(name,str) or not re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*',name):
            raise Refused('ADAPTER_DEPENDENCY','Local Python dependencies must use module names.')
        if name not in self.modules:
            file = inside(self.root, name + '.py')
            raw = file.read_bytes()
            if name+'.py' in self.expected and digest(raw)!=self.expected[name+'.py']:
                raise Refused('ADAPTER_SOURCE_CHANGED','Source changed after the conversion plan was recorded.')
            text = raw.decode()
            try:
                tree = ast.parse(text)
            except SyntaxError as error:
                raise Refused('ADAPTER_SOURCE', 'A source module has invalid Python syntax.') from error
            values, imports = {}, {}
            for node in tree.body:
                if isinstance(node, (ast.Assign, ast.AnnAssign)):
                    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                    for target in targets:
                        if isinstance(target, ast.Name):
                            values[target.id] = node.value
                elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name) and isinstance(node.op, ast.Add):
                    if node.target.id in values:
                        values[node.target.id] = ast.BinOp(left=values[node.target.id], op=ast.Add(), right=node.value)
                elif isinstance(node, ast.Import):
                    imports.update((v.asname or v.name, v.name) for v in node.names)
            self.modules[name] = dict(text=text, tree=tree, values=values, imports=imports)
        return self.modules[name]

    def constant(self, module, name):
        key = (module, name)
        if key in self.stack:
            raise ValueError('Cyclic constant')
        self.stack.add(key)
        try:
            return self.value(module, self.module(module)['values'][name])
        finally:
            self.stack.remove(key)

    def value(self, module, node):
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            return self.constant(module, node.id)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            return self.value(module, node.left) + self.value(module, node.right)
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            return [self.value(module, item) for item in node.elts]
        if isinstance(node, ast.Dict):
            return {self.value(module,key):self.value(module,value) for key,value in zip(node.keys,node.values)}
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and node.func.value.id == 're' and node.func.attr == 'compile' and node.args:
            pattern = self.value(module, node.args[0])
            flags = ast.unparse(node.args[1]) if len(node.args)>1 else ''
            return dict(pattern=pattern, flags=''.join(flag for token,flag in (('I','i'),('M','m'),('S','s')) if re.search(r'\b'+token+r'\b',flags)))
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            imported = self.module(module)['imports'][node.value.id]
            return self.constant(imported, node.attr)
        raise ValueError('Constant needs runtime execution')

    def closure(self, name, seen=None):
        """All local Python imports, including imports inside helper functions."""
        seen = set() if seen is None else seen
        if name in seen:
            return {}
        seen.add(name)
        module = self.module(name)
        result = {name + '.py': module['text']}
        for node in ast.walk(module['tree']):
            names = [v.name for v in node.names] if isinstance(node, ast.Import) else [node.module] if isinstance(node, ast.ImportFrom) and node.module else []
            for imported in names:
                if re.fullmatch(r'[a-zA-Z_][a-zA-Z_0-9]*', imported) and (self.root / (imported + '.py')).is_file():
                    result.update(self.closure(imported, seen))
        return result


def _redact_paths(text, root):
    # Inert evidence remains useful after the old harness is gone.
    return text.replace(str(root.parent.parent), '${SOURCE_WORKSPACE}').replace(str(root), '${SOURCE_TOOLS}')


def _page_parts(source, module):
    values = source.module(module)['values']
    scripts = {}
    for name in values:
        try:
            value = source.constant(module, name)
        except (KeyError, ValueError, TypeError, FileNotFoundError):
            continue
        if isinstance(value, str):
            scripts[name] = value
    if 'STATE' in scripts:
        site_js = ''.join(v for k, v in scripts.items() if k.endswith('_JS'))
        if 'PRELUDE' in scripts:
            prelude = scripts['PRELUDE']
        else:
            try:
                prelude = source.constant('form_page', 'BASE')
            except (KeyError, ValueError, FileNotFoundError):
                prelude = ''
        # Preserve lexical closure exactly: BASE/PRELUDE + site helpers + STATE.
        return prelude + site_js, scripts['STATE'], scripts
    if 'FIELDS' in scripts:
        return '', '() => {' + scripts['FIELDS'] + '\n}', scripts
    return '', None, scripts


def _menu_observation(source, module):
    """Compose one reviewed source read closure; this emits observations only."""
    if module != 'bamboohr_page':
        return None
    # Admit the complete reviewed source or inert fixture environment before
    # inspecting one symbol. Later definitions, imports, defaults and captures
    # can change its live binding without changing that symbol's first AST.
    admitted={
        'apply_bamboohr':{'76914eea924fde4a3569ba03d2ef2a53fbc5e147c169fccfac3908657b58ee02',
                          '17b6f98dd14dc69fcf7aa8cdb86780958f2e456a931d9f8a713809b560334f2e'},
        'form_page':{'e8578bfe1a2ab6df379f88a855fe7127fc8075a1734353787ea2bd129ab4be1a',
                     'c5317a1b6204c5e0c17108ea6249a83e2434f1ed4ab62e2943996d048cd1b8fa'},
        'bamboohr_page':{'3c81fd4c2bd44aecf844959eedd8731ce32108efbd7b940920fb4632975637d0',
                         'bb49efea7930ca50b228ede814c62f8f24414aecf9140bfb5256e72afb2d1c14'}}
    if not _module_binding(source,admitted):
        return None
    pins = {
        'BAMBOO_JS':'522bfc74324a89bd4c26b8839cd55c1eee29d9f0e0db8a2d3f47f4e1dc076e20',
        'STATE':'ce3dcbdc88b2d7299eb0e615a42cbcdcde2ddc116e871381a5590ff8daee741c',
        'MENU':'9e2cd6bea4b4edb58142a00dc0d81b21150eeac6c41257d91bb6c58866c47cf5',
        'MENU_VALUE':'bfd2c984eaf5a72da6b65d2d0e9d4d3675541b928aa75733b3ce383baac06955'}
    try:
        scripts={name:source.constant(module,name) for name in pins}
        base=source.constant('form_page','BASE')
        fields=source.constant('form_page','FIELDS')
        prelude,_,local_scripts=_page_parts(source,module)
        rows=source.module('apply_bamboohr')['tree']
        menu=next(node for node in rows.body if isinstance(node,ast.FunctionDef) and node.name=='menu_rows')
        if (any(not isinstance(scripts[name],str) or digest(scripts[name].encode())!=sha for name,sha in pins.items()) or
                not isinstance(base,str) or digest(base.encode())!='b5bad2efc15e37ef75c4bf7c76fafa76806c7de4ede284f50523c4e6295e6285' or
                not isinstance(fields,str) or digest(fields.encode())!='44f200c8673c408593b1e01e18b23de38a8ee985bc39e0a7d0a9b1b57270445c' or
                prelude!=base+scripts['BAMBOO_JS'] or local_scripts.get('FIELDS',fields)!=fields or
                digest(ast.unparse(menu).encode())!='4e65a2d92b7721b053b23a09a5264973773b25247a6ce2b36385ab0beb2a2731'):
            return None
    except (KeyError,ValueError,TypeError,FileNotFoundError,StopIteration):
        return None
    return '''((observation, catalog) => {
      const readMenu=(__MENU__), readValue=(__MENU_VALUE__);
      const fields=[...observation.fields], bindings=[];
      for(const m of observation.state.menus || []) {
        const matches=m.button && m.button.nth==null ? document.querySelectorAll(m.button.sel) : [];
        const button=matches.length===1?matches[0]:null;
        const roots=ROOT()?[...ROOT().querySelectorAll('[data-fabric-component~="SelectField"]')].filter(w=>w.querySelector('button[data-menu-id]')===button):[];
        const root=roots.length===1?roots[0]:null, label=root?.querySelector('label'), popup=document.getElementById(m.menu);
        const got=readMenu(m.menu), display=readValue(m.menu);
        fields.push({label:m.label,widget:'select',required:m.required,fid:'menu:'+m.menu,aid:m.menu,
          options:got.items.map(item=>({text:item.text})),value:m.value || '',refs:{button:m.button}});
        bindings.push({button:m.button,root:REF(root),label:REF(label),popup:REF(popup),
          owner:{attribute:'data-menu-id',value:m.menu},items:got.items,
          display:{raw_text:T(button),value:display.v,empty_text:'–Select–'}});
      }
      return {...observation,fields,menu_bindings:bindings,choice_catalog:catalog};
    })'''.replace('__MENU__',scripts['MENU']).replace('__MENU_VALUE__',scripts['MENU_VALUE'])


def _workday_observation(source, module):
    """Workday knowledge from the harness's own reader, as observations only.

    The harness's workday_page.py (FIELD, OPTIONS, apply_workday.md) fills multiselect prompts by typing in the
    searchBox and pressing Enter, which shows a result list ("No Items." when empty, or a chip Workday picks itself for
    a single hit), then clicking the promptLeafNode of a result. Each result renders as menuItem, promptOption and
    promptLeafNode; the leaf is the click target. Only one list is open at a time, for the focused searchBox, and it
    renders outside the field. Its only file field on My Experience is the resume, under a "Resume/CV" heading.
    These become prompt bindings and labels for the shared core; the core still owns every action and readback."""
    if module != 'workday_page':
        return None
    pins = {'PRELUDE': 'e55e5bddc452a8016e991155a3a1b24520de9adf260a33e00afd4f53102e506e',
            'FIELDS': '8d8f9f783c37fb155f67a7ebd8e6a0e255a5c587d742d364a1dbabc1d1f3d226'}
    try:
        if any(digest(source.constant(module, name).encode()) != sha for name, sha in pins.items()):
            return None
    except (KeyError, ValueError, TypeError, AttributeError, FileNotFoundError):
        return None
    return r'''((observation, catalog) => {
      const one = ref => { if (!ref || typeof ref.sel !== 'string') return null; let all; try { all = document.querySelectorAll(ref.sel); } catch (e) { return null; }
        return ref.nth == null ? (all.length === 1 ? all[0] : null) : all[ref.nth] || null; };
      const own = el => { if (!el || !el.id) return null; const s = '#' + CSS.escape(el.id); return document.querySelectorAll(s).length === 1 ? s : null; };
      const containers = CONTAINERS(), fields = observation.fields.map(f => ({...f})), bindings = [];
      const RANK = ['promptLeafNode', 'promptOption', 'menuItem'];
      const lists = () => [...document.querySelectorAll('[role="listbox"]')].filter(l => VIS(l) && !l.closest('[data-automation-id^="formField-"]') &&
        l.querySelector('[data-automation-id="promptLeafNode"], [data-automation-id="promptOption"], [data-automation-id="menuItem"], [role="option"]'));
      const files = fields.filter(f => f.widget === 'file');
      for (const f of fields) {
        const root = containers[f.key];
        if (f.widget === 'file' && !f.label && root) {
          let heading = '';
          for (let n = root, d = 0; n && d < 4 && !heading; n = n.parentElement, d++)
            for (let s = n.previousElementSibling; s && !heading; s = s.previousElementSibling) {
              if (s.matches('h2, h3, h4, [data-automation-id="sectionLabel"]')) heading = T(s);
              else if (s.querySelector('input, select, textarea, button')) break;
            }
          f.label = heading || (files.length === 1 ? 'Resume/CV' : '');
        }
        if (f.widget !== 'multiselect' || !f.refs || !f.refs.search || !root) continue;
        const search = one(f.refs.search);
        if (!search || !root.contains(search)) continue;
        const open = lists(), popup = document.activeElement === search && open.length === 1 ? open[0] : null;
        const best = new Map();
        if (popup) for (const el of popup.querySelectorAll('[data-automation-id], [role="option"]')) {
          const aid = el.getAttribute('data-automation-id'), rank = RANK.includes(aid) ? RANK.indexOf(aid) : el.getAttribute('role') === 'option' ? 3 : -1;
          const text = T(el);
          if (rank < 0 || !VIS(el) || !text || text === 'No Items.') continue;
          const prev = best.get(text);
          if (!prev || rank < prev.rank) best.set(text, {el, rank});
        }
        const noItems = popup && [...popup.querySelectorAll('*')].find(e => VIS(e) && !e.children.length && T(e) === 'No Items.');
        const selector = own(search);
        const evidence = 'Workday prompt (harness workday_page.py and apply_workday.md, live NVIDIA 2026-10-20): Enter in the searchBox runs the search or adds the typed or single matching chip; a result click adds one chip. Neither submits the application.';
        bindings.push({root: REF(root), search: f.refs.search, popup: popup ? REF(popup) : null, path: [],
          chips: [...root.querySelectorAll('[data-automation-id="selectedItem"]')].map(c => ({ref: REF(c), key: null})),
          options: [...best.values()].map(({el}) => ({ref: REF(el), key: null, kind: 'leaf', non_submitting: true, evidence})),
          no_results: noItems ? REF(noItems) : null,
          ownership_evidence: popup ? 'The one open Workday prompt list belongs to the focused searchBox (harness workday_page.py OPTIONS).' : '',
          commit: selector ? {command: 'keys', key: 'Enter', search_selector: selector, non_submitting: true, evidence} : null,
          search_trigger: selector ? {command: 'keys', key: 'Enter', search_selector: selector, non_submitting: true, evidence} : null});
      }
      // Repeated blocks (Work Experience, Education) reuse labels such as "From". Such a field takes its section
      // heading and block number, as the harness named its rows ("Education 1 ...").
      const heading = el => { for (let n = el, d = 0; n && d < 8; n = n.parentElement, d++)
        for (let s = n.previousElementSibling; s; s = s.previousElementSibling) if (s.matches('h2, h3, h4')) return T(s);
        return ''; };
      const seen = {};
      for (const f of fields) {
        if (!f.label || fields.filter(o => o.label === f.label).length < 2 || !containers[f.key]) continue;
        const h = heading(containers[f.key]); if (!h) continue;
        const key = h + '\u0000' + f.label; seen[key] = (seen[key] || 0) + 1;
        f.section = h + ' ' + seen[key];
      }
      return {...observation, fields, prompt_bindings: bindings};
    })'''


INDEED_APPLY_SITE = 'indeed-apply'
_INDEED_APPLY_EVIDENCE = {
    'indeed_page': ("const ON_APPLY = () => /(^|\\.)smartapply\\.indeed\\.com$/.test(location.hostname) || /\\/indeedapply\\//.test(location.pathname);",
                    "easy_apply_href: ia ? (ia.getAttribute('href') || '') : ''"),
    'apply_indeed': ('if not re.match(r"https://(smartapply\\.indeed\\.com|www\\.indeed\\.com)/", href):',),
}


def _indeed_apply(source, site):
    """Indeed's own apply form, from the harness's indeed_page.py and apply_indeed.py.

    "Apply with Indeed" on the posting (www.indeed.com/viewjob) is a same-tab link to smartapply.indeed.com, and every
    page of that wizard sits under /beta/indeedapply/ (harness ON_APPLY, IndeedFlow.open_flow and its tests). The form
    is therefore on another origin than the posting: the adapter names the jobs-login site registered for it
    (`indeed-apply`, the switch-over kit's shared site) and the reader offers the observed link as the application
    opener. The engine still proves that site's origin and grant through sign-in before every write."""
    if site != 'indeed':
        return None
    try:
        if any(any(line not in source.module(module)['text'] for line in lines) for module, lines in _INDEED_APPLY_EVIDENCE.items()):
            return None
    except (KeyError, FileNotFoundError, AttributeError):
        return None
    return dict(apply_origins={'https://smartapply.indeed.com': dict(site=INDEED_APPLY_SITE, path='/beta/indeedapply/')},
                reader_extension=r'''((page, observation) => {
      // The posting page's "Apply with Indeed" link (harness indeed_page.py easy_apply_href) opens Indeed's form.
      // Only the one native link whose address is exactly that href becomes the opener; the engine checks where it
      // points (the adapter's apply origins) before it follows it.
      const state = observation && observation.state;
      if (!state || state.dialog || (page.fields || []).length || page.apply_control) return page;
      let target = null;
      try { target = state.easy_apply_href ? new URL(state.easy_apply_href, location.href).href : null; } catch (e) { return page; }
      const links = target ? (page.controls || []).filter(control => control.tag === 'a' && control.href === target && !control.in_form && control.enabled === true) : [];
      const evidence = 'Indeed (harness indeed_page.py STATE easy_apply_href and apply_indeed.py IndeedFlow.open_flow, live 2026-11-17): ' +
        '"Apply with Indeed" is a same-tab link to Indeed\'s own form on smartapply.indeed.com; following it opens the form and sends nothing.';
      return links.length === 1 ? {...page, apply_control: {...links[0], non_submitting: true, evidence}} : page;
    })''')


def _page_program(source, module, rules=None, *, _observation_transform=None):
    prelude, state, scripts = _page_parts(source, module)
    if not state:
        return None
    fields = scripts.get('FIELDS')
    if not fields and prelude:
        try:
            fields = source.constant('form_page', 'FIELDS')
        except (KeyError, ValueError, FileNotFoundError):
            pass
    field_call = '('+fields+')()' if fields and ARROW.match(fields) else 'Array.isArray(state) ? state : []'
    site = module.removesuffix('_page').replace('_','-')
    observation='{platform:'+json.dumps(site)+',state,fields:'+field_call+',rules:'+json.dumps(rules or [])+'}'
    if _observation_transform is not None:
        observation='('+_observation_transform+')('+observation+',typeof catalog === "object" ? catalog : {})'
    return ('(() => {' + prelude + '\nconst state = (' + state + ')();\n'
            'return '+observation+';})')


def reader_extensions(*extensions):
    readers=[source for source in extensions if source]
    if not readers:return None
    return '((page,observation,helpers)=>{'+''.join('page=('+source+')(page,observation,helpers);' for source in readers)+'return page;})'


def _extension(observation, reader_extension=None):
    return '''(async (hashFiles=true, catalog={}, core={}, helpers={}) => {
      const observation = await (__SITE_OBSERVATION__)();
      const page = await __CAREER_NORMALIZE_SITE_STATE__(core, observation);
      return (__SITE_READER_EXTENSION__)(page, observation, helpers);
    })'''.replace('__SITE_OBSERVATION__', observation).replace('__SITE_READER_EXTENSION__',reader_extension or '((page)=>page)')


def _domain(source, module):
    # Domain is supplied by migration from the user's company/site configuration.
    # Literal HTTPS URLs provide a suggestion only, never a guessed routing origin.
    urls = re.findall(r'https://([a-z0-9.-]+)', source.module(module)['text'])
    return list(dict.fromkeys(urls))


def _javascript(site, domain, program, helpers=None):
    return """import {cli} from '@jackwener/opencli/registry';
const site = SITE, domain = DOMAIN, observation = OBSERVATION, helpers = HELPERS;
cli({site, name:'form', domain, browser:true, access:'read', navigateBefore:false,
  description:'Read application state; career supplies the shared core form reader.',
  args:[{name:'core-reader',type:'string',help:'Shared career native_reader_source expression'},
    {name:'normalizer',type:'string',help:'Shared career site-state normalizer expression'},
    {name:'helper',type:'string',help:'Read a named site helper'},
    {name:'input',type:'string',default:'null',help:'JSON argument for the read helper'}],
  func:async(page,args)=>{
    if(args.helper){
      if(!Object.hasOwn(helpers,args.helper))throw Error('ADAPTER_HELPER_MISSING');
      return page.evaluate('('+helpers[args.helper]+')('+JSON.stringify(JSON.parse(args.input))+')');
    }
    const core=args['core-reader'] ? await page.evaluate('('+args['core-reader']+')()') : {};
    const site=await page.evaluate('('+observation+')()');
    if(args.normalizer)return page.evaluate('('+args.normalizer+')('+JSON.stringify(core)+','+JSON.stringify(site)+')');
    return {...core,site_state:site.state,site_fields:site.fields};
  }});
cli({site,name:'formfill',domain,browser:true,access:'write',navigateBefore:false,
  description:'Fill one observed text field through OpenCLI; sign-in checks site grants.',
  args:[{name:'selector',type:'string',required:true,help:'Observed field selector'},
    {name:'value',type:'string',required:true,help:'Value supplied by the career engine'}],
  func:async(page,args)=>page.fillText(args.selector,args.value)});
cli({site,name:'submit',domain,browser:true,access:'write',navigateBefore:false,
  description:'Final action requires the career engine current-request ledger and guarded browser hook.',
  args:[],func:async()=>{throw Object.assign(Error('Use the career engine current-request submit hook'),{code:'CURRENT_REQUEST_REQUIRED'});}});
""".replace('SITE', json.dumps(site)).replace('DOMAIN', json.dumps(domain)).replace('OBSERVATION', json.dumps(program)).replace('HELPERS', json.dumps(helpers or {}))


def assert_complete(receipt):
    if receipt.get('pending'):
        raise Refused('ADAPTER_PORT_REQUIRED', 'Site helpers still require executable replacements; migration must not switch over.')
    if any(not binding_operable(check) for check in receipt.get('binding_checks',[])):
        raise Refused('ADAPTER_BINDING_UNPROVEN', 'A replaced browser facility still needs visible read, fill and guard proof for its site binding.')
    return dict(receipt, complete=True)


def _data_command(site, command, module, helpers):
    config = dict(site=site, name=command, browser=False, access='read', navigateBefore=False,
                  description='Pure site data helpers: ' + ', '.join(helpers),
                  args=[dict(name='helper', type='string', required=True, choices=helpers, help='Site helper name'),
                        dict(name='input', type='string', default='{}', help='JSON keyword arguments')])
    return ("import {cli} from '@jackwener/opencli/registry';\n"
            "import {spawnSync} from 'node:child_process';\nimport {fileURLToPath} from 'node:url';\n"
            'cli({...'+json.dumps(config)+',func:async(args)=>{\n'
            'const result=spawnSync("python3",["-I",fileURLToPath(new URL('+json.dumps('./'+module)+',import.meta.url))],'
            '{input:JSON.stringify({helper:args.helper,arguments:JSON.parse(args.input)}),encoding:"utf8",timeout:10000,maxBuffer:1048576});\n'
            'if(result.error || result.status!==0)throw Object.assign(Error("Site data helper failed"),{code:"ADAPTER_HELPER_FAILED"});\n'
            'return JSON.parse(result.stdout);}});\n')


def convert(source_tools, destination_clis, *, domains=None, binding_catalog=None):
    """Create adapters in an empty staging root; never overwrite user code.

    ``domains`` maps site names to verified sign-in hostnames. Browser helpers
    without a domain remain pending; pure data helpers require no login.
    Receipt ``complete`` is false whenever Python behaviour needs a manual port.
    Every source file and its dependency closure is preserved as inert JSON.
    """
    root, destination = Path(source_tools).resolve(), Path(destination_clis).resolve()
    if destination == root or destination.is_relative_to(root) or root.is_relative_to(destination):
        raise Refused('ADAPTER_DESTINATION', 'Stage adapters outside the source tools tree.')
    domains = {} if domains is None else domains
    if not isinstance(domains, dict) or any(not isinstance(value, str) or not re.fullmatch(r'[a-z0-9]+(?:[.-][a-z0-9]+)*\.[a-z0-9]+', value) for value in domains.values()):
        raise Refused('ADAPTER_DOMAIN', 'Supply verified site hostnames without schemes, ports or paths.')
    plan = plan_import(root)
    source = Source(root,{row['path']:row['sha256'] for row in plan['files']+plan['dependencies']})
    output, sites, pending, replacements, bindings, rewrites, ports, reader_ports = {}, {}, [], {}, [], {}, [], []
    proposed_source_policy = None
    helper_trees={}

    def put(site, relative, text):
        identifier(site)
        path = site + '/' + relative
        inside(destination, path)
        if path in output and output[path] != text:
            raise Refused('ADAPTER_CONFLICT', 'Two sources produce different adapter files.')
        output[path] = text

    def port_data(site, module, selected=None):
        state = sites.setdefault(site, dict(commands={}, sources=[]))
        originals=[node.name for node in source.module(module)['tree'].body if isinstance(node,ast.FunctionDef)]
        if module not in helper_trees:helper_trees[module]=helper_tree(source,module)
        ported = port_helpers(helper_trees[module], selected=originals if selected is None else selected)
        if ported['helpers']:
            stem = module.replace('_', '-')
            put(site, stem+'-helpers.py', ported['source'])
            put(site, stem+'-data.js', _data_command(site, 'data-'+stem, stem+'-helpers.py', ported['helpers']))
            state.setdefault('data_helpers', {})[stem] = ported['helpers']
            state['commands'].setdefault('detail', dict(name='data-'+stem,browser=False,transport='public',help='Site data helpers: '+', '.join(ported['helpers'])))
        return ported

    def core_symbols(module, nodes, ported=()):
        mapped = {}
        for node in nodes:
            if getattr(node,'name',None) in ported:continue
            spec = replacement(module, node,tree=source.module(module)['tree'])
            if spec:
                mapped[node.name] = spec
                if spec['binding'] in ('requires-visible-proof','requires-automation-proof'):
                    bindings.append(dict(source=module+'.py', symbol=node.name, source_sha256=spec['source_sha256'],
                        site=module.removeprefix('apply_').removesuffix('_page').replace('_','-'), facility=spec['target'],
                        status=spec['binding'],proof=spec['proof'],expected_effects=spec.get('expected_effects',[])))
        if mapped:
            replacements.setdefault(module+'.py',{}).update(mapped)
        return set(mapped)

    def field_rules(module, site):
        values=source.module(module)['values']
        node=values.get('SPECS')
        if not isinstance(node,(ast.List,ast.Tuple)):
            return
        rules=[]
        for index,item in enumerate(node.elts):
            try:
                row=source.value(module,item)
                pattern=row.get('label') if isinstance(row,dict) else row[0]
                key=row.get('key') if isinstance(row,dict) else row[1]
                note=row.get('note') if isinstance(row,dict) else row[2] if len(row)>2 else None
                flags='i'
                if isinstance(pattern,dict):
                    pattern,flags=pattern['pattern'],pattern['flags']
                if not isinstance(pattern,str) or key is not None and not isinstance(key,str):
                    raise ValueError('Unresolved rule')
                rules.append(dict(pattern=pattern,flags=flags,profile_key=key,note=note))
            except (ValueError,KeyError,TypeError,IndexError,FileNotFoundError):
                pending.append(dict(site=site,source=module+'.py',reason='Field binding needs an executable port',definitions=['SPECS['+str(index)+']']))
        sites[site].setdefault('field_rules',[]).extend(rules)

    for row in plan['files']:
        relative = Path(row['path'])
        if row['kind'] == 'notes':
            continue
        if row['kind'] == 'opencli':
            if len(relative.parts) < 3:
                raise Refused('ADAPTER_SOURCE', 'OpenCLI site modules must live in a site directory.')
            site = identifier(relative.parts[1])
            text = inside(root, str(relative)).read_text()
            # Preserve local module layout and its complete static JS import closure.
            state=sites.setdefault(site, dict(commands={}, sources=[]))
            _copy_js(root / 'opencli_adapters' / site, relative.relative_to(Path('opencli_adapters') / site), site, put, rewrites=rewrites,
                expected=source.expected,source_root=root,dependencies=state.setdefault('dependencies',[]))
            state['sources'].append(row['path'])
            for metadata in _command_metadata(text):
                command=metadata.get('name')
                canonical = 'detail' if command == 'job' else command
                if canonical in ('search', 'detail'):
                    if metadata.get('site')!=site:
                        raise Refused('ADAPTER_NAMESPACE','The source command namespace must match its site directory.')
                    declared=metadata.get('domain') or domains.get(site)
                    spec=dict(name=command,help=metadata.get('description') or 'Read site data through its preserved OpenCLI command.',
                        browser=metadata.get('browser',True),transport='sign-in')
                    if declared:spec['domain']=declared
                    if spec['browser'] is False and metadata.get('access')=='read':spec['transport']='public'
                    if spec['browser'] is not False and not declared:
                        pending.append(dict(site=site,source=row['path'],reason='Missing verified domain',command=command))
                    sites[site]['commands'][canonical] = spec
            continue
        module = relative.stem
        if module in ('form_page', 'render_page'):
            replacements[row['path']] = dict(form='reader_source.native_reader_source', browser='integrations.OpenCLIBrowser')
            continue
        if module == 'apply':
            for site, function in (('ashby', 'ashby_fields'), ('greenhouse', 'parse_greenhouse')):
                if function not in {n.name for n in source.module(module)['tree'].body if isinstance(n, ast.FunctionDef)}:
                    continue
                ported = port_data(site, module, [function])
                state = sites[site]
                state['sources'].append(row['path'])
                put(site, 'migration/apply.json', json.dumps(dict(version=1, entry='apply.py',
                    modules={name:_redact_paths(text, root) for name,text in source.closure(module).items()}), ensure_ascii=False, indent=2)+'\n')
                if function not in ported['helpers']:
                    pending.append(dict(site=site, source=row['path'], reason='Site data parser needs a port', definitions=[function]))
                if domains.get(site):
                    program = '(() => ({platform:'+json.dumps(site)+',state:{},fields:[]}))'
                    extension = _extension(program)+'\n'
                    put(site, 'page-reader.js', extension)
                    state['reader'] = dict(path='page-reader.js', sha256=digest(extension.encode()), normalizer='site-state-v1')
                    put(site, 'career-form.js', _javascript(site, domains[site], program))
                    state['commands'].update(form=dict(name='form', help='Read through the shared career native form reader.', core_reader=True, normalizer=True),
                        formfill=dict(name='formfill', help='Fill an observed field through OpenCLI under the site fill grant.'),
                        submit=dict(name='submit', help='Final action through the engine current-request guard.'))
                    for operation in ('form','formfill','submit'):state['commands'][operation]['domain']=domains[site]
                else:
                    state.setdefault('capabilities',{})['form']=dict(status='core-at-observed-application-origin',registration='on-first-application')
            replacements[row['path']] = dict(READ_JS='reader_source.native_reader_source',
                browser='integrations.OpenCLIBrowser', application_state='workflow.Workflow')
            nodes = [n for n in source.module(module)['tree'].body if isinstance(n, (ast.FunctionDef, ast.ClassDef))]
            # Preserve executable user policy before considering a common facility.
            # A matching helper name does not establish equivalent answer semantics.
            ported = port_data('application-routing', module)
            if ported['helpers']:
                sites['application-routing']['sources'].append(row['path'])
            elif not sites['application-routing']['commands'] and not sites['application-routing']['sources']:
                sites.pop('application-routing')
            mapped = core_symbols(module,nodes,ported['helpers'])
            other = [n.name for n in nodes if n.name not in ported['helpers'] and n.name not in mapped]
            if other:
                pending.append(dict(site='shared', source=row['path'], reason='Verify remaining helpers against shared core replacements', definitions=other))
            continue
        site = identifier(module.removeprefix('apply_').removesuffix('_page').replace('_', '-'))
        state = sites.setdefault(site, dict(commands={}, sources=[]))
        state['sources'].append(row['path'])
        field_rules(module,site)
        doc = ast.get_docstring(source.module(module)['tree']) or ''
        if doc:
            state.setdefault('cautions', []).append(_redact_paths(doc, root)[:1500])
        closure = source.closure(module)
        state.setdefault('dependencies',[]).extend(name for name in closure if name not in state.get('dependencies',[]))
        evidence = {name: _redact_paths(text, root) for name, text in closure.items()}
        put(site, 'migration/' + module + '.json', json.dumps(dict(version=1, entry=relative.name, modules=evidence), ensure_ascii=False, indent=2) + '\n')
        definitions = [n.name for n in source.module(module)['tree'].body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
        ported = port_data(site, module)
        mapped = core_symbols(module,source.module(module)['tree'].body,ported['helpers'])
        unresolved = [name for name in definitions if name not in ported['helpers'] and name not in mapped]
        if unresolved:
            pending.append(dict(site=site, source=row['path'], reason='Python helpers require a port onto the shared career engine', definitions=unresolved))
        if module.endswith('_page'):
            program = _page_program(source, module, state.get('field_rules'),
                _observation_transform=_menu_observation(source,module) or _workday_observation(source,module))
            dismiss=render_dismiss_controls(source,site)
            bootstrap=render_bootstrap(source,site)
            apply_handoff=_indeed_apply(source,site)
            if apply_handoff:state['apply_origins']=apply_handoff['apply_origins']
            reader_pending=dismiss['pending']+bootstrap['pending']
            if reader_pending:
                symbols={name for item in reader_pending for name in item.get('definitions',[])}
                pending=[dict(item,definitions=[name for name in item['definitions'] if name not in symbols])
                    if item.get('source')==row['path'] and 'definitions' in item else item for item in pending]
                pending=[item for item in pending if item.get('definitions')!=[]]
                pending.extend(reader_pending)
            domain = domains.get(site)
            if program:
                extension=_extension(program,reader_extensions(dismiss['reader_extension'],bootstrap['reader_extension'],
                                                               (apply_handoff or {}).get('reader_extension')))+'\n'
                put(site,'page-reader.js',extension)
                state['reader']=dict(path='page-reader.js',sha256=digest(extension.encode()),normalizer='site-state-v1')
                if bootstrap['reader_extension']:
                    for name,text in bootstrap['files'].items():put(site,name,text)
                    state.setdefault('extra_notes',[]).extend(bootstrap['files'])
                    state.setdefault('capabilities',{})['application_bootstrap']=dict(status='partial',entrance='explicit-fill',read_only=True)
                    reader_ports.append(dict(site=site,variant='application-bootstrap-data',source_modules=bootstrap['source_modules'],
                        reader=state['reader'],proof=bootstrap['proof'],replacements={},pending=bootstrap['pending']))
                if dismiss['reader_extension']:
                    for name,text in dismiss['files'].items():put(site,name,text)
                    state.setdefault('extra_notes',[]).extend(dismiss['files'])
                    state.setdefault('capabilities',{})['cookie_dismiss']=dict(status='partial',policy=dismiss['policy'],native='button-type-button-only')
                    reader_ports.append(dict(site=site,variant='cookie-action-data',source_modules=dismiss['source_modules'],
                        reader=state['reader'],proof=dismiss['proof'],replacements={},pending=dismiss['pending'],policy=dismiss['policy']))
            if program and domain:
                if not isinstance(domain, str) or not re.fullmatch(r'[a-z0-9]+(?:[.-][a-z0-9]+)*\.[a-z0-9]+', domain):
                    raise Refused('ADAPTER_DOMAIN', 'Supply a verified site hostname without a scheme, port or path.')
                prelude, _, scripts = _page_parts(source, module)
                read_names = ('STATE', 'FIELDS', 'READ', 'CHIP_DELETES', 'OPTIONS', 'FILES', 'MENU', 'MENU_VALUE', 'DIALOG_TEXT')
                helpers = {name.lower().replace('_', '-'): '((arg) => {' + prelude + '\nreturn (' + scripts[name] + ')(arg);})'
                           for name in read_names if name in scripts and ARROW.match(scripts[name])}
                put(site, 'career-form.js', _javascript(site, domain, program, helpers))
                state['commands']['form'] = dict(name='form', help='Shared core fields plus the site-specific observed state.', core_reader=True, normalizer=True)
                state['commands']['formfill'] = dict(name='formfill', help='Fill an observed field using OpenCLI under the site fill grant.')
                state['commands']['submit'] = dict(name='submit', help='Submit only through the engine current-request ledger and guarded browser hook.')
                for operation in ('form','formfill','submit'):state['commands'][operation]['domain']=domain
            elif program:
                state.setdefault('capabilities',{})['form']=dict(status='core-at-observed-application-origin',registration='on-first-application')
                state['binding_template']=dict(source=row['path'],source_sha256=row['sha256'],reader_sha256=state['reader']['sha256'],
                    engine_only=True,domain_binding='observed-owned-context-at-use')
            elif unresolved or mapped:
                pending.append(dict(site=site,source=row['path'],reason='No supported static state reader',
                    definitions=list(dict.fromkeys(unresolved+list(mapped))),domain_suggestions=_domain(source,module)))

    # Port recognized source behavior before deciding which definitions remain.
    retired=set()
    candidates=[]
    if (root/'session.py').is_file() and 'JOBSPY_CODE' in source.module('session')['values']:
        candidates.extend((site,'anonymous','search',render_public_search) for site in ('linkedin','indeed'))
    for site,module,symbol in [('lever','apply_lever','fetch_form'),('workable','workable_page','api_fields'),
            ('smartrecruiters','apply_smartrecruiters','oneclick_url'),('greenhouse','apply','fetch_greenhouse_schema'),
            ('ashby','apply','fetch_ashby_form')]:
        if (root/(module+'.py')).is_file() and any(isinstance(node,ast.FunctionDef) and node.name==symbol
                for node in source.module(module)['tree'].body):
            candidates.append((site,'source-read','detail',render_site_reads))
    for site,module,symbol in [('bamboohr','apply_bamboohr','date_available'),
            ('smartrecruiters','apply_smartrecruiters','answer'),('workday','apply_workday','prefill_source'),
            ('linkedin','apply_linkedin','decide')]:
        if (root/(module+'.py')).is_file() and any(isinstance(node,ast.FunctionDef) and node.name==symbol
                for node in source.module(module)['tree'].body):
            candidates.append((site,'answer-bindings','detail',render_answer_bindings))
    for symbol,variant,renderer in [('parse_exp_tex','material-bindings',render_material_bindings),
                                  ('fill_my_experience','entry-bindings',render_entry_bindings)]:
        if (root/'apply_workday.py').is_file() and any(isinstance(node,ast.FunctionDef) and node.name==symbol
                for node in source.module('apply_workday')['tree'].body):
            candidates.append(('workday',variant,'detail',renderer))
    if (root/'linkedin_page.py').is_file() and any(isinstance(node,ast.FunctionDef) and node.name=='select_card'
            for node in source.module('linkedin_page')['tree'].body):
        candidates.append(('linkedin','stored-files',None,render_stored_files))
    if (root/'apply.py').is_file() and any(isinstance(node,ast.FunctionDef) and node.name in ('pick_resume','portfolio_pdf')
            for node in source.module('apply')['tree'].body):
        candidates.append(('application-routing','material-policy','detail',render_material_policy))
    for site,variant,operation,renderer in candidates:
        validator=prepare_browser_port if variant=='stored-files' else prepare_port
        try:port=validator(source,site,variant,renderer(source,site))
        except Refused as error:
            if error.code not in ('ADAPTER_PLATFORM_PORT_REQUIRED','ADAPTER_ANSWER_DEPENDENCY','ADAPTER_ANSWER_UNSAFE','ADAPTER_ANSWER_BINDING'):raise
            pending.append(dict(site=site,source='session.py' if variant=='anonymous' else 'apply_'+site+'.py',reason=str(error),code=error.code));continue
        pending.extend(port['pending'])
        if not port['command'] and not port['commands']:continue
        for name,text in port['files'].items():put(site,name,text)
        state=sites.setdefault(site,dict(commands={},sources=[]))
        state.setdefault('dependencies',[]).extend(name for name in port['source_files'] if name not in state.get('dependencies',[]))
        commands=port['commands'] or {operation:port['command']}
        state.setdefault('companies',{})[variant]=dict(version=1,commands=commands,notes=port['notes'],
            capabilities={name:dict(status='implemented') for name in commands})
        if port['observer_spec']:
            state['observer_descriptor']=port['observer_spec']
            state['companies'][variant]['observer_descriptor']=port['observer_spec']
        if port['stored_file_binding']:
            state['stored_file_binding']=port['stored_file_binding']
            state['companies'][variant]['stored_file_binding']=port['stored_file_binding']
        capability=dict(status='partial' if port['commands'] else 'implemented',company=variant,
            dependencies=port['dependencies'])
        if port['commands']:capability['operations']=list(commands)
        else:capability.update(operation=operation,command=port['command']['name'])
        state.setdefault('capabilities',{})[{'anonymous':'anonymous','source-read':'source_reads','answer-bindings':'answer_bindings',
            'material-bindings':'material_data','entry-bindings':'entry_bindings','stored-files':'stored_files',
            'material-policy':'material_policy_data'}[variant]]=capability
        if port.get('material_resolver'):
            capability['status']='data-only'
            proposed_source_policy=dict(port['material_resolver'],files=port['file_hashes'],
                notes=[dict(path=name,sha256=port['file_hashes'][name]) for name in port['notes']],
                source_files=port['source_files'],proof=port['proof'])
            if port.get('material_readset'):proposed_source_policy['readset']=dict(port['material_readset'])
        if port['field_rules']:
            rules=state.setdefault('field_rules',[])
            rules.extend(rule for rule in port['field_rules'] if rule not in rules)
        if port['field_resolver']:
            resolver=dict(port['field_resolver'],files=port['file_hashes'])
            state['field_resolver']=resolver
        if port['schema_resolver']:
            state['schema_resolver']=dict(port['schema_resolver'],files=port['file_hashes'])
        if port['entry_resolver']:
            state['entry_resolver']=dict(port['entry_resolver'],files=port['file_hashes'],rules=port['entry_rules'],normalizations=port['normalizations'])
        for path,symbols in port['replacements'].items():retired.update((path,symbol) for symbol in symbols)
        ports.append({key:value for key,value in port.items() if key!='files'})
    shared=[name for row in pending if row.get('source')=='apply.py' for name in row.get('definitions',[])
            if ('apply.py',name) not in retired and any(isinstance(node,ast.FunctionDef) and node.name==name
                for node in source.module('apply')['tree'].body)] if (root/'apply.py').is_file() else []
    if shared:
        data=port_data('application-routing','apply',shared)
        if data['helpers']:
            sites['application-routing']['sources'].append('apply.py')
            retired.update(('apply.py',name) for name in data['helpers'])
        elif not sites['application-routing']['sources']:
            sites.pop('application-routing')
    remaining=[]
    for row in pending:
        if 'definitions' not in row:remaining.append(row);continue
        definitions=[name for name in row['definitions'] if (row['source'],name) not in retired]
        if definitions:remaining.append(dict(row,definitions=definitions))
    pending=remaining
    bindings=[binding_contract(check,source_file_sha256=digest(source.module(Path(check['source']).stem)['text'].encode()),
        reader_sha256=sites.get(check['site'],{}).get('reader',{}).get('sha256')) for check in bindings]
    bindings=apply_catalog(bindings,binding_catalog)

    for row in plan['files']:
        if row['kind'] != 'notes':
            continue
        stem = Path(row['path']).stem
        site = 'application-routing' if stem == 'apply' else stem.removeprefix('apply_').replace('_', '-')
        if site not in sites:
            pending.append(dict(site=site, source=row['path'], reason='No adapter was created for this site guide'))
            continue
        name = 'harness-' + row['path']
        put(site, name, _redact_paths(inside(root, row['path']).read_text(), root))
        sites[site]['sources'].append(row['path'])
        sites[site].setdefault('extra_notes', []).append(name)
    for site, state in sites.items():
        notes = ('# ' + site + '\n\nSite commands use the jobs sign-in login and its site permissions. '
                 'A fill grant never authorizes submission; submit goes through the career current-request guard.\n\n'
                 'Migration evidence is inert JSON, not executable code. Check the migration receipt for helpers that still need a port.\n')
        if state.get('data_helpers'):
            notes += '\nData helpers: ' + '; '.join(name+': '+', '.join(helpers) for name, helpers in state['data_helpers'].items())+'\n'
        if state.get('cautions'):
            notes += '\n'+ '\n\n'.join(state['cautions'])+'\n'
        for origin, spec in state.get('apply_origins', {}).items():
            notes += ('\nThe application continues on ' + origin + spec['path'] + ', another origin than the posting. '
                      'Pages there are proven and granted through the jobs-login site `' + spec['site'] + '` '
                      '(register it with that origin, and grant it fill and upload). Its steps must stay under '
                      + spec['path'] + '.\n')
        unported = [row for row in pending if row.get('definitions') and pending_site(row) == site]
        if unported:
            notes += _unported_notes(unported)
        if state.get('field_rules'):
            put(site,'field-rules.json',json.dumps(state['field_rules'],ensure_ascii=False,indent=2)+'\n')
            notes += '\nField binding rules are in field-rules.json. Computed @keys require their named site helper; never guess a personal value.\n'
        if any(name.startswith(site+'/') for name in rewrites):
            notes += '\nAuthenticated search reads use sign-in’s protected same-origin GET request. The request token remains inside sign-in; filters and pagination stay in the site command.\n'
        put(site, 'NOTES.md', notes)
        put(site, 'career.json', json.dumps(dict(version=1, opencli=OPENCLI_VERSION, site=site,
            platform=dict(version=1, commands=state['commands'], notes=['NOTES.md',*state.get('extra_notes',[])],capabilities=state.get('capabilities',{}),
                **{key:state[key] for key in ('field_resolver','entry_resolver','schema_resolver','observer_descriptor','stored_file_binding','apply_origins') if state.get(key)},
                **({'field_rules':'field-rules.json'} if state.get('field_rules') else {}), **({'reader': state['reader']} if 'reader' in state else {})), companies=state.get('companies',{}), applications={}), indent=2) + '\n')
        put(site, 'package.json', '{"type":"module","private":true}\n')
    # Validate every target before writing any output; staging is the updater's transaction.
    for row in plan['files']+plan['dependencies']:
        if digest(inside(root,row['path']).read_bytes())!=row['sha256']:
            raise Refused('ADAPTER_SOURCE_CHANGED','Source or a local dependency changed during conversion; no output was written.')
    for relative in output:
        if (destination / relative).exists():
            raise Refused('ADAPTER_EXISTS', 'An adapter file already exists; preserve user changes and choose an empty staging directory.')
    for relative, text in output.items():
        target = inside(destination, relative)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
    mapping = {row['path']: [name for name in sorted(output) if name.split('/')[0] in
               [site for site, state in sites.items() if row['path'] in state['sources'] or row['path'] in state.get('dependencies',[])]] for row in plan['files']+plan['dependencies']}
    return dict(version=1, opencli=OPENCLI_VERSION, source=plan, sites=sites, mapping=mapping, core_replacements=replacements,
                binding_templates=[dict(site=site,**state['binding_template']) for site,state in sites.items() if state.get('binding_template')],
                binding_checks=bindings, rewrites=rewrites, ports=ports,reader_ports=reader_ports,pending=pending,
                proposed_source_policy=proposed_source_policy,
                code_complete=not pending and not any(check['status']=='requires-automation-proof' for check in bindings),
                complete=not pending and all(binding_operable(check) for check in bindings),
                files={relative: digest(text.encode()) for relative, text in sorted(output.items())})


def _js_imports(text):
    parsed=_javascript_knowledge(text,'imports')
    imports=parsed['imports']
    if parsed['dynamic']:
        raise Refused('ADAPTER_DEPENDENCY', 'Port dynamic imports to explicit static site dependencies before migration.')
    for imported in imports:
        if not imported.startswith(('.', '@jackwener/opencli/', 'node:', '/opt/homebrew/lib/node_modules/@jackwener/opencli/')):
            raise Refused('ADAPTER_DEPENDENCY', 'Declare and port non-OpenCLI package dependencies before converting this site.')
    return [name for name in imports if name.startswith('.')]


def _js_closure(base, relative, found=None):
    found={} if found is None else found
    path=inside(base,str(relative))
    if path in found:return found
    found[path]=path.read_bytes()
    for imported in _js_imports(found[path].decode()):
        dependency=inside(base,str(path.relative_to(base.resolve()).parent/imported))
        _js_closure(base,dependency.relative_to(base.resolve()),found)
    return found


def _copy_js(base, relative, site, put, seen=None, rewrites=None,*,expected=None,source_root=None,dependencies=None):
    seen = set() if seen is None else seen
    path = inside(base, str(relative))
    key = str(path.relative_to(base.resolve()))
    if key in seen:
        return
    seen.add(key)
    raw=path.read_bytes()
    if source_root is not None:
        source_path=str(path.relative_to(source_root))
        if expected is not None and expected.get(source_path)!=digest(raw):
            raise Refused('ADAPTER_SOURCE_CHANGED','A site dependency changed after the conversion plan was recorded.')
        if dependencies is not None and source_path not in dependencies:dependencies.append(source_path)
    text = raw.decode()
    if 'page.getCookies(' in text:
        if site!='linkedin' or key!='search.js':
            raise Refused('ADAPTER_PRIVATE_BROWSER','Port private browser calls to a protected site request before migration.')
        before=digest(text.encode())
        text=protected_csrf_get(text)
        if rewrites is not None:
            rewrites[site+'/'+key]=dict(operation='protected-csrf-get-v1',source_sha256=before,
                proof=['test_site_search_adapters.py::test_linkedin_search_uses_protected_get_without_cookie_exposure'])
    text = _redact_paths(text, base.parent.parent)
    text = text.replace('/opt/homebrew/lib/node_modules/@jackwener/opencli', '@jackwener/opencli')
    for imported in _js_imports(text):
        dependency = inside(base, str(Path(key).parent / imported))
        _copy_js(base, dependency.relative_to(base.resolve()), site, put, seen, rewrites=rewrites,
            expected=expected,source_root=source_root,dependencies=dependencies)
    put(site, key, text)
