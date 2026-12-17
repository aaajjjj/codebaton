# Security Policy

## Reporting a vulnerability

Please **do not** open a public issue. Report privately through GitHub:
**Security → Report a vulnerability** on this repository (private vulnerability reporting
must be enabled in the repo settings before going public).

Include what you found, how to reproduce it, and the impact. Expect an acknowledgement
within 7 days and a fix or mitigation plan within 30 days for confirmed issues.

## Supported versions

Pre-1.0: only the latest release receives fixes.

## Security model (v0)

- **No secrets in files.** API keys come from environment variables or the OS keychain.
  Config loading rejects any key that looks like a credential, the audit log redacts
  credential-shaped values, and gitleaks runs in pre-commit and CI.
- **Native permissions.** Interactive sessions are the real Claude Code / Codex CLIs with
  their own permission prompts; the router only adds a status line and hooks for that
  session and never changes your settings files.
- **Least privilege for unattended `run`.** Agents work in the repo directory. Codex runs in
  its `workspace-write` sandbox; Claude Code gets an explicit tool allow-list. Web access,
  `git push` and arbitrary commands are off unless `allow_web`, `allow_push` or
  `allow_all_commands` is set in `.codebaton/config.yaml`, and the `strict` profile ignores those
  switches. No profile uses `--dangerously-*` or bypass modes.
- **Checkpoints commit only the agent's turn**, never work that was already uncommitted.
- **Safe defaults.** If an approval cannot be asked (no terminal), the answer is "no".
- **Checkpoint commits keep hooks on**, so a secret scanner can block them.
- **Supply chain.** Dependencies pinned in `uv.lock`; Dependabot, pip-audit, CodeQL and
  OpenSSF Scorecard run in CI; GitHub Actions are pinned to commit SHAs and workflow
  tokens default to read-only.
