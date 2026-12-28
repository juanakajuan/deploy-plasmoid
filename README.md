# Deploy

A KDE Plasma 6 panel widget that runs `scripts/deploy.sh` for each of your projects that changed since its last deploy.

![Panel button and popup](test/preview.png)

## Use

1. Click the arrow on the panel button to open the list.
2. Click **Add project** and choose a folder. The widget runs `scripts/deploy.sh` in that folder. If the file is missing, the row shows a warning.
3. Click the icon on the panel button to deploy every changed project. To deploy one project, use the button in its row.

Click a row to see the end of its log, open the full log, or remove the project from the list. If you already deployed the current files from a terminal, click **Mark deployed**.

## What counts as a change

The widget compares the files in the folder with the files at the last successful deploy from the widget. It includes uncommitted edits and untracked files, and skips files that Git ignores. If you commit files that are already deployed, that is not a change.

- A new project counts as changed until you deploy it or mark it deployed.
- A project with a failed deploy counts as changed until a deploy succeeds.
- The widget can't detect changes in a folder that is not a Git repository. You can still deploy it from its row.

## Pulling new commits

The widget runs `git fetch` for each project every 5 minutes and when you open the popup. If a merged pull request changed a project, the project counts as changed and its row shows how many commits there are to pull.

Before each deploy, the widget pulls the branch that is checked out. It never switches branches, and it only fast-forwards. If local commits or edits prevent that, the deploy fails and nothing is deployed. If the remote can't be reached, the row shows a warning and the widget deploys the files you have.

## Projects with several targets

If `scripts/deploy.sh` deploys to more than one place, add `scripts/deploy.json` to say which files belong to each target:

```json
{
  "targets": {
    "server": ["server"],
    "ios": ["ios"],
    "linux": ["src", "Cargo.toml", "Cargo.lock"]
  },
  "ignore": ["README.md", "docs"]
}
```

- The widget tracks each target separately and runs `scripts/deploy.sh <target>` for the changed ones, in the order of the file.
- If a target fails, the targets after it do not run and stay pending.
- Paths are files or folders, relative to the project folder. Wildcards do not work.
- The row warns about files that are not in a target or in `ignore`.
- Expand the row to deploy one target, or to deploy all of them without a change.

## How deploys run

- `scripts/deploy.sh` runs with no terminal, and with no arguments unless the project has targets, so it can't ask for input.
- Deploys run one at a time. Each one is a systemd user unit, so it continues if Plasma restarts.
- A notification tells you when each deploy finishes or fails.

The project list is in `~/.config/deploy-plasmoid`. Logs and deploy records are in `~/.local/state/deploy-plasmoid`.

## Install

You need Plasma 6, Python 3, Git, systemd, and `notify-send`.

```bash
git clone https://github.com/juanakajuan/deploy-plasmoid.git
cd deploy-plasmoid
scripts/deploy.sh
```

Right-click the panel, select **Add Widgets**, and search for "Deploy". Run `scripts/deploy.sh` again to update. An update restarts Plasma.

To uninstall:

```bash
kpackagetool6 -t Plasma/Applet -r com.juanix.deploy
```

## Develop

```bash
python3 tests/test_deployer.py   # change detection and deploy results
qml6 test/Harness.qml            # the widget with sample data
```
