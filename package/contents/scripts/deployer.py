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
from pathlib import Path

DEPLOY_SCRIPT = "scripts/deploy.sh"
CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "deploy-plasmoid"
STATE_DIR = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "deploy-plasmoid"
PROJECTS_FILE = CONFIG_DIR / "projects.json"

PENDING_STATES = {"new", "changed", "failed"}
BUSY_STATES = {"queued", "running"}
LOG_TAIL_LINES = 12
LOG_TAIL_BYTES = 16384
ANSI_ESCAPE = re.compile(r"\x1b(\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(\x07|\x1b\\)|[@-Z\\-_])")


class Cancelled(Exception):
    pass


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


def record_path(project):
    return STATE_DIR / f"{project_key(project)}.json"


def log_path(project):
    return STATE_DIR / f"{project_key(project)}.log"


def unit_name(project):
    return f"deploy-plasmoid-{project_key(project)}.service"


def update_record(project, **fields):
    write_json(record_path(project), read_json(record_path(project), {}) | fields)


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


def fingerprint(root):
    """Hash the files a deploy would see: tracked files plus untracked files that are not ignored.

    This is the tree id that committing everything would produce, so committing work that is
    already deployed does not count as a change. A temporary index and object store keep the
    repository itself untouched.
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
        return git(root, "write-tree", env=env).decode().strip()


# Status


def active_units(projects):
    if not projects:
        return set()
    units = [unit_name(project) for project in projects]
    output = subprocess.run(
        ["systemctl", "--user", "is-active", *units], capture_output=True, text=True
    ).stdout.split()
    return {unit for unit, state in zip(units, output) if state in ("active", "activating", "deactivating")}


def log_tail(project):
    try:
        with open(log_path(project), "rb") as log:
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


def assess(project, active, log):
    """Return (state, detail, branch) for one project."""
    if not Path(project).is_dir():
        return "missing", "Folder not found", ""
    root = repo_root(project)
    branch = current_branch(root) if root else ""
    record = read_json(record_path(project), {})
    phase = record.get("phase")

    if active:
        if phase == "running":
            return "running", log[-1] if log else "Deploying", branch
        return "queued", "Waiting for another deploy", branch
    if not Path(project, DEPLOY_SCRIPT).is_file():
        return "no-script", f"No {DEPLOY_SCRIPT}", branch
    if phase in ("queued", "running"):
        return "failed", "Deploy was interrupted", branch
    if phase == "failed":
        return "failed", log[-1] if log else "Deploy failed", branch
    if not root:
        when = f". Deployed {ago(record['deployedAt'])}" if "deployedAt" in record else ""
        return "no-git", f"Not a Git repository, can't detect changes{when}", branch
    if "deployed" not in record:
        return "new", "Not deployed from here yet", branch
    when = f"Deployed {ago(record['deployedAt'])}"
    if fingerprint(root) != record["deployed"]:
        return "changed", f"Changed. {when}", branch
    return "current", when, branch


def project_status(project, active):
    log = log_tail(project)
    try:
        state, detail, branch = assess(project, active, log)
    except (RuntimeError, OSError, ValueError) as error:
        state, detail, branch = "error", str(error).splitlines()[0], ""
    return {
        "path": project,
        "name": Path(project).name,
        "branch": branch,
        "state": state,
        "detail": detail,
        "pending": state in PENDING_STATES,
        "busy": state in BUSY_STATES,
        "log": log,
        "logPath": str(log_path(project)) if log else "",
    }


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


def remove(project):
    cancel(project)
    with editing_projects() as projects:
        if project in projects:
            projects.remove(project)
    record_path(project).unlink(missing_ok=True)
    log_path(project).unlink(missing_ok=True)


def mark_deployed(project):
    root = repo_root(project)
    if not root:
        raise RuntimeError(f"{project} is not a Git repository")
    update_record(project, phase="done", deployed=fingerprint(root), deployedAt=time.time())


def deploy(project):
    if active_units([project]):
        return
    if not Path(project, DEPLOY_SCRIPT).is_file():
        raise RuntimeError(f"{Path(project).name} has no {DEPLOY_SCRIPT}")
    result = subprocess.run(
        [
            "systemd-run", "--user", "--quiet", "--collect",
            f"--unit={unit_name(project)}",
            f"--description=Deploy {Path(project).name}",
            "--property=Type=exec",
            # An app that deploy.sh starts in the background must outlive the deploy.
            "--property=KillMode=process",
            "--property=TimeoutStopSec=15",
            sys.executable, os.path.realpath(__file__), "run", project,
        ],
        capture_output=True,
        text=True,
    )  # fmt: skip
    if result.returncode != 0 and not active_units([project]):
        raise RuntimeError(result.stderr.strip() or "systemd-run failed")


def deploy_changed():
    for project in status()["projects"]:
        if project["pending"]:
            deploy(project["path"])


def cancel(project):
    if active_units([project]):
        subprocess.run(["systemctl", "--user", "stop", unit_name(project)], check=True, capture_output=True)


def notify(project, title, body, icon):
    with contextlib.suppress(OSError):
        subprocess.run(["notify-send", "--app-name=Deploy", f"--icon={icon}", title, body], check=False)


def run_script(project, log):
    script = Path(project, DEPLOY_SCRIPT)
    command = [str(script)] if os.access(script, os.X_OK) else ["bash", str(script)]
    process = subprocess.Popen(
        command, cwd=project, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True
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


def run(project):
    """Entry point of the systemd unit. Deploys run one at a time."""

    def on_terminate(*_):
        raise Cancelled

    signal.signal(signal.SIGTERM, on_terminate)
    name = Path(project).name
    try:
        update_record(project, phase="queued")
        with open(log_path(project), "wb") as log, locked(STATE_DIR / "queue.lock"):
            # Hash before the script runs, so an edit made during the deploy still counts as a change.
            root = repo_root(project)
            deployed = fingerprint(root) if root else None
            update_record(project, phase="running")
            try:
                code = run_script(project, log)
            except OSError as error:
                log.write(f"{error}\n".encode())
                code = 1
    except Cancelled:
        update_record(project, phase="cancelled")
        return 0
    except RuntimeError as error:
        log_path(project).write_text(f"{error}\n")
        code = 1

    if code != 0:
        update_record(project, phase="failed")
        tail = log_tail(project)
        notify(project, f"{name} failed to deploy", tail[-1] if tail else f"Exit code {code}", "dialog-error")
        return code
    update_record(project, phase="done", deployed=deployed, deployedAt=time.time())
    notify(project, f"{name} deployed", "", "run-build-install")
    return 0


PROJECT_COMMANDS = {"add": add, "remove": remove, "mark": mark_deployed, "deploy": deploy, "cancel": cancel}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status")
    commands.add_parser("deploy-changed")
    for name in (*PROJECT_COMMANDS, "run"):
        commands.add_parser(name).add_argument("project")
    args = parser.parse_args()

    if args.command == "run":
        return run(args.project)
    error = ""
    try:
        if args.command == "deploy-changed":
            deploy_changed()
        elif args.command != "status":
            PROJECT_COMMANDS[args.command](args.project)
    except (RuntimeError, OSError, subprocess.CalledProcessError) as failure:
        error = str(failure)
    print(json.dumps({**status(), "error": error}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
