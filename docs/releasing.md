# Versioning and releases

agent-router uses **Semantic Versioning** (`MAJOR.MINOR.PATCH`). Releases are automated
by [release-please](https://github.com/googleapis/release-please), and publishing uses
**PyPI Trusted Publishing**. Nobody bumps versions or edits the changelog by hand.

## 1. Commit messages decide the next version

Commits on `main` follow [Conventional Commits](https://www.conventionalcommits.org):

| Commit message | Meaning | Version change while 0.x | After 1.0 |
|---|---|---|---|
| `fix: handle empty HANDOFF.md` | bug fix | 0.1.0 → 0.1.1 | 1.2.3 → 1.2.4 |
| `feat: add Gemini CLI provider` | new feature | 0.1.0 → 0.2.0 | 1.2.3 → 1.3.0 |
| `feat!: rename cap_percent` (or a `BREAKING CHANGE:` footer) | breaking change | 0.1.0 → 0.2.0 | 1.2.3 → 2.0.0 |
| `docs:`, `test:`, `chore:`, `ci:`, `refactor:`, `style:` | no user-facing change | none | none |

While the version starts with `0.`, breaking changes bump the minor number (the
`bump-minor-pre-major` option). Version 1.0.0 is a deliberate choice that says "the
config and commands are stable".

The router's own checkpoint commits are `chore(agent-router): ...`, so they never trigger
a release. When you squash-merge a pull request, its **title** becomes the commit message,
so give PRs Conventional Commit titles.

## 2. release-please keeps a "Release PR" open

On every push to `main`, `.github/workflows/release.yml` updates one pull request titled
like `chore(main): release 0.2.0`. It:

- bumps `version` in `pyproject.toml` and `uv.lock`,
- adds a section to `CHANGELOG.md` built from the `feat:` and `fix:` commit messages.

Nothing is released until you merge that PR. Merge it whenever you want a release.

## 3. Merging the Release PR publishes

Merging the PR makes the same workflow:

1. tag `vX.Y.Z` and create a GitHub Release with the changelog,
2. run the tests, build the wheel, and smoke-test it in a clean environment,
3. upload to PyPI with Trusted Publishing (OIDC). No PyPI password or token is stored in
   GitHub.

Users then upgrade with `pipx upgrade agent-router` (or `uv tool upgrade agent-router`,
or `pip install -U agent-router`).

## One-time setup (repository owner)

1. **GitHub:** Settings → Actions → General → Workflow permissions → tick **"Allow GitHub
   Actions to create and approve pull requests"** (release-please opens the Release PR).
2. **GitHub:** Settings → Environments → **New environment** named `pypi`. Optionally add
   yourself as a required reviewer so every upload waits for your click.
3. **PyPI:** create an account with two-factor authentication, then go to
   <https://pypi.org/manage/account/publishing/> → **Add a new pending publisher**:
   - PyPI project name: `agent-router`
   - Owner: `aaajjjj`
   - Repository name: `agent-router`
   - Workflow name: `release.yml`
   - Environment name: `pypi`

   The first successful release creates the project on PyPI under your account.

## Notes

- The current version lives in `pyproject.toml`. `.release-please-manifest.json` records
  the last released version. `agent-router --version` reads the installed package.
- The Release PR is opened with the built-in `GITHUB_TOKEN`, so GitHub does not run CI on
  it. It only changes version numbers and the changelog, and the publish job runs the
  tests again before uploading.
- A version on PyPI can be deleted ("yanked") but never replaced. Fix forward with a new
  patch release.
