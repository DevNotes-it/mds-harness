---
name: changelog-format
description: "Format a changelog built from Conventional Commits: readable, consistently grouped, scannable. Used by /mds-changelog."
---

# Changelog formatting

Turn the changelog tool's raw output into a clean, readable changelog. Base
every line on the commits; never invent changes.

## Sections (in this order)

1. **Breaking Changes** — first, whenever present.
2. **Features** — `feat`
3. **Bug Fixes** — `fix`
4. **Maintenance** — `build`, `ci`, `chore`, `perf`
5. **Documentation** — `docs`
6. **Other** — anything the tool could not map

The authoritative type→section mapping lives in the tool's `GROUPS`
(`.mds-harness/.agents/tools/changelog/mds_changelog.py`). Keep this list in
sync with it.

## Formatting rules

- One bullet per commit: `scope: subject (hash)`; drop the scope when empty.
- Keep entries short and scannable (main rule #2): trim noise, no run-on lines.
- Keep sections separate; preserve commit order (newest first) within a section.
- Breaking changes: one line stating what breaks and what to do about it.
- "Other": reword cryptic messages for clarity but keep the hash. If the section
  is large and the history is old, offer to scope the changelog to a release
  range (`--from <tag>`) instead of listing it all.

## Output

- Default: Markdown — `# Changelog` with `## <section>` headings.
- Add a version/date header only when the developer wants a release changelog.
- Present it to the developer before writing `CHANGELOG.md` or committing.