# Contributing

Thanks for your interest in comfyui-sandbox. Bug reports, fixes and ideas are all welcome.

For a security problem, follow [SECURITY.md](SECURITY.md) instead of opening an issue.

## Before you start

- **Bugs**: open an issue with the command you ran, what you expected and what happened. Output
  from `comfyui-sandbox check` and `comfyui-sandbox logs --cli` helps a lot.
- **Changes in behavior or new features**: open an issue first so we can agree on the shape
  before you write code. The decisions behind the current design are in [docs/adr/](docs/adr/),
  and the words the project uses are defined in [GLOSSARY.md](GLOSSARY.md).

## Development setup

You need:

- Windows with WSL2 (the CLI only runs on Windows for now),
- [uv](https://docs.astral.sh/uv/), which installs the Python version in `.python-version`,
- [Git for Windows](https://gitforwindows.org/), whose `bash.exe` the test suite uses.

Then:

```bash
uv sync
git config core.hooksPath .githooks
uv run pytest
```

The `git config` line turns on the hook that checks your [commit messages](#commit-messages).

`uv sync` installs the dev tools too, including shellcheck, ruff, ty, import-linter and Textual.
The suite shells out to real tools and fails, rather than skips, when one of them is missing.
`tests/toolchain.py` shows how they are found:

- **bash**: Git for Windows' `bash.exe`, found from the `git` install, then `bash` on PATH. The
  WSL launcher in `WindowsApps` is rejected. `COMFYUI_SANDBOX_TEST_BASH=<path>` overrides it.
- **shellcheck**: from `uv sync` (`shellcheck-py`), or `winget install koalaman.shellcheck`,
  `scoop install shellcheck` or `apt install shellcheck`. `COMFYUI_SANDBOX_TEST_SHELLCHECK=<path>`
  overrides it.

The tests run in parallel (`-n auto`, about a minute instead of eight). To debug one serially, or
to see a flow's timing without load, pass `-n 0`.

### Tests that can fail under load

A few TUI tests are sensitive to timing when the machine is busy (a parallel run loads it too).
Rerun a failure alone with `-n 0` before treating it as a regression. The ones seen so far:

- `home_install_fail` (a `MountError`): seen once, not reproduced. `tests/tui/test_quitting.py` failed the same way
  because home's flow still printed after home had quit, which `SandboxApp.leave` now prevents.

A snapshot taken after a fixed delay lands on a different frame when the machine is slow. Wait for
the text that ends what the screen is showing (`Rec.wait`), as `home_splash` waits for its last
line, rather than for a fixed time.

Suspects for the rest: Textual timers and workers still firing while the app exits,
`call_from_thread` after the app has closed, and snapshots taken before layout settles. Reproduce
a failure in a loop under load before changing code for it.

### The terminal UI

- [docs/tui.md](docs/tui.md) lists the rules home and the run window keep. Read it before changing
  either.
- `uv run python -m comfyui_sandbox.tui.demo` opens home on fake data, and `... demo run` the run
  window.
- `tests/tui/test_snapshots.py` compares each screen with `tests/tui/snapshots/`. After a change meant
  to alter a screen, re-record with `SNAPSHOT_UPDATE=1 uv run pytest tests/tui/test_snapshots.py` and
  include the reviewed snapshot diff in your pull request.

### Lint, format and types

The code is linted and formatted by ruff, configured in `pyproject.toml`. `uv sync` installs it, and
`tests/test_ruff.py` runs both checks, so the suite fails, rather than skips, when ruff is missing or
when a change leaves a finding. `uv run ruff format` and `uv run ruff check --fix` fix most of them.

The types are checked by ty, which is also configured in `pyproject.toml` and installed by `uv sync`.
`tests/test_ty.py` runs it over `src` and `tests`, and `uv run ty check` runs it on its own. ty is
pre-1.0, so an upgrade can bring new diagnostics: `pyproject.toml` pins the exact version, and an upgrade is a
deliberate step that fixes what it finds. Fix a finding rather than silence it; one that can't be
fixed gets a targeted `# ty: ignore[rule]` and its reason.

### Import rules

The CLI core and the TUI are kept apart by import-linter contracts in `pyproject.toml`
([ADR 0017](docs/adr/0017-two-front-ends-over-one-core.md)). `uv run lint-imports` checks them on
their own. If a change needs to break a contract, explain why in the pull request.

## Commit messages

Every commit, and every pull request title, must be a
[Conventional Commit](https://www.conventionalcommits.org/en/v1.0.0/). The changelog and the next version number
are made from them, and a commit in any other form is left out of both.

```text
fix: Refuse reinstall on an unfinished install
```

| Type | Use it for | Changelog | Release |
|---|---|---|---|
| `feat` | Something new a user can do | Added | minor |
| `fix` | A bug a user could hit | Fixed | patch |
| `perf` | The same behavior, faster | Performance | patch |
| `deps` | A runtime dependency change | Dependencies | patch |
| `revert` | Undoing an earlier commit | Reverted | patch |
| `docs`, `style`, `refactor`, `test`, `build`, `ci`, `chore` | Anything a user wouldn't notice | left out | none |

- After the type, write a short imperative sentence that says what changes for the user. It is the changelog
  line, so write it for someone who hasn't read the code. The reasons go in the body.
- A scope is optional and lowercase: `fix(wsl): ...`.
- A change that breaks the command line or the files the tool writes adds `!` (`feat!: ...`) and a
  `BREAKING CHANGE: ` footer that says what to do about it. It makes a major release.
- Put each change a user would notice in its own commit, so each gets its own line.

`.githooks/commit-msg` checks the subject when you commit. On GitHub, the "Commit messages" workflow runs the same
check on the title and every commit of a pull request, and on pushes to `main`.

## Pull requests

- Keep each pull request to one change, with tests that cover it.
- Run the whole suite before you open it. The "Tests" workflow runs it again on GitHub.
- Give the pull request and its commits [Conventional Commit](#commit-messages) titles. A squash merge keeps only
  one of them, and it becomes the changelog line.
- Text the user sees (messages, prompts, help) is plain and short, uses commas or periods rather
  than semicolons, and says what to do next when something fails.
- Don't edit [CHANGELOG.md](CHANGELOG.md) or the version number: [release-please](#releases) does.
- A change to what scripts and agents see (exit codes, the `--json` document, a command's `data`,
  `installs.json`) updates [docs/scripting.md](docs/scripting.md) in the same pull request. The suite
  checks the exit codes (`tests/test_exit_codes.py`) and the `data` keys (`tests/scripting_doc.py`,
  whose docstring says how it reads a row) against it. The code and tests a section governs cite it
  by title (`docs/scripting.md, "Exit codes"`), so a search for the title finds them. Renaming a
  section means updating those citations. A change to how a command is used updates the
  [README](README.md), and a change to a rule in [docs/tui.md](docs/tui.md) updates it.

## Releases

[release-please](https://github.com/googleapis/release-please) runs on every push to `main` and keeps a release
pull request open while there is something to release. It holds the new [CHANGELOG.md](CHANGELOG.md) section and the
version bump in `pyproject.toml`, `uv.lock`, `install.ps1` and the README badge. Merging it creates the tag and the
GitHub Release, so never tag or bump by hand.

- The workflows wait on that pull request, because a bot opened it. Click "Approve workflows to run" in its merge
  box, again after each update, and merge once they pass.
- To choose the version yourself, push a commit with a `Release-As: 2.0.0` footer.
- `release-please-config.json` holds the settings, and `.release-please-manifest.json` the last released version.
  Another file that names the version has to be added to `extra-files` there.

## Bots

These run on GitHub for free because the repository is public. None of them replaces the suite.

- **Dependabot** (`.github/dependabot.yml`) opens one pull request a month for `uv.lock` and one for the Actions,
  each update at least 7 days old, and one right away for a known vulnerability. It only updates the lock, so
  `pyproject.toml`, including the exact pins of ruff and ty, changes by hand. Its titles are `build:` and `ci:`,
  because a lock or Action update changes nothing a user installs. When an alert can't be fixed in the lock alone
  (an exact pin, or a floor users should no longer install below), change the constraint in `pyproject.toml`, run
  `uv lock`, and title the commit `deps:` for a runtime dependency, so it reaches the changelog, or `build:` for a
  dev tool.
- **CodeQL** (default setup, in the repository's settings) scans the Python and the workflows on each pull request
  and on `main`. Its alerts are under Security, where Copilot Autofix suggests a fix.
- **CodeRabbit** (`.coderabbit.yaml`) reviews a pull request against the guidelines it lists. Its comments are
  advice. While the repository has fewer than 10 stars it reviews only on request: tick "Trigger review" in its
  comment on the pull request, or comment `@coderabbitai review`.

By contributing, you agree that your contribution is licensed under the project's license.
