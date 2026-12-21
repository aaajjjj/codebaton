# HANDOFF

## Goal
codebaton v0: open the real Claude Code / Codex CLI with usage routing attached, and keep
work going when an agent nears its threshold. Personal use first; open source / MCP later.

## Done
- 0.2 (2026-12-16, from the owner's dogfooding): codebaton's files live in `.codebaton/`
  (config.yaml, model_routing.yaml, handoff.md, decisions.log; 0.1 projects are offered a
  one-time move); project AGENTS.md is read, never created; `claude_model` (default
  opusplan) for normal sessions; thresholds re-read live; "no checkpoints" warning at start
  and in the status line; shorter over-threshold status line (D-050..D-053).
- Status line colours (red over, yellow near), a pip-style update notice and `codebaton update [VERSION]` (D-054).
- Octopus redesign (2026-12-05): custom eight-arm vector mascot, holding Codex and
  Claude Code terminal badges with six arms free; enlarged README hero and standalone
  `docs/assets/codebaton-symbol.svg`. Owner approved committing and pushing the reviewed visuals to main.
- Local preview fix (2026-12-05): README image and demo links use relative asset paths
  so unpushed visuals can render locally. Local previews work before publishing.
- README visual refresh (2026-12-05): original SVG hero, quick navigation, and a taller
  full-width terminal demo with larger text and an explicit full-size link.
- Native sessions with session-only hooks (status line, turn-only checkpoints, handoff
  request, threshold warning, hand-over on exit); `use`, `help`, auto-setup.
- Real usage %: Claude from its replies/status line, Codex from its logs.
- Local models: memory check, `install-model` picker, Ollama on demand, `--chat` mode.
- Open-source prep (D-041..D-044): git-repo warning, safe defaults, `--version`, README with
  C4 L3 diagram, release-please + PyPI Trusted Publishing, turn-only checkpoints.
- Renamed to codebaton (D-045); `watch`, `report`, organisation policy, Claude PR reviews
  (D-046..D-048).

- 0.2 committed and pushed (2026-12-17); CI fixed for bot PRs and CodeQL version skew;
  README comparison now names other hand-over tools and says the switch needs `/exit`.

- PR #15 (open): update notice at the end of commands, like gh; plus per-session state files
  so two sessions in one repo no longer share a status line (D-055).

## Next
- Owner: merge PR #15 (update notice at end), then Release PR #3 (0.2.0); then
  `venv/bin/pip install --upgrade codebaton` in ai_fundamental_learning.
- Follow-up PR: per-session checkpoint baselines (two open sessions can still commit each
  other's edits); carry over-threshold windows on ProviderUsage instead of parsing notes.
- Ideas, not scheduled: use Kaseban/baton at hand-over; Gemini CLI provider; desktop
  notification at 80%; `codebaton doctor`; menu-bar widget; milestone 2 (quality gates).

## Open questions
- (none)
