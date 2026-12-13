#!/usr/bin/env python3
"""Check repository Python and documentation conventions from AGENTS.md.

Enforces mechanical rules in CI so human and LLM reviewers can focus on logic,
security, and architecture:
- Every Python function and method name is at most 50 characters long.
- Application code (`djangovue/`, `backend/`, `manage.py`) reads configuration
  through `djangovue/env.py` rather than touching `os.environ` or `os.getenv`
  directly (`scripts/` is exempt because standalone E2E scripts pass or set
  process environment variables for subprocesses and Django setup).
- Test modules under `backend/tests/` define tests as methods on `TestCase`
  subclasses rather than module-level `def test_*` functions.
- `AGENTS.md` at the repository root is the single agent instruction file.
"""

import argparse
import ast
import sys
from collections.abc import Iterator, Sequence
from pathlib import Path

MAX_FUNC_NAME_LENGTH: int = 50
ENV_ATTRS: frozenset[str] = frozenset({"environ", "environb", "getenv", "getenvb"})
DJANGO_ENTRYPOINTS: frozenset[str] = frozenset(
    {
        "djangovue/asgi.py",
        "djangovue/cli.py",
        "djangovue/wsgi.py",
    }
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
    ".cursor/rules/",
    ".github/instructions/",
)


def _walk_files(root: Path) -> Iterator[tuple[Path, str]]:
    """Yield `(path, posix_rel_path)` for repository files outside skipped dirs.

    Args:
        root: Repository root directory to walk.

    Yields:
        Tuples of `(absolute_path, posix_relative_path)` in sorted order.

    """
    stack: list[Path] = [root]
    while stack:
        current = stack.pop()
        entries = sorted(current.iterdir(), key=lambda p: p.name)
        dirs: list[Path] = []
        for entry in entries:
            rel_posix = entry.relative_to(root).as_posix()
            if entry.is_dir() and not entry.is_symlink():
                if entry.name in SKIP_DIR_NAMES or rel_posix in SKIP_REL_DIRS:
                    continue
                dirs.append(entry)
            elif entry.is_file():
                yield entry, rel_posix
        stack.extend(reversed(dirs))


def _is_migration_file(rel_path: str) -> bool:
    """Return True when `rel_path` is a Django migration file.

    Args:
        rel_path: POSIX path relative to the repository root.

    Returns:
        True if the file lives under `backend/migrations/`.

    """
    return rel_path.startswith("backend/migrations/")


def _is_app_env_checked(rel_path: str) -> bool:
    """Return True when `rel_path` must use `djangovue/env.py` for env reads.

    Standalone harnesses under `scripts/` are intentionally exempt because the
    E2E runners configure subprocess environments and set Django environment
    variables prior to `django.setup()`.

    Args:
        rel_path: POSIX path relative to the repository root.

    Returns:
        True for application Python files (`djangovue/`, `backend/`,
        `manage.py`) outside `djangovue/env.py`, `backend/tests/`, and
        `backend/migrations/`.

    """
    if rel_path == "djangovue/env.py":
        return False
    if rel_path.startswith(("backend/tests/", "backend/migrations/")):
        return False
    return rel_path == "manage.py" or rel_path.startswith(("djangovue/", "backend/"))


def check_function_names(rel_path: str, tree: ast.AST) -> list[str]:
    """Check that all functions and methods stay within the 50-character limit.

    Args:
        rel_path: POSIX path relative to the repository root.
        tree: Parsed AST for the Python file.

    Returns:
        Violation messages for any function or method exceeding the limit.

    """
    violations: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if len(node.name) > MAX_FUNC_NAME_LENGTH:
                violations.append(
                    f"{rel_path}:{node.lineno}: function '{node.name}' is "
                    f"{len(node.name)} chars (max {MAX_FUNC_NAME_LENGTH})"
                )
    return violations


def _allowed_settings_setdefault_nodes(
    tree: ast.AST,
    os_aliases: frozenset[str],
) -> set[int]:
    """Return object IDs of `os.environ` nodes used to default Django settings.

    Args:
        tree: Parsed AST for a Django entry-point module.
        os_aliases: Local names bound to the `os` module.

    Returns:
        Set of `id(node)` for `os.environ` attributes inside
        `os.environ.setdefault("DJANGO_SETTINGS_MODULE", ...)`.

    """
    allowed: set[int] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not (isinstance(func, ast.Attribute) and func.attr == "setdefault"):
            continue
        target = func.value
        if not (
            isinstance(target, ast.Attribute)
            and target.attr == "environ"
            and isinstance(target.value, ast.Name)
            and target.value.id in os_aliases
        ):
            continue
        if (
            node.args
            and isinstance(node.args[0], ast.Constant)
            and node.args[0].value == "DJANGO_SETTINGS_MODULE"
        ):
            allowed.add(id(target))
    return allowed


def check_direct_env_access(rel_path: str, tree: ast.AST) -> list[str]:
    """Check that application code does not touch `os.environ` or `os.getenv`.

    Django entry points (`asgi.py`, `cli.py`, `wsgi.py`) may call
    `os.environ.setdefault("DJANGO_SETTINGS_MODULE", ...)`, but no other direct
    environment access is allowed in application code (`djangovue/`, `backend/`,
    `manage.py`) outside `djangovue/env.py` and `backend/tests/`. Standalone
    `scripts/` harnesses are exempt by caller filtering.

    Args:
        rel_path: POSIX path relative to the repository root.
        tree: Parsed AST for the Python file.

    Returns:
        Violation messages for any disallowed environment access.

    """
    violations: list[str] = []
    os_aliases: set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "os":
                    os_aliases.add(alias.asname or alias.name)
                elif alias.name.startswith("os.") and alias.asname is None:
                    # `import os.path` binds the top-level `os` module name.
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

    allowed_ids = (
        _allowed_settings_setdefault_nodes(tree, frozenset(os_aliases))
        if rel_path in DJANGO_ENTRYPOINTS
        else set()
    )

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


def check_top_level_tests(rel_path: str, tree: ast.Module) -> list[str]:
    """Check that test modules do not define module-level `def test_*` functions.

    Django's `unittest` runner only discovers methods on `unittest.TestCase`
    subclasses and silently skips top-level `def test_*` functions.

    Args:
        rel_path: POSIX path relative to the repository root.
        tree: Parsed module AST for a file under `backend/tests/`.

    Returns:
        Violation messages for any module-level `test_*` function.

    """
    violations: list[str] = []
    for node in tree.body:
        if isinstance(
            node, (ast.FunctionDef, ast.AsyncFunctionDef)
        ) and node.name.startswith("test_"):
            violations.append(
                f"{rel_path}:{node.lineno}: top-level test function "
                f"'{node.name}' is silently skipped by Django's test runner; "
                "make it a method on a TestCase subclass"
            )
    return violations


def check_single_agents_file(
    root: Path,
    rel_paths: Sequence[str],
) -> list[str]:
    """Check that `AGENTS.md` at repo root is the sole agent instruction file.

    Args:
        root: Repository root directory.
        rel_paths: POSIX relative paths of all non-skipped files in the repo.

    Returns:
        Violation messages if `AGENTS.md` is missing or extra agent instruction
        files exist.

    """
    violations: list[str] = []
    if not (root / "AGENTS.md").is_file():
        violations.append("AGENTS.md: missing repository root agent instruction file")

    for rel_path in rel_paths:
        if rel_path == "AGENTS.md":
            continue
        name_lower = Path(rel_path).name.lower()
        if name_lower in ("agents.md", "agent.md"):
            violations.append(
                f"{rel_path}: duplicate agent instruction file; "
                "all rules belong in root AGENTS.md"
            )
        elif name_lower in FORBIDDEN_AGENT_FILENAMES:
            violations.append(
                f"{rel_path}: tool-specific agent instruction file is "
                "disallowed; all rules belong in root AGENTS.md"
            )
        elif rel_path.startswith(FORBIDDEN_AGENT_DIR_PREFIXES):
            violations.append(
                f"{rel_path}: nested agent instruction file is disallowed; "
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
    violations: list[str] = []
    all_files = list(_walk_files(root))
    rel_paths = [rel_path for _, rel_path in all_files]
    violations.extend(check_single_agents_file(root, rel_paths))

    for file_path, rel_path in all_files:
        if file_path.suffix != ".py":
            continue
        source = file_path.read_text(encoding="utf-8")
        try:
            tree = ast.parse(source, filename=rel_path)
        except SyntaxError as exc:
            lineno = exc.lineno or 1
            violations.append(f"{rel_path}:{lineno}: syntax error: {exc.msg}")
            continue

        if not _is_migration_file(rel_path):
            violations.extend(check_function_names(rel_path, tree))

        if _is_app_env_checked(rel_path):
            violations.extend(check_direct_env_access(rel_path, tree))

        if rel_path.startswith("backend/tests/"):
            violations.extend(check_top_level_tests(rel_path, tree))

    return sorted(violations)


def main(argv: Sequence[str] | None = None) -> int:
    """Run repository convention checks from the command line.

    Args:
        argv: Optional CLI argument sequence; defaults to `sys.argv[1:]`.

    Returns:
        Exit code `0` when all conventions pass, `1` when violations exist.

    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parent.parent,
        help="repository root directory to check",
    )
    args = parser.parse_args(argv)

    violations = check_repo(args.root.resolve())
    if violations:
        for violation in violations:
            print(f"error: {violation}", file=sys.stderr)
        return 1

    print("conventions-check: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
