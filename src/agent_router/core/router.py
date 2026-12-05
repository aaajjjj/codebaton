"""Router: pick the highest-preference provider still under cap, run it, fail over on rate limits.

On every switch the handoff is written first, so the next agent can resume.
"""

from __future__ import annotations

import shlex
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from agent_router.config import TIER_ORDER, ModelRoutingConfig, RouterConfig, Tier
from agent_router.core.audit import AuditLog
from agent_router.core.budget import BudgetManager, ProviderUsage
from agent_router.core.handoff import HandoffStore, Snapshot
from agent_router.core.model_routing import (
    Classifier,
    TierDecision,
    decide_tier,
    native_model,
    next_tier,
)
from agent_router.core.policy import (
    Confirm,
    compile_flags,
    needs_attempt_approval,
    needs_session_approval,
)
from agent_router.plugins.base import (
    Executor,
    ProviderAdapter,
    RunContext,
    RunResult,
    RunStatus,
    Task,
)

OutcomeStatus = Literal["ok", "no_provider", "error", "denied", "gates_failed"]


def select_provider(usages: list[ProviderUsage], exclude: set[str]) -> ProviderUsage | None:
    """First provider in preference order that is under its cap and not excluded."""
    for usage in usages:
        if usage.name not in exclude and usage.under_cap:
            return usage
    return None


@dataclass
class RunOutcome:
    status: OutcomeStatus
    message: str
    provider: str | None = None
    tier: Tier | None = None
    attempts: list[str] = field(default_factory=list)
    commit: str | None = None


class Orchestrator:
    def __init__(
        self,
        repo: Path,
        config: RouterConfig,
        routing: ModelRoutingConfig,
        budget: BudgetManager,
        adapters: Mapping[str, ProviderAdapter],
        audit: AuditLog,
        executor: Executor,
        confirm: Confirm,
        classifier: Classifier | None = None,
    ) -> None:
        self.repo = repo
        self.config = config
        self.routing = routing
        self.budget = budget
        self.adapters = adapters
        self.audit = audit
        self.executor = executor
        self.confirm = confirm
        self.classifier = classifier
        self.handoff = HandoffStore(repo)
        self._providers = {p.name: p for p in config.providers}

    # -- helpers ---------------------------------------------------------------------------

    def _checkpoint(self, message: str) -> str | None:
        if not self.config.git_checkpoint:
            return None
        sha = self.handoff.git_checkpoint(message)
        self.audit.record("checkpoint", message=message, commit=sha)
        return sha

    def _router_handoff(self, task: str, before: Snapshot, done: str, next_step: str) -> None:
        """Write the handoff ourselves if the agent did not, and log the decision."""
        handoff_done, decision_done = self.handoff.agent_updated(before)
        if not handoff_done:
            self.handoff.write_handoff(
                goal=task,
                done=[done],
                next_steps=[next_step],
                questions=["Check the working tree / last checkpoint for partial changes."],
            )
            self.audit.record("handoff_written_by_router", reason=done)
        if not decision_done:
            self.handoff.append_decision("agent-router", done)

    def _run_gates(self) -> tuple[bool, str]:
        for command in self.config.gates:
            result = self.executor.run(shlex.split(command), self.repo, 1800)
            if result.returncode != 0:
                return False, command
        return True, ""

    # -- main flow -------------------------------------------------------------------------

    def run(
        self,
        task_text: str,
        *,
        override: str | None = None,
        task_type: str | None = None,
        paths: list[str] | None = None,
    ) -> RunOutcome:
        decision: TierDecision = decide_tier(
            task_text,
            self.routing,
            override=override,
            task_type=task_type,
            paths=paths,
            classifier=self.classifier,
        )
        self.audit.record(
            "tier_decision",
            task=task_text,
            tier=decision.tier,
            reason=decision.reason,
            task_type=decision.task_type,
            confidence=decision.confidence,
        )
        profile = self.config.profile
        if needs_session_approval(profile):
            approved = self.confirm(f"Run task with agent-router (profile {profile})?")
            self.audit.record("approval", scope="session", approved=approved)
            if not approved:
                return RunOutcome("denied", "Session not approved; nothing ran.")

        tier: Tier = decision.tier
        tier_retry_used = False
        rate_limited: set[str] = set()
        attempts: list[str] = []

        while True:
            usages = self.budget.all_usage()
            choice = select_provider(usages, rate_limited)
            self.audit.record(
                "route",
                usage={
                    u.name: {
                        "percent": round(u.percent, 1),
                        "cap": u.cap_percent,
                        "source": u.source,
                        "exhausted": u.exhausted,
                    }
                    for u in usages
                },
                chosen=choice.name if choice else None,
                skipped=[u.name for u in usages if choice is None or u.name != choice.name],
                tier=tier,
            )
            if choice is None:
                msg = "No provider is under its cap; task not run."
                if attempts:
                    msg = f"All providers exhausted after: {', '.join(attempts)}."
                self.audit.record("no_provider", attempts=attempts)
                return RunOutcome("no_provider", msg, tier=tier, attempts=attempts)

            name = choice.name
            if needs_attempt_approval(profile):
                approved = self.confirm(f"Run '{name}' ({tier}) on this task?")
                self.audit.record("approval", scope="attempt", provider=name, approved=approved)
                if not approved:
                    return RunOutcome(
                        "denied", f"Attempt on {name} not approved.", name, tier, attempts
                    )

            provider = self._providers[name]
            model, effort = native_model(self.routing, provider.adapter_name, tier)
            context = RunContext(
                prompt=self.handoff.build_prompt(task_text, name),
                model=model,
                reasoning_effort=effort,
                permission_args=compile_flags(
                    profile,
                    provider.adapter_name,
                    self.config.allowed_commands,
                    allow_web=self.config.allow_web,
                    allow_push=self.config.allow_push,
                    allow_all_commands=self.config.allow_all_commands,
                ),
                timeout_seconds=provider.timeout_seconds,
            )
            before = self.handoff.snapshot()
            self.budget.record_run(name)
            attempts.append(f"{name}:{tier}")
            result: RunResult = self.adapters[name].run(Task(task_text, self.repo), context)
            self.budget.record_usage(name, result.usage)
            self.audit.record(
                "provider_call",
                provider=name,
                model=model or "(cli default)",
                reasoning_effort=effort,
                status=result.status.value,
                argv=result.argv,
                detail=result.detail[-500:],
            )

            if result.status is RunStatus.RATE_LIMITED:
                until = self.budget.mark_exhausted(name)
                rate_limited.add(name)
                self.audit.record("rate_limited", provider=name, exhausted_until=until)
                self._router_handoff(
                    task_text,
                    before,
                    done=f"{name} hit a rate limit mid-task; switching provider.",
                    next_step=f"Resume and finish the task: {task_text}",
                )
                self._checkpoint(f"chore(agent-router): checkpoint, {name} rate-limited")
                continue

            if result.status is RunStatus.ERROR:
                self._router_handoff(
                    task_text,
                    before,
                    done=f"{name} failed: {result.detail[-200:] or 'non-zero exit'}",
                    next_step=f"Investigate the failure, then retry: {task_text}",
                )
                sha = self._checkpoint(f"chore(agent-router): checkpoint, {name} failed")
                return RunOutcome(
                    "error", f"{name} failed; see audit log.", name, tier, attempts, sha
                )

            # OK
            handoff_done, decision_done = self.handoff.agent_updated(before)
            if not (handoff_done and decision_done):
                self.audit.record(
                    "agent_skipped_handoff",
                    provider=name,
                    handoff=handoff_done,
                    decisions=decision_done,
                )
                self._router_handoff(
                    task_text,
                    before,
                    done=f"{name} completed the task (agent did not update HANDOFF.md): "
                    f"{result.output[-300:]}",
                    next_step="Review the change and pick the next task.",
                )

            gates_ok, failed = self._run_gates()
            if not gates_ok:
                self.audit.record("gate_failed", provider=name, tier=tier, command=failed)
                up = next_tier(tier)
                if up is not None and not tier_retry_used:
                    self._checkpoint(f"chore(agent-router): checkpoint, gates failed on {tier}")
                    self.audit.record("tier_retry", from_tier=tier, to_tier=up)
                    tier, tier_retry_used = up, True
                    continue
                sha = self._checkpoint(f"chore(agent-router): {name} ({tier}), gates failed")
                return RunOutcome(
                    "gates_failed", f"Gate failed: {failed}", name, tier, attempts, sha
                )

            sha = self._checkpoint(f"chore(agent-router): {name} ({tier}): {task_text[:60]}")
            return RunOutcome("ok", f"Done by {name} ({tier}).", name, tier, attempts, sha)


__all__ = ["TIER_ORDER", "Orchestrator", "RunOutcome", "select_provider"]
