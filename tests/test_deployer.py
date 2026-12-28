"""Runs deployer.py as the widget does, against throwaway repositories. notify-send is stubbed."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).parent.parent / "package/contents/scripts/deployer.py"


class DeployerTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(os.path.realpath(scratch.name))
        stub = self.root / "bin/notify-send"
        stub.parent.mkdir()
        stub.write_text("#!/bin/sh\n")
        stub.chmod(0o755)
        self.env = {
            **os.environ,
            "PATH": f"{stub.parent}:{os.environ['PATH']}",
            "XDG_CONFIG_HOME": str(self.root / "config"),
            "XDG_STATE_HOME": str(self.root / "state"),
            "GIT_CONFIG_GLOBAL": "/dev/null",
        }
        self.project = self.root / "it's an app"
        self.write("scripts/deploy.sh", "echo deployed > ../result\n")
        self.write(".gitignore", "build/\n")
        self.git("init", "-q")
        self.commit()

    def write(self, name, text):
        path = self.project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def git(self, *args):
        identity = ("-c", "user.name=t", "-c", "user.email=t@example.com")
        return subprocess.check_output(["git", *identity, "-C", self.project, *args], env=self.env)

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "--allow-empty", "-qm", "change")

    def call(self, *args):
        return subprocess.run([sys.executable, SCRIPT, *args], env=self.env, capture_output=True, text=True)

    def state(self, *args):
        reply = json.loads(self.call(*(args or ("status",))).stdout)
        self.assertEqual(reply["error"], "")
        return reply["projects"][0]["state"]

    def test_only_content_changes_need_a_deploy(self):
        self.assertEqual(self.state("add", str(self.project)), "new")
        self.assertEqual(self.call("run", str(self.project)).returncode, 0)
        self.assertEqual((self.root / "result").read_text(), "deployed\n")
        self.assertEqual(self.state(), "current")

        self.write("build/output", "ignored")
        self.assertEqual(self.state(), "current")

        self.write("new.txt", "untracked")
        before = self.git("status", "--porcelain")
        self.assertEqual(self.state(), "changed")
        self.assertEqual(self.git("status", "--porcelain"), before)

        self.call("run", str(self.project))
        self.commit()
        self.assertEqual(self.state(), "current", "committing deployed files is not a change")

        self.write("new.txt", "edited")
        self.assertEqual(self.state(), "changed")
        self.assertEqual(self.state("mark", str(self.project)), "current")

    def test_nested_repository_is_ignored(self):
        self.state("add", str(self.project))
        self.call("run", str(self.project))
        self.git("init", "-q", "worktrees/agent")
        self.assertEqual(self.state(), "current")

    def test_failed_deploy_stays_pending(self):
        self.state("add", str(self.project))
        self.write("scripts/deploy.sh", "echo broken >&2; exit 3\n")
        self.assertEqual(self.call("run", str(self.project)).returncode, 3)
        project = json.loads(self.call("status").stdout)["projects"][0]
        self.assertEqual((project["state"], project["detail"], project["pending"]), ("failed", "broken", True))

    def test_missing_script_warns_and_does_not_deploy(self):
        (self.project / "scripts/deploy.sh").unlink()
        self.assertEqual(self.state("add", str(self.project)), "no-script")
        self.assertIn("has no scripts/deploy.sh", json.loads(self.call("deploy", str(self.project)).stdout)["error"])

    def add_manifest(self):
        manifest = {"targets": {"api": ["server"], "phone": ["ios"]}, "ignore": ["scripts", ".gitignore", "README.md"]}
        self.write("scripts/deploy.json", json.dumps(manifest))
        self.write("scripts/deploy.sh", 'echo "$1" >> ../result\n[ ! -e "../fail-$1" ]\n')
        self.write("server/main", "1")
        self.write("ios/main", "1")
        self.state("add", str(self.project))

    def targets(self):
        project = json.loads(self.call("status").stdout)["projects"][0]
        return project, {target["name"]: target["state"] for target in project["targets"]}

    def test_only_the_changed_target_is_pending(self):
        self.add_manifest()
        self.assertEqual(self.call("run", str(self.project)).returncode, 0)
        self.assertEqual((self.root / "result").read_text(), "api\nphone\n")
        self.assertEqual(self.targets()[1], {"api": "current", "phone": "current"})

        self.write("README.md", "docs")
        self.write("ios/new", "untracked")
        project, targets = self.targets()
        self.assertEqual(targets, {"api": "current", "phone": "changed"})
        self.assertEqual((project["detail"], project["warning"]), ("Changed: phone", ""))

        self.write("shared/lib", "x")
        self.assertIn("shared", self.targets()[0]["warning"])

        self.call("run", "--target", "phone", str(self.project))
        self.commit()
        self.assertEqual((self.root / "result").read_text(), "api\nphone\nphone\n")
        self.assertEqual(self.targets()[1], {"api": "current", "phone": "current"})

    def test_failed_target_keeps_earlier_ones_and_skips_later_ones(self):
        self.add_manifest()
        (self.root / "fail-phone").touch()
        self.call("run", str(self.project))
        self.assertEqual(self.targets()[1], {"api": "current", "phone": "failed"})

        self.write("server/main", "2")
        (self.root / "fail-api").touch()
        self.call("run", str(self.project))
        self.assertEqual((self.root / "result").read_text(), "api\nphone\napi\n")
        self.assertEqual(self.targets()[1], {"api": "failed", "phone": "new"})

    def test_broken_manifest_never_deploys_everything(self):
        self.add_manifest()
        self.write("scripts/deploy.json", '{"targets": {"api": "server"}}')
        reply = json.loads(self.call("deploy", str(self.project)).stdout)
        self.assertIn('"api" needs a list of paths', reply["error"])
        self.assertEqual(reply["projects"][0]["state"], "error")
        self.assertFalse((self.root / "result").exists())

    def add_remote(self):
        """Give the project a remote, and return a second clone that stands in for a merged pull request."""
        remote, other = self.root / "remote.git", self.root / "other"
        self.commit()
        self.git("init", "-q", "--bare", str(remote))
        self.git("remote", "add", "origin", str(remote))
        self.git("push", "-qu", "origin", "HEAD")
        self.git("clone", "-q", str(remote), str(other))
        return other

    def merge_pull_request(self, other, name, text):
        (other / name).parent.mkdir(parents=True, exist_ok=True)
        (other / name).write_text(text)
        project, self.project = self.project, other
        self.commit()
        self.git("push", "-q")
        self.project = project

    def test_pulls_merged_commits_and_deploys_only_what_they_change(self):
        self.add_manifest()
        other = self.add_remote()
        self.call("run", str(self.project))
        self.merge_pull_request(other, "ios/main", "2")
        self.assertEqual(self.targets()[1], {"api": "current", "phone": "current"})

        self.call("fetch")
        project, targets = self.targets()
        self.assertEqual(targets, {"api": "current", "phone": "changed"})
        self.assertIn("1 to pull", project["branch"])
        self.assertEqual((self.project / "ios/main").read_text(), "1")

        self.write("README.md", "unrelated local edit")
        self.assertEqual(self.call("run", str(self.project)).returncode, 0)
        self.assertEqual((self.project / "ios/main").read_text(), "2")
        self.assertEqual((self.project / "README.md").read_text(), "unrelated local edit")
        self.assertEqual((self.root / "result").read_text(), "api\nphone\nphone\n")
        self.assertEqual(self.targets()[1], {"api": "current", "phone": "current"})

    def test_blocked_pull_deploys_nothing_and_keeps_local_work(self):
        other = self.add_remote()
        self.state("add", str(self.project))
        self.merge_pull_request(other, "app", "remote")
        self.write("app", "local")
        self.assertEqual(self.call("run", str(self.project)).returncode, 1)
        project = json.loads(self.call("status").stdout)["projects"][0]
        self.assertEqual(project["state"], "failed")
        self.assertIn("local edits are in the way", project["detail"])

        self.commit()
        self.call("run", str(self.project))
        self.assertIn("local commits", json.loads(self.call("status").stdout)["projects"][0]["detail"])
        self.assertEqual((self.project / "app").read_text(), "local")
        self.assertFalse((self.root / "result").exists())

    def test_unreachable_remote_warns_and_deploys_local_files(self):
        self.add_remote()
        (self.root / "remote.git").rename(self.root / "gone")
        self.state("add", str(self.project))
        self.assertEqual(self.call("run", str(self.project)).returncode, 0)
        project = json.loads(self.call("status").stdout)["projects"][0]
        self.assertEqual(project["state"], "current")
        self.assertIn("Can't check the remote", project["warning"])

    def test_script_that_arrives_with_the_pull_is_deployable(self):
        (self.project / "scripts/deploy.sh").unlink()
        other = self.add_remote()
        self.assertEqual(self.state("add", str(self.project)), "no-script")
        self.merge_pull_request(other, "scripts/deploy.sh", "echo deployed > ../result\n")
        self.call("fetch")
        self.assertEqual(self.state(), "new")
        self.assertEqual(self.call("run", str(self.project)).returncode, 0)
        self.assertEqual((self.root / "result").read_text(), "deployed\n")


if __name__ == "__main__":
    unittest.main()
