"""Usage report from the audit log: sessions, time, checkpoints and hand-overs per agent.

Everything comes from ``.codebaton/audit.jsonl`` in a repository, so a team can collect
the JSON or CSV output from many repositories without any server.
"""

from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

_SINCE = re.compile(r"^(\d+)([hdw])$")


@dataclass
class AgentStats:
    agent: str
    sessions: int = 0
    minutes: float = 0.0
    checkpoints: int = 0
    handed_over: int = 0  # switches away from this agent at its threshold
    took_over: int = 0  # switches to this agent
    rate_limited: int = 0


@dataclass
class Report:
    since: str
    first_event: str | None
    last_event: str | None
    agents: list[AgentStats] = field(default_factory=list)

    @property
    def switches(self) -> int:
        return sum(a.handed_over for a in self.agents)


def parse_since(value: str, now: float) -> float | None:
    """'24h', '7d', '4w' -> epoch seconds; 'all' -> None."""
    if value == "all":
        return None
    match = _SINCE.match(value)
    if not match:
        raise ValueError("use a number with h, d or w (e.g. 24h, 7d, 4w) or 'all'")
    amount, unit = int(match.group(1)), match.group(2)
    return now - amount * {"h": 3600, "d": 86400, "w": 604800}[unit]


def _ts(entry: dict[str, Any]) -> float | None:
    try:
        return datetime.fromisoformat(str(entry.get("ts"))).timestamp()
    except ValueError:
        return None


def summarize(entries: list[dict[str, Any]], since: float | None, label: str) -> Report:
    stats: dict[str, AgentStats] = {}
    open_sessions: dict[str, float] = {}
    kept: list[dict[str, Any]] = []

    def agent(name: Any) -> AgentStats:
        key = str(name or "unknown")
        return stats.setdefault(key, AgentStats(key))

    for entry in entries:
        ts = _ts(entry)
        if ts is None or (since is not None and ts < since):
            continue
        kept.append(entry)
        event = entry.get("event")
        provider = entry.get("provider")
        if event == "session_start":
            agent(provider).sessions += 1
            open_sessions[str(provider)] = ts
        elif event == "session_end":
            started = open_sessions.pop(str(provider), None)
            if started is not None:
                agent(provider).minutes += (ts - started) / 60
        elif event == "checkpoint":
            agent(provider).checkpoints += 1
        elif event == "switch":
            agent(entry.get("from_provider")).handed_over += 1
            agent(entry.get("to_provider")).took_over += 1
        elif event == "rate_limited":
            agent(provider).rate_limited += 1
    return Report(
        label,
        str(kept[0]["ts"]) if kept else None,
        str(kept[-1]["ts"]) if kept else None,
        sorted(stats.values(), key=lambda a: (-a.sessions, a.agent)),
    )


def render(report: Report) -> str:
    if not report.agents:
        return f"No codebaton activity recorded ({report.since})."
    lines = [
        f"codebaton report · {report.since} · {report.first_event} → {report.last_event}",
        "",
        f"{'agent':<13}{'sessions':>9}{'hours':>8}{'checkpoints':>13}"
        f"{'handed over':>13}{'took over':>11}{'rate-limited':>14}",
    ]
    for a in report.agents:
        lines.append(
            f"{a.agent:<13}{a.sessions:>9}{a.minutes / 60:>8.1f}{a.checkpoints:>13}"
            f"{a.handed_over:>13}{a.took_over:>11}{a.rate_limited:>14}"
        )
    lines += ["", f"Hand-overs at a threshold: {report.switches}"]
    return "\n".join(lines)


def to_json(report: Report) -> str:
    data = asdict(report)
    data["switches"] = report.switches
    return json.dumps(data, indent=2)


def to_csv(report: Report) -> str:
    out = io.StringIO()
    names = list(AgentStats.__dataclass_fields__)
    writer = csv.DictWriter(out, fieldnames=names)
    writer.writeheader()
    for a in report.agents:
        writer.writerow(asdict(a))
    return out.getvalue()
