/**
 * mds-metrics — omp extension trigger (P8-METRICS).
 *
 * Thin trigger only: on assistant messages / turn end it invokes the shared
 * Python tool `<workspace>/.mds-harness/.agents/tools/metrics/mds_metrics.py
 * flush --source omp`. All data logic lives in the tool; this file holds none,
 * so an omp update can only break the trigger, never the capture pipeline.
 *
 * The install materializes this file in the user-level OMP extension
 * directory (`~/.omp/agent/extensions/`) because project `.omp/extensions`
 * discovery is launch-directory-only. Each event resolves its own cwd, so the
 * same user-level extension can capture any MDS task worktree on the machine.
 * Throttling is scoped to the resolved task; `turn_end` is never throttled.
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
  const taskRoot = parts.slice(0, wi + 3).join(path.sep)
  const worktree = parts.slice(0, wi + 4).join(path.sep)
  const workspace = parts.slice(0, wi).join(path.sep)
  const canonical = path.join(taskRoot, ".mds-harness", "sdlc", project,
    "tasks", task)
  const repoLocal = path.join(worktree, "sdlc", project, "tasks", task)
  const shared = path.join(workspace, ".mds-harness", "sdlc", project,
    "tasks", task)
  const candidates = [canonical]
  if (repoLocal !== canonical) candidates.push(repoLocal)
  candidates.push(shared)
  for (const candidate of candidates) {
    if (existsSync(candidate)) {
      return { taskDir: candidate, worktree, workspace }
    }
  }
  return null
}

export default function (pi: ExtensionAPI) {
  // Keyed by task, not by module: concurrent task worktrees cannot consume
  // each other's throttle window.
  const lastRun = new Map<string, number>()

  const run = async (cwd: string, immediate = false) => {
    const task = resolveTask(cwd)
    if (!task) return
    const key = task.taskDir
    const now = Date.now()
    if (!immediate && now - (lastRun.get(key) ?? 0) < THROTTLE_MS) return
    // Re-checked per trigger: the tool appears in the main checkout when
    // the metrics feature merges — no restart needed.
    const tool = path.join(task.workspace, ".mds-harness", ".agents",
      "tools", "metrics", "mds_metrics.py")
    if (!existsSync(tool)) return
    lastRun.set(key, now)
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
    await run(ctx.cwd, false)
  })
  pi.on("turn_end", async (_event, ctx) => {
    await run(ctx.cwd, true)
  })
}
