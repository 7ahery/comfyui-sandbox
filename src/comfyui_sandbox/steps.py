"""Helpers the install steps and the day-2 commands share (recreate, rebuild, update, node, backup).

They take only what they use: a `Wsl`, an `Output` and the install (anything with `distro` and
`linux_user`: an `Install` record or the install's `Answers`).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

from comfyui_sandbox import plans
from comfyui_sandbox.cli_command import PROG
from comfyui_sandbox.errors import CliError, NotReady
from comfyui_sandbox.instance import instance_name
from comfyui_sandbox.keepalive import Keepalive
from comfyui_sandbox.output import Outcome, Output, PlannedStep
from comfyui_sandbox.runner import Completed
from comfyui_sandbox.wsl import CALL_TIMEOUT, ROOT, Wsl


class Subject(Protocol):
    """What the helpers read from an install."""

    distro: str
    linux_user: str


# apt, image pulls, image builds and updates can be slow on a bad connection: an hour.
LONG_STEP_TIMEOUT = 3600
# `docker compose stop`: ComfyUI gets its grace period to shut down.
STOP_TIMEOUT = 120
# A few Docker and iptables calls: enough for a busy distro, short enough that a hung Docker doesn't hold a start up.
NETWORK_TIMEOUT = 30

# The steps these helpers say themselves, as a step table plans them (comfyui_sandbox.plans), with
# their expected seconds: `ending_stopped`'s stop first, and `container_up`'s start for one step.
STOP_COMFYUI = PlannedStep("Stop ComfyUI", 10)
START_FOR_STEP = PlannedStep("Start ComfyUI for this step", 20)


# This generic WSL service error can accompany startup failures. Keep diagnostics and
# offer a conditional update hint, rather than claiming an old kernel caused the failure.
WSL_UNEXPECTED = "Wsl/Service/E_UNEXPECTED"


def ensure_ok(done: Completed, what: str) -> None:
    """Raise a CliError naming `what` and the last output line when the command failed."""
    if done.returncode != 0:
        text = done.out() + "\n" + done.err()
        lines = [line for line in text.splitlines() if line.strip()]
        said = f": {lines[-1].strip()}" if lines else ""
        message = f"{what} failed (exit {done.returncode}){said}"
        if WSL_UNEXPECTED in text:
            message += (
                f". WSL reported {WSL_UNEXPECTED}. Run 'comfyui-sandbox check'. "
                "If it reports an old WSL package or bundled kernel, run 'comfyui-sandbox prereqs', then retry. "
                "If checks pass, inspect the WSL error and any custom kernel setting."
            )
        raise CliError(message)


def project_path(user: str) -> str:
    """The project folder of a Linux user (where deploy_comfyui.sh puts the docker assets)."""
    return f"/home/{user}/comfyui-docker"


def compose_argv(who: Subject, *args: str) -> list[str]:
    """`docker compose <args>` run inside the project folder: the argv every command runs.

    It changes into the folder rather than passing --project-directory: compose resolves the
    relative COMPOSE_FILE in `.env` against the working directory, and wsl.exe starts in `/`.
    """
    return ["env", "--chdir", project_path(who.linux_user), "docker", "compose", *args]


# The sign, in the project folder, that ComfyUI was stopped on purpose: an open run window's
# watch.sh ends at once on it instead of waiting to see whether the container restarts.
STOP_ASKED = ".stop-asked"


def stop_argv(who: Subject) -> list[str]:
    """`docker compose stop`, as every stop comfyui-sandbox asks for runs it: leaving STOP_ASKED
    first, so an open run window closes with the container rather than a minute later (its
    run-window marker held meanwhile, home would show the sandbox as starting)."""
    stop = compose_argv(who, "stop")
    return [*stop[:3], "sh", "-c", f'touch {STOP_ASKED}; exec "$@"', "sh", *stop[3:]]


def container_running(wsl: Wsl, who: Subject, *, timeout: float | None = CALL_TIMEOUT) -> bool:
    """Whether the ComfyUI container is up (a read only probe: it never starts anything)."""
    up = wsl.run_command(
        who.distro, who.linux_user, compose_argv(who, "ps", "--status", "running", "--quiet"), timeout=timeout
    )
    return up.returncode == 0 and bool(up.out().strip())


def set_network_rules(wsl: Wsl, out: Output, who: Subject) -> None:
    """Put the sandbox's own firewall rules in place (network_rules.sh). Call it after every start of the
    container, wherever it happens: all distros share one firewall, and another distro's Docker may have
    taken this sandbox's network away since the last start (docs/adr/0012).

    A failure only warns: isolation doesn't depend on these rules, so the start goes on.
    """
    try:
        done = wsl.run_script(who.distro, ROOT, "network_rules.sh", {"SANDBOX": who.distro}, timeout=NETWORK_TIMEOUT)
    except CliError as exc:
        reason = str(exc)
    else:
        if done.returncode == 0:
            return
        lines = [line for line in (done.out() + "\n" + done.err()).splitlines() if line.strip()]
        reason = lines[-1].strip().removeprefix("[error] ") if lines else f"exit {done.returncode}"
    out.warn(
        f"The sandbox's network rules could not be set ({reason.rstrip('.')}). ComfyUI may have no internet "
        "while another sandbox or another distro's Docker runs. Stop ComfyUI and start it again to retry."
    )


@dataclass(frozen=True)
class Network:
    """What network_check.sh found: whether the running container reaches the internet."""

    # "ok" | "stopped" (nothing to test) | "blocked" (by the shared firewall) | "offline" | "unknown" (not checked)
    state: str
    reason: str = ""
    next_step: str = ""


# network_check.sh's exit codes for a container without internet.
NETWORK_BLOCKED, NETWORK_OFFLINE = 3, 4


def check_network(wsl: Wsl, who: Subject, *, stop: str = f"{PROG} stop", start: str = f"{PROG} start") -> Network:
    """Whether `who`'s running container reaches the internet, why not and what to do about it
    (network_check.sh, which only reads). `stop` and `start` are the commands the next step names."""
    try:
        done = wsl.run_script(who.distro, ROOT, "network_check.sh", timeout=NETWORK_TIMEOUT)
    except CliError as exc:
        return Network("unknown", str(exc).rstrip("."))
    # What the script says is on stdout, marked. stderr also carries wsl.exe's own warnings.
    answers = [line.strip() for line in done.out().splitlines() if line.startswith(("[ok] ", "[info] ", "[error] "))]
    answer = answers[-1] if answers else ""
    lines = [line.strip() for line in (done.out() + "\n" + done.err()).splitlines() if line.strip()]
    said = answer or (lines[-1] if lines else f"exit {done.returncode}")
    said = said.removeprefix("[error] ").rstrip(".")
    if done.returncode == NETWORK_BLOCKED:
        advice = f"Stop ComfyUI and start it again ('{stop}', then '{start}') to put its network rules back."
        return Network("blocked", said, advice)
    if done.returncode == NETWORK_OFFLINE:
        advice = "Check that this PC is online and that no VPN or firewall blocks the sandbox, then try again."
        return Network("offline", said, advice)
    # Exit 0 alone says nothing: only "[ok]" is a test that passed.
    if done.returncode == 0 and answer.startswith("[ok] "):
        return Network("ok")
    if done.returncode == 0 and answer.startswith("[info] "):
        return Network("stopped", answer.removeprefix("[info] "))
    return Network("unknown", said)


def linux_ids(wsl: Wsl, who: Subject) -> tuple[int, int]:
    """The (uid, gid) of the install's Linux user."""
    ids = []
    for option in ("-u", "-g"):
        done = wsl.run_command(who.distro, who.linux_user, ["id", option])
        try:
            ids.append(int(done.out().strip()))
        except ValueError:
            raise CliError(f"Could not read the id of {who.linux_user} (id {option} exit {done.returncode}).") from None
    return ids[0], ids[1]


@contextmanager
def keep_distro_up(session, who: Subject):
    """Hold the distro up while the command works, so it can't idle out mid-build."""
    keepalive = Keepalive(session.wsl(), session.deps.winapi)
    keepalive.start(who.distro)
    try:
        yield
    finally:
        keepalive.stop()


def backup_stamp() -> str:
    """`YYYYMMDD-HHMMSS` in UTC: the suffix of backup files and `.env` / compose backups."""
    return datetime.now(UTC).strftime("%Y%m%d-%H%M%S")


# Where the Windows models folder is mounted in the distro (harden.sh writes the fstab line).
WINDOWS_MODELS_MOUNT = "/mnt/models"


def models_in_distro(mode: str, path: str) -> str:
    """The models folder as the distro sees it: the Windows mount, or the WSL path itself."""
    return WINDOWS_MODELS_MOUNT if mode == "windows" else path


# ComfyUI's first start installs PyTorch (several GB): up to an hour on a slow line.
FIRST_START_MINUTES = 60
RESTART_MINUTES = 10
WAIT_INTERVAL = 30
# Lines of the container log that explain a first start that is not a plain fresh install.
NOTABLE = ("[setup] Previous install did not finish", "[setup] Previous install is broken")
REPORT_START = "[error] the container is"


def wait_for_comfyui(
    wsl: Wsl, out: Output, who: Subject, minutes: int, what: str, retry: str = "Safe to retry."
) -> None:
    """Run wait_ready.sh: it prints the phase, elapsed time and data growth as it goes.

    Exit 0 is ready. Exit 1 means the container stopped: the error carries its last log
    lines ("not retrying" included). Exit 2 means not ready in time (exit 10, safe to retry).
    """
    warned: set[str] = set()

    def show(line: str) -> None:
        if line.startswith(NOTABLE) and line not in warned:
            warned.add(line)
            out.warn(line)
        elif not line.startswith(NOTABLE):
            out.progress(line)

    env = {"PROJECT_DIR": project_path(who.linux_user), "TIMEOUT_MIN": str(minutes), "INTERVAL": str(WAIT_INTERVAL)}
    done = wsl.run_script(who.distro, who.linux_user, "wait_ready.sh", env, on_line=show, timeout=minutes * 60 + 600)
    if done.returncode == 0:
        return
    lines = [line for line in done.out().splitlines() if line.strip()]
    if done.returncode == 2:
        raise NotReady(f"ComfyUI was not ready {what} after {minutes} minutes. It may still be installing. {retry}")
    start = next((i for i, line in enumerate(lines) if line.startswith(REPORT_START)), max(len(lines) - 40, 0))
    report = "\n".join(lines[start:]).removeprefix("[error] ")
    raise CliError(f"ComfyUI stopped {what}: {report}")


def models_structure(wsl: Wsl, out: Output, who: Subject, models_dir: str, *, create: bool) -> None:
    """Compare the models folder with the folders this ComfyUI version expects. A WSL folder
    gets the missing ones (`create`); a Windows folder is only checked (the person agreed to
    the folders at intake, and later changes need their consent)."""
    env = {"MODELS_DIR": models_dir, "PROJECT_DIR": project_path(who.linux_user)}
    if create:
        env["CREATE"] = "1"
    ensure_ok(
        wsl.run_script(who.distro, who.linux_user, "models_structure.sh", env, on_line=out.progress),
        "Creating the models structure",
    )


def manager_security(wsl: Wsl, out: Output, who: Subject, level: str) -> None:
    """Write the Manager security level explicitly (`normal` or `weak`, ...)."""
    env = {"SECURITY_LEVEL": level, "PROJECT_DIR": project_path(who.linux_user)}
    ensure_ok(
        wsl.run_script(who.distro, who.linux_user, "manager_settings.sh", env, on_line=out.progress),
        "Writing the Manager security level",
    )


# prepare_start.sh: what listens on the port is a program on Windows, or one in WSL.
PORT_TAKEN_ON_WINDOWS, PORT_TAKEN_IN_WSL = 3, 4


def prepare_start(session, who: Subject, *, env_text: str | None = None, change_port: str | None = None) -> None:
    """Run before every start of the container (`docker compose up`): fails when something else holds its
    port, and removes a container that lost its network, so compose creates a new one
    (prepare_start.sh says why). A container that is already up on its port is left alone.

    The port is the one compose will publish: `.env`'s, or compose's default when `.env` has none, never the
    record's (docs/adr/0005).

    env_text: the `.env` about to be deployed, when it isn't in the distro yet.
    change_port: the command that sets another port (by default `config --port`).
    """
    from comfyui_sandbox import intake, ports  # they import this module

    found = ports.env_port(session, who) if env_text is None else ports.port_in(env_text)
    port = found or intake.DEFAULT_PORT
    done = session.wsl().run_script(
        who.distro, who.linux_user, "prepare_start.sh", {"PORT": str(port)}, on_line=session.out.progress
    )
    if done.returncode in (PORT_TAKEN_ON_WINDOWS, PORT_TAKEN_IN_WSL):
        holder = "another program in WSL"
        if done.returncode == PORT_TAKEN_ON_WINDOWS:
            owner = session.deps.winapi.port_owner(port)
            holder = f"{owner.name or 'a program'} (PID {owner.pid})" if owner else "another program on Windows"
        change = change_port or command_for("config --port <n>", session, who.distro)
        raise CliError(
            f"Port {port} is already used by {holder}, so ComfyUI can't start. "
            f"Close it, or choose another port with '{change}', then try again."
        )
    ensure_ok(done, "Preparing the ComfyUI container")


def restart_container(wsl: Wsl, out: Output, who: Subject) -> None:
    ensure_ok(
        wsl.run_command(who.distro, who.linux_user, compose_argv(who, "restart"), on_line=out.progress, timeout=300),
        "Restarting ComfyUI",
    )
    set_network_rules(wsl, out, who)


@dataclass
class Context:
    """What the steps of a day-2 command's step table (comfyui_sandbox.plans) share while they run: the
    command's session and install, and an ExitStack for what a step sets up for the steps after it (the
    distro held up, the container started for these steps), which is closed, in reverse, once the last
    step has run or one has failed. A command with more to share (what an earlier step found, a name
    chosen up front) subclasses it.

    Why a stack rather than `with` blocks around the steps: a table runs its steps one by one, so what
    spans several of them can't be a block in one function; a step enters it here instead."""

    session: Any
    install: Any  # an Install record (Subject is all the helpers read)
    stack: ExitStack = field(default_factory=ExitStack)

    @property
    def out(self) -> Output:
        return self.session.out

    def wsl(self) -> Wsl:
        return self.session.wsl()

    def keep_distro_up(self) -> None:
        """Holds the distro up from now until the last step has run."""
        self.stack.enter_context(keep_distro_up(self.session, self.install))

    def start_for_these_steps(self) -> None:
        """Starts ComfyUI (if it's stopped) until the last step has run: the step that calls this says
        so in its title (START_FOR_STEP), so the start isn't announced again here."""
        self.stack.enter_context(container_up(self.session, self.install, for_step=True, announce=False))

    def run(self, chosen: Sequence[plans.Step]) -> None:
        """Takes the chosen steps (already announced) in order, then closes what they set up."""
        with self.stack:
            plans.run(self.out, chosen, self)


@contextmanager
def container_up(session, who: Subject, *, for_step: bool = False, announce: bool = True):
    """Make sure the container is up while the block runs (ComfyUI is stopped by default).

    Yields a dict `{"started_comfyui": bool}`: True when this had to start it, in which case it is
    stopped again afterwards (also when the block failed). By default (`backup`) that leaves ComfyUI as
    it was found. With `for_step` the block is one step of a command that ends stopped
    (`ending_stopped`): it starts ComfyUI just for that step and stops it again after.

    announce: say the start as a step of its own, when it has to start it. A step table that plans
    the start as a step (START_FOR_STEP, comfyui_sandbox.plans) has said it already, needed or not,
    so it passes False.
    """
    wsl, out = session.wsl(), session.out
    state = {"started_comfyui": False}
    if not container_running(wsl, who):
        if announce:
            out.step(START_FOR_STEP.title if for_step else "ComfyUI is stopped: starting it for this command")
        prepare_start(session, who)
        ensure_ok(
            wsl.run_command(
                who.distro, who.linux_user, compose_argv(who, "up", "-d"), on_line=out.progress, timeout=300
            ),
            "docker compose up -d",
        )
        state["started_comfyui"] = True
    try:
        if state["started_comfyui"]:
            set_network_rules(wsl, out, who)  # in the try: a cancel meanwhile still stops ComfyUI
        yield state
    finally:
        if state["started_comfyui"]:
            done = _compose_stop(wsl, who)
            if done.returncode == 0:
                out.info(
                    "ComfyUI is stopped again."
                    if for_step
                    else "ComfyUI was stopped before this command, so it is stopped again."
                )
            else:
                out.warn(
                    f"docker compose stop exited {done.returncode}: ComfyUI is still running. "
                    f"Stop it with '{PROG} stop'."
                )


def _compose_stop(wsl: Wsl, who: Subject) -> Completed:
    return wsl.run_command(who.distro, who.linux_user, stop_argv(who), timeout=STOP_TIMEOUT)


def stop_container(wsl: Wsl, who: Subject, out: Output | None = None, *, running: bool | None = None) -> bool:
    """`docker compose stop` when ComfyUI is running (naming the step on `out`, if given).
    True when it is stopped now. running: whether it runs, when the caller has just asked."""
    if not (container_running(wsl, who) if running is None else running):
        return True
    if out is not None:
        out.step(STOP_COMFYUI.title)
    return _compose_stop(wsl, who).returncode == 0


def ending_stopped(
    session, who: Subject, work: Callable[[], Outcome], plan: Sequence[PlannedStep] | None = None
) -> Outcome:
    """The rule of docs/adr/0015: stop ComfyUI if it is running, run `work`, and end with
    ComfyUI stopped (also when `work` failed). A step of `work` that needs the container starts it just for
    itself (`container_up(for_step=True)`). Nothing is asked: an open run window closes with the container,
    and the output says so and how to reopen it.

    Adds `container` ("stopped") and `run_window_closed` to the result's (or the error's) data, and says
    that ComfyUI is stopped and to run `comfyui-sandbox start`.

    plan: the steps `work` will take (comfyui_sandbox.plans). Given, the whole command's plan is
    announced here, once it's known whether ComfyUI has to be stopped first, which is then the
    plan's first step. The stop at the end is no step of its own: it's quick, and usually finds
    ComfyUI stopped already (a step that started it stopped it again).
    """
    out, wsl = session.out, session.wsl()
    window = session.deps.winapi.instance_exists(instance_name(who.distro))
    start = command_for("start", session, who.distro)
    running = container_running(wsl, who)
    if plan is not None:
        out.plan([*([STOP_COMFYUI] if running else []), *plan])
    if not stop_container(wsl, who, out, running=running):
        raise CliError(
            "docker compose stop failed: ComfyUI is still running. Stop it with "
            f"'{command_for('stop', session, who.distro)}' and try again. Nothing was changed.",
            data={"container": "running", "run_window_closed": False},
        )
    outcome, failure = None, None
    try:
        outcome = work()
    except BaseException as exc:
        failure = exc
    stopped = stop_container(wsl, who)

    stopped_text = f"ComfyUI is stopped: run '{start}' to start it again."
    closed_text = f"The run window closed when ComfyUI was stopped, '{start}' reopens it."
    data = {"container": "stopped" if stopped else "running", "run_window_closed": window}
    if stopped:
        out.info(stopped_text)
        if window:
            out.info(closed_text)
    else:
        out.warn(f"ComfyUI is still running, stop it with '{command_for('stop', session, who.distro)}'.")
    if failure is not None:
        if isinstance(failure, CliError):
            failure.data = {**failure.data, **data}
        raise failure
    assert outcome is not None
    if not stopped:
        raise CliError(
            "The command finished, but ComfyUI could not be stopped afterwards.", data={**outcome.data, **data}
        )
    outcome.message = " ".join(part for part in (outcome.message, stopped_text, closed_text if window else "") if part)
    outcome.data = {**outcome.data, **data}
    return outcome


def command_for(verb: str, session, distro: str) -> str:
    """`comfyui-sandbox <verb>`, naming the distro when `session` records more than one install."""
    flag = f" --distro {distro}" if len(session.installs().all()) > 1 else ""
    return f"{PROG} {verb}{flag}"


def keep_waiting_hint(verb: str, session, distro: str) -> str:
    """The retry advice for a first start that timed out: the exact command that continues it
    (the distro is named when `session` records more than one install). The setup runs again, but the
    pip/uv caches persist in data/, so the packages already downloaded are not fetched twice."""
    return (
        f"Wait a while, then run '{command_for(verb, session, distro)}' again: "
        "the setup runs again, but the downloaded packages are kept, so it does not fetch them twice."
    )


def wait_first_start(wsl: Wsl, out: Output, who: Subject, retry: str) -> None:
    wait_for_comfyui(wsl, out, who, FIRST_START_MINUTES, "during its first start", retry=retry)


def wait_after_restart(wsl: Wsl, out: Output, who: Subject) -> None:
    wait_for_comfyui(wsl, out, who, RESTART_MINUTES, "after the restart")
