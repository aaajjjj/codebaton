# HANDOFF

## Goal
codebaton v0: open the real Claude Code / Codex CLI with usage routing attached, and keep
work going when an agent nears its threshold. Personal use first; open source / MCP later.

## Done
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

## Next
- PAUSED (2026-12-05): 0.1.0 is on PyPI, repo public at aaajjjj/codebaton with branch
  rules, release automation and an animated demo. The owner is dogfooding it on another
  project; collect friction from that before changing anything.
- Owner, optional: `/install-github-app` (subscription token, skip its workflow files) to
  switch on Claude PR reviews; launch posts from ~/Projects/codebaton-launch-kit.md.
- Then: milestone 2 (quality gates, style contract), Gemini CLI provider, menu-bar widget.
- Idea: on hand-over, optionally run Kaseban/baton (`baton convert`, if installed) so the next
  agent also gets the full transcript. baton (29★, Rust) converts sessions between 9 agents
  but has no usage monitoring or auto-switching; it is complementary. Positioning: "know
  before you hit the limit, switch automatically"; avoid its "pass the baton" wording.

## Open questions
- (none)
