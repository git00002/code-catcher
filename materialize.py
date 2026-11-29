"""Materialize a drafted tree: create its directories and files on
disk, fill files from matched code blocks, and optionally stage the
result in git.

Stdlib only. Companion to tree_match.py: the tree declares the
structure, the blocks (in document order, with declared-name anchors)
supply the contents, and this module writes it all out -- nested
paths included.

Conventions:
  - A `.git/` entry in the tree is a signal, not a folder: the root
    is `git init`-ed instead of creating a literal `.git` directory.
  - A tree file with no matching block is created empty.
  - A directory with nothing under it gets a `.gitkeep` when the
    tree is headed for git (git cannot track an empty directory).
  - Tree paths that are absolute or climb out of the root (`..`)
    are skipped with a warning: the tree is model-drafted text, so
    it does not get to choose where on disk it lands.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from tree_match import match_blocks, parse_tree


def _safe_join(root: Path, rel: str) -> Path | None:
    if rel.startswith("/") or ".." in Path(rel).parts:
        return None
    return root / rel


def materialize(
    tree_text: str,
    blocks: list[str],
    root: str | Path,
    *,
    gitkeep: bool = True,
) -> dict:
    """Create the tree under `root` and return a report dict:
    {root, git_init, dirs, files, gitkeep, warnings}.
    `files` maps each created file path to "block" or "empty".
    """
    entries = parse_tree(tree_text)
    matched = match_blocks(entries, blocks)
    block_by_path = {
        path: blocks[i] for i, path in enumerate(matched) if path
    }

    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    report: dict = {
        "root": str(root), "git_init": False,
        "dirs": [], "files": {}, "gitkeep": [], "warnings": [],
    }

    wants_git = any(p == ".git" and d for p, d in entries)
    file_paths = {p for p, d in entries if not d}

    for path, is_dir in entries:
        if path == ".git":
            continue  # signal, not a folder (see module docstring)
        target = _safe_join(root, path)
        if target is None:
            report["warnings"].append(f"skipped unsafe path: {path}")
            continue
        if is_dir:
            target.mkdir(parents=True, exist_ok=True)
            report["dirs"].append(path)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            content = block_by_path.get(path)
            target.write_text(content if content is not None else "",
                              encoding="utf-8")
            report["files"][path] = "block" if content is not None else "empty"

    if gitkeep:
        for path, is_dir in entries:
            if not is_dir or path == ".git":
                continue
            if any(fp.startswith(path + "/") for fp in file_paths):
                continue  # something lands under it; not empty
            target = _safe_join(root, path)
            if target is not None:
                (target / ".gitkeep").write_text("", encoding="utf-8")
                report["gitkeep"].append(path + "/.gitkeep")

    if wants_git:
        subprocess.run(["git", "init", "-q", str(root)],
                       check=True, capture_output=True)
        report["git_init"] = True
    return report


def submit(root: str | Path) -> list[str]:
    """Stage everything under `root` (`git add -A`) and return the
    staged paths. Committing and pushing stay deliberate tool calls;
    this only prepares the stage, directories and nested files
    included."""
    root = Path(root)
    subprocess.run(["git", "-C", str(root), "add", "-A"],
                   check=True, capture_output=True)
    out = subprocess.run(
        ["git", "-C", str(root), "status", "--porcelain"],
        check=True, capture_output=True, text=True,
    ).stdout
    return [line[3:] for line in out.splitlines() if line.strip()]
