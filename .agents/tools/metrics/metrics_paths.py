#!/usr/bin/env python3
"""Shared filesystem, workspace, and native-store path helpers."""

import posixpath
from pathlib import Path
from urllib.parse import unquote, urlparse

def _readonly_sqlite_uri(path):
    """Return a properly escaped read-only SQLite URI for ``path``."""
    return Path(path).expanduser().resolve().as_uri() + "?mode=ro"
def find_workspace(start):
    """Walk up from `start` looking for a directory holding `.mds-harness`."""
    current = Path(start).resolve()
    for candidate in (current, *current.parents):
        if (candidate / ".mds-harness").is_dir():
            return candidate
    return None
def default_state_file(workspace):
    return workspace / ".mds-harness" / ".metrics" / "state.json"
def under_or_equal(path, root):
    """True when `path` equals `root` or lives under it.

    Compare path ancestry rather than string prefixes. In particular, ``/``
    is a parent of every absolute path; ``root + os.sep`` would incorrectly
    produce ``//`` and make root containment fail.
    """
    if not path or not root:
        return False
    try:
        path = Path(path).resolve()
        root = Path(root).resolve()
    except (OSError, RuntimeError, TypeError, ValueError):
        return False
    return path == root or root in path.parents
def resolve_task_from_cwd():
    """Resolve (task_dir, worktree) from the current directory via the
    worktree convention `<workspace>/.worktrees/<project>/<task>/<repo>`.
    Returns None when the cwd is not inside a task worktree."""
    parts = Path.cwd().resolve().parts
    if ".worktrees" not in parts:
        return None
    wi = parts.index(".worktrees")
    if len(parts) - wi < 4:
        return None
    project, task = parts[wi + 1], parts[wi + 2]
    worktree = Path(*parts[:wi + 4])
    workspace = Path(*parts[:wi])
    candidates = [
        worktree / "sdlc" / project / "tasks" / task,
        workspace / ".mds-harness" / "sdlc" / project / "tasks" / task,
    ]
    for candidate in candidates:
        if candidate.is_dir():
            return candidate, worktree
    return None
def _cursor_valid_uri_shape(uri):
    """Return whether known Cursor URI fields have native shapes.

    Cursor can persist optional URI containers and fields as JSON null.  Null
    means absent for attribution; other non-string/non-dictionary shapes are
    damaged metadata and must not silently authorize a match.
    """
    if uri is None or isinstance(uri, str):
        return True
    if not isinstance(uri, dict):
        return False
    return all(
        key not in uri or _cursor_valid_uri_shape(uri[key])
        for key in ("fsPath", "path", "external")
    )
def _cursor_uri_path(uri):
    """Convert Cursor's file URI shapes to a local absolute path.

    Cursor stores Windows paths as ``c:\\...``, ``/c:/...``, and encoded
    ``file:///c%3A/...`` URIs. WSL exposes the same drive under ``/mnt/c``.
    """
    if isinstance(uri, dict):
        for key in ("fsPath", "path", "external"):
            path = _cursor_uri_path(uri.get(key))
            if path:
                return path
        return None
    if not isinstance(uri, str):
        return None
    value = uri.strip()
    if value.startswith("file://"):
        try:
            parsed = urlparse(value)
            value = unquote(parsed.path)
        except (ValueError, UnicodeError):
            return None
        if parsed.netloc and parsed.netloc != "localhost":
            value = f"//{parsed.netloc}{value}"
    value = value.replace("\\", "/")
    # /c:/Users/... -> /mnt/c/Users/...
    if len(value) >= 3 and value[0] == "/" and value[2] == ":" \
            and value[1].isalpha():
        value = f"/mnt/{value[1].lower()}/{value[3:].lstrip('/')}"
    # c:/Users/... -> /mnt/c/Users/...
    elif len(value) >= 2 and value[1] == ":" and value[0].isalpha():
        value = f"/mnt/{value[0].lower()}/{value[2:].lstrip('/')}"
    return value if value.startswith("/") else None
def _cursor_comparison_path(value):
    """Normalize a Cursor path without collapsing UNC path namespaces."""
    normalized = _cursor_uri_path(str(value)) or str(value)
    normalized = posixpath.normpath(normalized.replace("\\", "/"))
    parts = normalized.split("/")
    is_drive_path = (len(parts) > 2 and parts[0] == "" and
                     parts[1] == "mnt" and len(parts[2]) == 1 and
                     parts[2].isalpha())
    if is_drive_path or normalized.startswith("//"):
        return normalized.casefold()
    return normalized
def _cursor_path_matches(path, worktree):
    """Compare Cursor paths using Windows-aware, case-insensitive semantics."""
    path = _cursor_comparison_path(path)
    worktree = _cursor_comparison_path(worktree)
    if not path.startswith("/") or not worktree.startswith("/"):
        return False
    if path == worktree:
        return True
    prefix = worktree if worktree.endswith("/") else worktree + "/"
    return path.startswith(prefix)
def _cursor_paths_conflict(paths):
    """Return whether paths identify disjoint workspace locations."""
    normalized = []
    for path in paths:
        comparison = _cursor_comparison_path(path)
        if comparison not in normalized:
            normalized.append(comparison)
    for index, path in enumerate(normalized):
        for other in normalized[index + 1:]:
            if not _cursor_path_matches(path, other) and not _cursor_path_matches(
                    other, path):
                return True
    return False
