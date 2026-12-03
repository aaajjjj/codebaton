# HANDOFF

## Goal
Finish v0 of agent-router and let the user try it: chat with agents and switch between
Claude, Codex and Ollama by threshold or by hand.

## Done
- v0 core: router, budget, handoff, policy, model tiers, audit, CLI (init/status/run/start).
- Chat mode (default command) with automatic switching, /use, /model, /status, /handoff, /new.
- Real usage percentages: Claude from its replies, Codex from its logs.
- Verified end to end with real Claude and Codex (2026-12-03).

## Next
- User tries chat mode in this repo: basic questions, /use and /model switching.
- Then milestone 2 (quality gates, style contract) per the architecture PDF.

## Open questions
- Ollama is chat-only until an OpenCode harness is added.
