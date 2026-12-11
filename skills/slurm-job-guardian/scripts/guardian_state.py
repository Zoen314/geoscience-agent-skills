#!/usr/bin/env python3
"""Store local Slurm monitoring state and classify scheduler observations."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


SCHEMA_VERSION = 1
GENERAL_FAILURE_LIMIT = 5
CONFIGURATION_FAILURE_LIMIT = 5
ACTIVE_STATES = {
    "PENDING",
    "CONFIGURING",
    "RUNNING",
    "COMPLETING",
    "SUSPENDED",
    "RESIZING",
}
FAILURE_STATES = {
    "BOOT_FAIL",
    "CANCELLED",
    "DEADLINE",
    "FAILED",
    "NODE_FAIL",
    "OUT_OF_MEMORY",
    "PREEMPTED",
    "REVOKED",
    "SPECIAL_EXIT",
    "TIMEOUT",
}
TERMINAL_MONITOR_STATUSES = {"completed", "needs_human", "cancelled"}
FORBIDDEN_CHANGE_TOKENS = {
    "barostat",
    "cutoff",
    "dataset",
    "dt",
    "ediff",
    "ediffg",
    "encut",
    "ensemble",
    "kpoints",
    "model",
    "npt",
    "nve",
    "nvt",
    "potential",
    "pressure",
    "pstress",
    "smass",
    "tebeg",
    "teend",
    "temperature",
    "thermostat",
    "timestep",
}
SENSITIVE_FIELD_TOKENS = {
    "apikey",
    "authorization",
    "cookie",
    "credential",
    "password",
    "passwd",
    "privatekey",
    "refreshtoken",
    "secret",
    "token",
    "totp",
}
SENSITIVE_ASSIGNMENT_RE = re.compile(
    r"(?i)\b(password|passwd|token|access[_-]?token|refresh[_-]?token|"
    r"api[_-]?key|secret|cookie|authorization)\b\s*[:=]\s*"
    r"(?:bearer\s+)?[^\s,;]+"
)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _safe_monitor_id(value: str) -> str:
    if not value or not re.fullmatch(r"[A-Za-z0-9_.-]+", value):
        raise ValueError("monitor_id must contain only letters, digits, dot, dash, or underscore")
    return value


def _normalize_state(value: Any) -> str:
    normalized = str(value or "UNKNOWN").strip().upper().split()[0].split("+")[0]
    if normalized == "OUT_OF_ME":
        return "OUT_OF_MEMORY"
    return normalized


def _sanitize_text(value: str) -> str:
    return SENSITIVE_ASSIGNMENT_RE.sub(
        lambda match: f"{match.group(1)}=<redacted>", value
    )


def _write_state(state_file: Path, state: dict[str, Any]) -> None:
    state_file.parent.mkdir(parents=True, exist_ok=True)
    temp_file = state_file.with_name(f".{state_file.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temp_file.open("w", encoding="utf-8", newline="\n") as handle:
            json.dump(state, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_file, state_file)
    finally:
        if temp_file.exists():
            temp_file.unlink()


def load_state(state_file: str | Path) -> dict[str, Any]:
    path = Path(state_file)
    with path.open("r", encoding="utf-8") as handle:
        state = json.load(handle)
    if state.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"unsupported state schema: {state.get('schema_version')!r}")
    return state


def find_active_monitors(
    state_root: str | Path, *, cluster: str, job_id: str
) -> list[Path]:
    root = Path(state_root)
    if not root.exists():
        return []
    matches: list[Path] = []
    for candidate in root.glob("*.json"):
        try:
            state = load_state(candidate)
        except (OSError, ValueError, json.JSONDecodeError):
            continue
        if state.get("status") != "active" or state.get("cluster") != cluster:
            continue
        known_jobs = set(state.get("job_lineage") or [])
        known_jobs.add(str(state.get("root_job_id") or ""))
        known_jobs.add(str(state.get("current_job_id") or ""))
        if str(job_id) in known_jobs:
            matches.append(candidate)
    return sorted(matches)


def create_monitor(
    *,
    state_root: str | Path,
    monitor_id: str,
    cluster: str,
    job_id: str,
    interval_hours: int,
    email_to: str,
    workdir: str,
    submit_command: str,
    slurm_script: str | None = None,
    script_sha256: str | None = None,
    stdout_path: str | None = None,
    stderr_path: str | None = None,
) -> Path:
    monitor_id = _safe_monitor_id(monitor_id)
    if not cluster.strip():
        raise ValueError("cluster is required")
    if not str(job_id).strip():
        raise ValueError("job_id is required")
    if int(interval_hours) < 1:
        raise ValueError("interval_hours must be at least 1")
    if "@" not in email_to:
        raise ValueError("email_to must be an email address")
    if _sanitize_text(submit_command) != submit_command:
        raise ValueError("submit_command contains a sensitive assignment")

    state_file = Path(state_root) / f"{monitor_id}.json"
    duplicate_monitors = find_active_monitors(
        state_root, cluster=cluster.strip(), job_id=str(job_id)
    )
    if duplicate_monitors:
        raise FileExistsError(
            f"active monitor already exists: {duplicate_monitors[0]}"
        )
    if state_file.exists():
        raise FileExistsError(f"monitor state already exists: {state_file}")

    created_at = utc_now()
    state = {
        "schema_version": SCHEMA_VERSION,
        "monitor_id": monitor_id,
        "status": "active",
        "cluster": cluster.strip(),
        "interval_hours": int(interval_hours),
        "email_to": email_to.strip(),
        "root_job_id": str(job_id),
        "current_job_id": str(job_id),
        "job_lineage": [str(job_id)],
        "workdir": workdir,
        "submit_command": submit_command,
        "slurm_script": slurm_script,
        "script_sha256": script_sha256,
        "stdout_path": stdout_path,
        "stderr_path": stderr_path,
        "automation_id": None,
        "automation_name": None,
        "automation_kind": "heartbeat",
        "automation_destination": "thread",
        "automation_paused_at": None,
        "notification_pending": False,
        "notification_sent_at": None,
        "escalation_reason": None,
        "general_failure_limit": GENERAL_FAILURE_LIMIT,
        "configuration_failure_limit": CONFIGURATION_FAILURE_LIMIT,
        "general_failure_count": 0,
        "configuration_failure_count": 0,
        "configuration_failure_streak": 0,
        "handled_terminal_jobs": [],
        "awaiting_resubmission": False,
        "last_slurm_state": None,
        "last_progress_fingerprint": None,
        "last_checked_at": None,
        "created_at": created_at,
        "updated_at": created_at,
        "history": [
            {
                "at": created_at,
                "event": "monitor_created",
                "job_id": str(job_id),
                "cluster": cluster.strip(),
                "interval_hours": int(interval_hours),
            }
        ],
    }
    _write_state(state_file, state)
    return state_file


def _decision(action: str, **overrides: Any) -> dict[str, Any]:
    result = {
        "action": action,
        "allow_resubmit": False,
        "pause_automation": False,
        "notify_email": False,
        "reason": action,
    }
    result.update(overrides)
    return result


def _append_history(state: dict[str, Any], event: str, **fields: Any) -> None:
    item = {"at": utc_now(), "event": event}
    item.update(fields)
    state["history"].append(item)


def _record_failure(
    state: dict[str, Any], *, job_id: str, failure_class: str, detail: str
) -> dict[str, Any]:
    if job_id in state["handled_terminal_jobs"]:
        return _decision("awaiting_resubmission")

    state["handled_terminal_jobs"].append(job_id)
    state["general_failure_count"] += 1
    if failure_class == "configuration":
        state["configuration_failure_count"] += 1
        state["configuration_failure_streak"] += 1
    else:
        state["configuration_failure_streak"] = 0
    state["awaiting_resubmission"] = True
    _append_history(
        state,
        "job_failed",
        job_id=job_id,
        failure_class=failure_class,
        detail=detail,
        general_failure_count=state["general_failure_count"],
        configuration_failure_count=state["configuration_failure_count"],
        configuration_failure_streak=state["configuration_failure_streak"],
    )

    if state["configuration_failure_streak"] >= state["configuration_failure_limit"]:
        state["status"] = "needs_human"
        state["awaiting_resubmission"] = False
        state["notification_pending"] = True
        return _decision(
            "pause_escalate",
            pause_automation=True,
            notify_email=True,
            reason="configuration_failure_limit",
        )
    if state["general_failure_count"] >= state["general_failure_limit"]:
        state["status"] = "needs_human"
        state["awaiting_resubmission"] = False
        state["notification_pending"] = True
        return _decision(
            "pause_escalate",
            pause_automation=True,
            notify_email=True,
            reason="general_failure_limit",
        )
    return _decision(
        "retry",
        allow_resubmit=True,
        reason=f"{failure_class}_failure",
    )


def record_observation(
    state_file: str | Path, observation: dict[str, Any]
) -> dict[str, Any]:
    path = Path(state_file)
    state = load_state(path)
    if state["status"] in TERMINAL_MONITOR_STATUSES:
        if state.get("automation_paused_at"):
            return _decision("terminal_pause_verified")
        return _decision("already_terminal", pause_automation=True)

    checked_at = utc_now()
    kind = str(observation.get("kind") or "slurm")
    job_id = str(observation.get("job_id") or state["current_job_id"])
    detail = _sanitize_text(str(observation.get("detail") or ""))

    if kind == "connection_unavailable":
        state["last_checked_at"] = checked_at
        state["updated_at"] = checked_at
        _append_history(state, "connection_unavailable", detail=detail)
        decision = _decision("defer", reason="connection_unavailable")
        _write_state(path, state)
        return decision

    if job_id != state["current_job_id"]:
        decision = _decision("stale_observation", reason="job_id_not_current")
        _append_history(
            state,
            "stale_observation",
            observed_job_id=job_id,
            current_job_id=state["current_job_id"],
        )
        state["updated_at"] = checked_at
        _write_state(path, state)
        return decision

    slurm_state = _normalize_state(observation.get("slurm_state"))
    exit_code = str(observation.get("exit_code") or "")
    raw_progress = observation.get("progress_fingerprint")
    progress = _sanitize_text(str(raw_progress)) if raw_progress is not None else None
    previous_slurm_state = state.get("last_slurm_state")
    previous_progress = state.get("last_progress_fingerprint")

    if slurm_state == "COMPLETED" and exit_code == "0:0":
        state["status"] = "completed"
        state["awaiting_resubmission"] = False
        state["notification_pending"] = False
        state["handled_terminal_jobs"].append(job_id)
        _append_history(state, "job_completed", job_id=job_id, exit_code=exit_code)
        decision = _decision(
            "pause_complete", pause_automation=True, reason="completed_zero_exit"
        )
    elif slurm_state in FAILURE_STATES:
        failure_class = str(observation.get("failure_class") or "recoverable")
        if failure_class == "user_cancelled":
            state["status"] = "cancelled"
            state["awaiting_resubmission"] = False
            _append_history(state, "job_cancelled_by_user", job_id=job_id)
            decision = _decision(
                "pause_cancelled", pause_automation=True, reason="user_cancelled"
            )
        else:
            decision = _record_failure(
                state,
                job_id=job_id,
                failure_class=failure_class,
                detail=detail,
            )
    elif slurm_state in ACTIVE_STATES:
        if (
            slurm_state == "RUNNING"
            and previous_slurm_state == "RUNNING"
            and progress is not None
            and progress == previous_progress
        ):
            _append_history(
                state,
                "possible_stall",
                job_id=job_id,
                progress_fingerprint=progress,
                detail=detail,
            )
            decision = _decision(
                "investigate_stall", reason="one_check_cycle_without_progress"
            )
        else:
            decision = _decision("continue", reason=f"slurm_{slurm_state.lower()}")
    else:
        decision = _decision("continue_unverified", reason="unknown_slurm_state")

    state["last_slurm_state"] = slurm_state
    if progress is not None:
        state["last_progress_fingerprint"] = progress
    state["last_checked_at"] = checked_at
    state["updated_at"] = checked_at
    _write_state(path, state)
    return decision


def _walk_change_keys(value: Any) -> list[str]:
    keys: list[str] = []
    if isinstance(value, dict):
        for key, child in value.items():
            keys.append(str(key))
            keys.extend(_walk_change_keys(child))
    elif isinstance(value, list):
        for child in value:
            keys.extend(_walk_change_keys(child))
    return keys


def _validate_changes(changes: dict[str, Any]) -> None:
    for key in _walk_change_keys(changes):
        normalized = re.sub(r"[^a-z0-9]", "", key.lower())
        if any(token in normalized for token in SENSITIVE_FIELD_TOKENS):
            raise ValueError(f"sensitive field is forbidden in state: {key}")
        if any(
            normalized == token or token in normalized
            for token in FORBIDDEN_CHANGE_TOKENS
        ):
            raise ValueError(f"forbidden scientific parameter change: {key}")


def _sanitize_structure(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _sanitize_structure(child) for key, child in value.items()}
    if isinstance(value, list):
        return [_sanitize_structure(child) for child in value]
    if isinstance(value, str):
        return _sanitize_text(value)
    return value


def record_resubmission(
    state_file: str | Path, *, new_job_id: str, changes: dict[str, Any]
) -> dict[str, Any]:
    path = Path(state_file)
    state = load_state(path)
    if state["status"] != "active":
        raise ValueError(f"cannot resubmit a {state['status']} monitor")
    if not state["awaiting_resubmission"]:
        raise ValueError("monitor is not awaiting resubmission")
    if not str(new_job_id).strip():
        raise ValueError("new_job_id is required")
    if str(new_job_id) in state["job_lineage"]:
        raise ValueError("new_job_id already exists in job lineage")
    _validate_changes(changes)
    changes = _sanitize_structure(changes)

    previous_job_id = state["current_job_id"]
    state["current_job_id"] = str(new_job_id)
    state["job_lineage"].append(str(new_job_id))
    state["awaiting_resubmission"] = False
    state["last_slurm_state"] = None
    state["last_progress_fingerprint"] = None
    state["updated_at"] = utc_now()
    _append_history(
        state,
        "resubmitted",
        previous_job_id=previous_job_id,
        job_id=str(new_job_id),
        changes=changes,
    )
    _write_state(path, state)
    return state


def set_automation(
    state_file: str | Path,
    *,
    automation_id: str,
    automation_name: str,
    automation_kind: str = "heartbeat",
    automation_destination: str = "thread",
) -> dict[str, Any]:
    if automation_kind != "heartbeat" or automation_destination != "thread":
        raise ValueError("Slurm guardian automation must be a thread heartbeat")
    path = Path(state_file)
    state = load_state(path)
    state["automation_id"] = automation_id
    state["automation_name"] = automation_name
    state["automation_kind"] = automation_kind
    state["automation_destination"] = automation_destination
    state["automation_paused_at"] = None
    state["updated_at"] = utc_now()
    _append_history(
        state,
        "automation_bound",
        automation_id=automation_id,
        automation_name=automation_name,
        automation_kind=automation_kind,
        automation_destination=automation_destination,
    )
    _write_state(path, state)
    return state


def mark_automation_paused(state_file: str | Path) -> dict[str, Any]:
    path = Path(state_file)
    state = load_state(path)
    if state["status"] not in TERMINAL_MONITOR_STATUSES:
        raise ValueError("cannot mark automation paused before monitor is terminal")
    if state.get("notification_pending"):
        raise ValueError("cannot mark automation paused while notification is pending")
    if not state.get("automation_id"):
        raise ValueError("cannot mark an unbound automation paused")
    if state.get("automation_paused_at"):
        return state

    paused_at = utc_now()
    state["automation_paused_at"] = paused_at
    state["updated_at"] = paused_at
    _append_history(
        state,
        "automation_pause_verified",
        automation_id=state["automation_id"],
    )
    _write_state(path, state)
    return state


def mark_notification_sent(state_file: str | Path) -> dict[str, Any]:
    path = Path(state_file)
    state = load_state(path)
    if not state.get("notification_pending"):
        raise ValueError("no notification is pending")
    sent_at = utc_now()
    state["notification_pending"] = False
    state["notification_sent_at"] = sent_at
    state["updated_at"] = sent_at
    _append_history(state, "notification_sent", recipient=state["email_to"])
    _write_state(path, state)
    return state


def escalate_to_human(
    state_file: str | Path, *, reason: str
) -> dict[str, Any]:
    path = Path(state_file)
    state = load_state(path)
    if state["status"] in {"completed", "cancelled"}:
        raise ValueError(f"cannot escalate a {state['status']} monitor")
    state["status"] = "needs_human"
    state["awaiting_resubmission"] = False
    state["notification_pending"] = True
    reason = _sanitize_text(reason)
    state["escalation_reason"] = reason
    state["updated_at"] = utc_now()
    _append_history(state, "manual_intervention_required", reason=reason)
    _write_state(path, state)
    return _decision(
        "pause_escalate",
        pause_automation=True,
        notify_email=True,
        reason="unsafe_or_unavailable_recovery",
    )


def _json_argument(value: str) -> dict[str, Any]:
    parsed = json.loads(value)
    if not isinstance(parsed, dict):
        raise argparse.ArgumentTypeError("value must be a JSON object")
    return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    init = subparsers.add_parser("init")
    init.add_argument("--state-root", required=True)
    init.add_argument("--monitor-id", required=True)
    init.add_argument("--cluster", required=True)
    init.add_argument("--job-id", required=True)
    init.add_argument("--interval-hours", required=True, type=int)
    init.add_argument("--email-to", required=True)
    init.add_argument("--workdir", required=True)
    init.add_argument("--submit-command", required=True)
    init.add_argument("--slurm-script")
    init.add_argument("--script-sha256")
    init.add_argument("--stdout-path")
    init.add_argument("--stderr-path")

    observe = subparsers.add_parser("observe")
    observe.add_argument("--state-file", required=True)
    observe.add_argument("--kind", default="slurm")
    observe.add_argument("--job-id")
    observe.add_argument("--slurm-state")
    observe.add_argument("--exit-code")
    observe.add_argument("--progress-fingerprint")
    observe.add_argument("--failure-class")
    observe.add_argument("--detail", default="")

    resubmit = subparsers.add_parser("resubmit")
    resubmit.add_argument("--state-file", required=True)
    resubmit.add_argument("--new-job-id", required=True)
    resubmit.add_argument("--changes-json", required=True, type=_json_argument)

    bind = subparsers.add_parser("set-automation")
    bind.add_argument("--state-file", required=True)
    bind.add_argument("--automation-id", required=True)
    bind.add_argument("--automation-name", required=True)
    bind.add_argument("--automation-kind", default="heartbeat")
    bind.add_argument("--automation-destination", default="thread")

    paused = subparsers.add_parser("mark-paused")
    paused.add_argument("--state-file", required=True)

    notify = subparsers.add_parser("mark-notified")
    notify.add_argument("--state-file", required=True)

    escalate = subparsers.add_parser("escalate")
    escalate.add_argument("--state-file", required=True)
    escalate.add_argument("--reason", required=True)

    show = subparsers.add_parser("show")
    show.add_argument("--state-file", required=True)

    find = subparsers.add_parser("find")
    find.add_argument("--state-root", required=True)
    find.add_argument("--cluster", required=True)
    find.add_argument("--job-id", required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "init":
        result: Any = create_monitor(
            state_root=args.state_root,
            monitor_id=args.monitor_id,
            cluster=args.cluster,
            job_id=args.job_id,
            interval_hours=args.interval_hours,
            email_to=args.email_to,
            workdir=args.workdir,
            submit_command=args.submit_command,
            slurm_script=args.slurm_script,
            script_sha256=args.script_sha256,
            stdout_path=args.stdout_path,
            stderr_path=args.stderr_path,
        )
        output: Any = {"state_file": str(result)}
    elif args.command == "observe":
        output = record_observation(
            args.state_file,
            {
                "kind": args.kind,
                "job_id": args.job_id,
                "slurm_state": args.slurm_state,
                "exit_code": args.exit_code,
                "progress_fingerprint": args.progress_fingerprint,
                "failure_class": args.failure_class,
                "detail": args.detail,
            },
        )
    elif args.command == "resubmit":
        output = record_resubmission(
            args.state_file,
            new_job_id=args.new_job_id,
            changes=args.changes_json,
        )
    elif args.command == "set-automation":
        output = set_automation(
            args.state_file,
            automation_id=args.automation_id,
            automation_name=args.automation_name,
            automation_kind=args.automation_kind,
            automation_destination=args.automation_destination,
        )
    elif args.command == "mark-paused":
        output = mark_automation_paused(args.state_file)
    elif args.command == "mark-notified":
        output = mark_notification_sent(args.state_file)
    elif args.command == "escalate":
        output = escalate_to_human(args.state_file, reason=args.reason)
    elif args.command == "find":
        output = {
            "matches": [
                str(path)
                for path in find_active_monitors(
                    args.state_root,
                    cluster=args.cluster,
                    job_id=args.job_id,
                )
            ]
        }
    else:
        output = load_state(args.state_file)
    print(json.dumps(output, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
