"""Distinguish generic failure reporting from operations needing browser proof."""
import environment
import ast

from site_adapter_import import convert
from site_core_replacements import replacement

GUARD='''
def guarded(fn):
    import functools
    @functools.wraps(fn)
    def wrap(*a, **kw):
        try:
            return fn(*a, **kw)
        except DriverError as e:
            return (False, f'OpenCLI error: {str(e)[:160]}')
    return wrap
'''


def test_empty_error_types_and_exact_driver_wrapper_are_not_browser_operations(tmp_path):
    source=tmp_path/'source';source.mkdir()
    (source/'workday_page.py').write_text('STATE="() => ({})"\nclass Refused(RuntimeError):\n    "A refused operation."\nclass DriverError(RuntimeError):\n    pass\n'+GUARD)
    (source/'apply_workday.py').write_text('class Blocked(RuntimeError):\n    pass\n')
    (source/'apply.py').write_text('class DefinitionUnavailable(RuntimeError):\n    pass\n')
    receipt=convert(source,tmp_path/'clis')
    assert receipt['complete'] and not receipt['pending'] and not receipt['binding_checks']
    for module,name in [('workday_page.py','Refused'),('workday_page.py','DriverError'),
                        ('apply_workday.py','Blocked'),('apply.py','DefinitionUnavailable')]:
        spec=receipt['core_replacements'][module][name]
        assert spec['target']=='runtime.Refused' and spec['binding']=='shared-engine'
    assert receipt['core_replacements']['workday_page.py']['guarded']['target']=='integrations.OpenCLIBrowser._command'


def test_error_policy_or_changed_wrapper_cannot_use_the_generic_failure_mapping(tmp_path):
    changed=GUARD.replace('return fn(*a, **kw)','audit_write(); return fn(*a, **kw)')
    node=ast.parse(changed).body[0]
    assert replacement('workday_page',node) is None
    for text in ('class Refused(RuntimeError):\n    def run(self):\n        policy()\n',
                 '@register\nclass DriverError(RuntimeError):\n    pass\n',
                 'class Blocked(SomeSitePolicy):\n    pass\n',
                 'class BrowserError(SomeSitePolicy):\n    pass\n'):
        assert replacement('workday_page',ast.parse(text).body[0]) is None
    assert replacement('apply',ast.parse('class BrowserError(SomeSitePolicy):\n    pass\n').body[0]) is None
    source=tmp_path/'source';source.mkdir()
    (source/'workday_page.py').write_text('STATE="() => ({})"\n'+changed)
    result=convert(source,tmp_path/'clis')
    assert not result['complete'] and any('guarded' in row.get('definitions',[]) for row in result['pending'])


def test_native_writers_and_browser_classes_still_require_exact_binding_proof():
    for node in ast.parse('class Page:\n    pass\ndef set_text(page,field,value):\n    page.fill(field,value)\n').body:
        spec=replacement('workday_page',node)
        assert spec['binding']=='requires-visible-proof'


def test_generic_review_refresh_wrapper_has_current_core_proof_and_rejects_site_effects(tmp_path):
    from site_core_replacements import _REVIEW_WRAPPER
    text=ast.unparse(_REVIEW_WRAPPER)
    node=ast.parse(text).body[0]
    node.body.insert(0,ast.Expr(value=ast.Constant('Generic CLI orchestration.')))
    spec=replacement('apply',node)
    assert spec['binding']=='shared-engine' and spec['target']=='workflow.Workflow.dispatch'
    source=tmp_path/'source';source.mkdir();(source/'apply.py').write_text(text)
    result=convert(source,tmp_path/'clis')
    assert result['complete'] and not result['pending'] and not result['binding_checks']
    node.body.insert(1,ast.parse('perform_site_action()').body[0])
    assert replacement('apply',node) is None


def test_empty_error_with_shadowed_builtin_base_keeps_the_policy_pending(tmp_path):
    for index,binding in enumerate(['RuntimeError = SomePolicy','from custom_policy import RuntimeError',
                                  'def construct(value=(RuntimeError := SomePolicy)):pass']):
        root=tmp_path/str(index);root.mkdir()
        (root/'apply_workday.py').write_text(binding+'\nclass Blocked(RuntimeError):\n    pass\n')
        result=convert(root,tmp_path/('clis-'+str(index)))
        assert not result['complete'] and any('Blocked' in row.get('definitions',[]) for row in result['pending'])
