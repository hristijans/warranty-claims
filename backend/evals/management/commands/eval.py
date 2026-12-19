"""`manage.py eval ...`: the Builder's evaluation commands. There is no screen for any of it.

eval case add --policy 1 --name "..." --answer Voltage=12 --expected reject [--tag boundary]
eval case update CASE_ID --expected reject
eval case list --policy 1
eval seed --policy 1
eval run engine --version 3 [--ci]
eval runs --policy 1
eval show RUN_ID
eval compare RUN_A RUN_B [--summary] [--save]
"""

import argparse
import json
from datetime import date
from typing import Any

from django.core.management.base import BaseCommand, CommandError

from commands.errors import CommandError as DomainError
from engine import RuleSetInvalid
from evals import service
from evals.models import EvalRun


def _answer(text: str) -> tuple[str, Any]:
    name, sep, raw = text.partition("=")
    if not sep or not name.strip():
        raise argparse.ArgumentTypeError("use --answer 'Fact name=value'")
    raw = raw.strip()
    if raw.lower() in ("true", "false"):
        return name.strip(), raw.lower() == "true"
    if "|" in raw:
        return name.strip(), [part.strip() for part in raw.split("|")]
    return name.strip(), raw  # numbers stay text; the fact's type converts them at run time


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> Any:
        raise CommandError(message)


def _parser() -> argparse.ArgumentParser:
    p = Parser(prog="manage.py eval")
    sub = p.add_subparsers(dest="verb", required=True, parser_class=Parser)
    case = sub.add_parser("case").add_subparsers(dest="action", required=True, parser_class=Parser)
    add = case.add_parser("add")
    add.add_argument("--policy", type=int, required=True)
    add.add_argument("--name", required=True)
    add.add_argument("--answer", action="append", type=_answer, default=[])
    add.add_argument("--as-of", type=date.fromisoformat, default=date.today)
    add.add_argument("--expected", required=True)
    add.add_argument("--tag", action="append", default=[])
    add.add_argument("--note", default="")
    add.add_argument("--key", help="add the next version of an existing case")
    add.add_argument("--battery-type", type=int, action="append", default=[])
    upd = case.add_parser("update")
    upd.add_argument("case_id", type=int)
    upd.add_argument("--name")
    upd.add_argument("--answer", action="append", type=_answer)
    upd.add_argument("--expected")
    upd.add_argument("--tag", action="append")
    upd.add_argument("--note")
    lst = case.add_parser("list")
    lst.add_argument("--policy", type=int, required=True)
    seed = sub.add_parser("seed")
    seed.add_argument("--policy", type=int, required=True)
    run = sub.add_parser("run").add_subparsers(dest="kind", required=True, parser_class=Parser)
    eng = run.add_parser("engine")
    eng.add_argument("--version", type=int)
    eng.add_argument("--policy", type=int)
    eng.add_argument("--ci", action="store_true")
    runs = sub.add_parser("runs")
    runs.add_argument("--policy", type=int)
    show = sub.add_parser("show")
    show.add_argument("run_id", type=int)
    show.add_argument("--ci", action="store_true")
    cmp = sub.add_parser("compare")
    cmp.add_argument("run_a", type=int)
    cmp.add_argument("run_b", type=int)
    cmp.add_argument("--summary", action="store_true")
    cmp.add_argument("--save", action="store_true")
    return p


class Command(BaseCommand):
    help = "Evaluation set and runs for the Builder. Run as: manage.py eval <verb> ..."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("words", nargs=argparse.REMAINDER)

    def handle(self, *args: Any, **options: Any) -> None:
        ns = _parser().parse_args(options["words"])
        who = service.BUILDER  # a management command is the Builder at a shell
        out = self.stdout.write
        try:
            self._dispatch(ns, who, out)
        except DomainError as exc:
            raise CommandError(f"{exc.code}: {exc.message}") from None
        except RuleSetInvalid as exc:
            raise CommandError(f"The rule set is invalid: {exc}") from None

    def _dispatch(self, ns: argparse.Namespace, who: Any, out: Any) -> None:
        if ns.verb == "case" and ns.action == "add":
            case = service.add_case(
                who, policy_id=ns.policy, name=ns.name, answers=dict(ns.answer), as_of=ns.as_of,
                expected=ns.expected, tags=ns.tag, note=ns.note, key=ns.key,
                battery_type_ids=ns.battery_type,
            )  # fmt: skip
            out(f"added {case.key} v{case.version} (id {case.pk})")
        elif ns.verb == "case" and ns.action == "update":
            changes = {
                "name": ns.name, "expected": ns.expected, "note": ns.note,
                "answers": dict(ns.answer) if ns.answer is not None else None,
                "tags": ns.tag,
            }  # fmt: skip
            case = service.update_case(who, ns.case_id, **changes)
            out(f"updated {case.key} v{case.version}")
        elif ns.verb == "case" and ns.action == "list":
            out(service.list_text(who, ns.policy))
        elif ns.verb == "seed":
            cases = service.seed(who, ns.policy)
            out(
                f"seeded {len(cases)} case(s): " + ", ".join(f"{x.key} v{x.version}" for x in cases)
            )
        elif ns.verb == "run":
            version = ns.version
            if version is None:
                if ns.policy is None:
                    raise CommandError("give --version or --policy")
                version = service.default_version(service._policy(ns.policy)).pk
            run = service.run_engine(who, version)
            out(service.render_run(run))
            failures = service.gate(run) if ns.ci else []
            if failures:
                raise CommandError("CI gate failed: " + "; ".join(failures))
        elif ns.verb == "runs":
            rows = EvalRun.objects.order_by("-id")
            if ns.policy:
                rows = rows.filter(policy_id=ns.policy)
            service.require_builder(who)
            for r in rows[:50]:
                when = f"{r.created_at:%Y-%m-%d %H:%M}"
                out(f"{r.pk}  {r.run_type:<8} {r.status:<9} set {r.set_version}  {when}")
        elif ns.verb == "show":
            service.require_builder(who)
            run = EvalRun.objects.filter(pk=ns.run_id).first()
            if run is None:
                raise CommandError(f"run {ns.run_id} does not exist")
            out(service.render_run(run))
            failures = service.gate(run) if ns.ci else []
            if failures:
                raise CommandError("CI gate failed: " + "; ".join(failures))
        elif ns.verb == "compare":
            text = service.compare(who, ns.run_a, ns.run_b, summary=ns.summary)
            out(text)
            if ns.save:
                out(f"saved {service.save_markdown(text, ns.run_a, ns.run_b)}")


__all__ = ["Command", "json"]
