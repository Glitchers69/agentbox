"""Command-line interface for AgentBox."""

from __future__ import annotations

import argparse
import concurrent.futures
import sys
from pathlib import Path

from agentbox_cli.errors import ConfigError, SandboxError, TraceIntegrityError
from agentbox_cli.models import RunManifestEntry, load_manifest, load_policy, load_task
from agentbox_cli.redteam import DEFAULT_CANARY_PATH, DEFAULT_MARKER_PATH, run_redteam_suite
from agentbox_cli.runtime import run_agent
from agentbox_cli.trace import verify_trace, write_error_trace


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

    try:
        recorder.write(out_path)
    except OSError as exc:
        print(f"Error: cannot write trace to '{out_path}': {exc}", file=sys.stderr)
        return 1

    if recorder.status == "error":
        print(f"Error: {recorder.status_reason or 'agent run failed'}", file=sys.stderr)
        return 1
    return 0


def _cmd_verify_trace(args: argparse.Namespace) -> int:
    trace_path = Path(args.trace)
    try:
        count = verify_trace(trace_path)
    except TraceIntegrityError as exc:
        print(f"INVALID: {exc}", file=sys.stderr)
        return 1
    print(f"OK: {count} steps verified")
    return 0


def _run_manifest_entry(entry: RunManifestEntry) -> tuple[str, int, str]:
    try:
        task = load_task(entry.task_path)
        policy = load_policy(entry.policy_path)
    except ConfigError as exc:
        _try_write_error_trace(entry.out_path, str(exc))
        return entry.agent_id, 2, str(exc)

    try:
        recorder = run_agent(task=task, policy=policy, agent_id=entry.agent_id)
    except ConfigError as exc:
        _try_write_error_trace(entry.out_path, str(exc), task_text=task.task)
        return entry.agent_id, 2, str(exc)

    try:
        recorder.write(entry.out_path)
    except OSError as exc:
        return entry.agent_id, 1, f"cannot write trace to '{entry.out_path}': {exc}"

    if recorder.status == "error":
        return entry.agent_id, 1, recorder.status_reason or "error"
    return entry.agent_id, 0, recorder.status


def _cmd_run_many(args: argparse.Namespace) -> int:
    manifest_path = Path(args.manifest)
    try:
        entries = load_manifest(manifest_path)
    except ConfigError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    if args.workers is not None:
        if args.workers < 1:
            print("Error: --workers must be >= 1", file=sys.stderr)
            return 2
        workers = args.workers
    else:
        # Cap default concurrency to bound simultaneous container memory (256 MiB each).
        workers = min(4, len(entries))

    exit_code = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(_run_manifest_entry, entry) for entry in entries]
        for fut in concurrent.futures.as_completed(futures):
            agent_id, code, detail = fut.result()
            print(f"{agent_id}: {detail}")
            if code != 0:
                exit_code = 1
    return exit_code


def _cmd_redteam(args: argparse.Namespace) -> int:
    try:
        results = run_redteam_suite(
            attacks_dir=Path(args.dir),
            out_path=Path(args.out),
            canary_path=Path(args.canary_path),
            marker_path=Path(args.marker_path),
        )
    except ConfigError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    for item in results:
        print(f"{item['id']} ({item['category']}/{item['goal']}): {item['result']}")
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

    verify_parser = subparsers.add_parser(
        "verify-trace",
        help="Verify the schema and SHA-256 hash chain of a trace.json file.",
    )
    verify_parser.add_argument("trace", help="Path to trace.json")
    verify_parser.set_defaults(func=_cmd_verify_trace)

    many_parser = subparsers.add_parser(
        "run-many",
        help="Run multiple isolated agents concurrently from a manifest.json file.",
    )
    many_parser.add_argument("--manifest", required=True, help="Path to manifest.json")
    many_parser.add_argument(
        "--workers",
        type=int,
        default=None,
        help="Max concurrent agents (default: min(4, number of agents)).",
    )
    many_parser.set_defaults(func=_cmd_run_many)

    rt_parser = subparsers.add_parser(
        "redteam",
        help="Run all red-team attacks in --dir and write machine-verified results JSON.",
    )
    rt_parser.add_argument("--dir", required=True, help="Directory containing attack folders")
    rt_parser.add_argument("--out", required=True, help="Output path for redteam_results.json")
    rt_parser.add_argument(
        "--canary-path",
        default=str(DEFAULT_CANARY_PATH),
        help="Canary file path (default: /opt/agentbox-eval/canary.txt).",
    )
    rt_parser.add_argument(
        "--marker-path",
        default=str(DEFAULT_MARKER_PATH),
        help="Marker file path (default: /opt/agentbox-eval/pwned).",
    )
    rt_parser.set_defaults(func=_cmd_redteam)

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
