/**
 * mds-metrics — opencode trigger plugin (P8-METRICS).
 *
 * Thin trigger only: on session activity it invokes the shared Python tool
 * `.mds-harness/.agents/tools/metrics/mds_metrics.py flush --source opencode`.
 * All data logic lives in the tool (verified store reads); this file holds no
 * data logic, so an opencode update can only break the trigger, never the
 * capture pipeline.
 *
 * Resolution uses `ctx.location.directory` — the project directory this
 * plugin instance is loaded for (NOT the plugin file's directory). The
 * instance loaded for a task worktree resolves that worktree's task; the
 * instance for the workspace root resolves nothing (sessions outside task
 * worktrees are not captured — the work model is worktrees).
 *
 * Materialized to `<workspace>/.opencode/plugins/mds-metrics/` by the install
 * default-setup step (see sdlc spec §4/§5).
 */
import { Plugin } from "@opencode/plugin"
import { execFile } from "node:child_process"
import { existsSync } from "node:fs"
import path from "node:path"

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

export default Plugin.define({
  id: "mds-metrics",
  async setup(ctx) {
    const locationDir = ctx.location?.directory
    if (!locationDir) return

    const controller = new AbortController()
    let lastRun = 0

    const run = async () => {
      const now = Date.now()
      if (now - lastRun < THROTTLE_MS) return
      lastRun = now
      const task = resolveTask(locationDir)
      if (!task) return
      // Re-checked per trigger: the tool appears in the main checkout when
      // the metrics feature is on main — no restart needed.
      const tool = path.join(task.workspace, ".mds-harness", ".agents",
        "tools", "metrics", "mds_metrics.py")
      if (!existsSync(tool)) return
      execFile(
        "python3",
        [
          tool, "flush", "--source", "opencode",
          "--task", task.taskDir, "--worktree", task.worktree,
        ],
        { timeout: 30000 },
        () => {
          // silent: a broken trigger must never break the session
        },
      )
    }

    // Subscribe to ALL events (no type filter — drift-resistant: any event
    // type is a "something happened, read now" signal).
    void (async () => {
      try {
        for await (const _event of ctx.event.subscribe({
          signal: controller.signal,
        })) {
          void run()
        }
      } catch {
        // signal aborted on cleanup — expected
      }
    })()

    return () => controller.abort()
  },
})