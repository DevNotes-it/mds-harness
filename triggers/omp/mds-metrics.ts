/**
 * mds-metrics — omp extension trigger (P8-METRICS).
 *
 * Thin trigger only: on assistant messages / turn end it invokes the shared
 * Python tool `<workspace>/.mds-harness/.agents/tools/metrics/mds_metrics.py
 * flush --source omp`. All data logic lives in the tool; this file holds
 * none, so an omp update can only break the trigger, never the capture
 * pipeline.
 *
 * Materialized to `<workspace>/.omp/extensions/mds-metrics.ts` by the install
 * default-setup step (see sdlc spec §4/§5). Limitation (v1): omp loads
 * project extensions from the launch directory — sessions launched outside
 * the workspace root won't carry this trigger.
 */
import { existsSync } from "node:fs"
import path from "node:path"
import type { ExtensionAPI } from "@oh-my-pi/pi-coding-agent"

const THROTTLE_MS = 5000

type Resolved = { taskDir: string; worktree: string; workspace: string }

function resolveTask(dir: string): Resolved | null {
  // Worktree convention: <workspace>/.worktrees/<project>/<task>/<repo>[...]
  const parts = path.resolve(dir).split(path.sep)
  const wi = parts.lastIndexOf(".worktrees")
  if (wi === -1 || parts.length - wi < 4) return null
  const project = parts[wi + 1]
  const task = parts[wi + 2]
  const worktree = parts.slice(0, wi + 4).join(path.sep)
  const workspace = parts.slice(0, wi).join(path.sep)
  const candidates = [
    path.join(worktree, "sdlc", project, "tasks", task),
    path.join(workspace, ".mds-harness", "sdlc", project, "tasks", task),
  ]
  for (const candidate of candidates) {
    if (existsSync(candidate)) {
      return { taskDir: candidate, worktree, workspace }
    }
  }
  return null
}

export default function (pi: ExtensionAPI) {
  let lastRun = 0 // module scope: shared across sessions and subagents

  const run = async (cwd: string) => {
    const now = Date.now()
    if (now - lastRun < THROTTLE_MS) return
    lastRun = now
    const task = resolveTask(cwd)
    if (!task) return
    // Re-checked per trigger: the tool appears in the main checkout when the
    // metrics feature merges — no restart needed.
    const tool = path.join(task.workspace, ".mds-harness", ".agents",
      "tools", "metrics", "mds_metrics.py")
    if (!existsSync(tool)) return
    try {
      await pi.exec("python3", [
        tool, "flush", "--source", "omp",
        "--task", task.taskDir, "--worktree", task.worktree, "--json",
      ])
    } catch {
      // silent: a broken trigger must never break the session
    }
  }

  pi.on("assistant_message", async (_event, ctx) => {
    await run(ctx.cwd)
  })
  pi.on("turn_end", async (_event, ctx) => {
    await run(ctx.cwd)
  })
}