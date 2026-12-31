/**
 * mds-metrics — opencode trigger plugin (P8-METRICS).
 *
 * Thin trigger only: on session activity it invokes the shared Python tool
 * `.mds-harness/.agents/tools/metrics/mds_metrics.py flush --source opencode`.
 * All data logic lives in the tool (verified store reads); this file holds no
 * data logic, so an opencode update can only break the trigger, never the
 * capture pipeline.
 *
 * Each event is attributed with `event.location.directory` when present, with
 * `ctx.location.directory` only as an explicit fallback for events that do not
 * carry a location. Throttling is scoped to the resolved task. Terminal
 * message/session events are never throttled, so the final usage flush cannot
 * be consumed by an earlier event.
 *
 * Materialized to `<workspace>/.opencode/plugins/mds-metrics/` by the install
 * default-setup step (see sdlc spec §4/§5).
 */
import { Plugin } from "@opencode/plugin"
import { execFile } from "node:child_process"
import { existsSync } from "node:fs"
import path from "node:path"

const THROTTLE_MS = 5000
// OpenCode V2 publishes one terminal execution event per busy period and a
// replayable boundary after each model step. V1's message.updated/session.idle
// names are intentionally absent: they are not in the V2 public event stream.
const TERMINAL_EVENT_TYPES = new Set([
  "session.execution.succeeded",
  "session.execution.failed",
  "session.execution.interrupted",
  "session.step.ended",
])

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

export default Plugin.define({
  id: "mds-metrics",
  async setup(ctx) {
    const controller = new AbortController()
    const fallbackDir = ctx.location?.directory
    const lastRun = new Map<string, number>()
    const trailing = new Map<string, {
      task: Resolved
      timer: ReturnType<typeof setTimeout>
    }>()

    const execute = (task: Resolved) => {
      const tool = path.join(task.workspace, ".mds-harness", ".agents",
        "tools", "metrics", "mds_metrics.py")
      if (!existsSync(tool)) return
      lastRun.set(task.taskDir, Date.now())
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

    const run = (task: Resolved, immediate: boolean) => {
      const key = task.taskDir
      const pending = trailing.get(key)
      if (pending !== undefined) {
        clearTimeout(pending.timer)
        trailing.delete(key)
      }
      if (immediate) {
        execute(task)
        return
      }
      const remaining = THROTTLE_MS -
        (Date.now() - (lastRun.get(key) ?? 0))
      if (remaining <= 0) {
        execute(task)
        return
      }
      const timer = setTimeout(() => {
        const current = trailing.get(key)
        if (current && current.timer === timer) {
          trailing.delete(key)
        }
        execute(task)
      }, remaining)
      trailing.set(key, { task, timer })
    }

    // Subscribe to ALL events (no type filter — drift-resistant: any event
    // type is a "something happened, read now" signal). Location-aware events
    // use their own directory; only location-less events use the load path.
    void (async () => {
      try {
        for await (const event of ctx.event.subscribe({
          signal: controller.signal,
        })) {
          const eventDir = typeof event.location?.directory === "string" &&
            event.location.directory
            ? event.location.directory
            : fallbackDir
          if (!eventDir) continue
          const task = resolveTask(eventDir)
          if (!task) continue
          void run(task, TERMINAL_EVENT_TYPES.has(event.type))
        }
      } catch {
        // signal aborted on cleanup — expected
      }
    })()

    return () => {
      for (const pending of trailing.values()) {
        clearTimeout(pending.timer)
        // Best-effort terminal drain: do not strand a flush that was already
        // scheduled when the plugin instance unloads.
        void execute(pending.task)
      }
      trailing.clear()
      controller.abort()
    }
  },
})
