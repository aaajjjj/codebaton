"""Chat engine: a conversation that keeps going across agents.

Each message goes to the current agent in headless mode, continuing its session. After
every reply the router knows the agent's real usage (it comes with the reply) and:

- at ``cap - warn_margin`` (e.g. 35% for a 40% cap) asks the agent, once, to bring
  HANDOFF.md fully up to date;
- at or over the cap, sends the *next* message to the next agent in ``router.yaml`` order,
  starting it with AGENTS.md, HANDOFF.md and the recent conversation;
- on a hard rate limit mid-reply, writes the handoff itself (no tokens) and retries the same
  message on the next agent;
- when every coding agent is over its cap, falls back to Ollama (chat only) if configured.

After every reply that changed files, a git checkpoint is committed (free, no tokens).
The user can pin an agent (``/use codex``) or a tier (``/model sonnet``) at any time.

This module has no terminal I/O: the CLI renders notices, progress and replies.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from agent_router.config import TIER_ORDER, ModelRoutingConfig, RouterConfig, Tier
from agent_router.core.audit import AuditLog
from agent_router.core.budget import BudgetManager, ProviderUsage
from agent_router.core.handoff import HandoffStore
from agent_router.core.model_routing import Classifier, decide_tier, native_model
from agent_router.core.policy import Confirm, compile_flags, needs_attempt_approval
from agent_router.core.router import select_provider
from agent_router.plugins.base import (
    ProgressCallback,
    ProviderAdapter,
    RunContext,
    RunResult,
    RunStatus,
    Task,
)

CHAT_INSTRUCTIONS = """
---
You are in an ongoing chat with the user. Keep HANDOFF.md current: whenever you finish a
meaningful step that changes files (a page, a feature, a fix), update its "## Done" and
"## Next" sections in a line or two. Plain questions need no update. Another agent may take
over at any time and will rely on it.
Do not commit; the router makes git checkpoints.
"""

WRAP_UP_PROMPT = (
    "Usage note from the router: you are close to your usage limit and another agent may "
    "take over after this. Bring HANDOFF.md fully up to date now (## Goal, ## Done, "
    "## Next, ## Open questions) so a different agent can continue without asking, append "
    "one line to decisions.log, then reply with just: handoff updated."
)

HELP = """Commands:
  /status                 usage of every agent vs its threshold
  /use <agent>|auto       pin an agent (e.g. /use codex), or go back to automatic
  /model <tier>|auto      pin a tier: haiku, sonnet or opus (or automatic)
  /handoff                ask the current agent to update HANDOFF.md now
  /new                    start fresh conversations (shared files are kept)
  /help                   this help
  /quit                   exit"""

TRANSCRIPT_KEEP = 8  # messages carried over to a new agent on a switch
TRANSCRIPT_CHARS = 800


@dataclass
class ChatReply:
    status: str  # ok | error | no_provider | denied
    text: str
    provider: str | None = None
    tier: Tier | None = None
    model: str = ""
    notices: list[str] = field(default_factory=list)


class ChatSession:
    def __init__(
        self,
        repo: Path,
        config: RouterConfig,
        routing: ModelRoutingConfig,
        budget: BudgetManager,
        adapters: Mapping[str, ProviderAdapter],
        audit: AuditLog,
        confirm: Confirm,
        *,
        fallback: ProviderAdapter | None = None,  # e.g. Ollama; chat only
        fallback_model: str = "",
        classifier: Classifier | None = None,
        on_progress: ProgressCallback | None = None,
        on_notice: Callable[[str], None] | None = None,
    ) -> None:
        self.repo = repo
        self.config = config
        self.routing = routing
        self.budget = budget
        self.adapters = adapters
        self.audit = audit
        self.confirm = confirm
        self.fallback = fallback
        self.fallback_model = fallback_model
        self.classifier = classifier
        self.on_progress = on_progress
        self.on_notice = on_notice
        self.handoff = HandoffStore(repo)
        self._providers = {p.name: p for p in config.providers}

        self.current: str | None = None  # agent that answered last
        self.sessions: dict[str, str] = {}  # agent -> session id to resume
        self.pinned_provider: str | None = None
        self.pinned_tier: Tier | None = None
        self.session_tier: Tier | None = None
        self.warned: set[str] = set()
        self.transcript: list[tuple[str, str]] = []

    # -- commands ---------------------------------------------------------------------------

    def command(self, line: str) -> str | None:
        """Handle a /command. Returns text to show, or None if ``line`` is not a command."""
        if not line.startswith("/"):
            return None
        name, _, arg = line[1:].strip().partition(" ")
        arg = arg.strip().lower()
        if name in {"help", "h", "?"}:
            return HELP
        if name == "status":
            return self.status_text()
        if name == "use":
            if arg in {"", "auto"}:
                self.pinned_provider = None
                return "Agent: automatic (first one under its threshold)."
            if arg not in self._providers:
                return f"Unknown agent '{arg}'. Choose from: {', '.join(self._providers)}, auto."
            self.pinned_provider = arg
            return f"Agent pinned to {arg}. Use /use auto to go back to automatic."
        if name == "model":
            if arg in {"", "auto"}:
                self.pinned_tier = None
                return "Model tier: automatic (based on the task)."
            if arg not in TIER_ORDER:
                return "Choose a tier: haiku, sonnet, opus, or auto."
            self.pinned_tier = arg
            return f"Model tier pinned to {arg} (Codex uses its matching model)."
        if name == "new":
            self.sessions.clear()
            self.transcript.clear()
            self.current = None
            self.session_tier = None
            self.warned.clear()
            return "Started fresh. AGENTS.md, HANDOFF.md and your files are unchanged."
        if name == "handoff":
            if self.current is None or self.current not in self.sessions:
                return "No agent is active yet."
            self._wrap_up(self.current, reason="requested")
            return "Asked the agent to update HANDOFF.md."
        return f"Unknown command /{name}. Type /help."

    def status_text(self) -> str:
        lines = []
        for u in self.budget.all_usage():
            flag = "rate-limited" if u.exhausted else ("ok" if u.under_cap else "over threshold")
            pin = "  (pinned)" if u.name == self.pinned_provider else ""
            lines.append(
                f"  {u.name:<12} {u.percent:5.1f}% used / {u.cap_percent:.0f}% threshold  "
                f"{flag}  [{u.note}]{pin}"
            )
        tier = self.pinned_tier or "auto"
        lines.append(f"  model tier: {tier}")
        return "\n".join(lines)

    # -- sending ----------------------------------------------------------------------------

    def _notice(self, text: str, notices: list[str]) -> None:
        notices.append(text)
        if self.on_notice:
            self.on_notice(text)

    def _tier_for(self, message: str) -> Tier:
        if self.pinned_tier:
            return self.pinned_tier
        decision = decide_tier(message, self.routing)  # rules only, free
        if decision.source in {"force", "rule", "override"}:
            tier = decision.tier
        elif self.session_tier is not None:
            tier = self.session_tier  # keep the conversation's tier for follow-ups
        else:  # first message and no rule matched: classify once
            decision = decide_tier(message, self.routing, classifier=self.classifier)
            tier = decision.tier
        self.audit.record("tier_decision", task=message[:200], tier=tier, reason=decision.reason)
        self.session_tier = tier
        return tier

    def _choose(
        self, usages: list[ProviderUsage], tried: set[str], notices: list[str]
    ) -> ProviderUsage | None:
        if self.pinned_provider and self.pinned_provider not in tried:
            pinned = next(u for u in usages if u.name == self.pinned_provider)
            if not pinned.exhausted:
                if not pinned.under_cap:
                    self._notice(
                        f"{pinned.name} is over its threshold ({pinned.percent:.0f}% / "
                        f"{pinned.cap_percent:.0f}%) but pinned; using it anyway.",
                        notices,
                    )
                return pinned
            self._notice(f"Pinned {pinned.name} is rate-limited; choosing automatically.", notices)
        return select_provider(usages, tried)

    def _prompt_for(self, name: str, message: str, switching_from: str | None) -> str:
        if name in self.sessions:
            return message  # continuing a conversation this agent already has
        context = message
        if self.transcript:
            recent = "\n".join(
                f"{role}: {text[:TRANSCRIPT_CHARS]}"
                for role, text in self.transcript[-TRANSCRIPT_KEEP:]
            )
            who = f"with {switching_from}" if switching_from else "so far"
            context = (
                f"=== Recent conversation ({who}) ===\n{recent}\n\n"
                f"=== The user's new message ===\n{message}"
            )
        return self.handoff.build_prompt(context, name, CHAT_INSTRUCTIONS)

    def _context(self, name: str, tier: Tier, prompt: str, resume: str | None) -> RunContext:
        provider = self._providers[name]
        model, effort = native_model(self.routing, provider.adapter_name, tier)
        return RunContext(
            prompt=prompt,
            model=model,
            reasoning_effort=effort,
            permission_args=compile_flags(
                self.config.profile,
                provider.adapter_name,
                self.config.allowed_commands,
                allow_web=self.config.allow_web,
                allow_push=self.config.allow_push,
                allow_all_commands=self.config.allow_all_commands,
            ),
            timeout_seconds=provider.timeout_seconds,
            resume_session=resume,
            on_progress=self.on_progress,
        )

    def _call(self, name: str, context: RunContext) -> RunResult:
        self.budget.record_run(name)
        result = self.adapters[name].run(Task("chat", self.repo), context)
        self.budget.record_usage(name, result.usage)
        if result.session_id:
            self.sessions[name] = result.session_id
        self.audit.record(
            "provider_call",
            provider=name,
            model=context.model or "(cli default)",
            status=result.status.value,
            resumed=bool(context.resume_session),
            detail=result.detail[-300:],
        )
        return result

    def _wrap_up(self, name: str, reason: str) -> None:
        tier = self.session_tier or self.routing.default_tier
        context = self._context(name, tier, WRAP_UP_PROMPT, self.sessions.get(name))
        result = self._call(name, context)
        self.audit.record("wrap_up", provider=name, reason=reason, status=result.status.value)

    def send(self, message: str) -> ChatReply:
        notices: list[str] = []
        tier = self._tier_for(message)
        tried: set[str] = set()
        while True:
            usages = self.budget.all_usage()
            choice = self._choose(usages, tried, notices)
            if choice is None:
                return self._fallback_reply(message, tier, notices)
            name = choice.name

            switching_from = self.current if self.current not in {None, name} else None
            if switching_from:
                prev = next((u for u in usages if u.name == switching_from), None)
                why = (
                    f"{prev.percent:.0f}% / {prev.cap_percent:.0f}% threshold"
                    if prev and not prev.exhausted
                    else "rate-limited"
                )
                self._notice(
                    f"Switching {switching_from} -> {name} ({switching_from}: {why}).", notices
                )
                self.handoff.append_decision(
                    "agent-router", f"switched {switching_from} -> {name}: {why}"
                )
                self.audit.record(
                    "switch", from_provider=switching_from, to_provider=name, reason=why
                )

            if needs_attempt_approval(self.config.profile) and not self.confirm(
                f"Send this to {name} ({tier})?"
            ):
                return ChatReply("denied", "Not sent.", name, tier, notices=notices)

            prompt = self._prompt_for(name, message, switching_from)
            context = self._context(name, tier, prompt, self.sessions.get(name))
            before = self.handoff.snapshot()
            result = self._call(name, context)

            if result.status is RunStatus.RATE_LIMITED:
                self.budget.mark_exhausted(name)
                self.sessions.pop(name, None)
                tried.add(name)
                self.current = name
                if not self.handoff.agent_updated(before)[0]:
                    self.handoff.write_handoff(
                        goal=self._goal(),
                        done=[f"{name} hit its usage limit mid-reply; see the last checkpoint."],
                        next_steps=[f"Continue the user's request: {message[:300]}"],
                        questions=["Check `git log -p -1` for partial changes."],
                    )
                self._checkpoint(f"agent-router: checkpoint, {name} rate-limited")
                self._notice(f"{name} hit its usage limit; handing over.", notices)
                continue

            if result.status is RunStatus.ERROR:
                self.current = name
                text = result.output or result.detail or "the agent failed with no output"
                return ChatReply("error", text, name, tier, context.model, notices)

            self.current = name
            self.transcript += [("user", message), (name, result.output)]
            self._checkpoint(f"agent-router: {name} ({tier}): {message[:60]}")
            self._maybe_wrap_up(name, notices)
            return ChatReply("ok", result.output, name, tier, context.model, notices)

    def _maybe_wrap_up(self, name: str, notices: list[str]) -> None:
        if name in self.warned or name == self.pinned_provider:
            return
        usage = self.budget.usage(name)
        if usage.percent >= usage.cap_percent - self.config.warn_margin_percent:
            self.warned.add(name)
            self._notice(
                f"{name} is at {usage.percent:.0f}% of its {usage.cap_percent:.0f}% threshold: "
                "asking it to update HANDOFF.md so the next agent can take over cleanly.",
                notices,
            )
            self._wrap_up(name, reason="near threshold")

    def _fallback_reply(self, message: str, tier: Tier, notices: list[str]) -> ChatReply:
        if self.fallback is None:
            return ChatReply(
                "no_provider",
                "Every agent is over its threshold or rate-limited. Wait for a reset, raise "
                "cap_percent in router.yaml, or pin one with /use <agent>.",
                tier=tier,
                notices=notices,
            )
        self._notice(
            "All coding agents are over their thresholds: answering with local Ollama "
            "(chat only, it cannot edit files).",
            notices,
        )
        recent = "\n".join(f"{r}: {t[:TRANSCRIPT_CHARS]}" for r, t in self.transcript[-6:])
        handoff = self.repo / "HANDOFF.md"
        state = handoff.read_text(encoding="utf-8")[:3000] if handoff.exists() else ""
        prompt = (
            f"Project state (HANDOFF.md):\n{state}\n\nRecent conversation:\n{recent}\n\n"
            f"User: {message}\nAssistant:"
        )
        context = RunContext(prompt, self.fallback_model, None, [], 600)
        result = self.fallback.run(Task("chat", self.repo), context)
        self.audit.record("provider_call", provider="ollama", status=result.status.value)
        if result.status is not RunStatus.OK:
            return ChatReply(
                "error",
                result.detail or "Ollama failed.",
                "ollama",
                tier,
                self.fallback_model,
                notices,
            )
        self.transcript += [("user", message), ("ollama", result.output)]
        return ChatReply("ok", result.output, "ollama", tier, self.fallback_model, notices)

    def _goal(self) -> str:
        first = next((t for r, t in self.transcript if r == "user"), "")
        return first[:300] or "See the conversation history."

    def _checkpoint(self, message: str) -> None:
        if self.config.git_checkpoint:
            sha = self.handoff.git_checkpoint(message)
            if sha:
                self.audit.record("checkpoint", message=message, commit=sha)
