#!/usr/bin/env python3
"""Career's command entrance. Browser writes require explicit setup enablement and personal application approval."""
import argparse
import json
import sys
from pathlib import Path

from runtime import HOME, Refused
from workflow import Workflow


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, default=HOME)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("fill", "apply-edits", "approve-submit", "submit", "confirm", "release", "gate", "review"):
        command = commands.add_parser(action)
        command.add_argument("id")
        if action == "approve-submit":
            command.add_argument("--digest", dest="fill_digest", required=True)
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
    command = commands.add_parser("chat")
    command.add_argument("--text-file", type=Path, required=True)
    command.add_argument("--reply", action="store_true")
    command.add_argument("--resolve", type=int)
    command.add_argument("--posting-id")
    commands.add_parser("messages")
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
    workflow = Workflow(args.pop("home"))
    action, pid = args.pop("action"), args.pop("id", None)
    if "value_file" in args:
        path = args.pop("value_file")
        args["value"] = path.read_text() if path else None
    if "text_file" in args:
        args["text"] = args.pop("text_file").read_text()
    if "learning_file" in args:
        path = args.pop("learning_file")
        args["learning"] = json.loads(path.read_text()) if path else {}
    if action == "gate":
        missing = workflow.gate(pid)
        result = {"allowed": not missing, "missing": missing}
    elif action == "review":
        workflow.record(pid)
        result = workflow.review(pid)
    elif action == "events":
        result = workflow.deliveries()
    elif action == "messages":
        result = workflow.messages()
    else:
        if action in ("approve-submit", "box", "pick", "resolve-uncertain"):
            if not sys.stdin.isatty() or input("Type yes to record this personal decision: ") != "yes":
                raise Refused("PERSON_APPROVAL", "The person must decide in the app or type yes in a terminal.")
            args["by"] = "terminal-person"
        elif action == "chat":
            args["by"] = "agent" if args.get("reply") else "terminal-person"
        result = workflow.dispatch(action, pid, **args)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Refused as error:
        print(json.dumps({"ok": False, "code": error.code, "error": str(error)}), file=sys.stderr)
        sys.exit(1)
