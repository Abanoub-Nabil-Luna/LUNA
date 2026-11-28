import argparse
import json
import sys
from pathlib import Path

from control_tower.database import Database
from control_tower.services import ControlTowerService


DEFAULT_DB = Path.home() / ".luna_labs" / "control_tower.db"


def output(value) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))


def read_sensitive_input(prompt_file=None, prompt_stdin=False) -> str:
    """Read private handoff content from a file or stdin, never a CLI literal."""
    if bool(prompt_file) == bool(prompt_stdin):
        raise ValueError("Choose exactly one of --prompt-file or --prompt-stdin.")
    if prompt_stdin:
        return sys.stdin.read()
    path = Path(prompt_file).expanduser()
    return path.read_text(encoding="utf-8")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="control-tower",
        description="LUNA LABS Control Tower - local, free, human-in-the-loop management.",
    )
    parser.add_argument("--db", default=str(DEFAULT_DB), help="SQLite database path.")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init")
    sub.add_parser("dashboard")

    project = sub.add_parser("project-create")
    project.add_argument("name")
    project.add_argument("--description", default="")
    project.add_argument("--priority", default="MEDIUM", choices=["LOW", "MEDIUM", "HIGH", "CRITICAL"])

    sub.add_parser("projects")

    task = sub.add_parser("task-create")
    task.add_argument("project_id", type=int)
    task.add_argument("title")
    task.add_argument("--description", default="")
    task.add_argument("--priority", default="MEDIUM", choices=["LOW", "MEDIUM", "HIGH", "CRITICAL"])
    task.add_argument("--acceptance", default="")

    task_list = sub.add_parser("tasks")
    task_list.add_argument("--project", type=int)
    task_list.add_argument("--state")

    transition = sub.add_parser("task-transition")
    transition.add_argument("task_id", type=int)
    transition.add_argument("state")
    transition.add_argument("--reason", default="")

    sub.add_parser("team")

    provider = sub.add_parser("provider-register")
    provider.add_argument("name")
    provider.add_argument("service_type")
    provider.add_argument("--url", default="")
    provider.add_argument("--role", default="")

    sub.add_parser("providers")

    handoff = sub.add_parser("handoff-create")
    handoff.add_argument("provider_id", type=int)
    handoff.add_argument("objective")
    handoff.add_argument("--task", type=int)
    handoff.add_argument("--type", default="ANALYSIS")
    handoff.add_argument("--class", dest="data_class", default="PUBLIC",
                         choices=["PUBLIC", "INTERNAL", "CONFIDENTIAL", "SECRET"])
    prompt_source = handoff.add_mutually_exclusive_group(required=True)
    prompt_source.add_argument("--prompt-file", help="Read sensitive prompt text from a UTF-8 file.")
    prompt_source.add_argument("--prompt-stdin", action="store_true",
                               help="Read sensitive prompt text from standard input.")

    response = sub.add_parser("handoff-response")
    response.add_argument("handoff_id", type=int)
    response.add_argument("text")

    review = sub.add_parser("review-create")
    review.add_argument("summary")
    review.add_argument("--task", type=int)
    review.add_argument("--handoff", type=int)
    review.add_argument("--reviewer", type=int)

    review_resolve = sub.add_parser("review-resolve")
    review_resolve.add_argument("review_id", type=int)
    review_resolve.add_argument("status", choices=["APPROVED", "CHANGES_REQUESTED", "REJECTED"])
    review_resolve.add_argument("--reason", default="")

    usage = sub.add_parser("usage-record")
    usage.add_argument("provider_id", type=int)
    usage.add_argument("usage_type", choices=["TEXT", "VOICE", "IMAGE", "REQUEST"])
    usage.add_argument("amount", type=float)
    usage.add_argument("unit")
    usage.add_argument("period")

    audit = sub.add_parser("audit")
    audit.add_argument("--limit", type=int, default=100)

    backup = sub.add_parser("backup")
    backup.add_argument("destination")

    sub.add_parser("integrity")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    db = Database(Path(args.db).expanduser())
    db.initialize()
    service = ControlTowerService(db)

    try:
        if args.command == "init":
            output({"database": str(db.path), "integrity": db.integrity_check()})
        elif args.command == "dashboard":
            output(service.dashboard())
        elif args.command == "project-create":
            output({"id": service.create_project(args.name, args.description, args.priority)})
        elif args.command == "projects":
            output(service.list_projects())
        elif args.command == "task-create":
            output({"id": service.create_task(args.project_id, args.title, args.description,
                                              priority=args.priority, acceptance_criteria=args.acceptance)})
        elif args.command == "tasks":
            output(service.list_tasks(args.project, args.state))
        elif args.command == "task-transition":
            service.transition_task(args.task_id, args.state, args.reason)
            output({"updated": args.task_id, "state": args.state})
        elif args.command == "team":
            output(service.list_members())
        elif args.command == "provider-register":
            output({"id": service.register_provider(args.name, args.service_type, args.url, args.role)})
        elif args.command == "providers":
            output(service.list_providers())
        elif args.command == "handoff-create":
            prompt = read_sensitive_input(args.prompt_file, args.prompt_stdin)
            output({"id": service.create_handoff(args.task, args.provider_id, args.objective,
                                                 args.type, args.data_class, prompt)})
        elif args.command == "handoff-response":
            service.save_handoff_response(args.handoff_id, args.text)
            output({"updated": args.handoff_id, "status": "RESPONSE_CAPTURED"})
        elif args.command == "review-create":
            output({"id": service.create_review(args.task, args.handoff, args.reviewer, args.summary)})
        elif args.command == "review-resolve":
            service.resolve_review(args.review_id, args.status, args.reason)
            output({"review": args.review_id, "status": args.status})
        elif args.command == "usage-record":
            output({"id": service.record_usage(args.provider_id, args.usage_type, args.amount,
                                               args.unit, args.period)})
        elif args.command == "audit":
            output(service.audit_rows(args.limit))
        elif args.command == "backup":
            path = db.backup(Path(args.destination).expanduser())
            output({"backup": str(path), "integrity": Database(path).integrity_check()})
        elif args.command == "integrity":
            output({"integrity": db.integrity_check()})
        return 0
    except (ValueError, OSError) as exc:
        output({"error": str(exc)})
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
