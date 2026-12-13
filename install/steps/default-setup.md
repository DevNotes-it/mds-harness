# Default setup

This step creates the shared links and the ADE-specific links for the selection saved by [Choose ADEs](choose-ades.md). Run it from the project root.

## Rules for every link

For each mapping below, resolve the source relative to the project root and check the destination:

- If the destination is already a symlink with the exact declared target, leave it in place and report `ok`.
- If the destination does not exist and the source exists, create the symlink with the exact declared target, creating parent directories as needed, and report `created`.
- If the source is missing, report `missing source` and do not create the link.
- If the destination exists in another form, is a broken symlink, or points elsewhere, preserve it and report `conflict`. Never replace an existing file, directory, or symlink with a different target.
- A conflict or failure never stops the remaining links.

`.agents` must be a real directory, not a link. If `.agents` is a symlink pointing anywhere, report `conflict` and skip its child links. If `.mds-harness` is missing, report it and skip every link that depends on it.

## Shared links (always)

| Link | Target |
|---|---|
| `.agents` | real directory |
| `.agents/AGENTS.md` | `../.mds-harness/.agents/AGENTS.md` |
| `.agents/commands` | `../.mds-harness/.agents/commands` |
| `.agents/agents` | `../.mds-harness/.agents/agents` |
| `.agents/skills` | `../.mds-harness/.agents/skills` |
| `AGENTS.md` | `.mds-harness/.agents/AGENTS.md` |

## ADE-specific links

Only for ADEs in the saved selection. With no ADE selected, create the shared links only and leave existing ADE-specific links untouched.

| ADE | Link | Target |
|---|---|---|
| `claude-code` | `.claude/commands` | `../.mds-harness/.agents/commands` |
| `opencode` | `.opencode/commands` | `../.mds-harness/.agents/commands` |
| `vscode` | `.github/prompts/<name>.prompt.md` for each `<name>.md` in `.mds-harness/.agents/commands/` | `../../.mds-harness/.agents/commands/<name>.md` |
| `cursor` | `.cursor/skills/<name>/SKILL.md` for each `<name>.md` in `.mds-harness/.agents/commands/` | `../../../.mds-harness/.agents/commands/<name>.md` |
| `copilot-cli` | none | reads `AGENTS.md` and `.agents/` directly |
| `omp` | none | reads `AGENTS.md` and `.agents/` directly |

Do not remove or report links of ADEs that are not selected, except when such a link conflicts with a link this step must create.

## Setup blocks

### sh

```sh
sh <<'SETUP'
set -u
tools="${TOOLS:-}"
created=0 ok=0 conflicts=0 missing=0

link() {
  dest=$1 target=$2
  if [ -L "$dest" ]; then
    actual=$(readlink "$dest")
    if [ "$actual" = "$target" ]; then
      if [ -e "$dest" ]; then ok=$((ok + 1)); else conflicts=$((conflicts + 1)); printf 'conflict: %s -> %s (dangling)\n' "$dest" "$actual"; fi
    else
      conflicts=$((conflicts + 1)); printf 'conflict: %s -> %s (expected %s)\n' "$dest" "$actual" "$target"
    fi
  elif [ -e "$dest" ]; then
    conflicts=$((conflicts + 1)); printf 'conflict: %s exists and is not a link\n' "$dest"
  else
    mkdir -p "$(dirname "$dest")" && ln -s "$target" "$dest" && created=$((created + 1)) || { conflicts=$((conflicts + 1)); printf 'failed: %s\n' "$dest"; }
  fi
}

if [ -d .mds-harness/.agents ]; then
  if [ -L .agents ]; then
    printf 'conflict: .agents is a symlink; shared child links skipped\n'
  else
    mkdir -p .agents
    link .agents/AGENTS.md ../.mds-harness/.agents/AGENTS.md
    link .agents/commands ../.mds-harness/.agents/commands
    link .agents/agents ../.mds-harness/.agents/agents
    link .agents/skills ../.mds-harness/.agents/skills
    link AGENTS.md .mds-harness/.agents/AGENTS.md
  fi
  case " $tools " in
    *" claude-code "*) link .claude/commands ../.mds-harness/.agents/commands ;;
  esac
  case " $tools " in
    *" opencode "*) link .opencode/commands ../.mds-harness/.agents/commands ;;
  esac
  for cmd in .mds-harness/.agents/commands/*.md; do
    [ -f "$cmd" ] || continue
    name=$(basename "$cmd" .md)
    case " $tools " in
      *" vscode "*) link ".github/prompts/$name.prompt.md" "../../.mds-harness/.agents/commands/$name.md" ;;
    esac
    case " $tools " in
      *" cursor "*) link ".cursor/skills/$name/SKILL.md" "../../../.mds-harness/.agents/commands/$name.md" ;;
    esac
  done
else
  printf 'missing: .mds-harness/.agents; no links created\n'
  missing=1
fi

printf 'mds-setup: created %d, ok %d, conflicts %d\n' "$created" "$ok" "$conflicts"
[ "$missing" -eq 0 ]
SETUP
```

Export `TOOLS` with the saved selection before running, for example `TOOLS='opencode claude-code' sh <<'SETUP'` … or set `tools=` to an empty string for no ADEs.

### PowerShell

```powershell
& {
  $ErrorActionPreference = 'Continue'
  $Tools = if ($null -ne $Tools) { @($Tools) } else { @() }
  $Created = 0; $Ok = 0; $Conflicts = 0
  function Set-MdsLink([string]$Dest, [string]$Target) {
    $Item = Get-Item -Force -LiteralPath $Dest -ErrorAction SilentlyContinue
    if ($null -ne $Item -and $Item.LinkType -eq 'SymbolicLink') {
      $Actual = "$($Item.Target)" -replace '\\', '/'
      if ($Actual -ceq $Target) {
        if (Test-Path -LiteralPath $Dest) { $script:Ok++ }
        else { $script:Conflicts++; Write-Output "conflict: $Dest -> $Actual (dangling)" }
      } else {
        $script:Conflicts++; Write-Output "conflict: $Dest -> $Actual (expected $Target)"
      }
    } elseif ($null -ne $Item) {
      $script:Conflicts++; Write-Output "conflict: $Dest exists and is not a link"
    } else {
      $Parent = Split-Path -Parent $Dest
      if ($Parent -and -not (Test-Path -LiteralPath $Parent)) { New-Item -ItemType Directory -Path $Parent -Force | Out-Null }
      try {
        New-Item -ItemType SymbolicLink -Path $Dest -Target $Target -ErrorAction Stop | Out-Null
        $script:Created++
      } catch {
        $script:Conflicts++; Write-Output "failed: $Dest ($($_.Exception.Message))"
      }
    }
  }
  if (Test-Path -LiteralPath '.mds-harness/.agents') {
    if ((Get-Item -Force '.agents' -ErrorAction SilentlyContinue).LinkType -eq 'SymbolicLink') {
      Write-Output 'conflict: .agents is a symlink; shared child links skipped'
    } else {
      if (-not (Test-Path -LiteralPath '.agents')) { New-Item -ItemType Directory -Path '.agents' | Out-Null }
      Set-MdsLink '.agents/AGENTS.md' '../.mds-harness/.agents/AGENTS.md'
      Set-MdsLink '.agents/commands' '../.mds-harness/.agents/commands'
      Set-MdsLink '.agents/agents' '../.mds-harness/.agents/agents'
      Set-MdsLink '.agents/skills' '../.mds-harness/.agents/skills'
      Set-MdsLink 'AGENTS.md' '.mds-harness/.agents/AGENTS.md'
      if ($Tools -ccontains 'claude-code') { Set-MdsLink '.claude/commands' '../.mds-harness/.agents/commands' }
      if ($Tools -ccontains 'opencode') { Set-MdsLink '.opencode/commands' '../.mds-harness/.agents/commands' }
      Get-ChildItem '.mds-harness/.agents/commands/*.md' -File -ErrorAction SilentlyContinue | ForEach-Object {
        $Name = [IO.Path]::GetFileNameWithoutExtension($_.Name)
        if ($Tools -ccontains 'vscode') { Set-MdsLink ".github/prompts/$Name.prompt.md" "../../.mds-harness/.agents/commands/$($_.Name)" }
        if ($Tools -ccontains 'cursor') { Set-MdsLink ".cursor/skills/$Name/SKILL.md" "../../../.mds-harness/.agents/commands/$($_.Name)" }
      }
    }
  } else {
    Write-Output 'missing: .mds-harness/.agents; no links created'
  }
  Write-Output "mds-setup: created $Created, ok $Ok, conflicts $Conflicts"
}
```

Set `$Tools` in the session before running (for example `$Tools = @('opencode', 'claude-code')`), or leave it unset for no ADEs.

Report the counts and every `conflict`, `failed`, `dangling` or `missing` line, then continue to [Verify](verify.md).