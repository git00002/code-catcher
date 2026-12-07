"""Offline tests for tree_match. Run: python3 test_tree_match.py"""

from tree_match import (
    declared_name,
    match_blocks,
    match_blocks_detailed,
    parse_tree,
)

UNICODE_TREE = """\
myproject/
├── README.md
├── src/
│   ├── main.py  # entry point
│   └── tools.py
└── tests/
    └── test_main.py
"""

ASCII_TREE = """\
myproject
|-- src
|   `-- app.py
`-- run.py
"""

failures = []


def check(label, got, want):
    if got != want:
        failures.append(f"{label}: got {got!r}, want {want!r}")
    else:
        print(f"ok - {label}")


tree = parse_tree(UNICODE_TREE)
check(
    "unicode tree paths",
    tree,
    [
        ("README.md", False),
        ("src", True),
        ("src/main.py", False),
        ("src/tools.py", False),
        ("tests", True),
        ("tests/test_main.py", False),
    ],
)

ascii_tree = parse_tree(ASCII_TREE)
check(
    "ascii tree paths",
    ascii_tree,
    [("src", True), ("src/app.py", False), ("run.py", False)],
)

check("declared name", declared_name("# file: tools.py\nx = 1\n"), "tools.py")
check("declared bare", declared_name("// app.py\n"), "app.py")
check("no declared name", declared_name("x = 1\n"), None)

# Blocks in tree order match by position.
blocks_in_order = ["print('readme')", "print('main')", "print('tools')",
                   "print('test')"]
check(
    "order matching",
    match_blocks(tree, blocks_in_order),
    ["README.md", "src/main.py", "src/tools.py", "tests/test_main.py"],
)

# A declared name wins even out of order; with every file present,
# the remaining blocks still align with the remaining files in order.
blocks_mixed = ["# file: tools.py\nprint('tools')", "print('readme')",
                "print('main')", "print('test')"]
check(
    "declared name wins, rest in order",
    match_blocks(tree, blocks_mixed),
    ["src/tools.py", "README.md", "src/main.py", "tests/test_main.py"],
)

# More blocks than files: the extra block gets None.
check(
    "extra block unmatched",
    match_blocks(tree, blocks_in_order + ["print('extra')"])[-1],
    None,
)

# --- Review-driven cases (2026-11-28) ---

DUP_TREE = parse_tree("""\
project/
├── tools.py
└── src/
    └── tools.py
""")

# Exact relative path beats the basename ambiguity.
detailed = match_blocks_detailed(
    DUP_TREE, ["# file: src/tools.py\nprint('src')\n"])
check("exact path wins over duplicate basename",
      (detailed[0].path, detailed[0].method),
      ("src/tools.py", "declared_exact"))

# "tools.py" is itself the exact relative path of the root file, so
# it resolves exactly too. A suffix-only declaration shows the
# basename tier: "src/tools.py" is already used, so plain "tools.py"
# as a suffix match would be ambiguous -- but exact wins first.
detailed = match_blocks_detailed(
    DUP_TREE,
    ["# file: src/tools.py\nprint('src')\n",
     "# file: tools.py\nprint('root')\n"])
check("root file resolves exactly too",
      (detailed[1].path, detailed[1].method),
      ("tools.py", "declared_exact"))

# Basename tier: the declaration names only a basename that matches
# exactly one nested file.
NESTED_ONE = parse_tree("""\
project/
├── main.py
└── src/
    └── tools.py
""")
detailed = match_blocks_detailed(
    NESTED_ONE, ["# file: tools.py\nprint('t')\n"])
check("unique basename resolves",
      (detailed[0].path, detailed[0].method),
      ("src/tools.py", "declared_basename"))

# Extensionless declarations.
EXT_TREE = parse_tree("""\
project/
├── Dockerfile
├── Makefile
└── .env
""")
check("extensionless declared names",
      match_blocks(EXT_TREE, ["# file: Dockerfile\nFROM python\n",
                              "# file: Makefile\nall:\n",
                              "# file: .env\nX=1\n"]),
      ["Dockerfile", "Makefile", ".env"])
check("extensionless via declared_name",
      declared_name("# file: LICENSE\n"), "LICENSE")

# Declarations that must be rejected.
check("path escape rejected",
      declared_name("# file: ../../somewhere/important.py\n"), None)
check("absolute path rejected",
      declared_name("# file: /etc/passwd.py\n"), None)
check("shebang is not a declaration",
      declared_name("#!/usr/bin/env python3\nprint(1)\n"), None)
check("prose comment is not a declaration",
      declared_name("# Utility functions for the app\n"), None)

# Malformed indentation is rejected, not silently misparsed.
for label, bad in [
    ("indent not multiple of 4",
     "root/\n├── a.py\n  ├── b.py\n"),
    ("indent jumps a level",
     "root/\n├── src/\n        └── deep.py\n"),
]:
    try:
        parse_tree(bad)
        check(label, "no error", "ValueError")
    except ValueError:
        check(label, "ValueError", "ValueError")

# Duplicate tree entries are dropped.
check("duplicate entries deduped",
      parse_tree("root/\n├── a.py\n└── a.py\n"),
      [("a.py", False)])

# Match methods are traceable.
detailed = match_blocks_detailed(
    tree, ["# file: src/tools.py\nprint('t')\n", "print('r')\n",
           "print('extra1')\n", "print('extra2')\n",
           "print('extra3')\n"])
check("methods recorded",
      [d.method for d in detailed],
      ["declared_exact", "document_order", "document_order",
       "document_order", "unmatched"])

# --- Review-driven cases (2026-12-06): silent reset, dash name ---

# An unrecognized line in the middle of a tree must raise, not
# silently reset the stack and corrupt every path after it.
for label, bad in [
    ("prose line mid-tree raises",
     "root/\n├── src/\n│   ├── a.py\na note the model added\n└── b.py\n"),
    ("tab-indented line raises",
     "root/\n├── src/\n\t├── a.py\n"),
]:
    try:
        parse_tree(bad)
        check(label, "no error", "ValueError")
    except ValueError:
        check(label, "ValueError", "ValueError")

# A YAML document marker is not a comment declaring a file named "-".
check("yaml marker is not a declaration",
      declared_name("---\nkey: value\n"), None)

if failures:
    print("\nFAILURES:")
    for f in failures:
        print(" -", f)
    raise SystemExit(1)
print("\nALL OK")
