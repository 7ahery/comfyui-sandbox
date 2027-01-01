# Changelog

All notable changes to this project are listed here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html). A major version may
break the command line or the files the tool writes.

## [1.2.1](https://github.com/7ahery/comfyui-sandbox/compare/v1.2.0...v1.2.1) (2027-01-01)


### Fixed

* Keep a sandbox's internet access when another sandbox or distro starts Docker ([#11](https://github.com/7ahery/comfyui-sandbox/issues/11)) ([a4fdfad](https://github.com/7ahery/comfyui-sandbox/commit/a4fdfad6f5ebd172f343403579f3665803cdcd46))
* Start ComfyUI again after another program held its port ([#9](https://github.com/7ahery/comfyui-sandbox/issues/9)) ([3c1f72b](https://github.com/7ahery/comfyui-sandbox/commit/3c1f72be34e761f7f89d7cdd2a36264cef59d6a7))

## [1.2.0](https://github.com/7ahery/comfyui-sandbox/compare/v1.1.1...v1.2.0) (2026-12-17)


### Added

* Show in home when a newer comfyui-sandbox is out ([#7](https://github.com/7ahery/comfyui-sandbox/issues/7)) ([6481a18](https://github.com/7ahery/comfyui-sandbox/commit/6481a1890a70d70982fb25214f27a53169a78de6))


### Fixed

* Quit home cleanly when Ctrl+C twice stops an install ([48da3a0](https://github.com/7ahery/comfyui-sandbox/commit/48da3a070528762cb50d15bc4ae56518d8d6e1ff))

## [1.1.1] - 2026-12-15

### Fixed

- `install` and `config` refuse a system folder of the distro (such as `/etc`, `/usr` or `/var`), a hidden folder or `~/comfyui-backups` as the models folder. The models folder is handed to the Linux user and mounted read-write into ComfyUI, so a custom node could have changed the distro's own files or the backups through it. The scripts that create and mount the folder refuse them too.
- `verify` checks two layers the README promised it did: the container has its own network and namespaces (no host networking), and it has only its two mounts, with a models folder of its own. A sandbox that already uses a refused models folder now fails `verify`, and its hint says how to move it.
- Home and the run window show the installed version, not 1.0.0.
- Home with no sandboxes says an install takes about half an hour, as the install's own plan estimates, not ten minutes.
- In a narrow window, a choice's hint no longer wraps onto a second row, where it made a click pick the choice above the one under the mouse. A hint that doesn't fit is cut short, or left out.
- The README links to the scripting contract at `docs/scripting.md`, not a missing `docs/contracts.md`.
- With WSL's mirrored networking (`networkingMode=mirrored` in `.wslconfig`), home shows a sandbox whose ComfyUI is up as Running. It stayed Starting while its run window was open, and showed as Stopped without one.

## [1.1.0] - 2026-10-29

### Added

- A one-line install: `install.ps1` installs uv with winget when it is missing, then installs the tagged release with `uv tool install` and puts it on PATH.

### Fixed

- Installing no longer needs Git for Windows. The one-line install fetches GitHub's archive of the release tag instead of a `git+` URL, which uv can only fetch with Git on PATH.
- Every new ComfyUI run checks sandbox isolation before launching. Failed or inconclusive checks show an advisory warning and ComfyUI still starts. The run window keeps the warning visible while ComfyUI runs.
- Hardening leaves shared WSL interop handlers alone and removes the boot helper from early PR builds on install or resume. `verify` checks both persisted interop settings and reports unavailable or enabled handler state as unverified isolation, with exit 1, rather than claiming Windows execution is enabled or silently passing an unreadable registry. A reliable execution probe for an enabled shared handler remains pending.
- `check` rejects a known bundled WSL kernel older than the supported minimum of 6.6, and `prereqs` offers an update. Kernel detection works with localized output. Unknown versions and custom kernels report compatibility as unverified without repeatedly updating WSL or changing the custom setting.
- A step that fails with `Wsl/Service/E_UNEXPECTED` keeps its exit code and original error detail, and adds a conditional hint to check WSL and update it when needed.

## [1.0.0] - 2026-10-17

The first public release. It ships:

### Added

- `comfyui-sandbox`, a Windows CLI that builds an isolated ComfyUI: a dedicated WSL2 distro with
  automount and interop off, Docker Engine, the NVIDIA Container Toolkit, and ComfyUI in a
  non-root container with every capability dropped and its port on `127.0.0.1` only.
- `home`, a full-screen terminal UI over the same core as the CLI.
- Setup and health: `check`, `prereqs`, `install` (resumable), `verify`.
- Everyday use: `run`, `start`, `stop`, `open`, `status`, `logs`.
- Changes and repairs: `config`, `rebuild`, `reinstall`, `update`, `uninstall`.
- Pass-throughs into the sandbox: `comfy`, `cm-cli`, `exec`.
- Every question has a flag, `--yes` and `--non-interactive` for scripts, and `--json` for one
  machine-readable result per command.
- Destructive actions ask for the distro name before they run.
- NVIDIA GPUs, with a CPU-only fallback on other hardware.
