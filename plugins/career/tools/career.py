#!/usr/bin/env python3
"""Career's command entrance. Every application needs the person's approval before submit."""
import argparse
import json
import sys
from pathlib import Path

from runtime import HOME, Refused, read_json


def main(argv=None, *, action_dispatcher=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, default=HOME)
    commands = parser.add_subparsers(dest="action", required=True)
    command = commands.add_parser('work-request', help='Execute only one named current request once')
    command.add_argument('request_id')
    command = commands.add_parser('company-work', help='Use the guarded engine within one owned company-agent assignment')
    command.add_argument('dispatch_id')
    command.add_argument('--operation', choices=('engine','finish','receipt','observe','learning-preview','learning-publish','learning-inspect'), default='engine')
    command.add_argument('--attempt-nonce', default='initial')
    command.add_argument('--result-file', type=Path)
    command.add_argument('--input-file', type=Path)
    command=commands.add_parser('company-agent',help='Inspect and personally confirm a persistent company actor transition')
    actors=command.add_subparsers(dest='operation',required=True)
    selected=actors.add_parser('transition-preview')
    selected.add_argument('company_key')
    selected.add_argument('--choice',choices=('reuse','replace'),required=True)
    selected=actors.add_parser('transition')
    selected.add_argument('--plan-file',type=Path,required=True)
    selected=actors.add_parser('recovery-preview')
    selected.add_argument('dispatch_id')
    selected=actors.add_parser('recover')
    selected.add_argument('--plan-file',type=Path,required=True)
    command = commands.add_parser('cv-setup', help='Extract the chosen CV and confirm source-backed profile or strategy proposals')
    cv_commands = command.add_subparsers(dest='operation',required=True)
    for operation in ('tools','extract','suggest','guidance','select'):
        selected=cv_commands.add_parser(operation)
        selected.add_argument('--input-file',type=Path,required=True)
    selected=cv_commands.add_parser('verify')
    selected.add_argument('receipt_id')
    selected.add_argument('--source')
    command = commands.add_parser('roles', help='Inspect editable roles or generate Claude definitions')
    operation = command.add_mutually_exclusive_group()
    operation.add_argument('--generate-claude', action='store_true')
    operation.add_argument('--record-defaults', action='store_true')
    operation.add_argument('--acknowledge-defaults', metavar='TOKEN')
    command = commands.add_parser('onboarding', help='Resume setup and explicitly apply confirmed choices')
    setup_commands = command.add_subparsers(dest='operation', required=True)
    setup_commands.add_parser('plan')
    setup_commands.add_parser('learning-offer')
    answer = setup_commands.add_parser('answer')
    answer.add_argument('step_id')
    answer.add_argument('--answers-file', type=Path, required=True)
    answer.add_argument('--revision', type=int, required=True)
    for operation in ('proposal','configure'):
        selected = setup_commands.add_parser(operation)
        selected.add_argument('--revision', type=int, required=True)
        selected.add_argument('--steps', nargs='*')
        if operation == 'configure': selected.add_argument('--digest', required=True)
    mode = setup_commands.add_parser('review-mode')
    mode.add_argument('mode', choices=('one_tap','two_tap'))
    mode.add_argument('--revision', type=int, required=True)
    window = setup_commands.add_parser('learning-window')
    window.add_argument('window', type=int)
    window.add_argument('--revision', type=int, required=True)
    command = commands.add_parser("list", help="Read existing workspace data without changing it")
    command.add_argument("kind", choices=("postings", "applications", "questions", "chat", "profile", "rulings", "writing"))
    command.add_argument("--open", dest="open_only", action="store_true", help="Only open questions")
    command = commands.add_parser("batch", help="Curate Today without changing posting rulings")
    batches = command.add_subparsers(dest="operation", required=True)
    for operation in ("set", "add"):
        batch = batches.add_parser(operation)
        batch.add_argument("ids", nargs="*")
        batch.add_argument("--why-file", type=Path, required=True, help="JSON or TSV posting ids and one-line reasons")
        batch.add_argument("--note")
    batches.add_parser("show")
    batches.add_parser("clear")
    for action in ("fill", "propose", "park", "resume-approved", "apply-edits", "approve-submit", "submit", "confirm", "release", "gate", "review", "preview"):
        command = commands.add_parser(action)
        command.add_argument("id")
        if action == 'propose': command.add_argument('--template-id')
        if action == "approve-submit":
            command.add_argument("--digest", dest="fill_digest", required=True)
        if action == 'resume-approved':
            command.add_argument('--fill-digest', required=True)
            command.add_argument('--review-digest', required=True)
    command = commands.add_parser('search-choice', help='Inspect choices for a current form search buffer')
    command.add_argument('id')
    command.add_argument('name')
    command.add_argument('--query', required=True)
    command = commands.add_parser('dismiss', help='List or perform an observed source-selected non-final surface action')
    command.add_argument('id')
    command.add_argument('--action-id')
    command = commands.add_parser('prepare-materials',help='Prepare configured application files without filling or submitting')
    command.add_argument('id')
    command.add_argument('--roles',nargs='+',choices=('resume','portfolio','cover_letter'))
    for action in ('prompt-option', 'prompt-commit'):
        command = commands.add_parser(action, help='Act on an exact observed prompt choice before approval')
        command.add_argument('id')
        command.add_argument('name')
        command.add_argument('--selection-file', type=Path, required=True)
    command = commands.add_parser('entry', help='Act on one observed bounded sub-entry')
    command.add_argument('id')
    command.add_argument('name')
    command.add_argument('--action', dest='entry_action', choices=('add', 'save'), required=True)
    command.add_argument('--entry')
    command = commands.add_parser("daily", help="Preview or personally approve an exact bounded daily list")
    daily = command.add_subparsers(dest="operation", required=True)
    daily.add_parser("preview").add_argument("ids", nargs="*")
    daily.add_parser("approve").add_argument("--preview-file", type=Path, required=True)
    daily.add_parser("submit").add_argument("--preview-file", type=Path, required=True)
    command = commands.add_parser("intake", help="Manage independent opt-in link intake channels")
    intake = command.add_subparsers(dest="operation", required=True)
    intake.add_parser("status")
    item = intake.add_parser("add")
    item.add_argument("url")
    item.add_argument("--channel", default="forwarded")
    item = intake.add_parser("configure")
    item.add_argument("channel")
    item.add_argument("--enabled", choices=("yes", "no"), required=True)
    item.add_argument("--quota", type=int)
    item = intake.add_parser('detail',help='Capture the selected read-only source detail for an intake record')
    item.add_argument('pid')
    item.add_argument('--adapter',required=True)
    item.add_argument('--arguments-file',type=Path,required=True)
    item.add_argument('--adapter-company')
    item = intake.add_parser('associate',help='Personally associate a captured intake record with an existing company')
    item.add_argument('pid')
    for option in ('detail-id','seen','company-key','site','application-url-field'):
        item.add_argument('--'+option,required=True)
    command = commands.add_parser("mail", help="Read-only Gmail reply observations")
    mail_commands = command.add_subparsers(dest="operation", required=True)
    mail_commands.add_parser("poll")
    mail_commands.add_parser("status")
    accept = mail_commands.add_parser("accept-config", help="Personally adopt changed mail settings and archive the previous cursor")
    accept.add_argument("--old-contract", required=True)
    accept.add_argument("--account", required=True)
    accept.add_argument("--query", required=True)
    command = commands.add_parser('followups', help='Preview mail followups and execute exact issued requests')
    followups = command.add_subparsers(dest='operation', required=True)
    for operation in ('read', 'record', 'draft', 'preview-reply', 'preview-calendar', 'assessment', 'record-assessment',
                      'offer-reply', 'offer-calendar', 'offer-assessment'):
        followups.add_parser(operation).add_argument('--input-file', type=Path, required=True)
    for operation in ('plan', 'create-calendar', 'request'):
        selected = followups.add_parser(operation)
        selected.add_argument('plan_id')
        if operation == 'request':
            selected.add_argument('--digest', dest='displayed_digest', required=True)
            selected.add_argument('--request-nonce', required=True)
    for operation in ('execute', 'status', 'cancel', 'assessment-request'):
        followups.add_parser(operation).add_argument('request_id')
    command = commands.add_parser('assessments', help='Bind an explicit native assessment and preview its requested answers')
    assessments = command.add_subparsers(dest='operation', required=True)
    for operation in ('read','fill','snapshot','preview-fill','preview-submit','bind','request-fill','request-submit'):
        selected = assessments.add_parser(operation)
        selected.add_argument('assessment_id')
        if operation == 'bind':selected.add_argument('--input-file',type=Path,required=True)
        if operation in ('request-fill','request-submit'):selected.add_argument('--request-nonce',required=True)
    command = commands.add_parser("pick")
    command.add_argument("id")
    command.add_argument("decision", choices=("approved", "skipped"))
    command.add_argument("--reason")
    command = commands.add_parser("box")
    command.add_argument("id")
    command.add_argument("name")
    command.add_argument("decision", choices=("approve", "edit"))
    command.add_argument("--value-file", type=Path)
    command = commands.add_parser("setup")
    command.add_argument("resume", help="UTF-8 resume material extracted by the agent")
    command = commands.add_parser("save", help="Save the person's chat answer; proposals stay in chat until ruled on")
    command.add_argument("--target", type=json.loads, required=True, help='For example: {"setting":"resume_pdf"}')
    command.add_argument("--value-file", type=Path, required=True)
    commands.add_parser("open", help="Open the running web app in this machine's browser, already paired")
    command = commands.add_parser("check", aliases=["doctor"], help="Report broken capabilities")
    command.add_argument("--offline", action="store_true", help="Do not contact sign-in or company feeds; report those as unverified")
    command = commands.add_parser("chat")
    command.add_argument("--text-file", type=Path, required=True)
    command.add_argument("--reply", action="store_true")
    command.add_argument("--resolve", type=int)
    command.add_argument("--posting-id")
    commands.add_parser("models",help="List the installed CLIs’ model choices without an agent turn")
    commands.add_parser("messages")
    command = commands.add_parser('chat-page')
    command.add_argument('--since', type=int, default=0)
    command.add_argument('--known')
    command = commands.add_parser('chat-read')
    command.add_argument('--through', type=int, required=True)
    command.add_argument('--seen', required=True)
    commands.add_parser("events")
    commands.add_parser("tracker")
    command = commands.add_parser("resolve-uncertain")
    command.add_argument("id")
    command.add_argument("--reason", required=True)
    command = commands.add_parser("recipe")
    command.add_argument("id")
    command.add_argument("system")
    command.add_argument("--learning-file", type=Path)
    args = vars(parser.parse_args(argv))
    root = args.pop("home")
    action, pid = args.pop("action"), args.pop("id", None)
    if action == 'entry':
        args['operation'] = args.pop('entry_action')
    if action == "list":
        from workspace import Workspace
        print(json.dumps(Workspace(root).listing(**args), indent=2, ensure_ascii=False))
        return 0
    if action not in ("check", "doctor"):
        from runtime import assert_writable
        assert_writable(root)
    if action == 'work-request':
        from work_requests import execute
        print(json.dumps(execute(root,args['request_id']),indent=2,ensure_ascii=False))
        return 0
    if action == 'company-work':
        from company_work import run
        selected = args.pop('result_file')
        input_file = args.pop('input_file')
        try:
            if selected and args['operation'] != 'finish':
                raise Refused('COMPANY_TOOL', 'Only finish accepts a result file.')
            args['result'] = json.loads(selected.read_text()) if selected else None
            args['payload'] = json.loads(input_file.read_text()) if input_file else None
        except (OSError, ValueError) as error:
            raise Refused('COMPANY_TOOL', 'Supply a readable JSON input or result file for the named operation.') from error
        print(json.dumps(run(root, **args),indent=2,ensure_ascii=False))
        return 0
    if action=='company-agent':
        from company_admin import CompanyAdmin
        admin=CompanyAdmin(root)
        if args['operation']=='transition-preview':
            result=admin.transition_preview(args['company_key'],choice=args['choice'])
        elif args['operation']=='recovery-preview':
            result=admin.recovery_preview(args['dispatch_id'])
        else:
            try:plan=json.loads(args['plan_file'].read_text())
            except (OSError,ValueError) as error:raise Refused('COMPANY_TRANSITION_PLAN','Use the exact displayed JSON plan.') from error
            print(json.dumps(plan,indent=2,ensure_ascii=False),file=sys.stderr)
            print('Type yes to personally confirm this exact company choice: ',end='',file=sys.stderr)
            if not sys.stdin.isatty() or input()!='yes':
                raise Refused('PERSON_APPROVAL','Personally confirm this transition in the app or terminal.')
            method=admin.transition_apply if args['operation']=='transition' else admin.recovery_apply
            result=method(plan,by='terminal-person')
        print(json.dumps(result,indent=2,ensure_ascii=False))
        return 0
    if action == 'followups':
        from followups import Followups
        followup = Followups(root)
        operation = args.pop('operation')
        try:
            if 'input_file' in args:
                args = json.loads(args['input_file'].read_text())
                if not isinstance(args, dict):
                    raise Refused('FOLLOWUP_INPUT', 'Supply a JSON object of explicit followup data.')
            if 'by' in args:
                raise Refused('CURRENT_REQUEST_REQUIRED', 'A JSON file cannot assert a personal caller.')
            if operation == 'record-assessment':
                args['by']='terminal-person'  # Local source data; a native request is issued separately.
            if operation in ('request', 'cancel', 'assessment'):
                shown = (followup.plan(args['plan_id']) if operation == 'request' else
                         followup.status(args['request_id']) if operation == 'cancel' else args)
                print(json.dumps(shown, indent=2, ensure_ascii=False), file=sys.stderr)
                if not sys.stdin.isatty() or input('Type yes to personally request this exact followup action: ') != 'yes':
                    raise Refused('CURRENT_REQUEST_REQUIRED', 'Use the app or personally confirm this displayed followup in a terminal.')
                args['by'] = 'terminal-person'
            method = {'read': 'read_message', 'record': 'record_message', 'draft': 'draft_reply',
                      'preview-reply': 'preview_reply', 'preview-calendar': 'preview_calendar',
                      'create-calendar': 'create_calendar', 'assessment-request': 'assessment_request',
                      'record-assessment':'record_assessment'}.get(operation, operation)
            if operation == 'execute':
                from work_requests import execute_followup
                result=execute_followup(root,args['request_id'])
            elif operation.startswith('offer-'):
                # The agent's draft or proposal goes to Questions; the person's answer there is the request.
                import followups as offers
                result = getattr(offers, operation.replace('-', '_'))(root, **args)
            else:
                result = getattr(followup, method)(**args)
        except (OSError, ValueError, TypeError) as error:
            raise Refused('FOLLOWUP_INPUT', 'Supply the documented followup arguments and a readable JSON input file.') from error
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    if action == 'assessments':
        from assessment_native import NativeAssessments
        owner = NativeAssessments(root)
        operation, aid = args['operation'], args['assessment_id']
        if operation == 'bind':
            try:binding=json.loads(args['input_file'].read_text())
            except (OSError,ValueError) as error:raise Refused('ASSESSMENT_BINDING','Supply the exact explicit assessment binding.') from error
            result=owner.bind(aid,binding,by='terminal-person')
        elif operation in ('request-fill','request-submit'):
            intent=operation.removeprefix('request-')
            plan=getattr(owner,'preview_'+intent)(aid)
            print(json.dumps(plan,indent=2,ensure_ascii=False),file=sys.stderr)
            if not sys.stdin.isatty() or input('Type yes to personally request this exact assessment action: ')!='yes':
                raise Refused('CURRENT_REQUEST_REQUIRED','Use the app or personally confirm this displayed assessment plan in a terminal.')
            request=owner.followups.request(plan['id'],by='terminal-person',displayed_digest=plan['digest'],request_nonce=args['request_nonce'])
            result={'request':request,'work_request_id':'assessment-'+intent+':'+request['id']}
        else:
            result=getattr(owner,operation.replace('-','_'))(aid)
        print(json.dumps(result,indent=2,ensure_ascii=False))
        return 0
    if action == 'roles':
        from roles import RoleCatalog
        catalog=RoleCatalog(root)
        if args['generate_claude']:
            result = {'generated':catalog.generate_claude()}
        elif args['record_defaults']:
            result = catalog.record_defaults()
        elif args['acknowledge_defaults'] is not None:
            result = {'acknowledged':catalog.acknowledge_defaults(seen=args['acknowledge_defaults'])}
        else:
            result = catalog.catalog()
        print(json.dumps(result,indent=2,ensure_ascii=False))
        return 0
    if action == 'cv-setup':
        import cv_setup
        operation=args.pop('operation')
        if operation=='verify':result=cv_setup.verify(root,**args)
        else:
            data=json.loads(args['input_file'].read_text())
            if not isinstance(data,dict):raise Refused('CV_SETUP_INPUT','Supply the documented CV operation arguments.')
            if operation=='select':
                import onboarding
                if set(data)!={'selection','revision'}:raise Refused('CV_SETUP_INPUT','Select the displayed CV receipts and current revision.')
                result=onboarding.select_cv(root,data['selection'],expected_revision=data['revision'],by='terminal-person')
            elif operation=='suggest':
                from workflow import Workflow
                result=cv_setup.suggest(Workflow(root),**data)
            else:result=getattr(cv_setup,operation)(root,**data)
        print(json.dumps(result,indent=2,ensure_ascii=False))
        return 0
    if action == 'onboarding':
        import onboarding
        operation=args.pop('operation')
        revision=args.pop('revision',None)
        if operation=='plan': result=onboarding.plan(root)
        elif operation=='learning-offer':
            from workflow import Workflow
            result=onboarding.deliver_learning_offer(Workflow(root))
        elif operation=='answer':
            result=onboarding.answer(root,args['step_id'],json.loads(args['answers_file'].read_text()),expected_revision=revision)
        elif operation=='review-mode':
            result=onboarding.set_review_mode(root,args['mode'],requested_by_user=True,expected_revision=revision)
        elif operation=='learning-window':
            result=onboarding.set_learning_window(root,args['window'],requested_by_user=True,expected_revision=revision)
        else:
            import onboarding_apply
            result=(onboarding_apply.proposal(root,expected_revision=revision,steps=args['steps'],by='terminal-person') if operation=='proposal' else
                    onboarding_apply.configure(root,expected_revision=revision,steps=args['steps'],
                        expected_digest=args['digest'],by='terminal-person'))
        if operation in ('review-mode','learning-window'):
            import onboarding_apply
            result['configuration']=onboarding_apply.configure(root,expected_revision=result['revision'],
                by='terminal-person',steps=['review_mode' if operation=='review-mode' else 'learning_window'])
        print(json.dumps(result,indent=2,ensure_ascii=False))
        return 0
    if action == "models":
        from models import catalog
        print(json.dumps(catalog(read_json(Path(root) / "settings.json",{})),indent=2))
        return 0
    if action == "open":
        from serve import open_web
        print(json.dumps({"opened": open_web()}))
        return 0
    if action in ("check", "doctor"):
        from doctor import inspect
        result = inspect(root, **args)
        print(json.dumps(result, indent=2))
        return 0 if result["ok"] else 1
    from workflow import Workflow
    from questions import AskError
    workflow = Workflow(root)
    if action in ("daily", "intake", "mail"):
        operation = args.pop("operation")
        if action == "daily":
            import daily
            if operation == "preview":
                result = daily.preview(workflow, args["ids"] or None)
            else:
                shown = json.loads(args["preview_file"].read_text())
                print(json.dumps(shown, indent=2, ensure_ascii=False))
                if not sys.stdin.isatty() or input("Type yes to approve every exact displayed application: ") != "yes":
                    raise Refused("PERSON_APPROVAL", "Approve the daily list in the app or type yes in a terminal.")
                result = daily.submit(workflow, shown.get("items"), shown.get("batch_digest"),
                                      by="terminal-person", dispatcher=action_dispatcher)
        elif action == "intake":
            import intake
            if operation == "configure":
                args["enabled"] = args["enabled"] == "yes"
            elif operation=='detail':
                args['arguments']=json.loads(args.pop('arguments_file').read_text())
            elif operation=='associate':
                shown=read_json(intake._capture_path(workflow.root,args['detail_id']))
                print(json.dumps(dict(capture=shown,selection=args),indent=2,ensure_ascii=False))
                if not sys.stdin.isatty() or input('Type yes to associate this observed posting with the selected company and login: ')!='yes':
                    raise Refused('PERSON_APPROVAL','Choose the company and login in the app or confirm personally in a terminal.')
                args['by']='terminal-person'
            result = getattr(intake, operation)(workflow, **args)
        else:
            import mail
            if operation == "accept-config":
                previous = mail.status(workflow.root)
                print(json.dumps(dict(previous={key:previous.get(key) for key in ("contract", "config", "cursor")},
                                      requested=dict(account=args["account"], query=args["query"])), indent=2), file=sys.stderr)
                if not sys.stdin.isatty() or input("Type yes to accept this mail configuration and archive its previous cursor: ") != "yes":
                    raise Refused("PERSON_APPROVAL", "The person must review mail status and type yes in a terminal.")
                result = mail.accept_config(workflow.root, **args, by="terminal-person")
            else:
                result = getattr(mail, operation)(workflow.root)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    if action == "batch" and "why_file" in args:
        from batch import cli_items
        args["items"] = cli_items(args.pop("ids"), args.pop("why_file"))
    if "value_file" in args:
        path = args.pop("value_file")
        args["value"] = path.read_text() if path else None
    if "text_file" in args:
        args["text"] = args.pop("text_file").read_text()
    if "learning_file" in args:
        path = args.pop("learning_file")
        args["learning"] = json.loads(path.read_text()) if path else {}
    if 'selection_file' in args:
        args['selection'] = json.loads(args.pop('selection_file').read_text())
    if action == "gate":
        missing = workflow.gate(pid)
        result = {"allowed": not missing, "missing": missing}
    elif action == "review":
        workflow.record(pid)
        result = workflow.review(pid)
    elif action == "preview":
        result = workflow.preview(pid)
    elif action == "events":
        result = workflow.deliveries()
    elif action == "messages":
        result = workflow.messages()
    elif action == 'chat-page':
        result = workflow.chat_page(**args)
    elif action == "save":
        try:
            result = workflow.dispatch(action, **args)
        except AskError as error:
            raise Refused("BAD_DECISION", str(error)) from error
    elif action in ('submit', 'approve-submit'):
        import tap_actions
        shown = workflow.preview(pid)
        print(json.dumps(shown, indent=2, ensure_ascii=False))
        if not sys.stdin.isatty() or input("Type yes to submit this exact displayed application now: ") != 'yes':
            raise Refused('CURRENT_REQUEST_REQUIRED', 'Submit in the app or personally confirm the displayed application in a terminal.')
        result = tap_actions.single(workflow, pid, args.get('fill_digest', shown.get('fill_digest')),
                                    seen=shown.get('seen'), by='terminal-person', dispatcher=action_dispatcher)
    else:
        if action in ("box", "pick", "resolve-uncertain"):
            if not sys.stdin.isatty() or input("Type yes to record this personal decision: ") != "yes":
                raise Refused("PERSON_APPROVAL", "The person must decide in the app or type yes in a terminal.")
            args["by"] = "terminal-person"
        elif action == "chat":
            args["by"] = "agent" if args.get("reply") else "terminal-person"
        elif action == 'chat-read':
            args['by'] = 'terminal-person'
        result = workflow.dispatch(action, pid, **args)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Refused as error:
        print(json.dumps({"ok": False, "code": error.code, "error": str(error)}), file=sys.stderr)
        sys.exit(1)
