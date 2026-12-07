"""Parse a drafted directory tree and match fenced code blocks to
the file paths the tree declares.

Stdlib only. The tree declares the structure; this module decides
which block belongs to which file. It never writes files -- staging
and path safety at write time live in materialize.py.

Required tree format: Unicode box-drawing (├── └── │) or ASCII
(|--, `--) trees where each nesting level indents by exactly 4
characters, the convention of `tree` output and of model-drafted
trees. Malformed indentation raises ValueError rather than silently
constructing wrong paths.

Matching strategy, in priority order:
  1. A filename the block declares itself (a first-line comment such
     as `# file: tools.py`), resolved first as an exact relative
     path, then as a unique basename.
  2. Otherwise blocks are matched to tree files in document order --
     models almost always emit blocks in the same order the tree
     lists the files.
  3. Blocks left over are unmatched (None); the caller falls back to
     a default staging name. Tree files left over get no block.

match_blocks_detailed() returns BlockMatch records naming the method
behind each decision, so a wrong placement can be traced afterwards.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# A tree line: optional indent/rail prefix, a branch marker, then a name.
_BRANCH = re.compile(
    r"^(?P<prefix>[│| ]*?)(?:├──|└──|\+--)\s*(?P<name>\S.*)$"
)
_BRANCH_ASCII = re.compile(
    r"^(?P<prefix>[| ]*?)(?:\|--|`--)\s*(?P<name>\S.*)$"
)
_COMMENT = re.compile(r"\s+#.*$")  # trailing "  # note" annotations
_DECLARED = re.compile(
    r"^(?:#+|//|--|;)\s*(?:(?P<label>file):\s*)?(?P<name>.+?)\s*$"
)


@dataclass
class BlockMatch:
    block_index: int
    path: str | None
    method: str  # declared_exact | declared_basename | document_order | unmatched


def parse_tree(text: str) -> list[tuple[str, bool]]:
    """Parse a drafted tree into [(relative_path, is_dir), ...].

    The first line, if it has no branch marker, is the root and is
    not included in the returned paths. Trailing "# comment"
    annotations are stripped. Duplicate entries are dropped (first
    occurrence wins). A path that is a prefix of another is a
    directory, as is one written with a trailing slash.

    Raises ValueError on indentation that is not a multiple of 4
    characters or that jumps more than one level deeper than the
    previous entry, and on any marker-less line after the first
    entry — a stray prose or tab-indented line mid-tree is an
    error, not a silent reset of the path stack.
    """
    entries: list[tuple[str, bool]] = []
    seen: set[str] = set()
    stack: list[str] = []  # path components, root excluded
    prev_depth = -1
    seen_branch = False
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.rstrip()
        if not line.strip():
            continue
        m = _BRANCH.match(line) or _BRANCH_ASCII.match(line)
        if m is None:
            if seen_branch:
                raise ValueError(
                    f"line {lineno}: not a tree line: {raw.strip()!r} "
                    "(a marker-less line is only allowed as the root, "
                    "before the first entry)"
                )
            # Root line (e.g. "myproject/"): reset and move on.
            stack = []
            prev_depth = -1
            continue
        seen_branch = True
        prefix = m.group("prefix")
        if len(prefix) % 4 != 0:
            raise ValueError(
                f"line {lineno}: indentation of {len(prefix)} chars "
                "is not a multiple of 4"
            )
        depth = len(prefix) // 4
        if depth > prev_depth + 1:
            raise ValueError(
                f"line {lineno}: indentation jumps from depth "
                f"{prev_depth} to {depth}"
            )
        prev_depth = depth
        name = _COMMENT.sub("", m.group("name")).strip()
        is_dir = name.endswith("/")
        name = name.rstrip("/")
        if not name:
            continue
        stack = stack[:depth] + [name]
        path = "/".join(stack)
        if path in seen:
            continue  # duplicate tree entry: first occurrence wins
        seen.add(path)
        entries.append((path, is_dir))
    paths = [p for p, _ in entries]
    return [
        (p, is_dir or any(q.startswith(p + "/") for q in paths))
        for p, is_dir in entries
    ]


def _valid_declared_name(name: str, *, labelled: bool) -> str | None:
    """Normalize a declared filename, or return None if it is not a
    plausible relative path. Rejects empty names, absolute paths,
    `..` components, drive letters, and (for unlabelled declarations)
    names with whitespace -- a bare first-line comment full of spaces
    is prose, not a filename. Extensionless names (Dockerfile,
    Makefile, .env, LICENSE) are accepted."""
    name = name.replace("\\", "/").strip()
    if not name or not any(c.isalnum() for c in name):
        return None  # punctuation only ("-", "---") is not a filename
    if name.startswith("/") or ":" in name.split("/")[0]:
        return None
    if any(part in ("", "..") for part in name.split("/")):
        return None
    if not labelled and (any(c.isspace() for c in name)
                         or name.startswith("!")):
        return None
    return name


def declared_name(code: str) -> str | None:
    """Return the filename a code block declares on its first line,
    normalized, or None. A declaration is a comment line, optionally
    labelled `file:`; the label form also permits spaces in names."""
    stripped = code.strip()
    if not stripped:
        return None
    first = stripped.splitlines()[0].strip()
    m = _DECLARED.match(first)
    if not m:
        return None
    return _valid_declared_name(m.group("name"),
                                labelled=bool(m.group("label")))


def match_blocks_detailed(
    tree: list[tuple[str, bool]], blocks: list[str]
) -> list[BlockMatch]:
    """Match code blocks (in document order) to tree file paths,
    recording how each match was decided."""
    files = [path for path, is_dir in tree if not is_dir]
    results = [BlockMatch(i, None, "unmatched") for i in range(len(blocks))]
    used: set[str] = set()

    # Pass 1: blocks that declare their own filename -- exact
    # relative path first, then unique basename.
    for i, code in enumerate(blocks):
        name = declared_name(code)
        if not name:
            continue
        exact = [p for p in files if p == name and p not in used]
        if len(exact) == 1:
            results[i] = BlockMatch(i, exact[0], "declared_exact")
            used.add(exact[0])
            continue
        basename = name.rsplit("/", 1)[-1]
        candidates = [
            p for p in files
            if p not in used and p.rsplit("/", 1)[-1] == basename
        ]
        if len(candidates) == 1:
            results[i] = BlockMatch(i, candidates[0], "declared_basename")
            used.add(candidates[0])

    # Pass 2: remaining blocks take remaining files in order.
    remaining = iter(p for p in files if p not in used)
    for match in results:
        if match.path is None:
            path = next(remaining, None)
            if path is not None:
                match.path = path
                match.method = "document_order"
    return results


def match_blocks(
    tree: list[tuple[str, bool]], blocks: list[str]
) -> list[str | None]:
    """Paths only, parallel to `blocks`; see match_blocks_detailed."""
    return [m.path for m in match_blocks_detailed(tree, blocks)]
