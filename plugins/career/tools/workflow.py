"""The application state machine shared by the CLI, HTTP clients and fake tests."""
from __future__ import annotations

import copy
import datetime
import hashlib
import io
import json
import re
import shlex
import os
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlsplit, parse_qsl

import yaml
from PIL import Image

from integrations import Agents, OpenCLIBrowser, Text
from field_policy import personal_control, compare_value, upload_field
from answer_fields import profile_node, profile_value, draft_supported, motivation_question, mixed_evidence, DRAFT_CONTRACT, free_text, instruction_only
from runtime import company_url, HOME, CODE, PERSON_BY, Refused, locked, now, read_json, slug, write_json, write_text


def _origin(url):
    try:
        parsed = urlsplit(url) if isinstance(url, str) else None
    except ValueError:
        return None
    return parsed.scheme + '://' + parsed.netloc if parsed and parsed.scheme == 'https' and parsed.netloc else None


def confirmed_material(value):
    if isinstance(value, dict):
        if value.get("confirm"):
            return None
        return {key: confirmed_material(node) for key, node in value.items()}
    if isinstance(value, list):
        return [confirmed_material(node) for node in value]
    return value


def date_scalar(value):
    if isinstance(value, (datetime.date, datetime.datetime)):
        return value.isoformat()
    raise TypeError("Only date scalars may be converted implicitly.")


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, default=date_scalar).encode()).hexdigest()


def normalize(value):
    return re.sub(r"\s+", " ", str(value or "")).strip().rstrip("* ").casefold()




AUTH_FACT = re.compile(
    r"\b(?:authori[sz]ed|eligible|permitted|legally able)\s+to\s+work\b|\bright\s+to\s+work\b|"
    r"\b(?:authorization to work|work eligibility|employment authorization|immigration status|green card)\b|\bwork\s+(?:authorization|authorisation|permit)\b|\bsponsor(?:ship|ed)?\b|\bvisa\b|\bcitizen(?:ship)?\b|\bnationality\b|\bpermanent\s+resident\b|\b(?:us|u\.s\.)\s+citizen\b", re.I)


class Workflow:
    def __init__(self, root=HOME, *, browser=None, agents=None, text=None, posting_id=None, reader=None):
        from runtime import assert_writable
        assert_writable(root)
        from runtime import harness_root, material_root
        self.harness = harness_root(root)
        self.root = material_root(root)
        self.posting_id = slug(posting_id) if posting_id is not None else None
        self._operation_pid = self.posting_id
        self.reader = reader
        self.settings = reader.json(self.root / "settings.json", {}) if reader is not None else read_json(self.root / "settings.json", {})
        self.browser = browser or OpenCLIBrowser(self.settings, root=self.root)
        self.agents = agents or Agents(self.settings,root=self.root)
        self.text = text or Text(settings=self.settings)

    def session_path(self, pid=None):
        selected = pid or self.posting_id or self._operation_pid
        if not selected:
            return self.root / 'data/active.json'
        return self.root / '.private/application-sessions' / (slug(selected)+'.json')

    @property
    def active_path(self):
        return self.session_path()

    def active_state(self, pid=None):
        selected = pid or self.posting_id or self._operation_pid
        state = read_json(self.session_path(selected))
        if state is None:
            legacy = read_json(self.root / 'data/active.json', {})
            return legacy if not selected or legacy.get('posting_id') == selected else {}
        return state

    def policy(self):
        from review_policy import configuration
        return configuration(self.settings)

    def timing(self, key):
        return self.settings.get('timing',{}).get(key,read_json(CODE / 'tools/defaults.json')['timing'][key])

    def record(self, pid):
        rec = read_json(self.root / "data/postings" / (slug(pid) + ".json"))
        if not isinstance(rec, dict) or rec.get("id") != pid:
            raise Refused("NOT_FOUND", "No such posting.")
        from workspace import submission_record
        rec = submission_record(self.root, rec)
        intent = read_json(self.adir(pid) / "submit-intent.json", {})
        if intent.get("attempted_at"):
            rec["submission"] = {**rec.get("submission", {}), **intent}
            if rec.get("status") not in ("applied","under_review","interview","offer","rejected","closed"):
                rec["status"] = "submission_unconfirmed"
        return rec

    def save(self, rec):
        with locked(self.root / ".records"):
            path = self.root / "data/postings" / (slug(rec["id"]) + ".json")
            from workspace import application_dir, submission_record
            latest = submission_record(self.root, read_json(path, {}))
            intent = read_json(application_dir(self.root, latest or rec) / "submit-intent.json", {})
            if latest.get("submission", {}).get("attempted_at") or intent.get("attempted_at"):
                rec["submission"] = {**latest.get("submission", {}), **rec.get("submission", {}), **intent}
                if rec.get("status") not in ("applied", "under_review", "interview", "offer", "rejected", "closed"):
                    rec["status"] = latest.get("status") if latest.get("status") == "applied" else "submission_unconfirmed"
            write_json(path, rec)
        self.tracker()

    def tracker(self):
        with locked(self.root / '.tracker'):
            return self._tracker()

    def _tracker(self):
        rows = []
        for path in sorted((self.root / "data/postings").glob("*.json")):
            rec = read_json(path)
            if rec.get("kind", "job") != "job" or rec.get("status") in ("new", "enriched", "skipped", "variant"):
                continue
            cell = lambda value: re.sub(r"\s+", " ", str(value or "")).replace("|", "/")
            rows.append("| " + " | ".join(cell(value) for value in (
                rec.get("status"), rec.get("company"), rec.get("title"), rec.get("track"),
                (rec.get("submission") or {}).get("confirmed_at"), rec.get("url"))) + " |")
        path = (self.harness / 'applications' if self.harness else self.root / 'data/applications') / 'TRACKER.md'
        old = path.read_text() if path.exists() else ""
        notes = old[old.index("\n## Notes"):] if "\n## Notes" in old else "\n## Notes\n"
        write_text(path, "# Applications\n\n| Status | Company | Role | Track | Applied on | Link |\n"
                   "|---|---|---|---|---|---|\n" + "\n".join(rows) + "\n" + notes)

    def adir(self, pid):
        from workspace import application_dir
        rec = read_json(self.root / 'data/postings' / (slug(pid) + '.json'), {'id':pid})
        return application_dir(self.root, rec)

    def artifact(self, pid, name=''):
        base = self.harness / 'applications' if self.harness else self.root / 'data/applications'
        path = self.adir(pid) / name
        return 'applications/' + str(path.relative_to(base))

    def question_paths(self):
        import questions
        return questions.Paths.for_workspace(self.root)

    def fill(self, pid):
        fill = read_json(self.adir(pid) / "form_fill.json")
        if fill is not None and (not isinstance(fill, dict) or fill.get('posting_id') != pid or
                not isinstance(fill.get('rows'), list) or any(not isinstance(row, dict) or not row.get('name') for row in fill['rows'])):
            raise Refused('HARNESS_REVIEW_REQUIRED', 'This harness fill needs a fresh /jobs fill and personal review; archive the old fill and review first. Never retry an uncertain submit.')
        return fill

    def review(self, pid):
        review = read_json(self.adir(pid) / "review.json", {"boxes": []})
        if (not isinstance(review, dict) or not isinstance(review.get('boxes'), list) or
                (review['boxes'] and (not review.get('fill_digest') or
                 any(not isinstance(box, dict) or not box.get('name') for box in review['boxes'])))):
            raise Refused('HARNESS_REVIEW_REQUIRED', 'This harness review needs a fresh /jobs fill and personal review; archive the old fill and review first. Saved approvals do not transfer.')
        return review

    def preview(self, pid):
        from presentation import preview
        return preview(self, pid)

    def batch(self, operation='show', items=None, note=None):
        from batch import change
        return change(self, operation, items, note)

    def event(self, rec, event):
        rec.setdefault("history", []).append({"at": now(), "event": event})

    def invalidate(self, rec):
        for key in ("submit_approved_at", "submit_approved_by", "submit_digest"):
            rec.setdefault("ruling", {}).pop(key, None)

    def receipt(self, message, *, kind="notice"):
        """Durable outbox; uncertain publication is visible and never automatically replayed."""
        import secrets
        from notifications import deliver_phone, save_outbox
        with locked(self.root / ".notifications"):
            path = self.root / "data/notifications.json"
            rows = read_json(path, [])
            row = {"n": len(rows) + 1, "message": message, "at": now(), "state": "attempting", "kind":kind,
                   "phone_event_id":secrets.token_hex(16), "phone":{"state":"attempting"}}
            rows.append(row)
            save_outbox(path, rows)
            row['phone'] = deliver_phone(self.root, row)
            save_outbox(path, rows)
            notification_settings = read_json(self.root / "settings.json", {})
            notification_choice = notification_settings.get("notifications")
            if kind == 'daily-summary' and notification_settings.get('notification_preferences', {}).get('daily_summary_whatsapp') is False:
                row['state'] = 'disabled'
                save_outbox(path, rows)
                return row
            if kind == 'daily-summary' and notification_settings.get('notification_preferences', {}).get('daily_summary_whatsapp') is True:
                notification_choice = 'Enabled'
            if notification_choice != "Enabled":
                row["state"] = "disabled" if notification_choice == "Disabled" else "awaiting setup choice"
                save_outbox(path, rows)
                return row
            try:
                row.update(state="sent", receipt=self.text.send(message, group=Text.destination((read_json(self.root / "settings.json", {}).get("notification_group") or {}).get("id"))))
            except Refused as error:
                row.update(state="unconfirmed", code=error.code, error=str(error))
            save_outbox(path, rows)
            return row

    def gate(self, pid, *, attempt_request=None):
        self.settings = read_json(self.root / "settings.json", {})
        rec, fill, review = self.record(pid), self.fill(pid), self.review(pid)
        from review_policy import configuration as review_configuration, selection, needs_approval, drafted_text_hold
        policy = review_configuration(self.settings)
        reviewer_enabled = selection(self.root)['enabled']
        drafts = drafted_text_hold(self.settings, reviewer_enabled)
        own_attempt = False
        if attempt_request is not None:
            from current_requests import CurrentRequests
            CurrentRequests(self.root).validate(self,attempt_request,pid,state='claimed')
            own_attempt = (rec.get('submission') or {}).get('current_request_id') == attempt_request
        missing = []
        from application_schema import require_values
        try:require_values(fill)
        except Refused as error:missing.append(str(error))
        if fill:
            try:self.verified_materials(rec)
            except Refused as error:missing.append(str(error))
        duplicate = self.duplicate_application(rec)
        if duplicate:
            missing.append("application already attempted under record " + duplicate)
        if rec.get("kind", "job") != "job":
            missing.append("only job records can be submitted as applications")
        if (rec.get("status") != "ready" and not own_attempt) or (rec.get("ruling") or {}).get("decision") != "approved":
            missing.append("pick and fill this application first")
        if rec.get("submission", {}).get("attempted_at") and not own_attempt:
            missing.append("a submit was already attempted; inspect its confirmation, never repeat it")
        if fill and fill.get("complete") is False:
            missing.append("complete every application step before submission")
        if not fill or fill.get("posting_id") != pid or not fill.get("rows"):
            missing.append("no verified fill")
        else:
            if reviewer_enabled and policy['require_reviewer'] and review.get('fill_digest') != digest(fill):
                missing.append('review does not cover this fill')
            if fill.get("material_digest") != self.material_digest(rec):
                missing.append("profile or resume material changed; release and rebuild the fill")
            if not self.country(rec) and any(AUTH_FACT.search(row["name"]) and row.get("value") for row in fill["rows"]):
                missing.append("confirm the job country before using an authorization answer")
            if fill.get("country") != self.country(rec):
                missing.append("the job country changed; resume and review authorization again")
            if fill.get("account") != self.settings.get("account") or fill.get("site") != rec.get("site") or fill.get("proof_site", rec.get("site")) != self.proof_site(rec):
                missing.append("application account or employer site changed; rebuild the fill")
            if fill.get("review_min_words") != self.threshold():
                missing.append("review threshold changed; rebuild the fill")
            if reviewer_enabled and policy['require_reviewer'] and not review.get("agent_reviewed_at"):
                missing.append("the agent reviewer has not reviewed the filled form")
            memory = read_json(self.answer_path('saved.json'), {})
            for row in fill["rows"]:
                saved = memory.get(self.cache_key(row, rec, personal=True)) or memory.get(self.cache_key(row, rec))
                if row.get("source") == "reused" or (saved and saved.get("edited_at") and saved.get("value") != "Ask me every time"):
                    if not saved or saved.get("value") != row["value"]:
                        missing.append("stored answer changed; resume this application: " + row["name"])
            if any(not row.get("verified") for row in fill["rows"]):
                missing.append("some fields have not been read back")
            for box in review.get("boxes", []):
                if policy['box_approval'] and box.get("state") == "approved" and box.get("approved_by") not in (*PERSON_BY, "auto"):
                    missing.append("this box has no personal approval: " + box["label"])
                if (box.get("state") != "approved" and needs_approval(box, policy, reviewer_enabled, self.threshold(), drafts=drafts)) or box.get("needs_apply"):
                    missing.append(f"review or apply edit: {box['label']}")
                if reviewer_enabled and policy['reviewer_flags'] and any(f.get("severity") == "block" and f.get("source") != "workflow" for f in box.get("flags", [])):
                    missing.append(f"blocked box: {box['label']}")
                if reviewer_enabled and policy['reviewer_flags'] and any(f.get('severity') == 'warn' and f.get('source') != 'workflow' for f in box.get('flags', [])):
                    missing.append(f"resolve the reviewer warning: {box['label']}")
            for path in (self.root / "data/questions").glob("*.json"):
                question = read_json(path)
                target = question.get("applies_to") or {}
                if (question.get("posting_id") or target.get("posting_id")) != pid:
                    continue
                if question.get('status') == 'open' or question.get('needs_reading'):
                    missing.append('read and resolve the coordinator question: ' + question.get('title', question.get('id', pid)))
                if not (target.get("form_question") or target.get("form_facts")):
                    continue
                if question.get("status") == "dismissed":
                    continue
                value = (question.get("context") if question.get("kind") == "confirm" and question.get("answer") == "Confirmed"
                         else question.get("answer"))
                if target.get("form_facts"):
                    try:
                        values = json.loads(value or "{}")
                    except (ValueError, TypeError):
                        values = {}
                    if target.get("country") != self.country(rec) and isinstance(values, dict):
                        values = {name: answer for name, answer in values.items() if not AUTH_FACT.search(name)}
                        if not values:
                            continue
                    actual = {row["name"]: row["value"] for row in fill["rows"]}
                    for name in list(values):
                        row = next((row for row in fill["rows"] if row["name"] == name), None)
                        newer = self.newer_saved_answer(row, rec, question, memory) if row else None
                        if newer is not None:
                            values[name] = newer
                    if (question.get("status") != "answered" or
                            question.get("needs_reading") or not values or not isinstance(values, dict) or
                            any(actual.get(name) != answer for name, answer in values.items())):
                        missing.append("read and apply the Questions batch correction")
                    continue
                if AUTH_FACT.search(target["form_question"]) and target.get("country") != self.country(rec):
                    continue
                row = next((row for row in fill["rows"] if normalize(row["name"]) == normalize(target["form_question"])), None)
                newer = self.newer_saved_answer(row, rec, question, memory) if row else None
                if newer is not None:
                    value = newer
                if question.get("status") != "answered" or question.get("needs_reading") or not row or row["value"] != value:
                    missing.append("read and apply the Questions correction: " + target["form_question"])
        if any(m.get("posting_id") == pid and m.get("from") == "user" and not m.get("resolved_at")
               for m in self.messages()):
            missing.append("resolve the application comment in chat")
        return missing

    def newer_saved_answer(self, row, rec, question, memory):
        saved = memory.get(self.cache_key(row, rec, personal=True))
        if not saved or saved.get("value") == "Ask me every time":
            return None
        try:
            edited = datetime.datetime.fromisoformat(saved.get("edited_at", "").replace("Z", "+00:00"))
            answered = datetime.datetime.fromisoformat(question.get("answered_at", "").replace("Z", "+00:00"))
        except (ValueError, AttributeError):
            return None
        return saved["value"] if edited >= answered else None

    def dispatch(self, action, pid=None, **body):
        if self.posting_id and pid and self.posting_id != pid:
            raise Refused('APPLICATION_CONTEXT', 'This worker owns one application context.')
        previous = self._operation_pid
        self._operation_pid = pid or self.posting_id
        if self._operation_pid:
            self.browser.posting_id = self._operation_pid
        try:
            return self._dispatch(action, pid, **body)
        finally:
            self._operation_pid = previous

    def _dispatch(self, action, pid=None, **body):
        if action == 'propose':
            return self.propose(self.record(pid),**body)
        if action == "batch":
            with locked(self.root, blocking=False):
                return self.batch(**body)
        if action == "setup":
            with locked(self.root / ".setup"):
                return self.setup(**body)
        if action == "save":
            return self.save_decision(**body)
        if action == "chat":
            # A review copy keeps every message in its thread and sends nothing: no agent, no WhatsApp copy.
            # Its one live path is a registered chat owner session (chat_owner.py), when there is one.
            review = self.review_copy()
            from chat_owner import owners
            live = review and bool(owners(self.root))
            with locked(self.root, blocking=False):
                message = self.chat(**body, off=review and not live and not body.get("reply"))
            if review:
                if live and message["from"] == "user":
                    self.deliver_chat(message)
                return message
            if message["from"] == "user":
                self.deliver_chat(message)
            self.receipt(("You: " if message["from"] == "user" else "Your agent: ")+message["text"],kind="chat")
            return message
        if action == "chat-retry":
            return self.retry_chat(**body)
        if action == 'chat-read':
            from chat_read import mark
            return mark(self, **body)
        application_action = action in ("fill", "prepare-materials", "park", "resume-approved", "search-choice", "entry", "dismiss", "prompt-option", "prompt-commit", "apply-edits", "submit", "confirm", "release", "recipe")
        application_lock = self.root / '.application' / slug(pid) if pid else self.root / '.application'
        lock_root = application_lock if application_action else self.root
        with locked(lock_root, blocking=False):
            self.settings = read_json(self.root / "settings.json", {})
            if action == "tracker":
                self.tracker()
                return {"ok": True}
            handlers = {"pick": self.pick, "fill": self.start, "prepare-materials":self.prepare_materials,"park": self.park, "resume-approved": self.resume_approved, "box": self.box,
                        "search-choice": self.search_choice, "entry": self.entry, "dismiss": self.dismiss,
                        "prompt-option": self.prompt_option, "prompt-commit": self.prompt_commit,
                        "apply-edits": self.apply_edits, "approve-submit": self.approve,
                        "submit": self.submit, "confirm": self.confirm, "release": self.release,
                        "recipe": self.recipe, "resolve-uncertain": self.resolve_uncertain}
            if action not in handlers:
                raise Refused("BAD_ACTION", "Unknown career action.")
            rec = self.record(pid)
            if action in ("pick", "box", "approve-submit", "resolve-uncertain"):
                with locked(application_lock, blocking=False):
                    result = handlers[action](rec, **body)
            else:
                asked = self.open_questions(rec['id'])
                try:
                    result = handlers[action](rec, **body)
                except Refused as error:
                    announced = False
                    if error.code in ("HUMAN_SIGN_IN", "IDENTITY_OR_PAGE", "SENSITIVE_FIELD", "HUMAN_ACCOUNT", "FIELD_CONTRACT", "UPLOAD_REQUIRED", "UNTRUSTED_POSTING", "FORM_CHANGED", "READBACK_MISMATCH", "AMBIGUOUS_FIELDS", "WRONG_APPLICATION", "STEP_CONTRACT", "STEP_CONTROL", "SUBMIT_CONTROL", "SUBMISSION_UNCONFIRMED", "NAVIGATION_UNCERTAIN", "FORM_UNREADABLE", "DAEMON_CONFLICT", "BROWSER_RUNTIME", "OPENCLI_VERSION", "TAB_MISSING", "DEPENDENCY_MISSING", "DEPENDENCY_REFUSED", "DEPENDENCY_UNAVAILABLE", "DAEMON_STOPPED", "CLI_CONFLICT", "OPTION_MISMATCH", "UNSUPPORTED_DRAFT", "UPLOAD_RECEIPT", "ACCOUNT_REQUIRED", "MATERIAL_CHANGED", "FIELD_MEANING", "PAGE_SCRIPT", "FORM_ERRORS", "SUBMIT_OBSCURED", "SUBMIT_STORAGE", "SUBMIT_PREFLIGHT", "ALREADY_ATTEMPTED"):
                        announced = self.stop_question(rec, error)
                    if not announced:
                        self.announce_questions(rec, asked)
                    raise
                self.announce_questions(rec, asked)
        if action in ("pick", "box", "approve-submit"):
            self.wake(action, pid)
        return result

    def deliveries(self):
        events = read_json(self.root / "data/events.json", [])
        pending = [event for event in events if not (event.get("receipt") or {}).get("ok")]
        return {"pending": len(pending), "events": events,
                "help": "Read career.py events, fix the named dependency or coordinator, then ask your agent to read the saved workspace. Delivery is never silently retried."}

    def wake(self, action, pid):
        with locked(self.root / ".events"):
            path = self.root / "data/events.json"
            events = read_json(path, [])
            event = {"n": len(events) + 1, "action": action, "posting_id": pid, "at": now()}
            events.append(event)
            write_json(path, events)
            try:
                event["receipt"] = self.agents.message(
                    f"[Career {action}] {pid}. Read the workspace record and pending edits. "
                    "Use career.py; submitting requires the current request ID naming the exact application. Saved approvals never authorize a submit.")
            except Refused as error:
                event["delivery_error"] = {"code": error.code, "error": str(error)}
            write_json(path, events)

    def pick(self, rec, decision, reason=None, by="web"):
        if by not in PERSON_BY:
            raise Refused("PERSON_APPROVAL", "Only the person's decision can pick a job.")
        if decision not in ("approved", "skipped") or (decision == "skipped" and not reason):
            raise Refused("BAD_DECISION", "Approve or skip with a reason.")
        if self.active_state().get("posting_id") == rec["id"]:
            raise Refused("FORM_ACTIVE", "Release the active form before changing its pick.")
        allowed = ("new", "enriched", "approved", "skipped")
        if rec.get("status") not in allowed:
            raise Refused("STATE", "This application has already been filled.")
        rec["status"] = decision
        rec["ruling"] = {"decision": decision, "reason": reason, "by": by, "decided_at": now()}
        self.event(rec, f"{decision} by {by}")
        self.save(rec)
        return rec

    def answer_path(self, name, *, write=False):
        canonical = self.root / 'answers' / name
        legacy = self.root / ({'saved.json':'data/answers.json', 'earlier.json':'data/earlier_answers.json',
                               'labels.json':'field-rules.json'}[name])
        return canonical if write or canonical.exists() or not legacy.exists() else legacy

    def writing_path(self):
        canonical = self.root / 'writing.md'
        return canonical if canonical.exists() else self.root / 'WRITING.md'

    def profile(self):
        path = self.root / "profile.yml"
        if not (self.reader.is_file(path) if self.reader is not None else path.is_file()):
            raise Refused("SETUP_REQUIRED", "Read the resume and save the profile agreed in chat or Questions.")
        return yaml.safe_load(self.reader.text(path) if self.reader is not None else path.read_text()) or {}

    def home_path(self, value):
        """A settings path; a relative one (as the importer writes) is inside this workspace."""
        path = Path(value or "").expanduser()
        if not value or path.is_absolute():
            return path
        return self.root / ('data/' + str(value) if str(value).startswith('applications/') else path)

    def material(self, rec, *, resume_source=None):
        profile = self.profile()
        if resume_source is not None and not isinstance(resume_source,(str,Path)):
            raise Refused('RESUME_TEXT_REQUIRED','Choose an explicit UTF-8 resume material file.')
        resume = self.home_path(resume_source if resume_source is not None else self.settings.get("resume"))
        if not resume.is_file():
            raise Refused("RESUME_REQUIRED", "Set the person's resume material path in settings.json.")
        # Setup accepts agent-extracted UTF-8 resume material. Uploaded PDFs are separate profile facts.
        try:text = resume.read_text()
        except (OSError,UnicodeError) as error:
            raise Refused('RESUME_TEXT_REQUIRED','Read the chosen UTF-8 resume material before preparing document text.') from error
        material = {"profile": confirmed_material(profile), "resume": text, "posting": rec}
        earlier = self.earlier_answers()
        if earlier:
            material["earlier_answers"] = earlier
        writing = self.writing_path()
        if writing.is_file():
            material["writing_rules"] = writing.read_text()
        rulings = self.root / 'rulings.md'
        if rulings.is_file(): material['rulings'] = rulings.read_text()
        knowledge = self.adapter_knowledge(rec)
        if knowledge: material['site_knowledge'] = knowledge
        material['screening_rules'] = self.screening_rules()
        return material

    def screening_rules(self):
        path = self.root / 'answers/screening_rules.yaml'
        if not path.is_file():
            return []
        value = yaml.safe_load(path.read_text())
        rules = value.get('rules') if isinstance(value, dict) else value
        if (not isinstance(rules, list) or any(not isinstance(rule, dict) or
                not isinstance(rule.get('match'), (str, list)) or 'answer' not in rule for rule in rules)):
            raise Refused('SCREENING_RULES', 'Screening rules need match strings and an explicit answer.')
        result = []
        for rule in rules:
            terms = [rule['match']] if isinstance(rule['match'], str) else rule['match']
            # YAML reads an unquoted keyword such as true or 40 as a bool or number; the person meant the word.
            terms = [('true' if term else 'false') if isinstance(term, bool) else
                     str(term) if isinstance(term, (int, float)) else term for term in terms]
            if any(not isinstance(term, str) for term in terms):
                raise Refused('SCREENING_RULES', 'Screening rule matches must be strings.')
            keywords = [term.strip().lower() for term in terms if term.strip()]
            answer = rule['answer']
            answer = ('Yes' if answer else 'No') if isinstance(answer, bool) else str('' if answer is None else answer).strip()
            if keywords and answer:
                result.append(dict(match=keywords, answer=answer, confirm=bool(rule.get('confirm')), note=rule.get('note') or ''))
        return result

    def answer_snapshot(self, rec, fields, saved, prefix=None):
        answers = dict(self.question_answers(rec['id']))
        aliases, ambiguous = {}, set()
        for source in fields:
            field = dict(source, name=prefix + ' / ' + source['name']) if prefix else source
            cached = saved.get(self.cache_key(field, rec, personal=True)) or saved.get(self.cache_key(field, rec))
            if not cached or cached.get('value') == 'Ask me every time':
                continue
            for name in (field['name'], source.get('field_name'), source.get('visible_name')):
                if not isinstance(name, str) or not name:
                    continue
                name = normalize(name)
                if name in aliases and aliases[name] != cached['value']:
                    ambiguous.add(name)
                aliases[name] = cached['value']
        for name, value in aliases.items():
            if name not in ambiguous:
                answers.setdefault(name, value)
        return answers

    def adapter_answer(self, rec, field, page, material, saved, *, choice=False):
        """Resolve an opted-in site's data helper using an explicit workspace snapshot."""
        knowledge = material.get('site_knowledge') or {}
        resolver = knowledge.get('field_resolver')
        if not resolver or resolver.get('enabled') is False:
            return {'matched': False}
        command = resolver.get('choice_resolver') if choice else resolver
        if not command:
            return {'matched': False}
        from site_adapters import SiteAdapters
        snapshot = dict(profile=material['profile'], answers=self.answer_snapshot(rec, [field], saved), reuse_answers=self.earlier_answers(),
                        fields=page.get('fields', []), state=page.get('site_state', page),
                        rules=material.get('screening_rules', []), company=rec.get('company'),
                        posting_text=(rec.get('posting') or {}).get('description') or rec.get('description') or '',
                        found_on=rec.get('found_on') or (rec.get('source_evidence') or {}).get('adapter') or rec.get('source'), material=material)
        observed = page.get('site_fields', [])
        snapshot.update(step_fields=observed,
                        step_labels=[row['label'] for row in observed if isinstance(row, dict) and isinstance(row.get('label'), str)],
                        channel=(resolver.get('context_defaults') or {}).get('channel'))
        policy = resolver.get('version') == 2 and not choice
        target = field
        if policy:
            native_name=field.get('field_name',field['name'])
            targets=[item for item in page.get('fields',[]) if item.get('name')==native_name]
            if len(targets)!=1:
                raise Refused('ADAPTER_INFORMATION_CONTRACT','The policy helper needs one exact current native field.')
            target=targets[0]  # The snapshot above intentionally uses the classified personal meaning.
        receipt = SiteAdapters().invoke(knowledge['site'], 'detail',
            [*command['arguments'], '--input', json.dumps({'field': target}, default=date_scalar),
             '--context', json.dumps(snapshot, default=date_scalar)], company=resolver['company'])
        value = receipt.get('result')
        if isinstance(value, dict) and value.get('ok') is True:
            value = value.get('data')
        if (not isinstance(value, dict) or type(value.get('matched')) is not bool or
                'missing' in value and not isinstance(value['missing'], (bool, str)) or
                value['matched'] and not value.get('missing') and 'value' not in value):
            raise Refused('ADAPTER_ANSWER_RECEIPT', 'The site answer helper returned no matched value or explicit missing fact.')
        if policy:
            if (set(value)-{'version','matched','value','meaning','source','missing','write_policy'} or
                    type(value.get('version')) is not int or value['version']!=2 or
                    any(key in value and not isinstance(value[key],str) for key in ('meaning','source')) or
                    not value['matched'] and 'write_policy' in value):
                raise Refused('ADAPTER_INFORMATION_RECEIPT','Keep the exact version 2 field-policy response.')
            if value['matched']:
                packet=value.get('write_policy');spec=packet.get('spec') if isinstance(packet,dict) else None
                required={'key','label','aid','value','alternatives','source','profile_key','confirm','note'}
                if (not isinstance(packet,dict) or set(packet)!={'version','spec'} or type(packet['version']) is not int or packet['version']!=1 or
                        not isinstance(spec,dict) or not required<=set(spec) or set(spec)-required-{'only_if_empty','cascade','confirm_via','rule'} or
                        any(not isinstance(spec.get(key),str) or not spec[key].strip() for key in ('key','label','aid')) or
                        type(spec['confirm']) is not bool or any(key in spec and type(spec[key]) is not bool for key in ('only_if_empty','cascade')) or
                        any(spec.get(key) is not None and not isinstance(spec[key],str) for key in ('source','profile_key','note','confirm_via')) or
                        not isinstance(spec['alternatives'],list) or any(type(item) not in (str,int,float,bool) for item in spec['alternatives']) or
                        spec['value'] is not None and type(spec['value']) not in (str,int,float,bool) or
                        spec.get('rule') is not None and not isinstance(spec['rule'],dict)):
                    raise Refused('ADAPTER_INFORMATION_RECEIPT','Keep the complete typed source information spec.')
                try:json.dumps(spec,allow_nan=False)
                except (TypeError,ValueError):raise Refused('ADAPTER_INFORMATION_RECEIPT','Information policy needs finite DATA values.') from None
                if spec['confirm'] and not value.get('missing'):
                    raise Refused('ADAPTER_INFORMATION_RECEIPT','Source confirmation must remain an explicit missing answer.')
                if not value.get('missing') and target.get('type') in ('text','textarea','email','tel','url','search') and json.dumps(value['value'],sort_keys=True)!=json.dumps(spec['value'],sort_keys=True):
                    raise Refused('ADAPTER_INFORMATION_RECEIPT','The plaintext response must retain its complete source wanted value.')
        if choice and (type(value.get('version')) is not int or value['version'] != 1 or
                       value['matched'] and not isinstance(value.get('source_decision'), dict)):
            raise Refused('ADAPTER_CHOICE_RECEIPT', 'The choice helper must recompute its complete source decision from current observations.')
        if 'choice' in value:
            data = value['choice']
            if (not isinstance(data,dict) or type(data.get('version')) is not int or data['version'] != 1 or
                    data.get('query') is not None and not isinstance(data['query'],str) or
                    type(data.get('strict')) is not bool or not isinstance(data.get('alternatives'),list) or
                    not isinstance(data.get('source_decision'),dict)):
                raise Refused('ADAPTER_CHOICE_RECEIPT', 'Keep the typed query, strict flag, alternatives and full source decision together.')
        return value

    def adapter_claims(self,field,page,material):
        """Ask only whether current native/source observations prove ownership."""
        knowledge=material.get('site_knowledge') or {}
        resolver=knowledge.get('field_resolver') or {}
        coverage=resolver.get('coverage')
        if not coverage:return None
        from site_adapters import SiteAdapters
        snapshot=dict(state=page.get('site_state',page))
        if 'fields' in page:snapshot['fields']=page['fields']
        if 'site_fields' in page:snapshot['step_fields']=page['site_fields']
        receipt=SiteAdapters().invoke(knowledge['site'],'detail',
            [*coverage['arguments'],'--input',json.dumps({'field':field},default=date_scalar),
             '--context',json.dumps(snapshot,default=date_scalar)],company=resolver['company'])
        value=receipt.get('result')
        if isinstance(value,dict) and value.get('ok') is True:value=value.get('data')
        if not isinstance(value,dict) or set(value)!={'version','claimed'} or type(value['version']) is not int or value['version']!=1 or type(value['claimed']) is not bool:
            raise Refused('ADAPTER_COVERAGE_RECEIPT','The data helper must return exact current-field coverage before computing an answer.')
        return value['claimed']

    def application_schema(self,rec,url,*,saved=None,compare=False,phase='definition',definition_url=None):
        from application_schema import ApplicationSchema
        knowledge=self.adapter_knowledge(rec)
        resolver=(knowledge or {}).get('schema_resolver')
        primary=definition_url if resolver and resolver.get('policy') is not None and phase=='definition' and definition_url else url
        schema=ApplicationSchema(knowledge,rec,primary,phase=phase) if resolver and resolver.get('enabled',True) else None
        if compare:
            if schema:schema.compare(saved)
            elif saved is not None:raise Refused('FORM_CHANGED','The configured application definition changed; rebuild the reviewed fill.')
        return schema

    def _active_identity(self, pid):
        if self.posting_id and self.posting_id != pid:
            raise Refused('APPLICATION_CONTEXT', 'This worker owns a different application.')
        self._operation_pid = pid
        self.browser.posting_id = pid
        state = self.active_state(pid)
        if state.get("posting_id") != pid:
            raise Refused("NO_ACTIVE_FORM", "Fill this application first; one form is active at a time.")
        rec = self.record(pid)
        settings = read_json(self.root / "settings.json", {})
        if state.get("account") != settings.get("account") or state.get("site") != rec.get("site") or state.get("proof_site", rec.get("site")) != self.proof_site(rec) or state.get("url") != ((rec.get("posting") or {}).get("apply_url") or rec.get("url")):
            raise Refused("IDENTITY_OR_PAGE", "The chosen account or employer changed; release this form before opening another context.")
        return state

    def active(self, pid, *, inspect_choices=True):
        state = self._active_identity(pid)
        if inspect_choices:
            self.browser.bind(state["handle"])
        elif isinstance(self.browser, OpenCLIBrowser):
            self.browser.bind(state["handle"], inspect_choices=False)
        else:
            raise Refused('DISMISS_OWNED_BROWSER_REQUIRED', 'Use the owned native browser for observational dismissal binding.')

    def observe(self, pid):
        """Preserve the native unknown inventory and existing Questions without actions."""
        state = self._active_identity(pid)
        if not isinstance(self.browser, OpenCLIBrowser):
            raise Refused('NATIVE_OBSERVATION_REQUIRED', 'Observe through the owned native application browser.')
        def check(*args, **kwargs):
            if self._active_identity(pid) != state:
                raise Refused('IDENTITY_OR_PAGE', 'The application identity changed during native observation.')
        self.browser._bind_identity(state['handle'])
        owned = self.browser.state
        if (owned.get('posting_id') != pid or owned.get('account') != state['account']
                or owned.get('site') != state.get('proof_site', state['site']) or owned.get('origin') != state['url']):
            raise Refused('IDENTITY_OR_PAGE', 'The native browser lease does not belong to this application identity.')
        check()
        view, _ = self.browser._lease_view(check)
        page = view.observe(state['handle'])
        check()
        return page

    def search_choice(self, rec, name, query):
        if rec.get('submission', {}).get('attempted_at') or rec.get('ruling', {}).get('approved_at'):
            raise Refused('APPROVAL_ACTIVE', 'Search choices before personal submission approval or any attempt.')
        self.active(rec['id'])
        return self.browser.search_choices(name, query)

    def dismiss(self, rec, action_id=None):
        """Observe or perform one source-selected non-final surface action."""
        if rec.get('submission', {}).get('attempted_at'):
            raise Refused('SUBMISSION_UNCONFIRMED', 'Resolve this application attempt before changing its page.')
        try:
            self.active(rec['id'], inspect_choices=False)
        except Refused as error:
            if error.code != 'HUMAN_SIGN_IN' or not isinstance(self.browser, OpenCLIBrowser) or not self.browser.state:
                raise
            # bind has already checked the saved lease and proved its context.
            # Only the scoped dismissal primitive may act on the blocked page.
        page = self.browser._raw_read()
        url = (rec.get('posting') or {}).get('apply_url') or rec['url']
        if not self.application_destination(rec, url, page.get('url')):
            raise Refused('WRONG_APPLICATION', 'The dismiss surface is outside the selected posting.')
        actions = page.get('dismiss_controls', [])
        if not isinstance(actions, list):
            raise Refused('DISMISS_CONTRACT', 'The site reader must list its current non-final actions.')
        if action_id is None:
            return dict(actions=actions)
        if not isinstance(action_id, str) or not action_id.strip():
            raise Refused('DISMISS_CONTRACT', 'Choose the exact observed source action id.')
        path = self.adir(rec['id']) / 'dismissals.json'
        journal = read_json(path, {'version': 1, 'actions': {}})
        if not isinstance(journal, dict) or journal.get('version') != 1 or not isinstance(journal.get('actions'), dict):
            raise Refused('DISMISS_OUTCOME_UNCERTAIN', 'Preserve the unreadable dismissal journal for inspection.')
        owned = {key: self.browser.state[key] for key in ('handle', 'tab', 'account', 'site', 'context')}
        key = digest([action_id, page['url'], owned])
        previous = journal['actions'].get(key)
        retryable = previous if isinstance(previous, dict) and previous.get('state') == 'not-attempted' else None
        if retryable is not None:
            previous = None
        if previous is not None:
            if not isinstance(previous, dict) or not isinstance(previous.get('action'), dict):
                raise Refused('DISMISS_OUTCOME_UNCERTAIN', 'The previous dismiss intent cannot be reconciled.')
            action = previous['action']
        else:
            matched = [action for action in actions if isinstance(action, dict) and action.get('id') == action_id]
            if len(matched) != 1:
                raise Refused('DISMISS_CONTRACT', 'The source action is absent or ambiguous; nothing was clicked.')
            action = matched[0]
            history = [*(retryable.get('preflight_holds', []) if retryable else [])]
            if retryable:
                history.append(dict(started_at=retryable.get('started_at'), state='not-attempted'))
            journal['actions'][key] = dict(action=copy.deepcopy(action), browser=owned, state='pending', started_at=now(), preflight_holds=history)
            write_json(path, journal)
        from dismiss_controls import dismiss
        try:
            result = dismiss(self.browser, action, allow_click=previous is None)
        except BaseException as error:
            journal['actions'][key]['state'] = ('not-attempted' if previous is None and
                getattr(error, 'dismiss_click_attempted', None) is False else 'uncertain')
            write_json(path, journal)
            raise
        journal['actions'][key].update(state='completed', observed_at=now(), result=result['state'])
        write_json(path, journal)
        return dict(result, page=self.browser.read(inspect_choices=False))

    def _dismiss_requested_surface(self, rec, page):
        actions = page.get('dismiss_controls') or []
        if not actions:
            return page
        if not isinstance(actions, list) or len(actions) != 1 or not isinstance(actions[0], dict):
            raise Refused('DISMISS_CONTRACT', 'Choose a single source-selected surface action before filling.')
        return self.dismiss(rec, actions[0].get('id'))['page']

    def entry(self, rec, name, operation, entry=None):
        if rec.get('submission', {}).get('attempted_at') or rec.get('ruling', {}).get('approved_at'):
            raise Refused('APPROVAL_ACTIVE', 'Change sub-entries before personal submission approval or any attempt.')
        self.active(rec['id'])
        return self.browser.repeater(name, operation, entry=entry)

    def prompt_option(self, rec, name, selection):
        return self.prompt_action(rec, name, 'option', selection)

    def prompt_commit(self, rec, name, selection):
        return self.prompt_action(rec, name, 'commit', selection)

    def prompt_action(self, rec, name, operation, selection):
        if rec.get('submission', {}).get('attempted_at') or rec.get('ruling', {}).get('approved_at'):
            raise Refused('APPROVAL_ACTIVE', 'Change prompt choices before personal submission approval or any attempt.')
        self.active(rec['id'])
        return self.browser.prompt_action(name, operation, selection)

    def page(self, page, url, *, prefix=None, allow_empty=False):
        if isinstance(page, dict) and page.get("unreadable"):
            raise Refused("FORM_UNREADABLE", "The application contains controls the reader cannot inspect.")
        if not isinstance(page, dict) or page.get("blocked") or page.get("challenge") or page.get("signed_out"):
            raise Refused("HUMAN_SIGN_IN", "Stop for the person to handle account sign-in or a challenge through /sign-in.")
        if not page.get("identity_verified") or company_url(page.get("url", "")) != company_url(url):
            raise Refused("IDENTITY_OR_PAGE", "Identity or application origin does not match.")
        if page["url"].split("#")[0] != url.split("#")[0]:
            raise Refused("WRONG_APPLICATION", "The bridge is showing another application or step.")
        fields = page.get("fields")
        if not isinstance(fields, list) or (not fields and not allow_empty):
            raise Refused("FORM_UNREADABLE", "No named application fields were returned.")
        if any(not isinstance(field, dict) for field in fields):
            raise Refused("FIELD_CONTRACT", "Fields must be named objects.")
        names = [field.get("name") for field in fields]
        if any(not isinstance(name, str) or not name for name in names) or len(set(names)) != len(names):
            raise Refused("AMBIGUOUS_FIELDS", "Fields need unique accessible names; qualify repeated sections by name.")
        for field in fields:
            if personal_control(field) and not field.get("human_completed"):
                raise Refused("SENSITIVE_FIELD", "The person must handle authentication or their explicitly reserved fields directly.")
            if (not isinstance(field.get('write'), dict) and not field.get('human_completed') or
                    not isinstance(field.get('compare'), dict) or
                    not isinstance(field.get('options', []), list) or
                    any(not isinstance(option, str) for option in field.get('options', []))):
                raise Refused('FIELD_CONTRACT', 'Each field states its write action, comparison and visible options.')
            compare_value('', '', field.get('compare'))
        if prefix:
            return {prefix + " / " + field["name"]: dict(field, field_name=field["name"], name=prefix + " / " + field["name"]) for field in fields}
        return {field["name"]: field for field in fields}

    def field_rule(self, field):
        label = field['name']
        stored = read_json(self.answer_path('labels.json'), {}).get(label, {})
        observed = {k:field[k] for k in ('scope','meaning','profile_key','disposition','resume','material_role','subject','human_only','value_map') if k in field}
        return {**stored, **observed} if stored.get('origin') == 'classifier' else {**observed, **stored}

    def classify(self, field, material):
        rule = self.field_rule(field)
        explicit_role = rule.get('material_role')
        if explicit_role is not None and (explicit_role not in ('resume','portfolio','cover_letter') or not upload_field(field)):
            raise Refused('MATERIAL_ROLE','A document role must name resume, portfolio or cover_letter on an upload control.')
        if not rule.get('disposition'):
            rule = self.agents.task('classifier', dict(material, field={k:v for k,v in field.items() if k!='value'}))
            if not isinstance(rule, dict) or rule.get('disposition') not in ('draft','ask','profile'):
                raise Refused('FIELD_MEANING', 'Classify this field as draft, ask, or profile in field-rules.json.')
            if explicit_role is not None:
                rule['material_role'] = explicit_role
            rule.setdefault('scope', 'application')
            rule.setdefault('meaning', field.get('field_name', field['name']))
            rule['origin'] = 'classifier'
            with locked(self.root / '.field-rules'):
                path = self.answer_path('labels.json')
                rules = read_json(path, {})
                rules[field['name']] = rule
                write_json(self.answer_path('labels.json',write=True), rules)
        if rule.get('profile_key') is not None and (not isinstance(rule['profile_key'],str) or not rule['profile_key'].strip()):
            raise Refused('FIELD_MEANING','A profile mapping names a confirmed profile key.')
        if rule.get('value_map') is not None and not isinstance(rule['value_map'],dict):
            raise Refused('FIELD_MEANING','An option mapping must be a value-to-label object.')
        role = rule.get('material_role', field.get('material_role'))
        if role is not None and (role not in ('resume','portfolio','cover_letter') or not upload_field(field)):
            raise Refused('MATERIAL_ROLE','A document role must name resume, portfolio or cover_letter on an upload control.')
        if role is None and rule.get('resume') and upload_field(field):
            rule['material_role'] = 'resume'
        rule.setdefault('scope','application')
        rule.setdefault('meaning',field['name'])
        if rule.get('disposition') not in ('draft','ask','profile') or not isinstance(rule.get('meaning'),str) or not rule['meaning'].strip():
            raise Refused('FIELD_MEANING','State this field’s meaning and disposition.')
        if rule.get('scope', 'application') not in ('person','country','employer','application'):
            raise Refused('FIELD_MEANING', 'Choose person, country, employer or application answer scope.')
        return {**field, **rule, 'human_only':bool(field.get('human_only') or rule.get('human_only'))}

    def cache_key(self, field, rec, *, personal=False):
        rule = self.field_rule(field)
        # Classification chooses a field's policy; identity must describe the
        # concrete field supplied here, including an explicitly changed scope.
        rule.update({key:field[key] for key in ('scope','meaning','profile_key') if key in field})
        scope = rule.get('scope', 'application')
        # Authorization can only become more restricted than the agent's chosen scope.
        if AUTH_FACT.search(field['name']):
            scope = 'country' if scope in ('person','country') else scope
        identity = {'person':None, 'country':self.country(rec) or rec['id'],
                    'employer':rec.get('company'), 'application':rec.get('job_key') or rec.get('url') or rec['id']}[scope]
        if AUTH_FACT.search(field['name']) and scope not in ('person','country'):
            identity = [identity,self.country(rec) or rec['id']]
        meaning = rule.get('meaning') or field.get('field_name', field['name'])
        key = rule.get('profile_key')
        version = 'personal answer' if personal else profile_node(confirmed_material(self.profile()),key) if key else self.material_digest(rec)
        return digest([meaning, scope, identity, version])

    def earlier_answers(self, limit=None):
        """The person's submitted and approved custom answers, newest first, for the drafter to reuse."""
        entries = (self.reader.json(self.answer_path('earlier.json'), {}) if self.reader is not None
                   else read_json(self.answer_path('earlier.json'), {})).get("entries", [])
        keep = [e for e in entries if isinstance(e, dict) and e.get("status") in ("submitted", "approved") and e.get("answer")]
        keep.sort(key=lambda e: str(e.get("date") or ""), reverse=True)
        return [{k: e.get(k) for k in ("type", "status", "company", "role", "question", "answer")} for e in keep[:limit if limit is not None else self.settings.get("earlier_answer_limit",15)]]

    def add_earlier_answer(self, pid, name, value, by):
        """A custom answer the person approved joins the earlier answers the drafter reuses."""
        if by not in ("phone", "web", "terminal-person") or len(str(value or "").split()) < self.threshold():
            return
        rec = self.record(pid)
        path = self.answer_path('earlier.json')
        with locked(self.root / ".answers"):
            data = read_json(path, {"entries": []})
            entries = [e for e in data.get("entries", []) if not (e.get("posting_id") == pid and e.get("question") == name)]
            entries.append({"type": "other", "status": "approved", "company": rec.get("company"), "role": rec.get("title"),
                            "date": now()[:10], "question": name, "answer": value, "posting_id": pid})
            write_json(self.answer_path('earlier.json',write=True), {'entries':entries})

    def remember_answer(self, pid, name, value, by, field=None, *, personal=True):
        if personal_control(field or {"name":name}):
            return
        rec = self.record(pid)
        if AUTH_FACT.search(name) and not self.country(rec):
            return  # An unknown country never becomes a portable authorization answer.
        field = field or next((row for row in (self.fill(pid) or {}).get("rows", []) if row["name"] == name), {"name":name})
        field = self.classify(field, self.material(rec))
        with locked(self.root / ".answers"):
            path = self.answer_path('saved.json')
            cache = read_json(path, {})
            key = self.cache_key(field, rec, personal=personal)
            if cache.get(key, {}).get("value") == "Ask me every time" and value != "Ask me every time":
                return
            rule = self.field_rule(field)
            scope = rule.get('scope', 'application')
            if AUTH_FACT.search(name) and scope == 'person': scope = 'country'
            previous = cache.get(key, {})
            keep_edit = previous.get("value") == value and previous.get("edited_at")
            cache[key] = {"value":value, "name":name, "field_name":field.get("field_name", name), "scope":scope, "meaning":rule.get("meaning") or name, "approved_at":now(),
                "posting_id":pid, "answer_source":by, "country":self.country(rec), "personal":personal or bool(keep_edit)}
            if keep_edit:
                cache[key]["edited_at"] = previous["edited_at"]
            write_json(self.answer_path('saved.json',write=True), cache)

    def answers(self):
        return [dict(row, id=key) for key, row in read_json(self.answer_path('saved.json'), {}).items()]

    def change_answer(self, key, value, by='web', scope=None, meaning=None):
        if not isinstance(value, str) or not value.strip():
            raise Refused('BAD_VALUE', 'Supply an answer or Ask me every time.')
        if scope is not None and scope not in ('person','country','employer','application'):
            raise Refused('FIELD_MEANING', 'Choose person, country, employer or application scope.')
        if meaning is not None and (not isinstance(meaning,str) or not meaning.strip()):
            raise Refused('FIELD_MEANING', 'Give this answer a meaning.')
        with locked(self.root / '.answers'):
            path = self.answer_path('saved.json')
            cache = read_json(path, {})
            if key not in cache:
                raise Refused('NOT_FOUND', 'No such saved answer.')
            row = cache.pop(key)
            rec = read_json(self.root / 'data/postings' / (slug(row.get('posting_id') or key)+'.json'),{}) or {'id':row.get('posting_id') or key,'country':row.get('country'),'company':row.get('company')}
            previous_scope = row.get('scope','application')
            previous_scope = 'person' if previous_scope == 'profile' else 'country' if previous_scope.startswith('country: ') else 'application' if previous_scope.startswith('role: ') else previous_scope
            field = {'name':row['name'], 'field_name':row.get('field_name',row['name']),
                     'scope':scope or previous_scope, 'meaning':meaning or row.get('meaning') or row['name']}
            if AUTH_FACT.search(field['name']) and field['scope']=='person':field['scope']='country'
            row.update(value=value.strip(), scope=field['scope'], meaning=field['meaning'], answer_source=by, approved_at=now(), edited_at=now(), personal=True)
            rules = read_json(self.answer_path('labels.json'), {})
            rules.setdefault(field['name'], {}).update(scope=field['scope'], meaning=field['meaning'], origin='person')
            write_json(self.answer_path('labels.json',write=True),rules)
            key = self.cache_key(field, rec, personal=True)
            cache[key] = row
            write_json(self.answer_path('saved.json',write=True), cache)
        # Any changed saved meaning or scope revokes existing application approvals.
        for record_path in (self.root / 'data/postings').glob('*.json'):
            record = read_json(record_path)
            if (record.get('ruling') or {}).get('submit_digest'):
                self.invalidate(record)
                self.save(record)
        return dict(row,id=key)

    @staticmethod
    def country(rec):
        return rec.get("country") or (rec.get("posting") or {}).get("country")

    def material_digest(self, rec=None, *, include_rules=True):
        path = self.home_path(self.settings.get("resume"))
        if not path.is_file():
            raise Refused("RESUME_REQUIRED", "Resume material is unavailable.")
        mode = self.settings.get("resume_mode")
        selected = ((rec or {}).get("materials") or {}).get("resume_pdf") or self.settings.get("resume_pdf")
        pdf = self.home_path(selected).resolve() if selected else None
        fingerprint = {"mode":mode, "path":str(pdf) if pdf else None,
                       "sha256":hashlib.sha256(pdf.read_bytes()).hexdigest() if pdf and pdf.is_file() else None}
        from application_materials import _source,_target,_source_alias,semantic_choices
        config=self.settings.get('application_materials',{})
        config_map=config if isinstance(config,dict) else {}
        materials=(rec or {}).get('materials') or {}
        evidence=materials.get('evidence') or {}
        if not isinstance(evidence,dict):raise Refused('MATERIAL_CONFIG','Application material evidence must be an object keyed by role.')
        def file_input(value):
            if not value:return None
            selected_path=_source(self.root,value)
            return dict(path=str(selected_path),sha256=hashlib.sha256(selected_path.read_bytes()).hexdigest() if selected_path.is_file() else None)
        fingerprint.update(strategy=self.settings.get('resume_strategy'),choices=semantic_choices(config),
            selection=read_json(self.root/'resume/selection.json',{}),
            files={role:file_input(materials.get(role+'_pdf') or (self.settings.get('resume_pdf') if role=='resume' else None) or
                ((config_map.get(role) or {}).get('source') if isinstance(config_map.get(role),dict) and config_map[role].get('mode')=='ready' else None))
                for role in ('resume','portfolio','cover_letter')},
            sources={role:file_input(choice.get('source')) for role,choice in config_map.items()
                     if role in ('resume','portfolio','cover_letter') and isinstance(choice,dict) and choice.get('source')},
            evidence={role:{key:value.get(key) for key in ('sha256','policy_digest')} for role,value in evidence.items()
                      if role in ('resume','portfolio','cover_letter') and isinstance(value,dict)})
        logical_sources={}
        for role,prepared in (materials.get('prepared') or {}).items():
            if role not in ('resume','portfolio','cover_letter') or not isinstance(prepared,dict):continue
            if materials.get(role+'_pdf')!=prepared.get('path'):continue
            origin=prepared.get('source_origin')
            choice=config_map.get(role,{})
            if origin=='settings.resume_pdf':logical_sources[role]=file_input(self.settings.get('resume_pdf'))
            elif origin in ('choices.'+role+'.source','settings.application_materials.'+role+'.source') and isinstance(choice,dict) and choice.get('mode')=='ready':
                logical_sources[role]=file_input(choice.get('source'))
            elif origin=='record.materials.'+role+'_pdf' and not prepared.get('generation'):
                alias=_source_alias(self.root,role,Path(prepared['path']),rec)
                if alias:logical_sources[role]=file_input(str(alias[0]))
        fingerprint['logical_sources']=logical_sources
        if rec is not None:
            from application_materials import _select_source
            fingerprint['source_policies']={role:_select_source(self,rec,role,config_map[role],config_map)[1]
                for role in ('resume','portfolio') if isinstance(config_map.get(role),dict) and
                config_map[role].get('mode')=='source-policy'}
            stage_roles=[role for role in ('resume','portfolio','cover_letter')
                         if isinstance(config_map.get(role),dict) and config_map[role].get('mode')=='source-stage']
            if stage_roles and isinstance(rec.get('id'),str) and rec['id']:
                from application_materials import stage_fingerprint
                fingerprint['source_stages']={role:stage_fingerprint(self,rec,role) for role in stage_roles}
        if any(isinstance(config_map.get(role),dict) and config_map[role].get('mode')=='generate' for role in ('resume','portfolio','cover_letter')):
            from roles import RoleCatalog
            selected_role=RoleCatalog(self.root,self.settings).get('drafter')
            fingerprint['drafter']={key:selected_role.get(key) for key in ('name','app','model','reasoning_effort','count','enabled','prompt')}
        writing = self.writing_path()
        role_material=_target(self,rec or {})
        return digest([DRAFT_CONTRACT,self.profile(), path.read_text(), fingerprint,role_material,
                       writing.read_text() if writing.is_file() else None,
                       read_json(self.answer_path('labels.json'), {}) if include_rules else None,
                       self.screening_rules(), self.workspace_scripts_digest(rec)])

    def adapter_knowledge(self, rec):
        company = self.company(rec or {})
        site = company.get('adapter') or (rec or {}).get('adapter')
        if not site:
            return None
        from site_adapters import SiteAdapters
        return SiteAdapters().describe(site, company=company.get('adapter_company'),
                                       application=(rec or {}).get('adapter_application'))

    def workspace_scripts_digest(self, rec=None):
        # The complete layered metadata, notes and composed reader are approved material.
        return digest([self.company(rec or {}), self.adapter_knowledge(rec or {}),
                       (self.root / 'rulings.md').read_text() if (self.root / 'rulings.md').is_file() else None])

    def company(self, rec):
        from workspace import company
        return company(self.root, rec)

    def login_site(self, rec):
        """The company's jobs-login site (companies.yml login, else the record's)."""
        company = self.company(rec)
        return company.get('login') if company else rec.get('login') or rec.get('site')

    def apply_origins(self, rec):
        """{origin: {site, path}}: other origins the adapter says this site's applications continue on."""
        if not (self.company(rec).get('adapter') or rec.get('adapter')):
            return {}
        return copy.deepcopy((self.adapter_knowledge(rec) or {}).get('apply_origins') or {})

    def proof_site(self, rec):
        """The jobs-login site proven for the application address.

        It is the company's login, unless the application address is on an origin the adapter registered as another
        jobs-login site (Indeed's form on smartapply.indeed.com): then that site. Sign-in still refuses a page outside
        the site's registered origin, and a write still needs that site's grant."""
        login = self.login_site(rec)
        url = (rec.get('posting') or {}).get('apply_url') or rec.get('url')
        spec = self.apply_origins(rec).get(_origin(url)) if login else None
        return spec['site'] if spec else login

    def origin_sites(self, rec, url):
        """The owned browser lease's sites for the other origins this application may continue on."""
        sites = {origin: spec['site'] for origin, spec in self.apply_origins(rec).items() if origin != _origin(url)}
        return {'origin_sites': sites} if sites else {}

    def application_destination(self, rec, url, target):
        """A step stays under this posting, or under the declared path of an origin its applications continue on."""
        if self.posting_destination(url, target):
            return True
        spec = self.apply_origins(rec).get(_origin(target))
        try:
            parsed = urlsplit(target)
        except (TypeError, ValueError):
            return False
        return bool(spec and parsed.scheme == 'https' and not parsed.username and not parsed.password and
                    parsed.path.startswith(spec['path']))

    def site_question(self, rec):
        import questions
        paths = self.question_paths()
        if not any((q.get('applies_to') or {}).get('job_site') and q.get('posting_id')==rec['id'] and q.get('status')=='open' for q in questions.list_q(paths)):
            questions.add(paths, topic='application', title='Choose this company login', question='Name the verified login you use for this company in companies.yml.', context=rec.get('url',''), posting_id=rec['id'], applies_to={'posting_id':rec['id'],'job_site':True})

    def propose(self, rec, template_id=None):
        from proposals import propose
        return propose(self,rec['id'],template_id=template_id)

    def prepare_materials(self,rec,*,roles=None):
        """Prepare configured files for this posting without creating approval."""
        if (rec.get('submission') or {}).get('attempted_at') or rec.get('status') in ('applied','under_review','interview','offer','rejected','closed'):
            raise Refused('ALREADY_ATTEMPTED','Keep historical and attempted application material unchanged.')
        if (rec.get('ruling') or {}).get('submit_digest'):
            raise Refused('APPROVAL_ACTIVE','Release the existing submission approval before preparing changed material.')
        from application_materials import prepare,choose
        before=copy.deepcopy(rec)
        inputs=copy.deepcopy(rec)
        config=read_json(self.root/'settings.json',{}).get('application_materials') or {}
        for role,old in ((inputs.get('materials') or {}).get('prepared') or {}).items():
            if role not in ('resume','portfolio','cover_letter') or not isinstance(old,dict):continue
            choice=config.get(role,{}) if isinstance(config,dict) else {}
            derived=inputs['materials'].get(role+'_pdf')==old.get('path')
            logical=old.get('source_origin') in ('settings.resume_pdf','choices.'+role+'.source','settings.application_materials.'+role+'.source')
            if derived and logical and isinstance(choice,dict) and choice.get('mode')!='generate':
                inputs['materials'].pop(role+'_pdf',None)
        receipt=prepare(self,inputs,roles=roles)
        if self.record(rec['id'])!=before:
            raise Refused('MATERIAL_CHANGED','The posting changed during preparation; retain the attempt and prepare the current record.')
        if receipt['state']!='ready':return receipt
        materials=rec.setdefault('materials',{})
        previous=copy.deepcopy(materials)
        evidence=materials.setdefault('evidence',{})
        prepared=materials.setdefault('prepared',{})
        relative=str((Path(receipt['directory'])/'receipt.json').relative_to(self.adir(rec['id']).resolve()))
        for role in receipt['files']:
            entry=choose(receipt,role)
            old=prepared.get(role,{})
            same=(old.get('sha256'),old.get('policy_digest'))==(entry['sha256'],entry['policy_digest'])
            generation=({key:copy.deepcopy(entry[key]) for key in ('draft_sha256','draft_evidence','role','role_prompt_sha256',
                'recipe','build_argv','build','latex_source','document_scope','generation_context_digest',
                'source_path','source_sha256') if key in entry}
                if entry.get('mode')=='generated' else old.get('generation') if same else None)
            materials[role+'_pdf']=entry['path']
            evidence[role]={key:entry[key] for key in ('sha256','policy_digest')}
            source_fields={key:entry.get(key) for key in ('source_origin','source_path','source_sha256')}
            if (same and entry.get('source_origin')=='record.materials.'+role+'_pdf' and
                    before.get('materials',{}).get(role+'_pdf')==old.get('path')):
                source_fields={key:old.get(key,entry.get(key)) for key in source_fields}
            prepared[role]=dict(receipt=relative,path=entry['path'],sha256=entry['sha256'],policy_digest=entry['policy_digest'],
                content_review_required=bool(entry.get('content_review_required') or generation),
                **source_fields,
                **({'generation':generation} if generation else {}))
        if materials!=previous:
            self.invalidate(rec)
            self.save(rec)
        return receipt

    def material_roles(self, rec):
        """Selected document roles are explicit record/config choices, not field labels."""
        from application_materials import ROLES
        config = self.settings.get('application_materials', {})
        if not isinstance(config, dict):
            raise Refused('MATERIAL_CONFIG','Application material choices must be an object.')
        material = rec.get('materials') or {}
        return [role for role in ROLES if material.get(role+'_pdf') or
                role == 'resume' and self.settings.get('resume_pdf') or config.get(role)]

    def verified_materials(self, rec, *, roles=None):
        """Read exact stored receipts; approved restoration cannot prepare replacements."""
        from application_materials import verify
        selected = self.material_roles(rec) if roles is None else roles
        from application_materials import _target
        current = self.record(rec['id'])
        if current.get('materials') != rec.get('materials') or _target(self,current) != _target(self,rec):
            raise Refused('MATERIAL_CHANGED','The posting or selected documents changed while preparing the form.')
        prepared = (rec.get('materials') or {}).get('prepared') or {}
        directory = self.adir(rec['id']).resolve()
        files = {}
        for role in selected:
            metadata = prepared.get(role)
            reference = metadata.get('receipt') if isinstance(metadata, dict) else None
            if not isinstance(reference, str) or Path(reference).is_absolute():
                raise Refused('MATERIAL_RECEIPT','Prepare the selected '+role+' file before using it.')
            path = directory / reference
            if not path.resolve().is_relative_to(directory) or any(part.is_symlink() for part in (path,*path.parents)):
                raise Refused('MATERIAL_RECEIPT','Material receipts must remain inside this application.')
            receipt = read_json(path, {})
            files.update(verify(self, rec, receipt, roles=[role]))
        return files

    def ensure_materials(self, rec, *, allow_prepare=True):
        roles = self.material_roles(rec)
        if not roles:
            return {}
        try:
            return self.verified_materials(rec, roles=roles)
        except Refused:
            if not allow_prepare:
                raise
        receipt = self.prepare_materials(rec, roles=roles)
        if receipt['state'] != 'ready':
            hold = receipt['holds'][0]
            raise Refused(hold['code'],hold['message'])
        return self.verified_materials(rec, roles=roles)

    def park(self, rec):
        """Close an owned, complete unapproved form while retaining its review."""
        pid = rec['id']
        fill, review = self.fill(pid), self.review(pid)
        if (rec.get('submission') or {}).get('attempted_at'):
            raise Refused('ALREADY_ATTEMPTED', 'Keep the attempted application in its existing context.')
        if any(key in (rec.get('ruling') or {}) for key in ('submit_digest', 'submit_approved_at', 'submit_approved_by')):
            raise Refused('APPROVAL_ACTIVE', 'An approved application must retain its active context until submission.')
        from review_policy import selection
        if (rec.get('status') != 'ready' or not fill or fill.get('complete') is not True or
                not fill.get('rows') or any(row.get('missing') or not row.get('verified') for row in fill['rows']) or
                (self.policy()['require_reviewer'] and selection(self.root)['enabled'] and not review.get('agent_reviewed_at')) or review.get('fill_digest') != digest(fill) or
                any(box.get('needs_apply') for box in review.get('boxes', []))):
            raise Refused('PARK_INCOMPLETE', 'Finish fill, read-back and reviewer coverage before parking this form.')
        self.active(pid)
        state = self.active_state()
        self.browser.close()  # A refused/uncertain close retains ownership.
        with locked(self.root):
            if self.active_state() != state:
                raise Refused('FORM_BUSY', 'The active context changed while closing; its ownership was retained.')
            write_json(self.active_path, {})
        return rec

    def resume_approved(self, rec, fill_digest, review_digest):
        """Reattach an exact personal decision, never create or broaden approval."""
        if not fill_digest or not review_digest:
            raise Refused('STALE_APPROVAL', 'Supply the exact approved fill and review digests.')
        return self.start(rec, approved=(fill_digest, review_digest))

    def start(self, rec, approved=None):
        pid = rec["id"]
        if self.posting_id and self.posting_id != pid:
            raise Refused("APPLICATION_CONTEXT", "This worker owns another application.")
        self._operation_pid = pid
        self.browser.posting_id = pid
        self.approved_resume = None
        if self.settings.get("application_assistance") not in (None, "Enabled"):
            raise Refused("SETUP_CHOICE_REQUIRED", "Application assistance is disabled in your settings; change that choice before filling.")
        if self.duplicate_application(rec):
            raise Refused("DUPLICATE_APPLICATION", "This application or a known variant was already attempted.")
        if rec.get("submission", {}).get("attempted_at"):
            raise Refused("SUBMISSION_UNCONFIRMED" if rec.get("status") == "submission_unconfirmed" else "ALREADY_ATTEMPTED", "An attempt is already recorded. Inspect its existing outcome; never restart it.")
        if rec.get("kind", "job") != "job" or rec.get("status") not in ("approved", "ready"):
            raise Refused("PICK_REQUIRED", "Pick a job in the inbox before filling.")
        active = self.active_state()
        if active.get("posting_id") and active["posting_id"] != pid:
            raise Refused("FORM_BUSY", "Finish or release the active application first.")
        if approved is not None:
            fill, review, ruling = self.fill(pid), self.review(pid), rec.get('ruling', {})
            if (not isinstance(approved, (tuple, list)) or len(approved) != 2 or not fill or
                    tuple(approved) != (digest(fill), digest(review)) or
                    ruling.get('submit_digest') != approved[0] or not ruling.get('submit_approved_at') or
                    ruling.get('submit_approved_by') not in PERSON_BY):
                raise Refused('STALE_APPROVAL', 'The saved fill, review or personal approval changed; review it again.')
            if fill.get('url') != ((rec.get('posting') or {}).get('apply_url') or rec.get('url')):
                raise Refused('IDENTITY_OR_PAGE', 'The selected application URL changed; review it again.')
            missing = self.gate(pid)
            if missing:
                raise Refused('GATE', '; '.join(missing))
            self.approved_resume = (*approved, copy.deepcopy(ruling))
        self.ensure_materials(rec, allow_prepare=approved is None and not (rec.get('ruling') or {}).get('submit_digest'))
        material = self.material(rec)
        url = (rec.get("posting") or {}).get("apply_url") or rec.get("url")
        company_url(url)
        account = self.settings.get("account")
        if not isinstance(self.settings.get('resume_mode'),str) or not self.settings['resume_mode'].strip():
            raise Refused('SETUP_CHOICE_REQUIRED', 'Choose your CV strategy during setup.')
        proof_site = self.proof_site(rec)
        login_site = self.login_site(rec)
        if login_site and approved is None:
            rec['login'] = rec['site'] = login_site
            self.save(rec)
        if not isinstance(account, str) or not account.strip() or not rec.get("site") or not proof_site:
            self.site_question(rec)
            raise Refused("ACCOUNT_REQUIRED", "Save your /sign-in account in settings.json and choose this company's verified login in Questions (companies.yml).")
        if active.get("handle") and (active.get("account") != account or active.get("site") != rec["site"] or active.get("proof_site", rec["site"]) != proof_site or active.get("url") != url):
            raise Refused("IDENTITY_OR_PAGE", "The chosen account, employer or application changed; release the old form first.")
        input_digest = self.material_digest(rec, include_rules=False)
        handle = active.get("handle") or "career-" + pid
        write_json(self.active_path, {"posting_id": pid, "url": url, "account": account,
                                                     "site": rec["site"], "proof_site":proof_site, "handle": handle})
        self.restoring = approved is not None
        from saved_file_fields import configuration,prepare_account
        saved=configuration(self,rec)
        if saved and saved[0]['material_role'] in self.material_roles(rec) and not all(
                callable(getattr(self.browser,method,None)) for method in ('reservation_pending','reserve_application','bind_reserved_application','load_application')):
            raise Refused('STORED_FILE_BINDING','This saved-file adapter needs an owned browser with the application reservation interface.')
        if active.get('handle') and saved and self.browser.reservation_pending(handle):
            if approved is not None:
                raise Refused('FORM_CHANGED','An approved form cannot rebuild its pending account preparation.')
            self.browser.bind_reserved_application(handle)
            prepare_account(self,rec)
            page=self.browser.load_application()
        elif active.get("handle"):
            try:
                self.browser.bind(handle)
                page = self.browser.read()
            except Refused as error:
                if error.code == 'HUMAN_SIGN_IN' and isinstance(self.browser, OpenCLIBrowser) and self.browser.state:
                    raw = self.browser._raw_read()
                    if not raw.get('dismiss_controls'):raise
                    page = self._dismiss_requested_surface(rec, raw)
                elif error.code not in ("TAB_MISSING", "SESSION_LOST", "BRIDGE_NOT_RUNNING"):
                    raise
                else:
                    self.restoring = True
                    page = self.browser.open(url, account, proof_site, handle, **self.origin_sites(rec, url))
        else:
            try:
                if approved is None and saved and saved[0]['material_role'] in self.material_roles(rec):
                    self.browser.reserve_application(url,account,proof_site,handle)
                    prepare_account(self,rec)
                    page=self.browser.load_application()
                else:
                    page = self.browser.open(url, account, proof_site, handle, **self.origin_sites(rec, url))
            except Refused as error:
                if error.code == "BROWSER_WRITES_DISABLED":
                    write_json(self.active_path, {})
                if error.code == 'HUMAN_SIGN_IN' and isinstance(self.browser, OpenCLIBrowser) and self.browser.state:
                    raw = self.browser._raw_read()
                    if not raw.get('dismiss_controls'):raise
                    page = self._dismiss_requested_surface(rec, raw)
                else:
                    raise
        journal = read_json(self.adir(pid) / "steps.json", {})
        if page.get("confirmation"):
            self.navigation_outcome(rec, page)
        if journal.get("moving"):
            raise Refused("NAVIGATION_UNCERTAIN", "The previous navigation outcome is unknown. The person must inspect the tab before continuing.")
        known = [url] + [step["url"] for step in journal.get("steps", [])]
        if not self.application_destination(rec, url, page.get("url", "")):
            raise Refused("WRONG_APPLICATION", "The saved tab left the application and its observed steps.")
        try:
            observe_display = getattr(self.browser, 'display_diagnostic', None)
            if callable(observe_display):
                observe_display()
            result = self._journey(rec, page, url, account, input_digest)
        finally:
            display = getattr(self.browser, 'last_display', None)
            if isinstance(display, dict):
                write_json(self.adir(pid) / 'browser-display.json', display)
        if approved is not None and (digest(self.fill(pid)), digest(self.review(pid))) != tuple(approved):
            raise Refused('FORM_CHANGED', 'The restored application differs from the approved preview; review it again.')
        if isinstance(display, dict):
            from browser_display import notice
            return dict(result, browser_display=display, browser_notice=notice(display))
        return result

    def _fill_page(self, rec, page, url, prefix, *, schema=None):
        pid = rec["id"]
        input_material = self.material_digest(rec, include_rules=False)
        material = self.material(rec)
        fields = self.page(page, url, prefix=prefix, allow_empty=True)
        from posting_guard import check
        text = [rec.get("title") or "", (rec.get("posting") or {}).get("description") or "", page.get("text") or ""]
        text.extend(field["name"] + "\n" + "\n".join(field.get("options", [])) for field in fields.values())
        guard = check("\n".join(text))
        if guard["flags"] and self.policy()["posting_flags"]:
            raise Refused("UNTRUSTED_POSTING", "Posting or form text targets the agent; inspect the prompt-injection flags before continuing.")
        fields = {name:{**self.classify(field, material), 'required':bool(field.get('required')),
                       **{key:field[key] for key in ('id','native_name','field_path','schema_key','schema_required','schema_binding','schema_advisory') if key in field}}
                  for name,field in fields.items()}
        selected_files = self.verified_materials(rec)
        cache = read_json(self.answer_path('saved.json'), {})
        old_country = (self.fill(pid) or {}).get("country")
        old_review = self.review(pid)
        old_boxes = {box["name"]: box for box in old_review["boxes"]}
        plan_path = self.adir(pid) / "plan.json"
        checkpoint = read_json(plan_path, {"rows": (self.fill(pid) or {}).get("rows", [])})
        if not old_review.get("agent_reviewed_at"):
            observed = {row["name"] for row in checkpoint["rows"] if row.get("step_id", "application") == self.step(page)["id"]}
            if observed - set(fields):
                raise Refused("FORM_CHANGED", "Previously observed fields disappeared before review; inspect the complete form before resuming.")
        current_material = self.material_digest(rec)
        planned = {row["name"]: row for row in checkpoint["rows"] if
                   not row.get("material_dependent", row.get("source") in ("draft", "reused")) or checkpoint.get("material_digest") == current_material}
        previous = {name: box for name, box in old_boxes.items() if box.get("source") in ("user edit", "prior edit")}
        answers = self.question_answers(pid)
        classified_rules=read_json(self.answer_path('labels.json'),{})
        rows = []
        handled = set()
        information_guard=None
        person_inputs = digest([answers, cache, old_review])
        def choice_material():
            if self.verified_materials(rec) != selected_files or self.material_digest(rec) != current_material:
                raise Refused('MATERIAL_CHANGED', 'Material or the verified source helper changed during choice planning.')
            if digest([self.question_answers(pid), read_json(self.answer_path('saved.json'), {}), self.review(pid)]) != person_inputs:
                raise Refused('PERSONAL_ANSWER_CHANGED', 'A personal answer or review changed during the source query; resume with that current choice.')
        def choice_surface(observation, target, *, selected=False):
            # Freeze every native field and page control except this field's
            # observed search results (and its selection after the native fill).
            native = self.page(observation, url, prefix=prefix, allow_empty=True)
            if observation.get('errors'):
                raise Refused('FORM_ERRORS', 'Inspect the observed form errors before choosing an answer.')
            if self.policy()['posting_flags'] and check(observation.get('text') or '')['flags']:
                raise Refused('UNTRUSTED_POSTING', 'Inspect changed form text before selecting a source answer.')
            envelope = copy.deepcopy({k:v for k,v in observation.items() if k not in ('fields','site_fields','text')})
            stable = copy.deepcopy(native)
            # The reader overlays these persisted meanings on its next read.
            # Bind only known missing additions; present observations still
            # participate verbatim in the whole native contract comparison.
            for item in stable.values():
                rule = classified_rules.get(item.get('field_name', item['name']), {})
                for key in ('scope','meaning','profile_key','disposition','resume','material_role','subject','value_map'):
                    if key not in item and key in rule:
                        item[key] = copy.deepcopy(rule[key])
            if target not in stable:
                raise Refused('FORM_CHANGED', 'The searchable field disappeared.')
            def project(item):
                item.pop('options', None)
                widget = item.get('choice') or {}
                item['choice'] = {k:v for k,v in widget.items() if k not in
                                  ('search','query','expanded','live','loading','ready','inspected')}
                if selected:
                    item.pop('value', None)
                    item.pop('choice_identity', None)
                    item['choice'].pop('selected_key', None)
                    item['choice'].pop('selection_known', None)
            project(stable[target])
            for item in envelope.get('safety_fields', []):
                if isinstance(item,dict) and digest(item.get('selector')) == digest(native[target].get('selector')):
                    project(item)
            return digest([envelope,stable])
        def information_surface(observation):
            self.page(observation,url,prefix=prefix,allow_empty=True)
            if observation.get('errors'):
                raise Refused('FORM_ERRORS','Inspect form errors before applying a source write policy.')
            if self.policy()['posting_flags'] and check(observation.get('text') or '')['flags']:
                raise Refused('UNTRUSTED_POSTING','The current form text changed to an untrusted instruction.')
            stable=copy.deepcopy(observation)
            for item in stable.get('fields',[]):
                key=(prefix+' / ' if prefix else '')+item['name']
                rule=classified_rules.get(key,{})
                for semantic in ('scope','meaning','profile_key','disposition','resume','material_role','subject','value_map'):
                    if semantic not in item and semantic in rule:item[semantic]=copy.deepcopy(rule[semantic])
            return digest(stable)
        def information_context(lease,record_digest):
            choice_material()
            if digest(self.record(pid))!=record_digest:
                raise Refused('MATERIAL_CHANGED','The current application changed during source policy planning.')
            if any((getattr(self.browser,'state',None) or {}).get(key)!=value for key,value in lease.items()):
                raise Refused('IDENTITY_OR_PAGE','The owned browser lease changed during source policy planning.')
        def information_fresh(before,lease,record_digest,reader=None):
            information_context(lease,record_digest)
            fresh=(reader if reader is not None else self.browser).read()
            if schema:fresh=schema.observe(fresh)
            if information_surface(fresh)!=before:
                raise Refused('FORM_CHANGED','The complete current page changed during source policy planning.')
            information_context(lease,record_digest)
            return fresh
        def information_view(lease,record_digest):
            view,_=self.browser._lease_view()
            if any(view.state.get(key)!=value for key,value in lease.items()):
                raise Refused('IDENTITY_OR_PAGE','The captured writer differs from the frozen information lease.')
            # An instance-bound command must follow the captured view too.
            command=getattr(view,'_command',None)
            if getattr(command,'__self__',None) is self.browser:
                view._command=command.__func__.__get__(view,type(view))
            information_context(lease,record_digest)
            return view
        def information_written(before,native,wanted,spec=None):
            expected=copy.deepcopy(before)
            if sum(item.get('selector')==native.get('selector') for item in expected['fields'])!=1:
                raise Refused('ADAPTER_INFORMATION_CONTRACT','One exact native field must own the plaintext effect.')
            target=next(item for item in expected['fields'] if item['name']==native['name'])
            target['value']=wanted
            for item in expected.get('safety_fields',[]):
                if isinstance(item,dict) and item.get('selector')==native.get('selector'):
                    if 'value' not in item or item['value']!=native['value']:
                        raise Refused('ADAPTER_INFORMATION_CONTRACT','The exact native safety mirror must retain the observed plaintext value.')
                    item['value']=wanted
            if spec is not None:
                # The helper already proved this one source container owns
                # the target. Its other facts and references stay frozen.
                mirrors=[item for item in expected.get('site_fields',[]) if isinstance(item,dict) and item.get('aid')==spec['aid']]
                if len(mirrors)!=1:
                    raise Refused('ADAPTER_INFORMATION_CONTRACT','The source policy needs one exact owned plaintext readback mirror.')
            else:
                # Mixed ordinary text writes may update only literal observed
                # locator mirrors, never labels, inferred IDs or nth matches.
                def refers(ref):
                    locator=native.get('selector')
                    if ref==locator:return True
                    if not isinstance(ref,dict) or ref.get('nth') is not None:return False
                    if isinstance(locator,str):return ref.get('sel')==locator and ref.get('roots',[])==[]
                    return (isinstance(locator,dict) and ref.get('sel')==locator.get('selector') and
                            ref.get('roots')==locator.get('roots'))
                mirrors=[]
                for item in expected.get('site_fields',[]):
                    if not isinstance(item,dict):continue
                    refs=list((item.get('refs') or {}).values())
                    if item.get('selector') is not None:refs.append(item['selector'])
                    refs=[ref for ref in refs if ref is not None]
                    if any(refers(ref) for ref in refs):
                        if not all(refers(ref) for ref in refs):
                            raise Refused('ADAPTER_INFORMATION_UNSUPPORTED','Mixed source mirrors must identify only this exact native plaintext field.')
                        mirrors.append(item)
            for item in mirrors:
                if 'value' not in item or item['value']!=native['value']:
                    raise Refused('ADAPTER_INFORMATION_CONTRACT','An owned source mirror must retain the exact observed plaintext value.')
                item['value']=wanted
            return information_surface(expected)
        for name, field in fields.items():
            required=bool(field.get('required') or field.get('schema_required'))
            draft_attempted = False
            draft_note = None
            answer_name = field.get("field_name", name)
            if personal_control(field) and not field.get("human_completed"):
                raise Refused("SENSITIVE_FIELD", f"The person must handle {name}.")
            key = field.get('profile_key') if field.get('disposition') == 'profile' else None
            value = profile_value(material['profile'], key) if key else None
            node = profile_node(material['profile'], key) if key else None
            if isinstance(node,dict) and ((node.get('country') and node['country'] != self.country(rec)) or
                    (node.get('role_url') and node['role_url'] != ((rec.get('posting') or {}).get('apply_url') or rec.get('url')))):
                value = None
            chosen_rule = self.field_rule(field)
            explicit_mapping = chosen_rule.get('origin') != 'classifier' and chosen_rule.get('disposition') in ('ask', 'profile')
            cached = cache.get(self.cache_key(field, rec, personal=True)) or cache.get(self.cache_key(field, rec))
            prior = previous.get(name) if not AUTH_FACT.search(name) or old_country == self.country(rec) else None
            person_value=(normalize(name) in answers and answers[normalize(name)] is not None or
                          cached and (cached.get('personal') or cached.get('value')=='Ask me every time') or
                          prior and prior.get('options',[])==field.get('options',[]) or field.get('human_completed'))
            chosen_file=field.get('material_role') in selected_files
            use_adapter=not (explicit_mapping or person_value or chosen_file or upload_field(field) and field.get('material_role'))
            resolver=(material.get('site_knowledge') or {}).get('field_resolver') or {}
            if resolver.get('version')==2 and (prior or cached or isinstance(field.get('value_map'),dict) and field['value_map'] and
                    field['value_map']!=classified_rules.get(name,{}).get('value_map')):
                use_adapter=False
            information_call=use_adapter and resolver.get('version')==2
            information_freeze=None
            if information_call:
                choice_material()
                lease={key:(getattr(self.browser,'state',None) or {}).get(key) for key in ('handle','tab','account','site','context','origin','purpose','posting_id')}
                information_freeze=(information_surface(page),lease,digest(self.record(pid)))
            claimed=self.adapter_claims(field,page,material) if use_adapter else False
            resolved = self.adapter_answer(rec, field, page, material, cache) if use_adapter and (claimed is True or claimed is None and (value is None or information_call)) else {'matched': False}
            if information_call:
                page=information_fresh(*information_freeze)
            adapter_value = resolved['matched'] and not resolved.get('missing')
            if adapter_value:
                value, key = resolved['value'], 'adapter data'
            elif resolved['matched'] and resolved.get('missing'):
                value = None
                field = dict(field, disposition='ask')
                draft_note = str(resolved['missing']) if isinstance(resolved['missing'], str) else None
            if chosen_file:
                value, key = selected_files[field['material_role']]['path'], field['material_role']
            elif field.get('material_role') and upload_field(field):
                if required:
                    raise Refused('UPLOAD_REQUIRED','Choose the required '+field['material_role']+' file before filling.')
                value, key = '', 'empty upload'
            elif field.get('write', {}).get('command') == 'upload':
                if value is not None:
                    if not isinstance(value,str) or not Path(value).expanduser().is_file():
                        raise Refused('UPLOAD_REQUIRED', 'Choose a readable file for '+name)
                    value = str(Path(value).expanduser().resolve())
                elif required:
                    raise Refused('UPLOAD_REQUIRED', 'Choose the required upload in your workspace.')
                else:
                    value, key = '', 'empty upload'
            classifier_rule=classified_rules.get(name,{})
            classifier_map=(classifier_rule.get('origin')=='classifier' and field.get('value_map')==classifier_rule.get('value_map'))
            if key and isinstance(field.get('value_map'),dict) and not chosen_file and not (adapter_value and classifier_map):
                value = field['value_map'].get(str(value),value)
            if AUTH_FACT.search(name) and not self.country(rec):
                value = None
            if field.get("human_completed"):
                value, key = field["value"], "personal action completed"
            ask_each_job = cached and cached.get("value") == "Ask me every time"
            if ask_each_job:
                value = None
            evidence = []
            source = 'adapter data' if adapter_value else "profile" if key else "draft"
            guidance = None
            if normalize(name) in answers and answers[normalize(name)] is not None:
                value, source = answers[normalize(name)], "person answer"
            if source == "person answer" and free_text(field) and motivation_question(field):
                # A reply in Questions is read, never pasted: for a drafted answer it is guidance for the drafter.
                guidance = None if instruction_only(value) else value
                value, source = None, "draft"
            if prior and prior.get("options", []) == field.get("options", []):
                value, source = prior["value"], "prior edit"
            if value is None and cached and not ask_each_job:
                value, source = cached["value"], "reused"
            prior_plan = planned.get(name) if not AUTH_FACT.search(name) or old_country == self.country(rec) else None
            if value is None and not ask_each_job and prior_plan and prior_plan.get("source") not in ("profile", "empty optional"):
                value = None if prior_plan.get("missing") else prior_plan["value"]
                source, evidence = prior_plan["source"], prior_plan.get("evidence", [])
            if cached and cached.get("personal") and not ask_each_job:
                value, source, evidence = cached["value"], "reused", []
            source_information=None
            retained_unexplained=False
            packet=resolved.get('write_policy')
            if information_call and packet is not None:
                spec=packet['spec']
                post_browser=self.browser
                native_name=field.get('field_name',name)
                native=next(item for item in page['fields'] if item['name']==native_name)
                source_information=dict(version=2,response=copy.deepcopy(resolved),native_before=copy.deepcopy(native),
                                        native_after=copy.deepcopy(native),material_digest=current_material)
                retained_nonblank=spec.get('only_if_empty') and isinstance(native.get('value'),str) and bool(native['value'].strip())
                if resolved.get('missing'):
                    # A technical checkpoint cannot confirm a newly missing source fact.
                    value=None
                    field=dict(field,disposition='ask')
                    source='missing'
                if not resolved.get('missing') or retained_nonblank:
                    if (spec.get('cascade') or native.get('type') not in ('text','textarea','email','tel','url','search') or
                            set(native.get('write',{}))!={'command'} or native['write']['command']!='fill' or
                            native.get('options') or native.get('choice') or not isinstance(native.get('value'),str)):
                        raise Refused('ADAPTER_INFORMATION_UNSUPPORTED','This source policy needs an unproved native writer; no flat fallback is permitted.')
                    page=information_fresh(*information_freeze)
                    native=next(item for item in page['fields'] if item['name']==native_name)
                    desired=value
                    if isinstance(desired,bool):desired='Yes' if desired else 'No'
                    elif isinstance(desired,(int,float)):desired=str(desired)
                    if not isinstance(desired,str) and not retained_nonblank:
                        raise Refused('ADAPTER_INFORMATION_UNSUPPORTED','The source plaintext policy needs a scalar wanted value.')
                    if spec.get('only_if_empty') and native['value'].strip():
                        value=native['value']
                        retained_unexplained=bool(resolved.get('missing')) or not compare_value(value,desired,native.get('compare'))
                        if retained_unexplained:
                            field=dict(field,disposition='ask')
                            source='retained native value (unexplained)'
                            draft_note='The source preserves this existing value, which does not match its known wanted answer.'
                        else:source='adapter data'
                    else:
                        expected=information_written(page,native,desired,spec)
                        if spec.get('only_if_empty'):
                            receipt=self.browser.fill(native_name,desired,native['type'],only_if_empty=True)
                            if (not isinstance(receipt,dict) or receipt.get('verified') is not True or
                                    receipt.get('locator')!=native.get('selector') or receipt.get('type')!=native['type'] or
                                    receipt.get('value')!=desired):
                                raise Refused('READBACK_MISMATCH','The conditional write needs its exact verified native receipt; no action was retried.')
                            source_information['write_receipt']=copy.deepcopy(receipt)
                        else:
                            post_browser=information_view(information_freeze[1],information_freeze[2])
                            post_browser.fill(native_name,desired,native['type'])
                        fresh=information_fresh(expected,information_freeze[1],information_freeze[2],post_browser)
                        actual=next((item for item in fresh['fields'] if item['name']==native_name),None)
                        if actual is None or not compare_value(actual.get('value'),desired,native.get('compare')):
                            raise Refused('READBACK_MISMATCH','The source policy write did not produce its known wanted value.')
                        if personal_control(actual) and not actual.get('human_completed'):
                            raise Refused('SENSITIVE_FIELD','The current field now requires personal handling.')
                        value=actual['value'];page=fresh
                    source_information['native_after']=copy.deepcopy(next(item for item in page['fields'] if item['name']==native_name))
                    handled.add(name)
                information_guard=(information_surface(page),information_freeze[1],information_freeze[2],post_browser)
            source_choice = None
            choice_data = resolved.get('choice')
            resolver = (material.get('site_knowledge') or {}).get('field_resolver') or {}
            observed_map = isinstance(field.get('value_map'),dict) and bool(field['value_map']) and not classifier_map
            if (choice_data is not None and resolver.get('enabled', True) and resolver.get('choice_resolver') and
                    use_adapter and not prior and not observed_map and not (AUTH_FACT.search(name) and not self.country(rec)) and
                    isinstance(choice_data,dict) and isinstance(choice_data.get('source_decision'),dict) and
                    choice_data['source_decision'].get('value') not in (None,'') and
                    not any(k in choice_data['source_decision'] for k in ('needs','blank')) and
                    not choice_data['source_decision'].get('confirm')):
                if (not isinstance(choice_data,dict) or type(choice_data.get('version')) is not int or choice_data['version'] != 1 or
                        not isinstance(choice_data.get('source_decision'),dict)):
                    raise Refused('ADAPTER_CHOICE_RECEIPT', 'The source choice needs its complete versioned decision.')
                raw = choice_data['source_decision']
                native_name = field.get('field_name', name)
                native = next((f for f in page['fields'] if f['name'] == native_name), None)
                if (native is None or not isinstance(native.get('selector'),str) or not native['selector'] or
                        native.get('write',{}).get('command') not in ('inspect-choice','select','check')):
                    raise Refused('ADAPTER_CHOICE_CONTRACT', 'This source choice needs a supported exact current native selection control.')
                query = choice_data.get('query')
                searching = native.get('choice',{}).get('requires_search')
                choice_material()
                lease_keys = ('handle','tab','account','site','context','origin','purpose','posting_id')
                lease = {k:(getattr(self.browser,'state',None) or {}).get(k) for k in lease_keys}
                if searching:
                    if (page.get('planning') or not isinstance(self.browser,OpenCLIBrowser) or
                            native.get('write',{}).get('command') != 'inspect-choice' or
                            not isinstance(native.get('choice',{}).get('search_selector'),str) or
                            not isinstance(query,str) or not query.strip()):
                        raise Refused('ADAPTER_CHOICE_CONTRACT', 'Search requires an owned live native choice and an explicit source query.')
                    before = choice_surface(page, name)
                    self.search_choice(rec, native_name, query)
                    fresh = self.browser.read()
                    if schema:fresh = schema.observe(fresh)
                    if choice_surface(fresh, name) != before:
                        raise Refused('FORM_CHANGED', 'Only this field\'s search results may change during a source query.')
                    page = fresh
                    native = next(f for f in page['fields'] if f['name'] == native_name)
                elif query:
                    raise Refused('ADAPTER_CHOICE_CONTRACT', 'A source query without an observed searchable control is pending.')
                if any((getattr(self.browser,'state',None) or {}).get(k) != v for k,v in lease.items()):
                    raise Refused('IDENTITY_OR_PAGE', 'The owned browser lease changed during the source query.')
                choice_material()
                chosen = self.adapter_answer(rec, native, page, material, cache, choice=True)
                if (not chosen['matched'] or chosen.get('missing') or not isinstance(chosen.get('value'),str) or
                        chosen['value'] not in native.get('options',[]) or
                        digest(chosen.get('source_decision')) != digest(raw)):
                    raise Refused('ADAPTER_CHOICE_REQUIRED', 'The fresh source matcher did not prove one exact current option and the same decision.')
                if searching:
                    fresh = self.browser.read()
                    if schema:fresh = schema.observe(fresh)
                    self.page(fresh, url, prefix=prefix, allow_empty=True)
                    if digest(fresh) != digest(page):
                        raise Refused('FORM_CHANGED', 'The current page changed while the source matcher was computing its choice.')
                    page = fresh
                    native = next(f for f in page['fields'] if f['name'] == native_name)
                choice_material()
                if any((getattr(self.browser,'state',None) or {}).get(k) != v for k,v in lease.items()):
                    raise Refused('IDENTITY_OR_PAGE', 'The browser lease changed before native selection.')
                if searching:
                    before = choice_surface(page, name, selected=True)
                    view, _ = self.browser._lease_view()
                    view.fill(native_name, chosen['value'], native['type'])
                    fresh = view.read()
                    if schema:fresh = schema.observe(fresh)
                    if choice_surface(fresh, name, selected=True) != before:
                        raise Refused('FORM_CHANGED', 'Other fields or controls changed during the native selection.')
                    page = fresh
                    native = next(f for f in page['fields'] if f['name'] == native_name)
                    if native['value'] != chosen['value'] or native.get('choice',{}).get('search'):
                        raise Refused('READBACK_MISMATCH', 'The native choice must be selected with its search buffer cleared.')
                    handled.add(name)
                field = dict(field, **{k:v for k,v in native.items() if k not in
                             ('name','field_name','visible_name','scope','meaning','profile_key','disposition','value_map')})
                fields[name] = field
                value, key, source = chosen['value'], 'adapter data', 'adapter data'
                source_choice = dict(version=1, decision=copy.deepcopy(choice_data), result=copy.deepcopy(chosen),
                                     options=copy.deepcopy(native['options']), material_digest=current_material)
            # Propose, never ask: a motivation answer the last plan left missing is drafted again.
            retry_contract = bool(prior_plan and prior_plan.get('missing') and field.get('disposition') == 'draft')
            if value is None and (prior_plan is None or retry_contract) and key is None and not ask_each_job and field.get('disposition') == 'draft':
                # The drafter writes from the material, never from text already typed in the live form.
                blank = {k: v for k, v in field.items() if k != "value"}
                draft = self.agents.task("drafter", dict(material, field=blank, **({"guidance": guidance} if guidance else {})))
                draft_attempted = True
                source = 'draft'
                if self.policy()['grounding'] and not draft_supported(draft,material,field) and mixed_evidence(draft,material,field):
                    draft = self.agents.task('drafter', dict(material, field=blank, revision={
                        'draft':draft, 'reason':'Attribute every claim to person or role, using exact excerpts from that source. Return ordered claims composing value. Do not add personal facts.'}))
                value, evidence = draft.get("value"), draft.get("evidence") or []
                if self.policy()['grounding'] and value and not draft_supported(draft,material,field):
                    value, evidence = None, []
                    draft_note = 'Claims need exact supporting quotes from their source.'
                elif value and draft.get('claims'):
                    evidence = [q for claim in draft['claims'] for q in claim['evidence']]
            phone_country_missing = False
            if value is None and not required and field.get('disposition') != 'ask' and (field.get('options') or field.get('write',{}).get('command') == 'type'):
                value, source = field.get('value', ''), 'existing optional'
            if (field.get('write') or {}).get('command') == 'toggle-options' and value is not None:
                from field_policy import multiselect_value
                try:
                    value = multiselect_value(value, field.get('options', []))
                except Refused:
                    value = None
            if isinstance(value, (datetime.date, datetime.datetime)):
                value = value.isoformat()
            elif isinstance(value, bool):
                value = "Yes" if value else "No"
            elif isinstance(value, (int, float)):
                value = str(value)
            elif value is not None and not isinstance(value, str):
                raise Refused("PROFILE_VALUE", "A field needs a scalar confirmed value, not profile metadata.")
            missing = value is None or (required and isinstance(value, str) and not value.strip())
            if missing:
                value, source = "", "missing" if required or phone_country_missing else "empty optional"
            if (field.get("write") or {}).get("command") != "toggle-options" and field.get("options") and value not in field["options"] and not (missing and required):
                if not (value == "" and not required):
                    node = ((material["profile"].get("standard_answers") or {}).get(answer_name)
                            if key and key.startswith("standard_answers.") else profile_node(material["profile"], key) if key else None)
                    alternatives = node.get("alternatives", []) if isinstance(node, dict) else []
                    matches = [option for option in field["options"] if normalize(option) == normalize(value)]
                    if not matches:
                        matches = [option for option in field["options"] if normalize(option) in {normalize(alt) for alt in alternatives}]
                    if len(matches) == 1:
                        value = matches[0]
                        missing = False
                    else:
                        value, source, missing = "", "missing", True
            if chosen_file and value != selected_files[field['material_role']]['path']:
                raise Refused('MATERIAL_SELECTION_CHANGED','The field answer differs from the selected prepared document; review the document choice first.')
            row = {"name": name, "label": field.get("visible_name") or field.get("field_name",name), "type": field.get("type", "text"),
                   **{key: field[key] for key in ('id', 'aid','native_name','field_path') if key in field},
                   "required": bool(field.get("required")), "options": field.get("options", []),
                   **{key:field.get(key) for key in ("write","compare","scope","meaning","profile_key","disposition","resume","material_role","subject")},
                   "value": value, "source": source, "custom": not bool(key), "evidence": evidence, **({"draft_note": draft_note} if draft_note else {}),
                   "section":field.get("section", ""), "context":field.get("context", ""), "material_dependent":draft_attempted or source in ("draft", 'adapter data') or bool(source == "reused" and cached and not cached.get("personal")), "human_completed":bool(field.get("human_completed")), "missing": missing and (required or source == "missing" or field.get("disposition") == "ask")}
            row.update({key:field[key] for key in ('schema_key','schema_required','schema_binding','schema_advisory') if key in field})
            if 'choice_identity' in field:
                row['choice_identity'] = copy.deepcopy(field['choice_identity'])
            if source_choice is not None:
                row.update(source_decision=copy.deepcopy(choice_data['source_decision']), source_choice=source_choice)
            if source_information is not None:
                row.update(source_information=source_information,wanted=copy.deepcopy(packet['spec']['value']),material_dependent=True)
                if retained_unexplained:
                    row.update(value=value,missing=True,profile_key=None,source='retained native value (unexplained)')
            if draft_attempted:row['draft_contract'] = DRAFT_CONTRACT
            elif prior_plan and prior_plan.get('draft_contract'):row['draft_contract'] = prior_plan['draft_contract']
            row["step_id"] = self.step(page)["id"]
            row['intentional_empty'] = bool(prior and prior.get('intentional_empty') and not required and value == '')
            if prefix:
                row.update(field_name=answer_name)
            rows.append(row)
            planned[name] = row
            write_json(plan_path, {"rows": list(planned.values()), "material_digest":current_material})
        if self.verified_materials(rec) != selected_files or input_material != self.material_digest(rec, include_rules=False):
            raise Refused('MATERIAL_CHANGED','Prepared documents changed while planning the field values.')
        for row in rows:
            if row['name'] in handled:
                continue
            empty_choice = (row.get('write') or {}).get('command') not in ('toggle-options','inspect-choice') and row.get("options") and row["value"] == "" and not row["required"]
            if not row.get("missing") and not row.get("human_completed") and row.get("source") != "existing optional" and not empty_choice and (not upload_field(row) or row["value"]):
                if information_guard is not None:
                    page=information_fresh(*information_guard)
                    native_name=row.get('field_name',row['name'])
                    native=next(item for item in page['fields'] if item['name']==native_name)
                    if (native.get('type') not in ('text','textarea','email','tel','url','search') or
                            native.get('write')!={'command':'fill'} or native.get('options') or native.get('choice') or
                            not isinstance(native.get('value'),str) or not isinstance(row['value'],str)):
                        raise Refused('ADAPTER_INFORMATION_UNSUPPORTED','Mixed writes alongside source information need one exact plaintext fill; no compound action was dispatched.')
                    expected=information_written(page,native,row['value'])
                    view=information_view(information_guard[1],information_guard[2])
                    view.fill(native_name,row['value'],row['type'])
                    page=information_fresh(expected,information_guard[1],information_guard[2],view)
                    information_guard=(expected,information_guard[1],information_guard[2],view)
                    continue
                if upload_field(row):
                    role = row.get('material_role')
                    if role:
                        fresh = self.verified_materials(rec, roles=[role])[role]
                        if fresh['path'] != row['value']:
                            raise Refused('MATERIAL_CHANGED','The selected document changed before uploading.')
                    row["upload_name"] = Path(row["value"]).name
                    row["upload_sha256"] = hashlib.sha256(Path(row["value"]).read_bytes()).hexdigest()
                receipt = self.browser.fill(row.get("field_name", row["name"]), row["value"], row["type"])
                if upload_field(row):
                    if fields[row['name']].get('saved_file'):
                        from saved_file_fields import verify_result
                        row['stored_file']=verify_result(self,rec,row,receipt)
                    elif receipt != {"name": row["upload_name"], "sha256": row["upload_sha256"]}:
                        raise Refused("UPLOAD_RECEIPT", "The bridge must confirm the exact uploaded filename and bytes.")
                if upload_field(row):
                    rel = self.artifact(pid, f"uploads/{row['upload_sha256'][:16]}-{row['upload_name']}")
                    target = self.adir(pid) / 'uploads' / Path(rel).name
                    target.parent.mkdir(parents=True,exist_ok=True)
                    raw = Path(row['value']).read_bytes()
                    if hashlib.sha256(raw).hexdigest() != row['upload_sha256']:
                        raise Refused('UPLOAD_RECEIPT','The upload changed before its preview copy was saved.')
                    target.write_bytes(raw)
                    row['file_link'] = rel
        if information_guard is not None:after=information_fresh(*information_guard)
        else:
            after = self.browser.read()
            if schema:after=schema.observe(after)
        current = self.page(after, url, prefix=prefix, allow_empty=True)
        for row in rows:
            actual = current.get(row['name'], {}).get('value')
            if row.get('compare', {}).get('mode') != 'exact' and compare_value(actual,row['value'],row.get('compare')):
                row['value'] = actual
        self.verify(rows, current)
        if current_material != self.material_digest(rec):
            raise Refused('MATERIAL_CHANGED','Your material or field interpretations changed during this fill. Resume before approving.')
        if information_guard is not None:information_context(information_guard[1],information_guard[2])
        write_json(plan_path, {'rows':list(planned.values()), 'material_digest':current_material})
        return rows, after

    @staticmethod
    def step(page):
        raw = page.get("step") or {"id":"application", "label":"Application"}
        if not isinstance(raw.get("id"), str) or not raw["id"] or not isinstance(raw.get("label"), str):
            raise Refused("STEP_CONTRACT", "A form step needs a stable identity and label.")
        return raw

    @staticmethod
    def posting_destination(origin, target):
        """A step remains under this posting, never merely on a shared ATS host."""
        try:
            same_origin = company_url(origin) == company_url(target)
        except Refused:
            return False
        if not same_origin:
            return False
        def path(url):
            value = urlsplit(url)
            base = value.path.rstrip("/")
            query = [(k, v) for k, v in parse_qsl(value.query) if not k.startswith("utm_") and k not in ("source", "ref")]
            return base, dict(query)
        base, query = path(origin)
        actual, changed = path(target)
        navigation_keys = {"step", "page", "stage"}
        if any(key not in query and key not in navigation_keys for key in changed):
            return False
        return bool(base and (actual == base or actual.startswith(base + "/")) and
                    all(changed.get(key) == value for key, value in query.items()))

    def navigation_outcome(self, rec, page):
        path = self.adir(rec["id"]) / "steps.json"
        journal = read_json(path, {})
        outside = not self.application_destination(rec, (rec.get("posting") or {}).get("apply_url") or rec.get("url"), page.get("url", ""))
        if outside and not journal.get("moving"):
            journal["moving"] = {"name":"Unresolved navigation", "url":page.get("url")}
        if journal.get("moving") or page.get("confirmation"):
            journal.setdefault("outcomes", []).append({"at":now(),"url":page.get("url"),"heading":page.get("heading"),"confirmation":page.get("confirmation")})
            if journal.get("moving") and not page.get("confirmation") and self.application_destination(rec, (rec.get("posting") or {}).get("apply_url") or rec.get("url"), page.get("url", "")):
                journal.update(moving=None, observed_destination=self.step(page))
            write_json(path, journal)
        if page.get("confirmation"):
            rec = self.record(rec["id"])
            rec.setdefault("submission", {}).setdefault("attempted_at", now())
            write_json(self.adir(rec["id"]) / "submit-intent.json", rec["submission"])
            rec["status"] = "submission_unconfirmed"
            self.save(rec)
            raise Refused("SUBMISSION_UNCONFIRMED", "A navigation reached a confirmation. Inspect the recorded outcome; do not repeat the transition.")

    def entry_profile(self, rec, page, bindings, material, prefix=None):
        """Project explicit person mappings into this invocation's entry snapshot only."""
        profile = copy.deepcopy(material['profile'])
        if not isinstance(bindings, dict) or not isinstance(bindings.get('groups'), list):
            raise Refused('ENTRY_PLAN_HOLD', 'The entry adapter returned no current group bindings.')
        labels = read_json(self.answer_path('labels.json'), {})
        answers = self.question_answers(rec['id'])
        fields = {digest(field['selector']): field for field in page['fields']}
        groups = list(bindings['groups'])
        # Missing-fact receipts can describe a current field even when the
        # adapter withheld its complete plan. Honor a person mapping before
        # asking for the adapter's default source fact, then resolve again.
        for hold in bindings.get('holds', []):
            if not isinstance(hold, dict) or hold.get('code') not in ('ADAPTER_ENTRY_FACT_REQUIRED', 'ADAPTER_ENTRY_BRANCH_MISMATCH'):
                continue
            binding = hold.get('binding')
            if (not isinstance(binding, dict) or not isinstance(hold.get('item_index'), int) or
                    isinstance(hold['item_index'], bool) or hold['item_index'] < 0):
                continue
            source = str(hold.get('profile_path')) + '.' + str(hold['item_index']) + '.' + str(binding.get('item_path'))
            if hold.get('profile_key') != source:
                continue  # A missing branch fact is not the dependent field's answer.
            field = fields.get(digest(binding.get('selector')))
            group = next((g for g in page.get('repeaters', []) if g.get('selector') == hold.get('group_selector')), None)
            entry = next((e for e in (group or {}).get('entries', []) if e.get('selector') == hold.get('entry_selector')), None)
            controls = [p.get('selector') for p in (field or {}).get('write', {}).get('parts', [])] or [
                ((field or {}).get('choice') or {}).get('search_selector') or (field or {}).get('selector')]
            if field is None or entry is None or not set(map(digest, controls)) <= set(map(digest, entry.get('field_selectors', []))):
                continue
            groups.append(dict(profile_path=hold['profile_path'], entries=[dict(item_index=hold['item_index'], fields=[binding])]))
        selected = {}
        for group in groups:
            for entry in group.get('entries', []):
                for binding in entry.get('fields', []):
                    field = fields.get(digest(binding.get('selector')))
                    if field is None:
                        continue  # The pure planner reports incomplete native coverage.
                    key = group['profile_path'] + '.' + str(entry['item_index']) + '.' + binding['item_path']
                    name = prefix + ' / ' + field['name'] if prefix else field['name']
                    rule = labels.get(name, labels.get(field['name'], {}))
                    if rule.get('origin') == 'classifier':
                        rule = {}
                    if rule.get('human_only'):
                        field['human_only'] = True
                    answer = answers.get(normalize(name), answers.get(normalize(field['name'])))
                    if answer is not None:
                        value = answer
                        if field.get('type') == 'checkbox' and value in ('Yes', 'No'):
                            value = value == 'Yes'
                    elif rule.get('disposition') == 'ask':
                        import questions
                        paths = self.question_paths()
                        if not any(q.get('status') == 'open' and q.get('posting_id') == rec['id'] and
                                   (q.get('applies_to') or {}).get('entry_field') == name for q in questions.list_q(paths)):
                            questions.add(paths, topic='application', title=name,
                                question='What should this application use for ' + name + '?', posting_id=rec['id'],
                                kind='yesno' if field.get('type') == 'checkbox' else 'text',
                                applies_to={'posting_id': rec['id'], 'entry_field': name, 'form_question': name})
                        raise Refused('ENTRY_PLAN_HOLD', 'Answer your explicitly reserved entry field before filling: ' + field['name'])
                    elif rule.get('profile_key'):
                        key = rule['profile_key']
                        value = profile_value(material['profile'], key)
                        if value is None:
                            raise Refused('ENTRY_PLAN_HOLD', 'Your chosen profile entry value is missing: ' + key)
                    else:
                        selected[digest(field['selector'])] = key
                        continue
                    selected[digest(field['selector'])] = key
                    source = group['profile_path'] + '.' + str(entry['item_index']) + '.' + binding['item_path']
                    node = profile
                    parts = source.split('.')
                    try:
                        for part in parts[:-1]:
                            node = node[int(part)] if isinstance(node, list) else node[part]
                        last = int(parts[-1]) if isinstance(node, list) else parts[-1]
                        prior = node[last] if isinstance(node, list) else node.get(last)
                        if isinstance(prior, dict) and 'value' in prior:
                            node[last]['value'] = value
                        else:
                            node[last] = value
                    except (KeyError, IndexError, ValueError, TypeError) as error:
                        raise Refused('ENTRY_PLAN_HOLD', 'The chosen entry value has no declared profile destination.') from error
        return profile, selected

    def ask_entry_holds(self, rec, page, holds):
        """Ask only for source-declared missing facts, without performing an action."""
        import questions
        paths = self.question_paths()
        existing = questions.list_q(paths)
        profile = self.profile()
        for hold in holds:
            if not isinstance(hold, dict) or hold.get('code') != 'ADAPTER_ENTRY_FACT_REQUIRED':
                continue
            key = hold.get('profile_key')
            if not isinstance(key, str) or '.' not in key or not isinstance(profile_node(profile, key.rsplit('.', 1)[0]), dict):
                continue
            if any(q.get('status') == 'open' and q.get('posting_id') == rec['id'] and
                   (q.get('applies_to') or {}).get('entry_fact') and
                   (q.get('applies_to') or {}).get('profile_key') == key for q in existing):
                continue
            field = hold.get('field') or {}
            fallback = ' / '.join(str(int(part) + 1) if part.isdecimal() else part.replace('_', ' ') for part in key.split('.'))
            label = field.get('name') if field.get('type') == hold.get('type') else None
            label = label or fallback
            boolean = hold.get('type') == 'checkbox'
            target = dict(posting_id=rec['id'], profile_key=key, entry_fact=True)
            if boolean:
                target['profile_value_type'] = 'boolean'
            created = questions.add(paths, topic='application', title=label,
                question=('Please confirm: ' if boolean else 'What should this application use for ') + label + '?',
                kind='yesno' if boolean else 'text', posting_id=rec['id'], applies_to=target)
            existing.append(created)

    def populate_entries(self, rec, page, prefix=None):
        """Execute one observed entry action at a time through the owned browser."""
        material = self.material(rec)
        knowledge = material.get('site_knowledge') or {}
        resolver = knowledge.get('entry_resolver')
        if not resolver or resolver.get('enabled') is False:
            return page
        if not page.get('repeaters') and not resolver.get('expected_steps'):
            return page
        from entry_plans import plan_entries
        from site_adapters import SiteAdapters
        step = self.step(page)
        path = self.adir(rec['id']) / 'entry-progress.json'
        journal = read_json(path, {'version': 1, 'steps': {}})
        if journal.get('version') != 1 or not isinstance(journal.get('steps'), dict):
            raise Refused('ENTRY_PLAN_HOLD', 'Inspect the unreadable entry progress before resuming this form.')
        progress = journal['steps'].get(step['id'])
        while True:
            self.navigation_outcome(rec, page)
            self.page(page, page['url'], allow_empty=True)
            OpenCLIBrowser._safe(page)
            if self.step(page) != step:
                raise Refused('ENTRY_PLAN_HOLD', 'The application step changed while preparing its entries.')
            current_material = self.material(rec)
            if digest(current_material) != digest(material):
                raise Refused('MATERIAL_CHANGED', 'Your facts or adapter knowledge changed while preparing entries.')
            context = dict(profile=material['profile'], material=material,
                           answers=self.answer_snapshot(rec, page['fields'], read_json(self.answer_path('saved.json'), {}), prefix),
                           entry_sources=self.settings.get('entry_sources', {}))
            def resolve_entries(snapshot):
                raw = SiteAdapters().invoke(knowledge['site'], 'detail',
                    [*resolver['arguments'], '--input', json.dumps({'page': page}, default=date_scalar),
                     '--context', json.dumps(snapshot, default=date_scalar)], company=resolver['company'])['result']
                return raw.get('data') if isinstance(raw, dict) and raw.get('ok') is True else raw
            raw = resolve_entries(context)
            if isinstance(raw, dict) and isinstance(raw.get('holds'), list) and raw['holds']:
                projected, _ = self.entry_profile(rec, page, raw, material, prefix)
                if projected != context['profile']:
                    raw = resolve_entries(dict(context, profile=projected))
            if isinstance(raw, dict) and isinstance(raw.get('holds'), list) and raw['holds']:
                self.ask_entry_holds(rec, page, raw['holds'])
                raise Refused('ENTRY_PLAN_HOLD', 'Review the missing entry facts or current form observations before filling.')
            if not page.get('repeaters'):
                if not isinstance(raw, dict) or raw.get('groups') != [] or raw.get('holds') != []:
                    raise Refused('ENTRY_PLAN_HOLD', 'The adapter must account for the absence of entry groups on this step.')
                return page  # The source classifier identified an ordinary, non-entry step.
            profile, selected = self.entry_profile(rec, page, raw, material, prefix)
            planned = plan_entries(page, profile, raw, progress=progress)
            progress = planned['progress']
            journal['steps'][step['id']] = progress
            write_json(path, journal)
            action = planned['next']
            if action is None:
                # Keep the explicit source mapping for the ordinary field planner.
                by_selector = {digest(field['selector']): field for field in page['fields']}
                for group in raw['groups']:
                    for entry in group['entries']:
                        for binding in entry['fields']:
                            field = by_selector[digest(binding['selector'])]
                            key = selected[digest(field['selector'])]
                            value = profile_value(material['profile'], key)
                            field.update(profile_key=key, disposition='profile',
                                         value_map={str(value): field['value']})
                return page
            progress = dict(progress, after=action)
            journal['steps'][step['id']] = progress
            write_json(path, journal)  # The action is durable before its one external call.
            if action['action'] == 'fill':
                field = action['field']
                self.browser.fill(field['name'], action['value'], field.get('type', 'text'))
                page = self.browser.read()
            elif action['action'] in ('add', 'save'):
                page = self.browser.repeater(action['group_name'], action['action'],
                    **({'entry': action['entry_selector']} if action['action'] == 'save' else {}))
            else:
                raise Refused('ENTRY_PLAN_HOLD', 'The entry planner returned an unsupported action.')

    def _journey(self, rec, page, url, account, input_digest):
        pid = rec["id"]
        material = self.material(rec)
        old_fill = self.fill(pid)
        old_ruling = copy.deepcopy(rec.get("ruling", {}))
        old_country = (old_fill or {}).get("country")
        old_review = self.review(pid)
        expected = getattr(self, 'approved_resume', None)
        if expected and ((digest(old_fill), digest(old_review)) != expected[:2] or old_ruling != expected[2]):
            raise Refused('STALE_APPROVAL', 'The approved decision changed while reopening its form.')
        schema=self.application_schema(rec,page['url'],saved=(old_fill or {}).get('schema'),compare=bool(expected),
                                       phase='definition' if expected else 'prefill',definition_url=(old_fill or {}).get('url') if expected else None)
        old_boxes = {box["name"]:box for box in old_review["boxes"]}
        journal_path = self.adir(pid) / "steps.json"
        page = self._dismiss_requested_surface(rec, page)
        if hasattr(self.browser, "first"):
            page = self.browser.first()
        steps, rows, readbacks = [], [], []
        for _ in range(int(self.timing('max_steps'))):
            page = self._dismiss_requested_surface(rec, page)
            self.navigation_outcome(rec, page)
            if not self.application_destination(rec, url, page.get("url", "")):
                raise Refused("WRONG_APPLICATION", "The form left the selected posting. Its transition outcome is recorded; the person must inspect it.")
            descriptor = self.step(page)
            if page.get("apply_control") and not page.get("fields"):
                control = page["apply_control"]
                link = control.get('tag') == 'a' and bool(control.get('href')) and not control.get('in_form')
                button = (control.get('tag') == 'button' and control.get('type') == 'button' and
                          control.get('non_submitting') is True and bool(str(control.get('evidence') or '').strip()))
                if not (link or button):
                    raise Refused("STEP_CONTROL", "Opening the form requires an observed link or a proven non-final native button.")
                if control.get('href') and not self.application_destination(rec, url, control["href"]):
                    raise Refused("WRONG_APPLICATION", "Apply points to another posting; no navigation or fill was performed.")
                write_json(journal_path, {"steps":steps, "current":descriptor["id"], "moving":control})
                page = self.browser.advance("apply_control", control["name"])
                continue
            if descriptor["id"] in {step["id"] for step in steps}:
                raise Refused("STEP_CONTRACT", "A step repeated without a stable forward transition.")
            prefix = descriptor["label"] if page.get("step") and (page.get("next_control") or page.get("previous_control") or steps) else None
            if schema:page=schema.observe(page)
            page = self.populate_entries(rec, page, prefix)
            if schema:
                page=schema.observe(page)
                if schema.phase!='prefill' and page.get('submit_control') and not page.get('next_control'):schema.require_coverage()
            if expected:
                saved = next((step for step in old_fill.get('steps', []) if step['id'] == descriptor['id']), None)
                observed = self.page(page, page['url'], prefix=prefix, allow_empty=True)
                matches = bool(saved and saved['url'] == page['url'] and saved.get('prefix') == prefix and
                               set(observed) == {row['name'] for row in saved['rows']} and
                               all(page.get(key, '' if key == 'submission_terms' else None) ==
                                   saved.get(key, '' if key == 'submission_terms' else None)
                                   for key in ('next_control', 'submit_control', 'submission_terms')))
                if matches:
                    for row in saved['rows']:
                        field = observed[row['name']]
                        value = row.get('upload_name', row['value']) if upload_field(row) else row['value']
                        if (self.definition(field) != self.definition(row) or
                                field.get('value') and not compare_value(field['value'], value, row.get('compare')) or
                                upload_field(row) and field.get('value') and field.get('sha256') != row.get('upload_sha256')):
                            matches = False
                            break
                if not matches:
                    current = self.record(pid)
                    self.invalidate(current)
                    self.save(current)
                    raise Refused('FORM_CHANGED', 'A restored step, field, value or agreement changed; review it before filling again.')
            page_rows, after = self._fill_page(rec, page, page["url"], prefix,schema=schema)
            if schema and schema.phase!='prefill' and after.get('submit_control') and not after.get('next_control'):schema.require_coverage()
            readbacks.append((copy.deepcopy(after),copy.deepcopy(page_rows),prefix))
            rows.extend(page_rows)
            if len({row["name"] for row in rows}) != len(rows):
                raise Refused("AMBIGUOUS_FIELDS", "Repeated step labels need distinct accessible names.")
            entry = {**descriptor, "url":after["url"], "prefix":prefix, "heading":after.get("heading", descriptor["label"]), "rows":page_rows,
                     "next_control":after.get("next_control"), "submit_control":after.get("submit_control"), "submission_terms":after.get("submission_terms", "")}
            try:
                shot = self.browser.snapshot()
                name = ('resumed-filled-' if expected else 'filled-')+hashlib.sha256(descriptor['id'].encode()).hexdigest()[:12]+'.png'
                (self.adir(pid) / name).write_bytes(shot)
                entry['screenshot'] = {'file':self.artifact(pid, name), 'caption':entry.get('heading') or 'Filled form'}
            except (Refused,OSError) as error:
                entry['screenshot_error'] = str(error)
            steps.append(entry)
            write_json(journal_path, {"steps":steps, "current":descriptor["id"], "moving":None})
            if not after.get("next_control"):
                page = after
                break
            control = after["next_control"]
            if control.get('non_submitting') is not True or not str(control.get('evidence') or '').strip():
                raise Refused('STEP_CONTROL', 'Unproven navigation requires application approval before its click.')
            if not control.get("enabled"):
                page = after
                break
            write_json(journal_path, {"steps":steps, "current":descriptor["id"], "moving":control})
            try:
                page = self.browser.advance("next_control", control["name"])
            except Refused as error:
                if error.code != "STEP_CONTRACT" or not any(row.get("missing") for row in page_rows):
                    raise
                page = self.browser.read()
                if self.step(page)["id"] != descriptor["id"] or page.get("confirmation"):
                    raise
                write_json(journal_path, {"steps":steps,"current":descriptor["id"],"moving":None})
                break
        else:
            raise Refused("STEP_CONTRACT", "The form exceeded the bounded step traversal; inspect its recipe.")
        if not rows:
            raise Refused("FORM_UNREADABLE", "No named application fields were returned.")
        after = page
        complete = bool(after.get("submit_control") and not after.get("next_control"))
        if schema and schema.phase=='prefill' and complete:
            definition=self.application_schema(rec,url)
            if definition is None:
                raise Refused('FORM_CHANGED','The source definition was disabled during native preparation.')
            if schema.definition['status']=='available' and schema.signature!=definition.signature:
                raise Refused('FORM_CHANGED','The public definition changed between preparation and final readback.')
            fresh=self.browser.read()
            prior,last_rows,last_prefix=readbacks[-1]
            native_keys=('name','selector','locator','id','key','native_name','field_path')
            identities=lambda value:[{key:field.get(key) for key in native_keys} for field in value['fields']]
            if (identities(fresh)!=identities(prior) or
                    any(fresh.get(key)!=prior.get(key) for key in ('url','step','heading','next_control','submit_control','submission_terms'))):
                raise Refused('FORM_CHANGED','Native field bindings changed during the final public definition read.')
            readbacks[-1]=(fresh,last_rows,last_prefix)
            rebound=definition.rebind(readbacks)
            rows=[]
            for entry,(observed,page_rows,prefix) in zip(steps,rebound):
                self.verify(page_rows,self.page(observed,observed['url'],prefix=prefix,allow_empty=True))
                entry['rows']=page_rows
                rows.extend(page_rows)
            schema=definition
            from application_schema import require_values
            require_values({'schema':schema.receipt(),'rows':rows})
        fields = {row["name"]:row for row in rows}
        if input_digest != self.material_digest(rec, include_rules=False):
            raise Refused('MATERIAL_CHANGED','Your material or page scripts changed while traversing the form. Resume before approving.')
        fill = {"posting_id": pid, "country":self.country(rec), "url": url, "filled_at": now(), "rows": rows,
                "submit_control": after.get("submit_control"), "material_digest": self.material_digest(rec),
                "account": account, "site": rec["site"], "proof_site":self.proof_site(rec), "review_min_words": self.threshold(), "steps":steps, "complete":complete, "submission_terms":after.get("submission_terms", "")}
        if schema:fill['schema']=schema.receipt()
        from review_policy import configuration as review_configuration, selection, identity, receipt, execute, needs_approval, drafted_text_hold
        policy = review_configuration(read_json(self.root / 'settings.json', {}))
        reviewer_role = selection(self.root)
        # One tap: a long draft that the reviewer passed is approved by the review
        # itself ("auto"); a reviewer flag on it still makes it pending.
        drafts = drafted_text_hold(read_json(self.root / 'settings.json', {}), reviewer_role['enabled'])
        info_notes = old_review.get("info_notes", [])
        seen_by_reviewer = {}
        reviewed_steps = set(old_review.get("reviewed_steps", []))
        unseen_steps = [step for step in steps if step["id"] not in reviewed_steps]
        unseen_names = {row["name"] for step in unseen_steps for row in step["rows"]}
        stale = {row["name"] for row in rows if (box := old_boxes.get(row["name"])) is not None and "reviewed_value" in box and
                 (box["reviewed_value"] != row["value"] or bool(box.get("reviewed_missing")) != bool(row.get("missing")))}
        old_rows = {row['name']: row for row in (old_fill or {}).get('rows', [])}
        changed_drafts = any((row.get('disposition') == 'draft' or row.get('draft_contract') or
                              old_rows.get(row['name'], {}).get('draft_contract')) and
                             row['name'] in old_rows and row['value'] != old_rows[row['name']]['value'] for row in rows)
        previous_reviewer = old_review.get('reviewer', {})
        role_changed = bool(previous_reviewer and previous_reviewer.get('identity') != identity(reviewer_role)) or (
            not previous_reviewer and reviewer_role['count'] != 1)
        full_review = (not old_review.get('agent_reviewed_at') or role_changed or policy['rereview_on_refill'] or
                       policy['rereview_drafted_text'] and changed_drafts)
        flags = {name: box.get('flags', []) for name, box in old_boxes.items() if name in fields}
        if not reviewer_role['enabled']:
            flags = {name: [flag for flag in values if flag.get('source') == 'workflow'] for name, values in flags.items()}
            reviewed_at = None
            reviewed_steps = set()
            reviewer = receipt(reviewer_role, state='disabled')
        elif not full_review and not unseen_steps:
            reviewed_at = old_review['agent_reviewed_at']
            reviewer = dict(previous_reviewer or receipt(reviewer_role, state='reused'), state='reused')
        else:
            review_fill = fill if full_review else dict(fill,
                rows=[row for row in rows if row['name'] in unseen_names], steps=unseen_steps)
            reviewed_flags, notes, reviewer = execute(self, material, review_fill, reviewer_role)
            info_notes = [*info_notes, *notes]
            flags = reviewed_flags if full_review else {**flags, **reviewed_flags}
            reviewed_steps.update(step['id'] for step in review_fill['steps'])
            reviewed_at = now()
            seen_by_reviewer = {row['name']: (row['value'], bool(row.get('missing'))) for row in review_fill['rows']}
        prior_steps = (self.fill(pid) or {}).get("steps", [])
        prior_ids = [step["id"] for step in prior_steps]
        current_ids = [step["id"] for step in steps]
        changed_steps = set(current_ids) - set(prior_ids)
        threshold = self.threshold()
        boxes = []
        for row in rows:
            field_flags = flags.get(row["name"], [])
            if not isinstance(field_flags, list) or any(not isinstance(flag, dict) or
                    flag.get("severity") not in ("warn", "block") or not flag.get("text") for flag in field_flags):
                raise Refused("REVIEW_OUTPUT", "Invalid reviewer flags.")
            if old_review.get("agent_reviewed_at"):
                field_flags = [flag for flag in field_flags if flag.get("source") != "workflow"]
                if row["name"] in stale and row["name"] not in seen_by_reviewer:
                    field_flags = []
            else:
                field_flags = [{"severity":flag["severity"], "text":flag["text"]} for flag in field_flags]
            old = old_boxes.get(row["name"])
            changed = bool(old_fill) and (old is None or row.get("step_id") in changed_steps or self.definition(old) != self.definition(row) or (not old.get("missing") and old.get("value") != row["value"]) or (AUTH_FACT.search(row["name"]) and old_country is not None and old_country != self.country(rec)))
            changed = changed or bool(old and old.get("requires_person"))
            if row.get("missing"):
                field_flags = field_flags + [{"severity": "warn", "source":"workflow", "text": "A fact is missing; answer its question in Questions."}]
            if changed:
                field_flags = field_flags + [{"severity": "warn", "source":"workflow", "text": "This box changed since the agent review; the person must review it."}]
            if (row["source"] == "prior edit" and not row.get('intentional_empty')) or (row["source"] == "draft" and row["options"]):
                field_flags = field_flags + [{"severity": "warn", "source":"workflow", "text": "Confirm this proposed fact or retained edit."}]
            needs = needs_approval(dict(row, flags=field_flags, requires_person=bool(changed)),
                                   policy, reviewer_role['enabled'], threshold, drafts=drafts)
            approved = (old and not changed and old.get("value") == row["value"] and
                        old.get("approved_by") in ("phone", "web", "terminal-person") and not old.get("needs_apply"))
            seen = seen_by_reviewer.get(row["name"]) or ((old["reviewed_value"], old.get("reviewed_missing", False)) if old and "reviewed_value" in old else None)
            boxes.append(dict(row, **({"reviewed_value": seen[0], "reviewed_missing": seen[1]} if seen else {}), requires_person=bool(changed) and policy['box_approval'], flags=field_flags, state="approved" if approved or not needs else "pending",
                              approved_by=old["approved_by"] if approved else None if needs else "auto", needs_apply=False))
        for name, old in old_boxes.items():
            if name not in fields:
                acknowledged = not policy['box_approval'] or old.get("removed") and old.get("approved_by") in PERSON_BY and old.get("state") == "approved"
                boxes.append(dict(old, removed=True, needs_apply=False, requires_person=not acknowledged,
                    state="approved" if acknowledged else "pending", approved_by=old.get("approved_by") if acknowledged else None,
                    flags=[{"severity":"warn","source":"workflow","text":"The form removed this box. Acknowledge this change before submission."}]))
        same = bool(old_fill and self.approval_content(fill) == self.approval_content(old_fill))
        if same:
            keys = ('label', 'section', 'context', 'resume', 'subject', 'human_completed', 'missing', 'verified')
            same = all({key: row.get(key) for key in keys} == {key: old.get(key) for key in keys}
                       for row, old in zip(fill['rows'], old_fill['rows']))
        if (getattr(self, "restoring", False) and same and old_ruling.get('submit_approved_by') in PERSON_BY and
                old_ruling.get("submit_digest") == digest(old_fill)):
            with locked(self.root):
                current = self.record(pid)
                if ((digest(self.fill(pid)), digest(self.review(pid))) != (digest(old_fill), digest(old_review)) or
                        current.get('ruling') != old_ruling or self.gate(pid)):
                    raise Refused('STALE_APPROVAL', 'The saved review, material or personal decision changed during restoration.')
            # The original bytes and decision remain in place; restoration never
            # writes an earlier snapshot over a concurrent personal edit.
            if complete:self.close_help_questions(rec)
            return old_review
        if self.fill(pid):
            archive = self.adir(pid) / "history" / digest(self.review(pid))[:16]
            write_json(archive / "form_fill.json", self.fill(pid))
            write_json(archive / "review.json", self.review(pid))
        write_json(self.adir(pid) / "form_fill.json", fill)
        review = {"posting_id": pid, "boxes": boxes, "info_notes":info_notes, "agent_reviewed_at": reviewed_at, "reviewer":reviewer, "reviewed_steps":sorted(reviewed_steps), "coverage_complete":complete, "submission_terms":fill.get("submission_terms", ""), "destinations":[{"url":s["url"],"heading":s.get("heading",s["label"])} for s in steps], "fill_digest": digest(fill)}
        write_json(self.adir(pid) / "review.json", review)
        rec = self.record(pid)
        rec["status"] = "ready"
        rec.setdefault("materials", {}).update(application_dir=self.artifact(pid),
                                              form_fill_json=self.artifact(pid, 'form_fill.json'))
        self.invalidate(rec)
        self.event(rec, "filled, read back, drafted and reviewed by agents")
        self.save(rec)
        if complete:self.close_help_questions(rec)
        missing_rows = [row for row in rows if row.get("missing")]
        self.missing_questions(rec, missing_rows)
        if missing_rows:
            raise Refused("MISSING_FACT", "The filled form was reviewed. Answer the missing facts in Questions, then resume.")
        if not complete:
            raise Refused("STEP_CONTROL", "The remaining application step is not ready. Resume after correcting the visible form error.")
        self.receipt(f"{rec['title']} at {rec['company']}: custom replies and flagged boxes are ready in the app.", kind='application-review')
        return review

    @staticmethod
    def approval_content(fill):
        return {**{key:fill.get(key) for key in ("url","account","site","proof_site","country","material_digest","review_min_words","complete","submission_terms","submit_control")},
                **({'schema':{'digest':fill['schema']['digest'],'coverage':fill['schema']['coverage']}} if fill.get('schema') else {}),
                "rows":[{key:row.get(key) for key in ("name","type","required","options","value","upload_name","upload_sha256","file_link","material_role","step_id","write","compare","scope","meaning","profile_key","disposition","choice_identity","schema_key","schema_required","schema_binding")} for row in fill["rows"]],
                "steps":[{key:step.get(key) for key in ("id","url","prefix","heading","next_control","submit_control","submission_terms")} for step in fill.get("steps",[])]}

    @staticmethod
    def definition(row):
        return [row.get("type", "text"), bool(row.get("required")), row.get("options", []), row.get("context", ""), row.get("write"), row.get("compare")]

    def question_answers(self, pid):
        answers = {}
        for path in sorted((self.root / "data/questions").glob("*.json")):
            question = read_json(path)
            target = question.get("applies_to") or {}
            if ((question.get("posting_id") or target.get("posting_id")) != pid or question.get("status") != "answered"):
                continue
            value = question.get("context") if question.get("answer") == "Confirmed" else question.get("answer")
            if target.get("form_question"):
                name = target["form_question"]
                if not AUTH_FACT.search(name) or target.get("country") == self.country(self.record(pid)):
                    answers[normalize(name)] = value
            elif target.get("form_facts") and value:
                try:
                    answers.update({normalize(name): value for name, value in json.loads(value).items() if value is not None and (not AUTH_FACT.search(name) or target.get("country") == self.country(self.record(pid)))})
                except (ValueError, AttributeError):
                    pass
        return answers

    def missing_questions(self, rec, rows):
        import questions
        paths = self.question_paths()
        existing = [q for q in questions.list_q(paths) if (q.get("posting_id") or (q.get('applies_to') or {}).get('posting_id')) == rec["id"]]
        missing={row['name'] for row in rows}
        for q in existing:
            target=q.get('applies_to') or {}
            if q.get('status')=='open' and (target.get('form_facts') or target.get('form_question') and target['form_question'] not in missing):
                questions.dismiss(paths,q['id'],by='career')
        need_country = not self.country(rec) and any(AUTH_FACT.search(row["name"]) for row in rows)
        if need_country and not any((q.get('applies_to') or {}).get('job_country') and q.get('status')=='open' for q in existing):
            questions.add(paths,topic='application',title="Job's work country",question="Which country are this job's work-authorization questions about? Use its country code, such as US or CA.",
                          posting_id=rec['id'],applies_to={'posting_id':rec['id'],'job_country':True})
        for row in rows:
            if need_country and AUTH_FACT.search(row['name']):continue
            options=row.get('options') or []
            kind='multiselect' if row['type']=='multiselect' else 'choice' if options else 'text'
            target={'posting_id':rec['id'],'form_question':row['name'],'country':self.country(rec)}
            label=re.sub(r'\s*\*\s*$','',row.get('label') or row['name'])
            title=label[:questions.MAX_TITLE]
            prompt=label if label.endswith('?') else label+'?'
            prompt=prompt[:questions.MAX_QUESTION]
            context=rec['company']+' · '+rec['title']
            candidates=[q for q in existing if (q.get('applies_to') or {}).get('form_question')==row['name']]
            current=next((q for q in candidates if q.get('status')=='open' and q.get('applies_to')==target),candidates[0] if candidates else None)
            for duplicate in candidates:
                if current and duplicate['id']!=current['id'] and duplicate.get('status')=='open':questions.dismiss(paths,duplicate['id'],by='career')
            if current and current.get('status')=='open' and current.get('applies_to')==target and current.get('options')==(options or None) and current['kind']==kind:continue
            if current:
                asked=questions.reply(paths,current['id'],text=prompt,title=title,kind=kind,options=options,context=context,applies_to=target)
            else:
                asked=questions.add(paths,topic='application',title=title,question=prompt,kind=kind,options=options,context=context,posting_id=rec['id'],applies_to=target)
            # The job, and a proposal he confirms for what the profile already answers or only he can judge.
            import question_context
            try:
                question_context.enrich(self,rec,asked)
            except (Refused,OSError,ValueError,KeyError,TypeError):
                pass

    def close_help_questions(self, rec):
        import questions
        paths = self.question_paths()
        for q in questions.list_q(paths,'open'):
            target=q.get('applies_to') or {}
            if (q.get('posting_id') or target.get('posting_id'))==rec['id'] and target.get('human_step') and target['human_step'] not in ('NAVIGATION_UNCERTAIN','SUBMISSION_UNCONFIRMED','ALREADY_ATTEMPTED'):
                questions.dismiss(paths,q['id'],by='career')

    def open_questions(self, pid):
        """Open questions for one application, except stop questions, which have their own notice."""
        import questions
        return {q['id'] for q in questions.list_q(self.question_paths(), 'open')
                if (q.get('posting_id') or (q.get('applies_to') or {}).get('posting_id')) == pid
                and not (q.get('applies_to') or {}).get('human_step')}

    def announce_questions(self, rec, before):
        """One generic notice when an application action leaves new questions waiting on the person.
        An action whose stop question already sent a notice is not announced twice."""
        new = self.open_questions(rec['id']) - before
        if new:
            self.receipt(f"{rec['company']}: {len(new)} new question{'s' if len(new) != 1 else ''} waiting on you in Questions.", kind='question')

    def stop_question(self, rec, error):
        import questions
        paths = self.question_paths()
        existing = [q for q in questions.list_q(paths) if q.get("posting_id") == rec["id"] and
                    (q.get("applies_to") or {}).get("human_step") == error.code and q.get("status") == "open" and
                    (q.get("applies_to") or {}).get("human_scope") == getattr(self.browser,"pending_human",None)]
        human=error.code in ('SENSITIVE_FIELD','HUMAN_SIGN_IN','HUMAN_ACCOUNT')
        prompt=("Inspect the uncertain navigation yourself. If it sent an application, use confirm. Only after verifying the outcome permits resuming, answer exactly Confirmed to clear this navigation stop." if error.code=='NAVIGATION_UNCERTAIN' else
                    "Inspect the existing tab and tell your agent the outcome. Do not repeat Submit." if error.code in ('SUBMISSION_UNCONFIRMED','ALREADY_ATTEMPTED') else
                    "Handle the named personal action in the browser yourself. Boxes that are not required may remain unticked. Then answer exactly Confirmed (or tap Confirm) and resume. Never send passwords, codes, legal answers or account-creation values in Questions." if human else
                    str(error)[:250]+" Your agent needs to resolve this stop and resume. Is there any context you want your agent to use?")
        title=("Application needs your help" if human else "Application stopped: "+error.code.replace('_',' ').lower())[:questions.MAX_TITLE]
        if existing:
            if existing[0]['question']!=prompt or str(error) not in (existing[0].get('context') or ''):
                questions.reply(paths,existing[0]['id'],text=prompt,title=title,context=str(error))
        else:
            questions.add(paths, topic="application", title=title,
                          kind="confirm" if error.code in ("SENSITIVE_FIELD","HUMAN_SIGN_IN","HUMAN_ACCOUNT") else "text",
                          question=prompt,
                          context=str(error), posting_id=rec["id"],
                          applies_to={"posting_id": rec["id"], "human_step": error.code, "human_scope":getattr(self.browser,"pending_human",None), "navigation_digest":digest(read_json(self.adir(rec["id"]) / "steps.json", {})) if error.code == "NAVIGATION_UNCERTAIN" else None, "note": True})
            if self.record(rec["id"]).get("submission", {}).get("attempted_at"):
                self.receipt(f"{rec['company']}: sending is unconfirmed. Intent is not proof of sending or non-sending. Inspect the existing tab. Only if you verify nothing was sent, you may submit manually and run confirm. Details are in Questions.", kind='question')
            else:
                self.receipt(f"{rec['company']}: application stopped for your help. Details are in Questions.", kind='question')
            return True

    def resolve_uncertain(self, rec, by="web", reason=""):
        if by not in PERSON_BY:
            raise Refused("PERSON_APPROVAL", "Only the person may resolve an uncertain submission.")
        if not rec.get("submission", {}).get("attempted_at") or rec.get("status") != "submission_unconfirmed" or not reason.strip():
            raise Refused("UNCERTAIN_ONLY", "Supply the person's reason for releasing an uncertain submission.")
        rec["submission"].update(resolved_at=now(), resolved_by=by, resolution=reason)
        self.invalidate(rec)
        self.event(rec, "person released uncertain submission; resubmission remains forbidden")
        self.save(rec)
        active = self.active_state()
        if active.get("posting_id") == rec["id"]:
            write_json(self.active_path, {})
        return rec

    def threshold(self):
        threshold = self.settings.get("review_min_words", 25)
        try:
            threshold = int(threshold)
        except (ValueError, TypeError) as error:
            raise Refused("BAD_SETTING", "Review threshold must be a positive integer.") from error
        if threshold < 1:
            raise Refused("BAD_SETTING", "Review threshold must be a positive integer.")
        return threshold

    def verify(self, rows, fields):
        if {row["name"] for row in rows} != set(fields):
            raise Refused("FORM_CHANGED", "Named fields changed; rebuild the fill and its review.")
        for row in rows:
            field = fields[row["name"]]
            if field.get('choice', {}).get('search'):
                raise Refused('FORM_CHANGED', 'Finish or clear the unselected search buffer before review: '+row['name'])
            if row.get("missing"):
                row.update(verified=False, status="needs user")
                continue
            expected = row.get("upload_name", row["value"]) if upload_field(row) else row["value"]
            if (field.get("value") != expected or field.get("type", "text") != row["type"] or
                    field.get("write") != row.get("write") or field.get("compare") != row.get("compare") or
                    field.get('choice_identity') != row.get('choice_identity') or
                    field.get('schema_binding') != row.get('schema_binding') or
                    field.get("options", []) != row["options"] or bool(field.get("required")) != row["required"] or field.get("context", "") != row.get("context", "") or
                    (upload_field(row) and field.get("sha256") != row.get("upload_sha256"))):
                raise Refused("READBACK_MISMATCH", f"The page does not match the approved value or definition of {row['name']}.")
            row["verified"] = True
            row["status"] = "filled"

    def box(self, rec, name, decision, value=None, by="web", seen=None):
        if by not in PERSON_BY:
            raise Refused("PERSON_APPROVAL", "An agent proposal cannot stand in for the person's box decision.")
        if rec.get("submission", {}).get("attempted_at"):
            raise Refused("ALREADY_ATTEMPTED", "The application has already reached submission.")
        review = self.review(rec["id"])
        box = next((box for box in review["boxes"] if box["name"] == name), None)
        if box is None or decision not in ("approve", "edit"):
            raise Refused("BAD_BOX", "Choose an existing box and approve or edit it.")
        if seen is not None and digest(box) != seen:
            raise Refused('FIELD_CHANGED', 'This answer changed. Read it again before approving.')
        changed = value is not None and value != box["value"]
        if decision == "edit" or (decision == "approve" and changed):
            if upload_field(box):
                raise Refused("UPLOAD_REQUIRED", "Choose upload material in the profile or application and rebuild the fill.")
            if not isinstance(value, str) or (box["required"] and not value.strip()):
                raise Refused("BAD_VALUE", "Supply a nonempty answer for a required field.")
            if box["type"] == "multiselect":
                from field_policy import multiselect_value
                value = multiselect_value(value, box["options"])
            if box["type"] != "multiselect" and box["options"] and value not in box["options"] and not (value == '' and not box['required']):
                raise Refused("OPTION_MISMATCH", "Choose an exact option.")
            box.update(value=value, needs_apply=True, flags=[], source="user edit")
        elif self.policy()['reviewer_flags'] and any(flag["severity"] == "block" for flag in box["flags"]):
            raise Refused("BLOCKED_BOX", "Edit the blocked answer before approval.")
        box.update(state="approved", approved_by=by, requires_person=False)
        box['intentional_empty'] = not box['required'] and box['value'] == ''
        write_json(self.adir(rec["id"]) / "review.json", review)
        if not box.get("removed"):
            self.remember_answer(rec["id"], name, box["value"], by, box, personal=box.get("source") in ("person answer","user edit","prior edit"))
            if box.get("custom"):
                self.add_earlier_answer(rec["id"], name, box["value"], by)
        # A preview edit is also the person's answer to the engine's missing-facts thread.
        # Resolve a batch only when every requested fact has a personal decision.
        import questions
        paths = self.question_paths()
        for question in questions.list_q(paths, 'open'):
            target = question.get('applies_to') or {}
            if (question.get('posting_id') or target.get('posting_id')) != rec['id']:
                continue
            if target.get('form_facts'):
                try:
                    requested, _ = json.JSONDecoder().raw_decode((question.get('context') or '{}').lstrip())
                except ValueError:
                    continue
                current = {b['name']:b for b in review['boxes']}
                if isinstance(requested,dict) and requested and name in requested and all(
                    key in current and current[key].get('approved_by') in PERSON_BY and
                    isinstance(current[key].get('value'),str) and current[key]['value'].strip() for key in requested):
                    questions.answer(paths,question['id'],json.dumps({key:current[key]['value'] for key in requested}),by=by)
            elif target.get('form_question') and target['form_question'] in (name, box.get('field_name')) and box['value']:
                questions.answer(paths,question['id'],box['value'],by=by)
        rec = self.record(rec['id'])
        self.invalidate(rec)
        self.event(rec, f"{decision} box: {name}")
        self.save(rec)
        return review

    def _walk_saved(self, fill, edits=None):
        self.verified_materials(self.record(fill['posting_id']))
        entries = fill.get("steps") or [{"id":"application", "url":fill["url"], "prefix":None,
                                          "rows":fill["rows"], "next_control":None, "submit_control":fill.get("submit_control")}]
        observed = self.browser.read()
        schema=self.application_schema(self.record(fill['posting_id']),observed['url'],saved=fill.get('schema'),compare=True,definition_url=fill['url'])
        if schema:observed=schema.observe(observed)
        observed_id = self.step(observed)["id"]
        all_rows = {row["name"]:row for row in fill["rows"]}
        for entry in entries:
            if entry["id"] == observed_id:
                current = self.page(observed, entry["url"], prefix=entry.get("prefix"), allow_empty=True)
                self.verify(copy.deepcopy([all_rows[row["name"]] for row in entry["rows"]]), current)
        page = self.browser.first() if hasattr(self.browser, "first") else observed
        boxes = {box["name"]:box for box in edits["boxes"]} if edits else {}
        for index, entry in enumerate(entries):
            if schema:page=schema.observe(page)
            if self.step(page)["id"] != entry["id"]:
                raise Refused("FORM_CHANGED", "The application added, removed or replaced a step; resume and review its changed boxes.")
            if page.get("heading", self.step(page)["label"]) != entry.get("heading", entry.get("label")):
                raise Refused("FORM_CHANGED", "The displayed role or step heading changed since the person's review.")
            current = self.page(page, entry["url"], prefix=entry.get("prefix"), allow_empty=True)
            rows = [all_rows[row["name"]] for row in entry["rows"]]
            if edits:
                for row in rows:
                    box = boxes[row["name"]]
                    if box.get("needs_apply"):
                        self.browser.fill(row.get("field_name", row["name"]), box["value"], box["type"])
                        row.update(value=box["value"], missing=False)
                page = self.browser.read()
                if schema:page=schema.observe(page)
                current = self.page(page, entry["url"], prefix=entry.get("prefix"), allow_empty=True)
            for row in rows:
                field = current.get(row["name"], {})
                # Revisited server pages can drop values. Restore only exact approved values,
                # only after our navigation, with unchanged definitions; never overwrite a different value.
                restore = not field.get("value") and row.get("value") and not row.get("missing") and not row.get("human_completed") and (index > 0 or observed_id != entry["id"])
                if not restore:
                    continue
                if not field or self.definition(field) != self.definition(row):
                    raise Refused("FORM_CHANGED", "A revisited field definition changed; no restoration was performed.")
                if upload_field(row):
                    if row.get('material_role'):
                        selected = self.verified_materials(self.record(fill['posting_id']), roles=[row['material_role']])[row['material_role']]
                        if selected['path'] != row['value']:
                            raise Refused('MATERIAL_CHANGED','The approved upload no longer selects its prepared file.')
                    path = Path(row["value"])
                    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != row.get("upload_sha256"):
                        raise Refused("READBACK_MISMATCH", "The approved resume bytes are no longer available.")
                receipt = self.browser.fill(row.get("field_name", row["name"]), row["value"], row["type"])
                if upload_field(row):
                    if row.get('stored_file'):
                        from saved_file_fields import verify_result,identity
                        proof=verify_result(self,self.record(fill['posting_id']),row,receipt)
                        if identity(proof)!=identity(row['stored_file']):
                            raise Refused('FORM_CHANGED','The restored saved asset differs from its reviewed binding.')
                    elif receipt != {"name":row["upload_name"], "sha256":row["upload_sha256"]}:
                        raise Refused("UPLOAD_RECEIPT", "The restored upload differs from the approved bytes.")
                page = self.browser.read()
                if schema:page=schema.observe(page)
                current = self.page(page, entry["url"], prefix=entry.get("prefix"), allow_empty=True)
            self.verify(rows, current)
            if page.get("submission_terms", "") != entry.get("submission_terms", ""):
                raise Refused("FORM_CHANGED", "The text beside Submit changed; the person must see it.")
            if page.get("next_control") != entry.get("next_control") or page.get("submit_control") != entry.get("submit_control"):
                raise Refused("FORM_CHANGED", "A step's navigation or submit control changed.")
            entry["rows"] = rows
            if edits:
                try:
                    name='edited-filled-'+hashlib.sha256(entry['id'].encode()).hexdigest()[:12]+'.png'
                    (self.adir(fill['posting_id']) / name).write_bytes(self.browser.snapshot())
                    entry['screenshot']={'file':self.artifact(fill['posting_id'],name),'caption':entry.get('heading') or 'Edited form'}
                except (Refused,OSError) as error:
                    entry['screenshot_error']=str(error)
            if index + 1 < len(entries):
                control = page.get("next_control")
                if not control or not control.get("enabled"):
                    raise Refused("STEP_CONTROL", "A reviewed step can no longer advance.")
                write_json(self.adir(fill["posting_id"]) / "steps.json", {"steps":entries, "current":entry["id"], "moving":control})
                page = self.browser.advance("next_control", control["name"])
                self.navigation_outcome(self.record(fill["posting_id"]), page)
                if not self.application_destination(self.record(fill["posting_id"]), fill["url"], page.get("url", "")):
                    raise Refused("WRONG_APPLICATION", "The reviewed transition left the posting; its outcome is recorded.")
        write_json(self.adir(fill["posting_id"]) / "steps.json", {"steps":entries, "current":entries[-1]["id"], "moving":None})
        if schema:
            from application_schema import require_values
            schema.require_coverage()
            require_values(fill)
        return page

    def apply_edits(self, rec):
        pid = rec["id"]
        self.active(pid)
        fill, review = self.fill(pid), self.review(pid)
        changed_draft = any(box.get('needs_apply') and box.get('value') != row.get('value') and
                            (row.get('disposition') == 'draft' or row.get('draft_contract'))
                            for row in fill['rows'] for box in review['boxes'] if box['name'] == row['name'])
        self._walk_saved(fill, edits=review)
        rows = fill["rows"]
        fill.update(rows=rows, filled_at=now())
        for box in review["boxes"]:
            box["needs_apply"] = False
        from review_policy import selection, execute, needs_approval
        role = selection(self.root)
        if role['enabled'] and self.policy()['rereview_drafted_text'] and changed_draft:
            flags, notes, reviewer = execute(self, self.material(rec), fill, role)
            review['reviewer'] = reviewer
            review['agent_reviewed_at'] = now()
            review['info_notes'] = [*review.get('info_notes',[]), *notes]
            for box in review['boxes']:
                box['flags'] = flags.get(box['name'], [])
                box['reviewed_value'] = box['value']
                box['reviewed_missing'] = bool(box.get('missing'))
                box['requires_person'] = False
                if self.policy()['reviewer_flags'] and box['flags']:
                    box.update(state='pending',approved_by=None)
        review["fill_digest"] = digest(fill)
        write_json(self.adir(pid) / "form_fill.json", fill)
        write_json(self.adir(pid) / "review.json", review)
        self.invalidate(rec)
        self.event(rec, "person's edits applied and read back by the working agent")
        self.save(rec)
        self.close_help_questions(rec)
        return review

    def approve(self, rec, by="web", note=None, fill_digest=None):
        if by not in PERSON_BY:
            raise Refused("PERSON_APPROVAL", "Only the person may approve submission.")
        if not fill_digest or fill_digest != self.review(rec["id"]).get("fill_digest") or fill_digest != digest(self.fill(rec["id"])):
            raise Refused("STALE_APPROVAL", "Reload the application: approval must include the exact digest displayed to the person.")
        missing = self.gate(rec["id"])
        if missing:
            raise Refused("GATE", "; ".join(missing))
        rec["ruling"].update(submit_approved_at=now(), submit_approved_by=by,
                             submit_digest=digest(self.fill(rec["id"])))
        for row in self.fill(rec["id"])["rows"]:
            self.remember_answer(rec["id"], row["name"], row["value"], by, row,
                                 personal=row["source"] in ("person answer", "user edit", "prior edit"))
        self.event(rec, f"person approved this application for submit via {by}")
        self.save(rec)
        return rec

    def submit_context(self, pid, request_id):
        from current_requests import CurrentRequests
        snapshot = CurrentRequests.snapshot(self, pid)
        return {'current_request_id':request_id, 'posting_id':pid,
                **{key:snapshot[key] for key in ('fill_digest','review_digest','material_digest')},
                'browser':{key:(getattr(self.browser,'state',None) or {}).get(key)
                           for key in ('handle','tab','account','site','context')}}

    def submit(self, rec, current_request_id=None):
        """The one submit path. Its authority is current_request_id alone: a pending
        `submit` request (second tap) or a bound `apply` request (one tap), checked by
        CurrentRequests against the live fill, review and material at every step."""
        from current_requests import CurrentRequests
        requests = CurrentRequests(self.root)
        pid = rec["id"]
        requests.validate(self, current_request_id, pid)
        if self.duplicate_application(rec):
            raise Refused("DUPLICATE_APPLICATION", "This application or a known variant was already attempted.")
        try:
            self.active(pid)
        except Refused as error:
            if error.code not in ("TAB_MISSING", "SESSION_LOST"):
                raise
            self.start(rec)
            self.active(pid)
            rec = self.record(pid)
        missing = self.gate(pid)
        fill = self.fill(pid)
        if missing or rec.get("ruling", {}).get("submit_digest") != digest(fill):
            raise Refused("GATE", "; ".join(missing) or "Approve this exact application before submitting.")
        try:
            if hasattr(self.browser, "prepare_submit"):
                self.browser.prepare_submit()
            page = self._walk_saved(copy.deepcopy(fill))
        except Refused as error:
            if error.code not in ("FORM_CHANGED", "READBACK_MISMATCH"):
                raise
            self.invalidate(rec)
            self.save(rec)
            self.start(rec)  # Resume saved drafts; the completed full review is never rerun.
            raise Refused("FORM_CHANGED", str(error) + " The changed application is back in the app for personal review.") from error
        control = page.get("submit_control")
        if not control or control != fill.get("submit_control") or not control.get("name") or not control.get("enabled"):
            raise Refused("SUBMIT_CONTROL", "The visible submit control has changed or is disabled.")
        last = fill["steps"][-1]
        approved = (copy.deepcopy(last["rows"]), last.get("prefix"), last["url"], last)
        if hasattr(self.browser, "preflight_submit"):
            self.browser.preflight_submit(control["name"], approved=approved,
                                          context=self.submit_context(pid, current_request_id))
        # Persist before the irreversible call. A crash or ambiguous result never permits a second click.
        with locked(self.root):
            rec = self.record(pid)
            if self.duplicate_application(rec):
                raise Refused("DUPLICATE_APPLICATION", "Another record already attempted this application.")
            missing = self.gate(pid)
            if missing or rec.get("ruling", {}).get("submit_digest") != digest(fill):
                raise Refused("GATE", "; ".join(missing) or "The person changed the application approval.")
            requests.claim(self, current_request_id, pid,browser=self.submit_context(pid,current_request_id)['browser'])
            rec["submission"] = {"attempted_at": now(), "current_request_id":current_request_id}
            write_json(self.adir(pid) / "submit-intent.json", rec["submission"])
            rec["status"] = "submission_unconfirmed"
            self.save(rec)
        try:
            last = fill["steps"][-1]
            self.browser.submit(control["name"], approved=(copy.deepcopy(last["rows"]), last.get("prefix"), last["url"], last),
                                context=self.submit_context(pid, current_request_id))
            confirmed = self.confirm(rec)
            requests.finish(current_request_id, pid, state='completed')
            return confirmed
        except BaseException:
            requests.finish(current_request_id, pid, state='uncertain', reason='Intent recorded; inspect the existing attempt.')
            self.receipt(f"Sending is unconfirmed: {rec['title']} at {rec['company']}. Intent is not proof of sending or non-sending. Inspect the existing tab. If you verify nothing was sent, you may submit manually and run confirm. Resolve the outcome in the app before releasing it.", kind='question')
            raise

    def confirm(self, rec, by="agent"):
        if by != 'agent' and by not in PERSON_BY:
            raise Refused('PERSON_APPROVAL','Only the person can confirm a manual submission.')
        if not rec.get("submission", {}).get("attempted_at"):
            raise Refused("NO_SUBMIT", "No submission attempt to confirm.")
        self.active(rec["id"])
        page = self.browser.await_confirmation() if hasattr(self.browser,"await_confirmation") else self.browser.read()
        if (not page.get("identity_verified") or page.get("blocked") or page.get("challenge") or page.get("signed_out") or
                page.get("errors") or not page.get("confirmation")):
            raise Refused("SUBMISSION_UNCONFIRMED", "No positive confirmation. Inspect the existing tab. Only if you verify nothing was sent, you may submit manually and run confirm.")
        if company_url(page.get("url", "")) != company_url(self.fill(rec["id"])["url"]):
            raise Refused("WRONG_CONFIRMATION", "The confirmation origin does not match this application.")
        shot = self.browser.snapshot()
        if not isinstance(shot, bytes) or not shot.startswith(b"\x89PNG\r\n\x1a\n"):
            raise Refused("SNAPSHOT_REQUIRED", "Save a PNG confirmation snapshot before marking applied.")
        try:
            with Image.open(io.BytesIO(shot)) as image:
                image.verify()
        except (OSError, SyntaxError) as error:
            raise Refused("SNAPSHOT_REQUIRED", "The confirmation snapshot is not a valid image.") from error
        adir = self.adir(rec["id"])
        (adir / "confirmation.png").write_bytes(shot)
        write_text(adir / "confirmation.txt", page["url"] + "\n" + str(page["confirmation"]) + "\n")
        rec["status"] = "applied"
        rec["submission"].update(confirmed_at=now(), confirmation=page["confirmation"], url=page["url"])
        rec.setdefault("materials", {}).update(confirmation_png=self.artifact(rec['id'], 'confirmation.png'),
                                              confirmation_txt=self.artifact(rec['id'], 'confirmation.txt'))
        self.event(rec, "Submitted; confirmation saved" if by == 'agent'
                   else "You confirmed the submission; confirmation saved")
        if self.adapter_knowledge(rec):
            rec['adapterOffer'] = {'site':self.company(rec).get('adapter') or rec.get('adapter'),
                                   'state':'offered', 'confirmed_at':rec['submission']['confirmed_at']}
        self.save(rec)
        try:
            self.browser.close()
        except Refused as error:
            # Confirmation is durable. A tab-close failure must not lose or repeat a successful submit.
            rec["submission"]["close_error"] = {"code": error.code, "error": str(error)}
            self.save(rec)
        write_json(self.active_path, {})
        self.receipt(f"Applied: {rec['title']} at {rec['company']}. Confirmation is saved in the app.", kind='submission')
        return rec

    @staticmethod
    def application_keys(rec):
        from index import norm_url
        from intake import known_urls
        keys = {norm_url(url) for url in known_urls(rec)}
        if rec.get('variant_of'):
            keys.add(norm_url(rec['variant_of']))
        if rec.get('job_key'):
            keys.add('job:'+str(rec['job_key']))
        return keys

    def duplicate_application(self, rec):
        keys = self.application_keys(rec)
        for path in (self.root / "data/postings").glob("*.json"):
            from workspace import submission_record
            other = submission_record(self.root, read_json(path))
            if other.get("id") != rec["id"] and ((other.get("submission") or {}).get("attempted_at") or read_json(self.adir(other["id"]) / "submit-intent.json", {}).get("attempted_at")) and keys & self.application_keys(other):
                return other["id"]
        return None

    def release(self, rec):
        state = self.active_state()
        if state.get("posting_id") not in (None, rec["id"]):
            raise Refused("FORM_BUSY", "Another application owns the active form.")
        if rec.get("submission", {}).get("attempted_at") and rec.get("status") != "applied":
            raise Refused("SUBMISSION_UNCONFIRMED", "Keep the attempted submission open for confirmation.")
        if state.get("posting_id") == rec["id"]:
            try:
                self.browser.bind(state["handle"])
                self.browser.close()
            except Refused as error:
                self.event(rec, "form slot released after unavailable tab: " + error.code)
        self.invalidate(rec)
        if rec.get("status") not in ("applied","under_review","interview","offer","rejected","closed"):
            rec["status"] = rec.get("ruling", {}).get("decision", "approved")
        self.save(rec)
        write_json(self.active_path, {})
        return rec

    def recipe(self, rec, **kwargs):
        raise Refused('OPENCLI_ADAPTER_REQUIRED', 'Site knowledge belongs in the site OpenCLI adapter commands and notes.')

    def review_copy(self):
        from review_workspace import marker
        return marker(self.root)

    def chat(self, text=None, by="web", reply=False, resolve=None, posting_id=None, field_name=None, off=False):
        if not isinstance(text, str) or not text.strip() or len(text) > 8000:
            raise Refused("CHAT_TEXT", "Write a message of 1 to 8000 characters.")
        if posting_id:
            self.record(posting_id)
        if field_name is not None:
            if not isinstance(field_name,str) or not field_name or not posting_id or field_name not in {b['name'] for b in self.review(posting_id)['boxes']}:
                raise Refused("BAD_BOX", "Choose a field from this application's preview.")
        messages = self.messages()
        message = {"n": max((m['n'] for m in messages), default=0) + 1, "at": now(), "from": "agent" if reply else "user",
                   "text": text, "by": by, "posting_id": posting_id, "field_name": field_name}
        if not reply:
            # Every surface shows where a message stands: sending, delivered, or not delivered and why.
            message["delivery_state"] = "sending"
            if off:
                message.update(delivery_state="not_sent", delivery_error={"code": "REVIEW_COPY",
                    "error": "Chat is off in this review copy. This message was not sent to any agent."})
        if resolve is not None:
            previous = next((item for item in messages if item["n"] == resolve), None)
            if not reply or not previous or previous["from"] != "user":
                raise Refused("CHAT_RESOLVE", "An agent reply can resolve an existing user comment.")
            previous["resolved_at"] = now()
        messages.append(message)
        self.save_messages(messages)
        if not reply and posting_id:
            rec = self.record(posting_id)
            self.invalidate(rec)
            self.save(rec)
        return message

    def deliver_chat(self, message):
        try:
            if self.review_copy():
                from chat_owner import deliver
                tools = Path(__file__).resolve().parent
                receipt = deliver(self.root, f"[Job Search review copy chat, message {message['n']}] {message['text']}\n"
                    f"Application: {message.get('posting_id') or 'general'}. Reply into the app's thread with:\n"
                    f"CAREER_HOME={shlex.quote(str(self.root))} python3 {shlex.quote(str(tools / 'career.py'))} chat --reply --text-file FILE")
            else:
                receipt = self.agents.message(f"[Career app message {message['n']}] {message['text']}\nField: {message.get('field_name') or 'application'}\n"
                f"Application: {message.get('posting_id') or 'general'}. Reply with the career chat command.")
            fields = {"delivery": receipt, "delivery_state": "delivered"}
        except Refused as error:
            failure = {"code": error.code, "error": str(error)}
            if error.code.startswith("ROLE_"):
                failure["role"] = "coordinator"   # the role that reads chat; Settings > Agents sets it up
            fields = {"delivery_error": failure, "delivery_state": "not_sent"}
        with locked(self.root):
            messages = self.messages()
            for stored in messages:
                if stored["n"] == message["n"]:
                    if "delivery" in fields:
                        stored.pop("delivery_error", None)
                        message.pop("delivery_error", None)
                    stored.update(fields)
                    message.update(fields)
            self.save_messages(messages)

    def retry_chat(self, n=None, by="web"):
        """Send a stored chat message that did not reach the agent again; it keeps its place in the thread."""
        from chat_owner import owners
        if self.review_copy() and not owners(self.root):
            raise Refused("REVIEW_COPY", "Chat is off in this review copy. Nothing is sent to any agent.")
        with locked(self.root, blocking=False):
            messages = self.messages()
            message = next((m for m in messages if m.get("n") == n and type(n) is int), None)
            if not message or message.get("from") != "user":
                raise Refused("CHAT_RETRY", "Choose one of your own messages to send again.")
            if not message.get("delivery_error") or message["delivery_error"].get("code") == "REVIEW_COPY":
                raise Refused("CHAT_RETRY", "This message has no failed delivery to retry.")
            message["delivery_state"] = "sending"
            message.setdefault("retries", []).append({"at": now(), "by": by, "after": message["delivery_error"].get("code")})
            self.save_messages(messages)
        self.deliver_chat(message)
        return message

    def messages(self):
        if self.harness:
            path = self.root / 'data/chat/thread.jsonl'
            try:
                raw = path.read_text() if path.exists() else ''
                messages = [json.loads(line) for line in raw.splitlines() if line.strip()]
                if raw and not raw.endswith('\n'):
                    raise ValueError('Incomplete chat append')
                ids = [m['n'] for m in messages]
                if any(type(n) is not int or n < 1 for n in ids) or len(set(ids)) != len(ids):
                    raise ValueError('Invalid chat sequence')
                return messages
            except (ValueError, TypeError, KeyError) as error:
                raise Refused('WORKSPACE_RECORD', 'Unreadable or incomplete chat thread; repair the saved copy before writing.') from error
        return read_json(self.root / "data/chat.json", [])

    def chat_page(self, *, since=0, known=None):
        from chat_read import page
        return page(self, since=since, known=known)

    def save_messages(self, messages):
        if self.harness:
            write_text(self.root/'data/chat/thread.jsonl', ''.join(json.dumps(m, ensure_ascii=False)+'\n' for m in messages))
        else:
            write_json(self.root/'data/chat.json', messages)

    def setup(self, resume, by="agent"):
        """Propose from resume text for a short chat; retain all saved decisions."""
        resume = Path(resume).expanduser().resolve()
        if not resume.is_file():
            raise Refused("RESUME_REQUIRED", "Provide extracted resume text in the person's workspace.")
        path = self.root / "data/setup.json"
        state = read_json(path, {})
        proposal = state.get("proposal") or self.agents.task("setup", {"resume": resume.read_text()})
        if not isinstance(proposal.get("profile"), dict) or not isinstance(proposal.get("targets"), dict):
            raise Refused("SETUP_OUTPUT", "The agent must propose profile and targets objects.")
        for name, filename in (("profile", "profile.yml"), ("targets", "companies.yml")):
            target = self.root / filename
            current = yaml.safe_load(target.read_text()) if target.exists() else None
            if current and (name == "profile" or current.get("companies")):
                proposal[name] = current
        write_json(path, {"proposal": proposal})
        self.settings = read_json(self.root / "settings.json", {})
        if not self.settings.get("resume"):
            self.settings["resume"] = str(resume)
        write_json(self.root / "settings.json", self.settings)
        return proposal

    def save_decision(self, target, value):
        """Save what the person said in chat through the same effect as Questions."""
        import questions
        paths = self.question_paths()
        if not isinstance(target, dict) or not target:
            raise Refused("BAD_TARGET", "Supply a nonempty answer target object.")
        if not any(target.get(key) for key in ("question_id", "setup_object", "setting", "profile_key",
                                               "job_site", "job_country", "form_facts", "form_question")):
            raise Refused("BAD_TARGET", "Choose a profile, setting, job fact or existing question target.")
        if target.get("question_id"):
            return questions.answer(paths, target["question_id"], value.strip(), by="chat")
        q = {"id": "chat", "applies_to": target, "answer": value.strip(), "status": "answered",
             "answered_at": now(), "answer_source": "chat", "kind": "text"}
        with questions.locked(paths):
            return {"saved": questions._effect(paths, q)}
