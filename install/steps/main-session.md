# Main session

This step defines how the installation conversation runs. The developer asks the agent to install MDS Harness into the current project (for example: "install mds-harness"). The agent then acts as the installer and walks through the steps listed in [`.mds-harness/install/steps.yaml`](../steps.yaml) in order, or in this repository's own `install/steps.yaml` when `.mds-harness` does not exist yet.

## Rules

- Work from the project root: the folder that holds `.mds-harness` (or will hold it) and the project repositories.
- Run the steps in the order listed in `steps.yaml`. A step that depends on an earlier one stops until that one is done.
- Ask the developer every question a step defines, one blocking question at a time, in normal chat. Wait for an explicit answer before dependent work. Treat skipped, empty or unclear answers as unanswered and ask again.
- Never delete, move or rename a file, folder or repository on your own. The only writes the installer performs are the ones a step explicitly defines: creating `.mds-harness`, materializing the effective set into `.agents/`, wiring the selected ADEs, and creating or updating `.mds-harness/config.yaml` and `.mds-user-config.yaml`.
- Before any command that changes something outside the steps' own writes (a clone, a pull, a config edit), show the exact command and what it touches, and ask for approval.
- When a step cannot complete, report what failed and why, then continue with the independent steps. Never stop the whole installation over one failing link or repository.
- Do not copy agent definitions, flows or other resources from elsewhere into the project. MDS Harness ships what it installs; anything missing is reported, not invented.

## Status reporting

After each step, print one status line: `mds-install: <step id> done`, `mds-install: <step id> skipped (<reason>)`, or `mds-install: <step id> failed (<reason>)`. At the end, [Complete installation](complete-installation.md) prints the full summary.