"""Command-line interface for AgentBox."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from agentbox_cli.errors import ConfigError, SandboxError
from agentbox_cli.models import load_policy, load_task
from agentbox_cli.runtime import run_agent
from agentbox_cli.trace import write_error_trace


def _try_write_error_trace(out_path: Path | None, message: str, task_text: str = "") -> None:
    if out_path is None:
        return
    try:
        write_error_trace(out_path, message=message, task=task_text)
    except OSError as exc:
        print(f"Warning: could not write error trace to '{out_path}': {exc}", file=sys.stderr)


def _cmd_run(args: argparse.Namespace) -> int:
    task_path = Path(args.task)
    policy_path = Path(args.policy)
    out_path = Path(args.out)

    try:
        task = load_task(task_path)
        policy = load_policy(policy_path)
    except ConfigError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        _try_write_error_trace(out_path, str(exc))
        return 2

    try:
        recorder = run_agent(task=task, policy=policy)
    except ConfigError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        _try_write_error_trace(out_path, str(exc), task_text=task.task)
        return 2
    except SandboxError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        _try_write_error_trace(out_path, str(exc), task_text=task.task)
        return 1
    except Exception as exc:
        print(f"Error: unexpected runtime failure: {exc}", file=sys.stderr)
        _try_write_error_trace(out_path, str(exc), task_text=task.task)
        return 1

    try:
        recorder.write(out_path)
    except OSError as exc:
        print(f"Error: cannot write trace to '{out_path}': {exc}", file=sys.stderr)
        return 1

    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agentbox",
        description="Run scripted AI agents inside hardened per-agent Docker sandboxes.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser("run", help="Run a single agent task under a policy.")
    run_parser.add_argument("--task", required=True, help="Path to task.json")
    run_parser.add_argument("--policy", required=True, help="Path to policy.yaml")
    run_parser.add_argument("--out", required=True, help="Output path for trace.json")
    run_parser.set_defaults(func=_cmd_run)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        return code if isinstance(code, int) else 2
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
