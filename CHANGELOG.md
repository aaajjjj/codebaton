# Changelog

## [0.3.0](https://github.com/aaajjjj/codebaton/compare/v0.2.0...v0.3.0) (2026-12-21)


### Features

* say which limit crossed the threshold (5-hour or weekly) ([267c76c](https://github.com/aaajjjj/codebaton/commit/267c76c1e23f03895e75c5a02889936d4b54d41d))
* show the threshold next to each usage window in the status line ([61cd23d](https://github.com/aaajjjj/codebaton/commit/61cd23d793ca93db7b41525852adff9103435c01))
* status line shows when checkpoints are paused by a second session ([1ae389c](https://github.com/aaajjjj/codebaton/commit/1ae389cfc966b90a7b4a8e215a3aca43599cd278))
* status line starts with codebaton instead of baton ([37b4934](https://github.com/aaajjjj/codebaton/commit/37b4934b8b588817b057cc14be87adce07624726))
* update notice at the end of commands, and per-session state ([662bce2](https://github.com/aaajjjj/codebaton/commit/662bce2badb55e43884c10f6ad46ed8c07884b32))


### Bug Fixes

* address review of the end-of-command update notice ([638ee23](https://github.com/aaajjjj/codebaton/commit/638ee23d8e9e7075c7ff7ac5f28499b30cd828ed))
* decide the update lookup in main() and guard the notice ([63ef4ed](https://github.com/aaajjjj/codebaton/commit/63ef4ed4eef3e0dc5b7541ad1cf8d6f4eda1a2ad))
* find the command past leading options; clean up temp files; more tests ([7215ee6](https://github.com/aaajjjj/codebaton/commit/7215ee602f55816a2bdbace6ff2133f8ad21069b))
* give each session its own state file ([0ee9403](https://github.com/aaajjjj/codebaton/commit/0ee940306d4ccf40ca5aa9b42d96ce32c47b22d8))
* harden session pid checks and failed-lookup caching; isolate tests ([9f35c96](https://github.com/aaajjjj/codebaton/commit/9f35c968bc7989802eb46c547f5d7cf3997e51e9))
* keep session.json loadable by older sessions; clean up on Ollama failure ([e245ffd](https://github.com/aaajjjj/codebaton/commit/e245ffd1142efe17de94327990cc2da9c2e6c407))
* never file a shared period's edits under one agent; fail open without a session id ([ae63e61](https://github.com/aaajjjj/codebaton/commit/ae63e617855f4a4bfee92b31f064f7c35a1c531a))
* pause checkpoints while another session is open; name limits from real numbers ([cabacde](https://github.com/aaajjjj/codebaton/commit/cabacdec4553e56cf004265e38c0153a3b596d20))
* race-free session writes; keep a fallback file an older session owns ([24b971e](https://github.com/aaajjjj/codebaton/commit/24b971e6a30d1430d80245965634173b20e2e8af))
* remove temp cache files left by a process killed mid-write ([10bb87a](https://github.com/aaajjjj/codebaton/commit/10bb87ae13cd02d991317500baf3d742e7e31aee))
* remove the shared session file left by a crashed session ([e616b10](https://github.com/aaajjjj/codebaton/commit/e616b10a5d12d19aa89183749601e59f8c725dae))
* remove the shared session file when the last session ends ([a3c3192](https://github.com/aaajjjj/codebaton/commit/a3c3192c79d78ca1e1f38319c838aee3ffa0e1ca))
* retry an unfinished update lookup after an hour, not a day ([bae3388](https://github.com/aaajjjj/codebaton/commit/bae33881b9bfe61445e2d64059de5594ffeed73d))


### Documentation

* note follow-ups from the PR [#15](https://github.com/aaajjjj/codebaton/issues/15) review ([8130a2e](https://github.com/aaajjjj/codebaton/commit/8130a2e8a77bee3605cbc34b26c1b9e5b82be218))
* README status line example uses the new format ([316e1c7](https://github.com/aaajjjj/codebaton/commit/316e1c71555712b5b24e41616ae361810f654d32))
* wrap the D-054 addendum ([87d0533](https://github.com/aaajjjj/codebaton/commit/87d0533674c8b319886e111806dd583f6ababa05))

## [0.2.0](https://github.com/aaajjjj/codebaton/compare/v0.1.0...v0.2.0) (2026-12-17)


### Features

* .codebaton/ folder, opusplan default, live thresholds and update notice ([f396d5a](https://github.com/aaajjjj/codebaton/commit/f396d5a56e377ee363b71853e4e6ff2fd563bd75))


### Bug Fixes

* **cli:** keep the command list in --help on separate lines ([0c1987b](https://github.com/aaajjjj/codebaton/commit/0c1987bcb50cad9ae062ba3e40d3306d858a8395))
* **policy:** machine-wide policy always applies; CODEBATON_POLICY only tightens ([468816a](https://github.com/aaajjjj/codebaton/commit/468816ab986367f2b0c331084fce7d48d06c7985))


### Documentation

* animated terminal demo in the README ([aef43c2](https://github.com/aaajjjj/codebaton/commit/aef43c2d71032c901052baf8a0e799a1469af9b1))
* honest comparison with other hand-over tools ([4fe6121](https://github.com/aaajjjj/codebaton/commit/4fe61212aa27b9ea91953fa9f54695465e7cec88))
* note baton integration idea and positioning ([2ef2a3c](https://github.com/aaajjjj/codebaton/commit/2ef2a3cd890e1c3865140161bca72ee6b6c03a56))
* record approval of octopus visual refresh ([4d55cbe](https://github.com/aaajjjj/codebaton/commit/4d55cbe45b8e6bbf36fe524bf24d7a4cdd6421b0))
* record paused state in HANDOFF ([46c83c9](https://github.com/aaajjjj/codebaton/commit/46c83c998c0f4e2f3a62bf51a4e70d03c49dbb6e))
* typed demo of every major command, comparison table, honest team section ([d300701](https://github.com/aaajjjj/codebaton/commit/d3007015265b88921442115ff83c2c2355befa56))

## 0.1.0 (2026-12-05)


### Features

* prepare open-source release ([1b96623](https://github.com/aaajjjj/codebaton/commit/1b96623c8996f036747cb33e46aae83923f7ffd1))
* rename to codebaton; add watch, report, org policy and Claude PR reviews ([0aebc6e](https://github.com/aaajjjj/codebaton/commit/0aebc6ef6dc0583cf1f2660ac02b0d59f84659eb))

## Changelog

From 0.1.0 onward this file is generated by
[release-please](https://github.com/googleapis/release-please) from Conventional Commit
messages (see [docs/releasing.md](docs/releasing.md)). Please don't edit released sections
by hand.

## Before 0.1.0 (development history)

- `codebaton` opens the real Claude Code / Codex CLI with usage routing attached through
  session-only hooks: status line, git checkpoint after every reply, handoff request near
  the threshold, warning over it, and an offer to continue in the next agent on exit.
- Real usage percentages: Claude from its replies and status line, Codex from its local
  session logs; `status --refresh`.
- `use claude|codex|ollama`, `help`, setup offered on first use, `--model` tiers
  (Codex: gpt-6-luna / gpt-6.2-sol / gpt-6.2-astra).
- Local models: memory safety check, `install-model` picker, Ollama started on demand,
  `--chat` mode.
- `run "<task>"`: unattended mode with model-tier routing, approval profiles compiled to
  native CLI flags, failover on rate limits and a JSONL audit log.
- Warning before setting up outside a git repository; the repository root is used when
  started from a subfolder; `--version`.
- Renamed to codebaton. `watch` (live usage with reset countdowns), `report` (JSON/CSV),
  organisation policy file, Claude PR reviews.
- CI: ruff, mypy, pytest on Python 3.11 to 3.13, pip-audit, gitleaks, CodeQL, OpenSSF
  Scorecard; Dependabot; automated releases with Trusted Publishing.
