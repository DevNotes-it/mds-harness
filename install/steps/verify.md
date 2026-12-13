# Verify

From the project root, verify every link the installation creates: `.agents` as a real directory, the shared links (`.agents/AGENTS.md`, `.agents/commands`, root `AGENTS.md`), and the ADE-specific links of each selected ADE. Links of ADEs that are not selected are not checked.

Verify takes the ADE selection from `TOOLS` (in PowerShell, `$Tools`) when set; otherwise it reads `ade.selected` from `.mds-user-config.yaml`. An empty selection means no ADEs. If neither source is usable, verify checks the shared links only and prints a note.

Verify changes nothing. It prints each problem on its own line on stderr: a missing link, a dangling link, a link with a different target (with the actual and expected targets), or a file or directory where a link is expected. If there is any problem, the block exits non-zero and prints `mds-verify: <n> problem(s)`; otherwise it prints `Shared and selected ADE links OK`.

### sh

```sh
sh <<'VERIFY'
set -u
tools="${TOOLS:-}"
problems=0
report() { printf '%s\n' "$1" >&2; problems=$((problems + 1)); }

check_link() {
  if [ -L "$1" ]; then
    actual=$(readlink "$1")
    if [ "$actual" = "$2" ]; then
      [ -e "$1" ] || report "Dangling link: $1 -> $2"
    else
      report "Wrong link target: $1 -> $actual (expected $2)"
    fi
  elif [ -e "$1" ]; then
    report "Not a link: $1 (expected -> $2)"
  else
    report "Missing link: $1 (expected -> $2)"
  fi
}

if [ -z "${TOOLS:-}" ] && [ -f .mds-user-config.yaml ]; then
  tools=$(sed -n 's/^[[:space:]]*selected:[[:space:]]*\[\(.*\)\][[:space:]]*$/\1/p' .mds-user-config.yaml | head -n 1 | tr -d '"' | tr ',' ' ' | tr -s ' ')
  printf 'note: ADE selection read from .mds-user-config.yaml: %s\n' "${tools:-none}"
fi
printf 'ADE selection: %s\n' "${tools:-none}"

if [ -L .agents ]; then
  report "Not a directory: .agents is a symlink to $(readlink .agents)"
elif [ -d .agents ]; then
  :
elif [ -e .agents ]; then
  report "Not a directory: .agents"
else
  report "Missing directory: .agents"
fi

if [ -d .mds-harness/.agents ]; then
  check_link .agents/AGENTS.md ../.mds-harness/.agents/AGENTS.md
  check_link .agents/commands ../.mds-harness/.agents/commands
  check_link .agents/agents ../.mds-harness/.agents/agents
  check_link .agents/skills ../.mds-harness/.agents/skills
  check_link AGENTS.md .mds-harness/.agents/AGENTS.md
  for tool in $tools; do
    case "$tool" in
      claude-code) check_link .claude/commands ../.mds-harness/.agents/commands ;;
      opencode) check_link .opencode/commands ../.mds-harness/.agents/commands ;;
      vscode | cursor)
        for cmd in .mds-harness/.agents/commands/*.md; do
          [ -f "$cmd" ] || continue
          name=$(basename "$cmd" .md)
          if [ "$tool" = vscode ]; then
            check_link ".github/prompts/$name.prompt.md" "../../.mds-harness/.agents/commands/$name.md"
          else
            check_link ".cursor/skills/$name/SKILL.md" "../../../.mds-harness/.agents/commands/$name.md"
          fi
        done
        ;;
      copilot-cli | omp) ;;
      *) report "Unsupported tool in TOOLS: $tool" ;;
    esac
  done
else
  report "Missing .mds-harness/.agents; run the clone-release step first"
fi

if [ "$problems" -gt 0 ]; then
  printf 'mds-verify: %d problem(s)\n' "$problems" >&2
  exit 1
fi
echo 'Shared and selected ADE links OK'
VERIFY
```

### PowerShell

```powershell
& {
  $ErrorActionPreference = 'Continue'
  $Problems = New-Object System.Collections.Generic.List[string]
  function Add-MdsProblem($Message) { $Problems.Add($Message); $Host.UI.WriteErrorLine($Message) }
  function Test-MdsLink($Link, $Target) {
    $Item = Get-Item -Force -LiteralPath $Link -ErrorAction SilentlyContinue
    if ($null -eq $Item) { Add-MdsProblem "Missing link: $Link (expected -> $Target)"; return }
    if ($Item.LinkType -ne 'SymbolicLink') { Add-MdsProblem "Not a link: $Link (expected -> $Target)"; return }
    $Actual = "$($Item.Target)" -replace '\\', '/'
    if ($Actual -cne $Target) { Add-MdsProblem "Wrong link target: $Link -> $Actual (expected $Target)"; return }
    $Parent = Split-Path -Parent $Link
    $Resolved = if ($Parent) { Join-Path $Parent $Target } else { $Target }
    if (-not (Test-Path -LiteralPath $Resolved)) { Add-MdsProblem "Dangling link: $Link -> $Target" }
  }

  if ($null -eq $Tools -and (Test-Path -LiteralPath '.mds-user-config.yaml')) {
    $Match = Select-String -Path '.mds-user-config.yaml' -Pattern '^\s*selected:\s*\[(.*)\]\s*$' | Select-Object -First 1
    $Tools = @()
    if ($null -ne $Match) {
      $Tools = @($Match.Matches[0].Groups[1].Value -replace '["\s]', '' -split ',' | Where-Object { $_ -ne '' })
    }
    Write-Output "note: ADE selection read from .mds-user-config.yaml: $(if ($Tools.Count) { $Tools -join ' ' } else { 'none' })"
  }
  Write-Output "ADE selection: $(if ($Tools -and $Tools.Count) { $Tools -join ' ' } else { 'none' })"

  $Agents = Get-Item -Force '.agents' -ErrorAction SilentlyContinue
  if ($null -eq $Agents) { Add-MdsProblem 'Missing directory: .agents' }
  elseif ($Agents.LinkType -eq 'SymbolicLink') { Add-MdsProblem "Not a directory: .agents is a symlink to $($Agents.Target)" }
  elseif (-not $Agents.PSIsContainer) { Add-MdsProblem 'Not a directory: .agents' }

  if (Test-Path -LiteralPath '.mds-harness/.agents') {
    Test-MdsLink '.agents/AGENTS.md' '../.mds-harness/.agents/AGENTS.md'
    Test-MdsLink '.agents/commands' '../.mds-harness/.agents/commands'
    Test-MdsLink '.agents/agents' '../.mds-harness/.agents/agents'
    Test-MdsLink '.agents/skills' '../.mds-harness/.agents/skills'
    Test-MdsLink 'AGENTS.md' '.mds-harness/.agents/AGENTS.md'
    foreach ($Tool in @($Tools)) {
      switch -CaseSensitive ($Tool) {
        'claude-code' { Test-MdsLink '.claude/commands' '../.mds-harness/.agents/commands' }
        'opencode' { Test-MdsLink '.opencode/commands' '../.mds-harness/.agents/commands' }
        'vscode' {
          Get-ChildItem '.mds-harness/.agents/commands/*.md' -File -ErrorAction SilentlyContinue | ForEach-Object {
            $Name = [IO.Path]::GetFileNameWithoutExtension($_.Name)
            Test-MdsLink ".github/prompts/$Name.prompt.md" "../../.mds-harness/.agents/commands/$($_.Name)"
          }
        }
        'cursor' {
          Get-ChildItem '.mds-harness/.agents/commands/*.md' -File -ErrorAction SilentlyContinue | ForEach-Object {
            $Name = [IO.Path]::GetFileNameWithoutExtension($_.Name)
            Test-MdsLink ".cursor/skills/$Name/SKILL.md" "../../../.mds-harness/.agents/commands/$($_.Name)"
          }
        }
        'copilot-cli' { }
        'omp' { }
        default { Add-MdsProblem "Unsupported tool in TOOLS: $Tool" }
      }
    }
  } else {
    Add-MdsProblem 'Missing .mds-harness/.agents; run the clone-release step first'
  }

  if ($Problems.Count -gt 0) { throw "mds-verify: $($Problems.Count) problem(s)" }
  Write-Output 'Shared and selected ADE links OK'
}
```

If verify fails, fix the reported problems (rerun [Default setup](default-setup.md) for missing links; resolve conflicts by hand) and verify again before continuing.