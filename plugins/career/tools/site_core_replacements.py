"""Semantic replacements for harness orchestration and browser transport.

These mappings retire obsolete callable APIs. Site parsing, selectors, answers,
and custom policies are separate adapter knowledge and are never inferred from
a function name in this table.
"""
from __future__ import annotations

import ast
import copy
import hashlib


_DRIVER_WRAPPER=ast.parse('''
def guarded(fn):
    import functools
    @functools.wraps(fn)
    def wrap(*a, **kw):
        try:
            return fn(*a, **kw)
        except DriverError as e:
            return (False, f'OpenCLI error: {str(e)[:160]}')
    return wrap
''').body[0]
_REVIEW_WRAPPER=ast.parse('''
def _adapter_then_review(rec: dict, args, run) -> int:
    before = _fill_stamp(rec['id'])
    rc = run(args)
    if not getattr(args, 'dry_run', False):
        after = _fill_stamp(rec['id'])
        if after and after != before:
            print(rebuild_review(rec['id']))
    return rc
''').body[0]


def _operation_shape(node):
    node=copy.deepcopy(node)
    if node.body and isinstance(node.body[0],ast.Expr) and isinstance(node.body[0].value,ast.Constant) and isinstance(node.body[0].value.value,str):
        node.body.pop(0)
    return ast.dump(node)


def _plain_error(node):
    return (isinstance(node,ast.ClassDef) and not node.decorator_list and not node.keywords and
        len(node.bases)==1 and isinstance(node.bases[0],ast.Name) and node.bases[0].id=='RuntimeError' and
        all(isinstance(part,ast.Pass) or isinstance(part,ast.Expr) and isinstance(part.value,ast.Constant) and
            isinstance(part.value.value,str) for part in node.body))


def _builtin_error_unshadowed(tree):
    class Bindings(ast.NodeVisitor):
        shadowed=False
        def visit_Name(self,node):
            if node.id=='RuntimeError' and isinstance(node.ctx,(ast.Store,ast.Del)):self.shadowed=True
        def visit_FunctionDef(self,node):
            if node.name=='RuntimeError':self.shadowed=True
            for value in [*node.decorator_list,*node.args.defaults,*[v for v in node.args.kw_defaults if v is not None]]:self.visit(value)
        visit_AsyncFunctionDef=visit_FunctionDef
        def visit_ClassDef(self,node):
            if node.name=='RuntimeError':self.shadowed=True
            for value in [*node.decorator_list,*node.bases,*node.keywords]:self.visit(value)
        def visit_Import(self,node):
            if any((alias.asname or alias.name.split('.')[0])=='RuntimeError' for alias in node.names):self.shadowed=True
        def visit_ImportFrom(self,node):
            if any((alias.asname or alias.name) in ('RuntimeError','*') for alias in node.names):self.shadowed=True
        def visit_ExceptHandler(self,node):
            if node.name=='RuntimeError':self.shadowed=True
            self.generic_visit(node)
        def visit_Lambda(self,node):
            for value in [*node.args.defaults,*[v for v in node.args.kw_defaults if v is not None]]:self.visit(value)
    bindings=Bindings();bindings.visit(tree)
    return not bindings.shadowed


def _generic_failure(module,node,tree=None):
    if _plain_error(node) and tree is not None and _builtin_error_unshadowed(tree):
        return dict(target='runtime.Refused',semantic='Report an operation failure through the common typed refusal; this empty exception type contains no site behavior.',
            proof=['test_browser.py::test_stock_boundary_can_fail_instead_of_approving_unverified_work'])
    if module.endswith('_page') and node.name=='guarded' and ast.dump(node)==ast.dump(_DRIVER_WRAPPER):
        return dict(target='integrations.OpenCLIBrowser._command',semantic='Propagate an OpenCLI failure through the common refusal boundary without approving or retrying the failed operation; the obsolete boolean-result wrapper is not a browser action.',
            proof=['test_browser.py::test_stock_boundary_can_fail_instead_of_approving_unverified_work'])


FACILITIES = {
    'workflow': dict(target='workflow.Workflow.dispatch', semantic='Persist application state and run fill, review, questions and approved submission through the common workflow.',
        proof=['test_steps.py::test_steps_apply_fill_review_approval_submit_cover_all_steps',
               'test_browser.py::test_one_page_stock_boundary_to_confirmation']),
    'browser': dict(target='integrations.OpenCLIBrowser', semantic='Own one jobs browser context and tab; read, fill and verify observed fields through OpenCLI.',
        proof=['test_browser.py::test_context_must_be_the_one_proven_by_sign_in',
               'test_site_adapters.py::test_provider_read_fill_and_submit_refusal_through_pinned_opencli']),
    'fill': dict(target='integrations.OpenCLIBrowser.fill', semantic='Fill an observed named field and compare exact native readback; preserve user questions and unsupported fields.',
        proof=['test_browser.py::test_stock_boundary_can_fail_instead_of_approving_unverified_work',
               'test_prompt_fields.py::test_exact_cascade_reinspects_branch_then_selects_leaf_with_real_stock_clicks']),
    'date': dict(target='structured_fields.write_date_parts', semantic='Fill a composite calendar date through its observed native part selectors and verify canonical parts.',
        proof=['test_structured_fields.py::test_date_writes_use_real_stock_commands_and_core_readback']),
    'repeater': dict(target='integrations.OpenCLIBrowser.repeater', semantic='Add or save an observed repeated entry, settle once, and verify the structural change.',
        proof=['test_structured_fields.py::test_add_and_bounded_save_use_one_stock_click_then_settle']),
    'submit': dict(target='workflow.Workflow.submit', semantic='Submit only the exact approved application through the current-request ledger and final native snapshot guard.',
        proof=['test_site_adapters.py::test_submit_never_uses_a_standing_grant_or_historical_ruling',
               'test_shadow_submit.py::test_exact_shadow_file_preflight_click_once_and_deep_hit']),
    'read': dict(target='integrations.OpenCLIBrowser.read', semantic='Compose the native reader with site observations and refuse unreadable or unsafe fields.',
        proof=['test_site_adapters.py::test_provider_read_fill_and_submit_refusal_through_pinned_opencli']),
    'records': dict(target='workflow.Workflow', semantic='Store profile, material, answers, review evidence and application records in the career workspace.',
        proof=['test_browser.py::test_one_page_stock_boundary_to_confirmation']),
    'navigation': dict(target='integrations.OpenCLIBrowser.advance', semantic='Advance one explicitly observed non-final control and re-read the next step.',
        proof=['test_steps.py::test_steps_apply_fill_review_approval_submit_cover_all_steps']),
    'facts': dict(target='workflow.Workflow._fill_page', semantic='Resolve profile facts and scoped saved answers through current field meaning, and surface unsupported answers to the user.',
        proof=['test_searchable_form.py::test_phone_country_uses_its_own_fact_and_never_borrows_residence',
               'test_browser.py::test_one_page_stock_boundary_to_confirmation']),
    'native': dict(target='root_actions.write_root_field', semantic='Write and verify an exact native field through its complete root-local locator, including open shadow roots.',
        proof=['test_shadow_submit.py::test_exact_shadow_file_preflight_click_once_and_deep_hit']),
}

# Names shared by the old per-site command entrances; computed values and site
# special functions deliberately remain outside these replacement sets.
APPLICATION = {
    'workflow': {'run','_run','main','finish','build_parser','build_ctx','fill_from_posting','walk',
                 'fill_form','fill_step','fill_my_information','fill_my_experience','fill_questions','fill_leftovers',
                 'apply_answered','post_review_boxes','ask_one','question_rows','_adapter_then_review','Flow','IndeedFlow'},
    'browser': {'close_tab','release_tab','own_tab_ids','force_close','session_tab','ats_session_tabs'},
    'records': {'_record','record_review','make_row','_row_from','field_row','standard','resume_row',
                '_profile','load_rules','account_row','now_iso'},
    'submit': {'submit_after_gate','submit_daily_list','workday_submit','daily_list_approval','approved_review_key',
               'approved_digest','reach_approved_review','resume_draft_to_review','workday_blockers','linkedin_blockers'},
    'navigation': {'nav','start_application','route_company_site'},
    'browser_settle': {'settle','wait_fields','review_settles','wait_experience'},
}

SHARED = {
    'records': set('mark_filled now_iso parse_iso slug record_path read_record update_record close_questions refresh_tracker refresh_answers_index app_dir rel_career resolve_path load_profile chat_paths commented_boxes rebuild_review user_approved_boxes cell print_rows fields_table write_fill kept_note load_fill _fill_stamp'.split()),
    'workflow': set('ready_to_submit apply_refusal confirm_pending profile_drift submit_blockers comment_blockers review_blockers competition_refusal approve_submit open_form cmd_apply cmd_approve_submit cmd_submit cmd_read cmd_questions cmd_submit_and_close cmd_close build_parser main release_fill_tab'.split()),
    'browser': set('Browser BrowserError Refused not_dispatched session_name keeps_bridge reveal'.split()),
    'fill': set('plan_fill execute dom_matches verify probe_options refill_rows fill_combobox fill_number open_dropdown gesture_target'.split()),
    'submit': set('_click_submit submit_control'.split()),
    'facts': set('norm norm_label pnode pget match_key match_field match_rule parse_answers_md find_answer questions_md norm_option unique choose_option is_free_text_question split_choices how_for as_date user_left_empty needs_user open_questions'.split()),
    'navigation': set('_guard_word_rx guard_names _clickable is_submit_control facts_from_entry is_dangerous is_data_entry safe_click'.split()),
}

PAGE = {
    'browser': {'Page','Refused','DriverError'},
    'fill': {'guarded','choose','set_text','_pick_from_open_list','pick_dropdown','pick_cascade','_accepts',
             '_after_search','pick_multiselect','pick_radio','set_checkbox','check_in_group','set_boxes',
             'upload','replace_upload','remove_chip','skill','upload_resume','pick_typeahead','pick_location','picked_name','clear_location'},
    'date': {'set_date'},
    'repeater': {'add_block','ensure_blocks'},
    'native': {'set_value','attach'},
    'read': {'fields'},
    'navigation': {'click_next'},
}


_WORKDAY_AUTOMATION = {
    'fill_my_experience': ['resume-upload','work-history-population','education-population','skills','links'],
    'fill_my_information': ['source-aid-field-binding','profile-and-rule-values','alternatives-and-cascade-selection',
                            'only-if-empty-preservation','native-value-readback','required-leftover-resolution'],
    'fill_questions': ['question-answer-resolution','self-id-signature-date','native-value-readback'],
}


def replacement(module, node, *, tree=None):
    if not isinstance(node, (ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)):
        return None
    failure=_generic_failure(module,node,tree)
    if failure:
        return dict(failure,source_symbol=node.name,source_sha256=hashlib.sha256(ast.unparse(node).encode()).hexdigest(),binding='shared-engine')
    if node.name in ('Refused','DriverError','BrowserError','Blocked','DefinitionUnavailable','guarded'):
        return None
    if module=='apply' and node.name=='_adapter_then_review':
        if _operation_shape(node)!=_operation_shape(_REVIEW_WRAPPER):return None
        return dict(target='workflow.Workflow.dispatch',semantic='Persist the changed fill and rebuild its current review through the common workflow; the obsolete CLI callback wrapper is not site behavior.',
            proof=['test_workflow.py::test_a_box_changed_after_the_one_review_keeps_no_stale_flags'],
            source_symbol=node.name,source_sha256=hashlib.sha256(ast.unparse(node).encode()).hexdigest(),binding='shared-engine')
    table = SHARED if module == 'apply' else APPLICATION if module.startswith('apply_') else PAGE if module.endswith('_page') else {}
    category = next((category for category, names in table.items() if node.name in names), None)
    if category == 'browser_settle':
        spec = dict(target='integrations.OpenCLIBrowser.wait_settled', semantic='Wait on repeated meaningful form observations without repeating the preceding action.',
                    proof=['test_browser.py::test_step_wait_observes_progress_without_repeating_the_click'])
    elif category:
        spec = dict(FACILITIES[category])
    elif module.endswith('_page') and isinstance(node, ast.ClassDef) and node.name.endswith('Page'):
        # The state/fields themselves are separately converted from their lexical
        # JavaScript closure. Site classes with active state transitions still need a port.
        calls = [part for part in ast.walk(node) if isinstance(part, ast.Call)]
        if any(isinstance(call.func, ast.Name) and call.func.id == 'open_form' for call in calls):
            return None
        spec = dict(FACILITIES['browser'])
    else:
        return None
    binding='requires-visible-proof' if module.endswith('_page') else 'shared-engine'
    if module=='apply_workday' and node.name in _WORKDAY_AUTOMATION:
        binding='requires-automation-proof'
        spec=dict(spec,semantic='Replace this source step only after its declared answer, write-policy and population effects have whole-effect automation proof.',
            expected_effects=list(_WORKDAY_AUTOMATION[node.name]),
            proof=[])
    return dict(spec, source_symbol=node.name, source_sha256=hashlib.sha256(ast.unparse(node).encode()).hexdigest(),binding=binding)
