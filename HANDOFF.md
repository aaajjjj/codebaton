# HANDOFF

## Goal
Finish v0 of agent-router and let the user try it: chat with agents and switch between
Claude, Codex and Ollama by threshold or by hand.

## Done
- v0 core: router, budget, handoff, policy, model tiers, audit, CLI (init/status/run/start).
- `agent-router` opens the real Claude Code / Codex CLI with session-only hooks (status bar,
  checkpoints, handoff request, threshold warning) and offers a handover on exit.
- Real usage percentages: Claude from its replies, Codex from its logs.
- Verified end to end with real Claude and Codex (2026-12-03).

## Next
- User tries `agent-router` in this repo: open Claude, watch the status bar, hand over to Codex.
- Then milestone 2 (quality gates, style contract) per the architecture PDF.

## Open questions
- Ollama is chat-only until an OpenCode harness is added.
