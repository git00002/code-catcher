"""Offline tests for materialize. Run: python3 test_materialize.py"""

import tempfile
from pathlib import Path

from materialize import materialize, submit

TREE = """\
agent/
├── .git/
├── .gitignore
├── README.md
├── agent.py
├── tools.py
├── config.py
└── tests/
"""

NESTED_TREE = """\
pkg/
├── src/
│   ├── core/
│   │   └── engine.py
│   └── util.py
└── docs/
    └── guide.md
"""

# Blocks in tree order: .gitignore, README.md, agent.py, tools.py,
# config.py. tests/ is an empty directory.
BLOCKS = [
    "__pycache__/\n*.pyc\n",
    "# Agent\n",
    "# file: agent.py\nprint('agent')\n",
    "print('tools')\n",
    "print('config')\n",
]

failures = []


def check(label, cond):
    if cond:
        print(f"ok - {label}")
    else:
        failures.append(label)


with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp) / "agent"
    report = materialize(TREE, BLOCKS, root)

    check("git init from .git/ marker", report["git_init"])
    check("no literal .git folder created by hand",
          (root / ".git").is_dir())  # created by git init, not by us
    check(".gitignore written from block",
          (root / ".gitignore").read_text() == BLOCKS[0])
    check("agent.py has its block",
          "print('agent')" in (root / "agent.py").read_text())
    check("tools.py has its block",
          (root / "tools.py").read_text() == BLOCKS[3])
    check("empty tests/ dir created", (root / "tests").is_dir())
    check("tests/ got a .gitkeep", (root / "tests" / ".gitkeep").is_file())

    staged = submit(root)
    check("submit stages nested + dotfiles",
          "tests/.gitkeep" in staged and ".gitignore" in staged
          and "agent.py" in staged)

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp) / "pkg"
    report = materialize(
        NESTED_TREE,
        ["print('engine')\n", "print('util')\n", "# Guide\n"],
        root,
    )
    check("nested file created with content",
          (root / "src" / "core" / "engine.py").read_text()
          == "print('engine')\n")
    check("mid-level file created",
          (root / "src" / "util.py").read_text() == "print('util')\n")
    check("no git init without marker", not report["git_init"])
    check("no .gitkeep for non-empty dirs", report["gitkeep"] == [])

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp) / "safe"
    report = materialize("root/\n├── ../evil.py\n└── ok.py\n",
                         ["print('ok')\n"], root)
    check("path escape skipped with warning",
          report["warnings"] and not (Path(tmp) / "evil.py").exists())
    check("safe sibling still created", (root / "ok.py").is_file())

if failures:
    print("\nFAILURES:")
    for f in failures:
        print(" -", f)
    raise SystemExit(1)
print("\nALL OK")
