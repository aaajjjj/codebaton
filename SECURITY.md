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
- **Least privilege for agents.** Agents run with the repo as their working directory.
  Codex runs in its `workspace-write` sandbox; Claude Code gets an explicit tool
  allow-list. `git push` and web access are denied in every profile. No profile uses
  `--dangerously-*` or bypass modes.
- **Safe defaults.** If an approval cannot be asked (no terminal), the answer is "no".
- **Checkpoint commits keep hooks on**, so a secret scanner can block them.
- **Supply chain.** Dependencies pinned in `uv.lock`; Dependabot, pip-audit, CodeQL and
  OpenSSF Scorecard run in CI; GitHub Actions are pinned to commit SHAs and workflow
  tokens default to read-only.
