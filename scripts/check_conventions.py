#!/usr/bin/env python3
"""Check mechanical Python and documentation conventions from AGENTS.md.

Enforces four rules in CI so reviews can focus on logic and architecture:
- Every Python function and method name is at most 50 characters long.
- Application code (`djangovue/`, `backend/`, `manage.py`) reads configuration
  through `djangovue/env.py` rather than direct `os.environ` / `os.getenv`
  access (`scripts/` is exempt for E2E harnesses).
- Test modules under `backend/tests/` define tests on `TestCase` subclasses
  rather than module-level `def test_*` functions.
- `AGENTS.md` at the repository root is the sole agent instruction file.
"""

import ast
import os
import sys
from collections.abc import Iterator, Sequence
from pathlib import Path

MAX_FUNC_NAME_LENGTH: int = 50
ENV_ATTRS: frozenset[str] = frozenset({"environ", "environb", "getenv", "getenvb"})
DJANGO_ENTRYPOINTS: frozenset[str] = frozenset(
    {"djangovue/asgi.py", "djangovue/cli.py", "djangovue/wsgi.py"}
)
SKIP_DIR_NAMES: frozenset[str] = frozenset(
    {
        ".git",
        ".mypy_cache",
        ".ruff_cache",
        ".venv",
        "__pycache__",
        "node_modules",
        "staticfiles",
    }
)
SKIP_REL_DIRS: frozenset[str] = frozenset({"frontend/dist"})
FORBIDDEN_AGENT_FILENAMES: frozenset[str] = frozenset(
    {
        ".clinerules",
        ".cursorrules",
        ".windsurfrules",
        "claude.local.md",
        "claude.md",
        "copilot-instructions.md",
        "copilot.md",
        "cursor.md",
        "gemini.md",
    }
)
FORBIDDEN_AGENT_DIR_PREFIXES: tuple[str, ...] = (
    ".claude/rules/",
    ".cursor/rules/",
    ".github/instructions/",
)


def _walk_files(root: Path) -> Iterator[tuple[Path, str]]:
    """Yield `(path, posix_rel_path)` for repository files outside skipped dirs.

    Args:
        root: Repository root directory to walk.

    Yields:
        Tuples of `(path, posix_relative_path)` in sorted order.

    """
    for dirpath, dirnames, filenames in os.walk(root):
        current = Path(dirpath)
        dirnames[:] = sorted(
            name
            for name in dirnames
            if name not in SKIP_DIR_NAMES
            and not (current / name).is_symlink()
            and (current / name).relative_to(root).as_posix() not in SKIP_REL_DIRS
        )
        for name in sorted(filenames):
            path = current / name
            if path.is_file():
                yield path, path.relative_to(root).as_posix()


def _check_direct_env_access(rel_path: str, tree: ast.AST) -> list[str]:
    """Flag direct `os.environ` / `os.getenv` imports or attribute access.

    Checks direct `os` module imports and attribute lookups (not dynamic
    aliasing or `getattr`). Django entry points may call
    `os.environ.setdefault("DJANGO_SETTINGS_MODULE", ...)`.

    Args:
        rel_path: POSIX path relative to the repository root.
        tree: Parsed AST for the Python file.

    Returns:
        Violation messages for disallowed environment access.

    """
    violations: list[str] = []
    os_aliases: set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "os":
                    os_aliases.add(alias.asname or "os")
                elif alias.name.startswith("os.") and alias.asname is None:
                    os_aliases.add("os")
        elif isinstance(node, ast.ImportFrom) and node.module == "os":
            for alias in node.names:
                if alias.name in ENV_ATTRS:
                    violations.append(
                        f"{rel_path}:{node.lineno}: direct import of "
                        f"'os.{alias.name}' is disallowed; use djangovue/env.py"
                    )

    if not os_aliases:
        return violations

    allowed_ids: set[int] = set()
    if rel_path in DJANGO_ENTRYPOINTS:
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "setdefault"
                and isinstance(node.func.value, ast.Attribute)
                and node.func.value.attr == "environ"
                and isinstance(node.func.value.value, ast.Name)
                and node.func.value.value.id in os_aliases
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and node.args[0].value == "DJANGO_SETTINGS_MODULE"
            ):
                allowed_ids.add(id(node.func.value))

    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Attribute)
            and node.attr in ENV_ATTRS
            and isinstance(node.value, ast.Name)
            and node.value.id in os_aliases
            and id(node) not in allowed_ids
        ):
            violations.append(
                f"{rel_path}:{node.lineno}: direct access to "
                f"'os.{node.attr}' is disallowed; use djangovue/env.py"
            )

    return violations


def _check_agents_files(root: Path, rel_paths: Sequence[str]) -> list[str]:
    """Verify `AGENTS.md` at repository root is the sole agent instruction file.

    Args:
        root: Repository root directory.
        rel_paths: POSIX relative paths of all non-skipped files in the repo.

    Returns:
        Violation messages for missing or extra agent instruction files.

    """
    violations: list[str] = []
    if not (root / "AGENTS.md").is_file():
        violations.append("AGENTS.md: missing repository root agent instruction file")

    for rel_path in rel_paths:
        if rel_path == "AGENTS.md":
            continue
        name_lower = Path(rel_path).name.lower()
        if (
            name_lower in ("agents.md", "agent.md")
            or name_lower in FORBIDDEN_AGENT_FILENAMES
            or rel_path.startswith(FORBIDDEN_AGENT_DIR_PREFIXES)
        ):
            violations.append(
                f"{rel_path}: extra agent instruction file is disallowed; "
                "all rules belong in root AGENTS.md"
            )
    return violations


def check_repo(root: Path) -> list[str]:
    """Run all repository convention checks under `root`.

    Args:
        root: Repository root directory to inspect.

    Returns:
        Sorted list of violation messages; empty when all checks pass.

    """
    all_files = list(_walk_files(root))
    violations = _check_agents_files(root, [rel for _, rel in all_files])

    for file_path, rel_path in all_files:
        if file_path.suffix != ".py":
            continue
        try:
            tree = ast.parse(file_path.read_text(encoding="utf-8"), filename=rel_path)
        except SyntaxError as exc:
            violations.append(f"{rel_path}:{exc.lineno or 1}: syntax error: {exc.msg}")
            continue

        if not rel_path.startswith("backend/migrations/"):
            for node in ast.walk(tree):
                if (
                    isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and len(node.name) > MAX_FUNC_NAME_LENGTH
                ):
                    violations.append(
                        f"{rel_path}:{node.lineno}: function '{node.name}' is "
                        f"{len(node.name)} chars (max {MAX_FUNC_NAME_LENGTH})"
                    )

        is_app_file = (
            rel_path == "manage.py" or rel_path.startswith(("djangovue/", "backend/"))
        ) and (
            rel_path != "djangovue/env.py"
            and not rel_path.startswith(("backend/tests/", "backend/migrations/"))
        )
        if is_app_file:
            violations.extend(_check_direct_env_access(rel_path, tree))

        if rel_path.startswith("backend/tests/"):
            for node in tree.body:
                if isinstance(
                    node, (ast.FunctionDef, ast.AsyncFunctionDef)
                ) and node.name.startswith("test_"):
                    violations.append(
                        f"{rel_path}:{node.lineno}: top-level test function "
                        f"'{node.name}' is skipped by Django's test runner; "
                        "make it a method on a TestCase subclass"
                    )

    return sorted(violations)


def main(argv: Sequence[str] | None = None) -> int:
    """Run repository convention checks from the command line.

    Args:
        argv: Optional CLI arguments; accepts an optional repository root path.

    Returns:
        Exit code `0` when all conventions pass, `1` on violations or usage errors.

    """
    args = list(sys.argv[1:] if argv is None else argv)
    if args in (["-h"], ["--help"]):
        print("usage: check_conventions.py [ROOT]")
        return 0
    if len(args) > 1 or (args and args[0].startswith("-")):
        print("usage: check_conventions.py [ROOT]", file=sys.stderr)
        return 1

    root = Path(args[0]).resolve() if args else Path(__file__).resolve().parent.parent
    violations = check_repo(root)
    if violations:
        for violation in violations:
            print(f"error: {violation}", file=sys.stderr)
        return 1

    print("conventions-check: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
