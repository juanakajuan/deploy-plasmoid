#!/usr/bin/env python3
"""Tracks projects and runs their scripts/deploy.sh. Every command prints the resulting status as JSON.

Each deploy runs in its own systemd user unit, so it keeps going when plasmashell restarts, and
the unit name stops the same project from deploying twice at once.
"""

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

DEPLOY_SCRIPT = "scripts/deploy.sh"
MANIFEST = "scripts/deploy.json"
CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "deploy-plasmoid"
STATE_DIR = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "deploy-plasmoid"
PROJECTS_FILE = CONFIG_DIR / "projects.json"

PENDING_STATES = {"new", "changed", "failed"}
BUSY_STATES = {"queued", "running"}
# A project with several targets shows the first of these states that any target is in.
STATE_PRIORITY = ("running", "queued", "failed", "changed", "new", "no-git", "current")
LOG_TAIL_LINES = 12
FETCH_TIMEOUT = 20
LOG_TAIL_BYTES = 16384
ANSI_ESCAPE = re.compile(r"\x1b(\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(\x07|\x1b\\)|[@-Z\\-_])")


class Cancelled(Exception):
    pass


class Target(NamedTuple):
    """One thing that deploy.sh can deploy. A project without a manifest has a single unnamed target."""

    project: str
    name: str = ""
    paths: tuple[str, ...] = ()

    @property
    def record_path(self):
        return self._state_file("json")

    @property
    def log_path(self):
        return self._state_file("log")

    def _state_file(self, extension):
        return STATE_DIR / ".".join(filter(None, (project_key(self.project), self.name, extension)))


class Manifest(NamedTuple):
    targets: list[Target]
    ignore: tuple[str, ...] = ()


# Storage


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as staged:
        json.dump(value, staged, indent=2)
    os.replace(staged.name, path)


def read_json(path, default):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return default


@contextlib.contextmanager
def locked(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def load_projects():
    return read_json(PROJECTS_FILE, [])


@contextlib.contextmanager
def editing_projects():
    with locked(CONFIG_DIR / "projects.lock"):
        projects = load_projects()
        yield projects
        write_json(PROJECTS_FILE, projects)


def project_key(project):
    slug = re.sub(r"[^A-Za-z0-9]+", "-", Path(project).name).strip("-") or "project"
    return f"{slug}-{hashlib.sha1(project.encode()).hexdigest()[:8]}"


def unit_name(project):
    return f"deploy-plasmoid-{project_key(project)}.service"


def update_record(target, **fields):
    write_json(target.record_path, read_json(target.record_path, {}) | fields)


def load_manifest(project):
    """Read which paths belong to which deploy.sh argument. See the README for the format."""

    def is_path_list(value):
        return isinstance(value, list) and all(isinstance(path, str) and path for path in value)

    try:
        data = read_json(Path(project, MANIFEST), None)
    except ValueError as error:
        raise RuntimeError(f"{MANIFEST} is not valid JSON: {error}") from error
    if data is None:
        return Manifest([Target(project)])
    targets = data.get("targets") if isinstance(data, dict) else None
    if not isinstance(targets, dict) or not targets:
        raise RuntimeError(f'{MANIFEST} needs a "targets" object')
    for name, paths in targets.items():
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]*", name):
            raise RuntimeError(f'{MANIFEST}: target name "{name}" can only use letters, digits, "-" and "_"')
        if not is_path_list(paths) or not paths:
            raise RuntimeError(f'{MANIFEST}: "{name}" needs a list of paths')
    ignore = data.get("ignore", [])
    if not is_path_list(ignore):
        raise RuntimeError(f'{MANIFEST}: "ignore" must be a list of paths')
    return Manifest([Target(project, name, tuple(paths)) for name, paths in targets.items()], tuple(ignore))


def select_targets(project, name):
    targets = load_manifest(project).targets
    if name is None:
        return targets
    selected = [target for target in targets if target.name == name]
    if not selected:
        raise RuntimeError(f"{Path(project).name} has no target named {name}")
    return selected


# Git


def git(project, *args, env=None, stdin=None):
    result = subprocess.run(
        ["git", "-C", project, *args],
        env={**os.environ, "GIT_OPTIONAL_LOCKS": "0", **(env or {})},
        input=stdin,
        capture_output=True,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.decode(errors="replace").strip() or f"git {args[0]} failed")
    return result.stdout


def repo_root(project):
    try:
        return git(project, "rev-parse", "--show-toplevel").decode().rstrip("\n")
    except RuntimeError:
        return None


def current_branch(root):
    try:
        return git(root, "symbolic-ref", "--short", "HEAD").decode().strip()
    except RuntimeError:
        return "detached"


def upstream_name(root):
    """The remote branch that the current branch follows, or None if there is none to pull from."""
    try:
        return git(root, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}").decode().strip()
    except RuntimeError:
        return None


def fetch_error_path(project):
    return STATE_DIR / f"{project_key(project)}.fetch.json"


def fetch(project):
    """Update the remote branches without touching the files. Record the outcome for the status."""
    if not os.path.isdir(project) or not upstream_name(project):
        fetch_error_path(project).unlink(missing_ok=True)
        return
    # Nobody can answer a password prompt here, so fail instead.
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "SSH_ASKPASS_REQUIRE": "never"}
    command = ["git", "-C", project, "-c", "maintenance.auto=false", "fetch", "--quiet", "--no-write-fetch-head"]
    error = ""
    with locked(STATE_DIR / f"{project_key(project)}.fetch.lock"):
        try:
            result = subprocess.run(
                command, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=FETCH_TIMEOUT
            )
            if result.returncode != 0:
                error = (result.stderr.decode(errors="replace").strip() or "git fetch failed").splitlines()[-1]
        except subprocess.TimeoutExpired:
            error = "the remote did not answer"
        write_json(fetch_error_path(project), {"error": error})


def fetch_all():
    projects = load_projects()
    if projects:
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(fetch, projects))


def commits_to_pull(root):
    if not upstream_name(root):
        return 0
    return int(git(root, "rev-list", "--count", "HEAD..@{upstream}"))


def pull(project):
    """Fast-forward to the remote branch. Local edits stay, and Git refuses if they would be overwritten."""
    fetch(project)
    if not commits_to_pull(project):
        return
    # Cancelling in the middle of the merge would leave the repository locked.
    signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM})
    try:
        git(project, "merge", "--ff-only", "--quiet", "@{upstream}")
    except RuntimeError as error:
        ahead = int(git(project, "rev-list", "--count", "@{upstream}..HEAD"))
        reason = "the branch has local commits that are not on the remote" if ahead else "local edits are in the way"
        raise RuntimeError(f"{error}\nCan't pull {upstream_name(project)}: {reason}") from error
    finally:
        signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGTERM})


def has_deploy_script(project):
    """True if the script exists now or arrives with the next pull."""
    if Path(project, DEPLOY_SCRIPT).is_file():
        return True
    try:
        git(project, "cat-file", "-e", f"@{{upstream}}:./{DEPLOY_SCRIPT}")
    except RuntimeError:
        return False
    return True


@contextlib.contextmanager
def snapshot(root):
    """Yield a Git environment whose index holds the files a deploy would see.

    That is tracked files plus untracked files that are not ignored. A temporary index and object
    store keep the repository itself untouched.
    """
    index, objects = (
        Path(root, git(root, "rev-parse", "--git-path", name).decode().rstrip("\n"))
        for name in ("index", "objects")
    )
    with tempfile.TemporaryDirectory(prefix="deploy-plasmoid-") as scratch:
        scratch_index = Path(scratch, "index")
        if index.exists():
            shutil.copy2(index, scratch_index)
        Path(scratch, "objects").mkdir()
        env = {
            "GIT_INDEX_FILE": str(scratch_index),
            "GIT_OBJECT_DIRECTORY": str(Path(scratch, "objects")),
            "GIT_ALTERNATE_OBJECT_DIRECTORIES": str(objects),
        }
        listing = git(root, "ls-files", "--others", "--exclude-standard", "-z", env=env)
        # Git lists a nested repository, such as an agent worktree, as "dir/". It is not project content.
        untracked = [name for name in listing.split(b"\0") if name and not name.endswith(b"/")]
        git(root, "add", "--update", env=env)
        if untracked:
            git(root, "update-index", "--add", "-z", "--stdin", env=env, stdin=b"\0".join(untracked) + b"\0")
        yield env


def excluding(paths):
    return [f":(exclude,literal){path}" for path in paths]


def fingerprint(target, env):
    """Hash the target's files in a snapshot. It depends only on content, so a commit does not change it."""
    if not target.name:
        return git(target.project, "write-tree", env=env).decode().strip()
    included = [f":(literal){path}" for path in target.paths]
    files = git(target.project, "ls-files", "--stage", "-z", "--", *included, *excluding([MANIFEST]), env=env)
    return hashlib.sha1(files).hexdigest()


def has_incoming_changes(target):
    """True if commits that are not pulled yet change the target's files."""
    if not commits_to_pull(target.project):
        return False
    included = [f":(literal){path}" for path in target.paths] or ["."]
    pathspecs = [*included, *excluding([MANIFEST])] if target.name else included
    return bool(git(target.project, "diff", "--name-only", "HEAD...@{upstream}", "--", *pathspecs))


def unassigned_paths(project, manifest, env):
    """Top-level names of files that no target lists, so a change to them would go unnoticed."""
    assigned = {path for target in manifest.targets for path in target.paths}
    listing = git(
        project, "ls-files", "-z", "--", ".", *excluding([MANIFEST, *manifest.ignore, *sorted(assigned)]), env=env
    )
    parts = [name.decode(errors="replace").split("/") for name in listing.split(b"\0") if name]
    # When a target lists part of a folder, naming only the folder would hide which file is missing.
    split_folders = {path.split("/")[0] for path in (*assigned, *manifest.ignore) if "/" in path}
    return sorted({"/".join(part) if part[0] in split_folders else part[0] for part in parts})


# Status


def active_units(projects):
    if not projects:
        return set()
    units = [unit_name(project) for project in projects]
    output = subprocess.run(
        ["systemctl", "--user", "is-active", *units], capture_output=True, text=True
    ).stdout.split()
    return {unit for unit, state in zip(units, output) if state in ("active", "activating", "deactivating")}


def log_tail(target):
    try:
        with open(target.log_path, "rb") as log:
            log.seek(0, os.SEEK_END)
            log.seek(max(0, log.tell() - LOG_TAIL_BYTES))
            text = log.read().decode(errors="replace")
    except FileNotFoundError:
        return []
    lines = [ANSI_ESCAPE.sub("", line).rstrip().rsplit("\r", 1)[-1] for line in text.split("\n")]
    return [line for line in lines if line][-LOG_TAIL_LINES:]


def ago(timestamp):
    seconds = max(0, time.time() - timestamp)
    for size, unit in ((86400, "d"), (3600, "h"), (60, "min")):
        if seconds >= size:
            return f"{int(seconds // size)} {unit} ago"
    return "just now"


def assess_target(target, active, env):
    """Return the state and detail of one target. env is None when the project is not a Git repository."""
    record = read_json(target.record_path, {})
    phase = record.get("phase")
    log = log_tail(target)
    when = f"Deployed {ago(record['deployedAt'])}" if "deployedAt" in record else ""

    if active and phase == "running":
        return "running", log[-1] if log else "Deploying"
    if active and (phase == "queued" or not target.name):
        return "queued", "Waiting to start"
    if phase in BUSY_STATES:
        return "failed", "Deploy was interrupted"
    if phase == "failed":
        return "failed", log[-1] if log else "Deploy failed"
    if env is None:
        return "no-git", ". ".join(filter(None, ("Not a Git repository, can't detect changes", when)))
    if "deployed" not in record:
        return "new", "Not deployed from here yet"
    if fingerprint(target, env) != record["deployed"] or has_incoming_changes(target):
        return "changed", f"Changed. {when}"
    return "current", when


def target_status(target, active, env):
    state, detail = assess_target(target, active, env)
    log = log_tail(target)
    return {
        "name": target.name,
        "state": state,
        "detail": detail,
        "pending": state in PENDING_STATES,
        "busy": state in BUSY_STATES,
        "log": log,
        "logPath": str(target.log_path) if log else "",
        "deployedAt": read_json(target.record_path, {}).get("deployedAt", 0),
    }


def summarize(targets):
    """Combine the targets of a manifest into the fields that the project row shows."""
    state = min((target["state"] for target in targets), key=STATE_PRIORITY.index)
    lead = max((target for target in targets if target["state"] == state), key=lambda target: target["deployedAt"])
    pending = [target for target in targets if target["pending"]]
    if state in ("running", "failed"):
        detail = f"{lead['name']}: {lead['detail']}"
    elif pending and state != "queued":
        verb = "Changed" if all(target["state"] == "changed" for target in pending) else "To deploy"
        detail = f"{verb}: {', '.join(target['name'] for target in pending)}"
    else:
        detail = lead["detail"]
    return {**lead, "state": state, "detail": detail, "pending": bool(pending)}


def inspect_project(project, active):
    """Return the status fields that depend on the project's files and records."""
    if not Path(project).is_dir():
        return {"state": "missing", "detail": "Folder not found"}
    root = repo_root(project)
    branch = current_branch(root) if root else ""
    behind = commits_to_pull(root) if root else 0
    if behind:
        branch += f", {behind} to pull"
    if not active and not has_deploy_script(project):
        return {"state": "no-script", "detail": f"No {DEPLOY_SCRIPT}", "branch": branch}

    manifest = load_manifest(project)
    warnings = []
    fetch_error = read_json(fetch_error_path(project), {}).get("error")
    if fetch_error:
        warnings.append(f"Can't check the remote for new commits: {fetch_error}")
    with snapshot(root) if root else contextlib.nullcontext() as env:
        targets = [target_status(target, active, env) for target in manifest.targets]
        if env and manifest.targets[0].name:
            unassigned = unassigned_paths(project, manifest, env)
            if unassigned:
                warnings.append(f"Not listed in {MANIFEST}: {', '.join(unassigned)}")
    warning = "\n".join(warnings)
    if not manifest.targets[0].name:
        return {**targets[0], "branch": branch, "warning": warning}
    fields = summarize(targets)
    if active and not fields["busy"]:
        # The unit is waiting for its turn or pulling. It picks its targets after that.
        fields |= {"state": "queued", "detail": "Waiting to start", "busy": True}
    return {**fields, "branch": branch, "targets": targets, "warning": warning}


def project_status(project, active):
    try:
        fields = inspect_project(project, active)
    except (RuntimeError, OSError, ValueError) as error:
        fields = {"state": "error", "detail": str(error).splitlines()[0], "busy": active}
    blank = {"branch": "", "pending": False, "busy": False, "log": [], "logPath": "", "targets": [], "warning": ""}
    return {**blank, **fields, "path": project, "name": Path(project).name}


def status():
    projects = load_projects()
    active = active_units(projects)
    default = Path.home() / "Projects"
    start = Path(projects[-1]).parent if projects else default
    return {
        "projects": [project_status(project, unit_name(project) in active) for project in projects],
        "startFolder": str(start if start.is_dir() else Path.home()),
    }


# Commands


def add(project):
    project = os.path.realpath(project)
    if not os.path.isdir(project):
        raise RuntimeError(f"{project} is not a folder")
    with editing_projects() as projects:
        if project not in projects:
            projects.append(project)
    fetch(project)


def remove(project):
    cancel(project)
    with editing_projects() as projects:
        if project in projects:
            projects.remove(project)
    for path in STATE_DIR.glob(f"{project_key(project)}.*"):
        path.unlink(missing_ok=True)


def mark_deployed(project, name=None):
    root = repo_root(project)
    if not root:
        raise RuntimeError(f"{project} is not a Git repository")
    if active_units([project]):
        raise RuntimeError(f"{Path(project).name} is deploying")
    with snapshot(root) as env:
        for target in select_targets(project, name):
            update_record(target, phase="done", deployed=fingerprint(target, env), deployedAt=time.time())


def pending_targets(project):
    """The targets to deploy when none are named. A project without a manifest always deploys."""
    targets = load_manifest(project).targets
    if not targets[0].name:
        return targets
    root = repo_root(project)
    with snapshot(root) if root else contextlib.nullcontext() as env:
        return [target for target in targets if assess_target(target, False, env)[0] in PENDING_STATES]


def deploy(project, name=None, every=False):
    if active_units([project]):
        return
    if not has_deploy_script(project):
        raise RuntimeError(f"{Path(project).name} has no {DEPLOY_SCRIPT}")
    select_targets(project, name)
    choice = ["--all"] if every else ["--target", name] if name else []
    result = subprocess.run(
        [
            "systemd-run", "--user", "--quiet", "--collect",
            f"--unit={unit_name(project)}",
            f"--description=Deploy {Path(project).name}",
            "--property=Type=exec",
            # An app that deploy.sh starts in the background must outlive the deploy.
            "--property=KillMode=process",
            "--property=TimeoutStopSec=15",
            sys.executable, os.path.realpath(__file__), "run", *choice, "--", project,
        ],
        capture_output=True,
        text=True,
    )  # fmt: skip
    if result.returncode != 0 and not active_units([project]):
        raise RuntimeError(result.stderr.strip() or "systemd-run failed")


def deploy_changed():
    fetch_all()
    for project in status()["projects"]:
        if project["pending"]:
            deploy(project["path"])


def cancel(project):
    if active_units([project]):
        subprocess.run(["systemctl", "--user", "stop", unit_name(project)], check=True, capture_output=True)


def notify(title, body, icon):
    with contextlib.suppress(OSError):
        subprocess.run(["notify-send", "--app-name=Deploy", f"--icon={icon}", title, body], check=False)


def run_script(target, log):
    script = Path(target.project, DEPLOY_SCRIPT)
    command = [str(script)] if os.access(script, os.X_OK) else ["bash", str(script)]
    if target.name:
        command.append(target.name)
    process = subprocess.Popen(
        command, cwd=target.project, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True
    )
    try:
        return process.wait()
    except Cancelled:
        os.killpg(process.pid, signal.SIGTERM)
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
        raise


def run_target(target):
    """Deploy one target and record the result. Return the exit code."""
    update_record(target, phase="running")
    with open(target.log_path, "wb") as log:
        try:
            # Hash before the script runs, so an edit made during the deploy still counts as a change.
            root = repo_root(target.project)
            deployed = None
            if root:
                with snapshot(root) as env:
                    deployed = fingerprint(target, env)
            code = run_script(target, log)
        except (OSError, RuntimeError) as error:
            log.write(f"{error}\n".encode())
            code = 1
    if code == 0:
        update_record(target, phase="done", deployed=deployed, deployedAt=time.time())
    else:
        update_record(target, phase="failed")
    return code


def report_failure(target, code):
    tail = log_tail(target)
    label = " ".join(filter(None, (Path(target.project).name, target.name)))
    notify(f"{label} failed to deploy", tail[-1] if tail else f"Exit code {code}", "dialog-error")


def run(project, name=None, every=False):
    """Entry point of the systemd unit. Projects deploy one at a time, and targets in manifest order."""

    def on_terminate(*_):
        raise Cancelled

    signal.signal(signal.SIGTERM, on_terminate)
    waiting = []
    try:
        with locked(STATE_DIR / "queue.lock"):
            pull_error = ""
            try:
                pull(project)
            except RuntimeError as error:
                pull_error = str(error)
            # Choose after the pull, because it can change more targets or the manifest itself.
            targets = select_targets(project, name) if name or every else pending_targets(project)
            if pull_error:
                # Deploying the old files would look like a successful deploy of the new ones.
                target = (targets or load_manifest(project).targets)[0]
                target.log_path.write_text(f"{pull_error}\n")
                update_record(target, phase="failed")
                report_failure(target, 1)
                return 1

            waiting = list(targets)
            for target in targets:
                target.log_path.unlink(missing_ok=True)
                update_record(target, phase="queued")
            while waiting:
                target = waiting[0]
                code = run_target(target)
                waiting.pop(0)
                if code != 0:
                    # Later targets may depend on this one, so they stay pending, as they would in deploy.sh.
                    for skipped in waiting:
                        update_record(skipped, phase="cancelled")
                    report_failure(target, code)
                    return code
    except Cancelled:
        for target in waiting:
            update_record(target, phase="cancelled")
        return 0
    if targets:
        names = ", ".join(target.name for target in targets if target.name)
        notify(f"{Path(project).name} deployed", names, "run-build-install")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status").set_defaults(action=lambda args: None)
    commands.add_parser("fetch").set_defaults(action=lambda args: fetch_all())
    commands.add_parser("deploy-changed").set_defaults(action=lambda args: deploy_changed())

    def project_command(name, action):
        command = commands.add_parser(name)
        command.add_argument("project")
        command.set_defaults(action=action)
        return command

    project_command("add", lambda args: add(args.project))
    project_command("remove", lambda args: remove(args.project))
    project_command("cancel", lambda args: cancel(args.project))
    mark = project_command("mark", lambda args: mark_deployed(args.project, args.target))
    mark.add_argument("--target")
    for command in (
        project_command("deploy", lambda args: deploy(args.project, args.target, args.all)),
        project_command("run", None),
    ):
        choice = command.add_mutually_exclusive_group()
        choice.add_argument("--target")
        choice.add_argument("--all", action="store_true", help="deploy unchanged targets too")
    args = parser.parse_args()

    if args.command == "run":
        return run(args.project, args.target, args.all)
    error = ""
    try:
        args.action(args)
    except (RuntimeError, OSError, subprocess.CalledProcessError) as failure:
        error = str(failure)
    print(json.dumps({**status(), "error": error}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
