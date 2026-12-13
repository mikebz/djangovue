"""Test suite for scripts/check_conventions.py repository rule checks."""

import io
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from django.test import SimpleTestCase

from scripts import check_conventions


def _write_file(root: Path, rel_path: str, content: str) -> Path:
    """Create a file relative to `root`, creating parent directories as needed.

    Args:
        root: Base temporary repository directory.
        rel_path: POSIX relative path of the file to write.
        content: UTF-8 text content to write.

    Returns:
        The created file path.

    """
    target = root / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return target


class FunctionNameLengthCheckTest(SimpleTestCase):
    """Test enforcement of the 50-character Python function-name limit."""

    def test_accepts_name_at_exact_50_char_limit(self) -> None:
        """Intent: functions whose names are exactly 50 characters pass.

        Steps:
            1. Create a temp repo with AGENTS.md and a 50-char function name.
            2. Run check_repo on the temp repo.

        Verification:
            No violations are reported.
        """
        name_50 = "a" * 50
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_file(root, "AGENTS.md", "# Rules\n")
            _write_file(
                root, "backend/sample.py", f"def {name_50}() -> None:\n    pass\n"
            )
            self.assertEqual(check_conventions.check_repo(root), [])

    def test_rejects_function_and_method_over_50_chars(self) -> None:
        """Intent: functions and methods over 50 characters are flagged.

        Steps:
            1. Create a temp repo with a 51-char function and a 51-char method.
            2. Run check_repo on the temp repo.

        Verification:
            Both the top-level function and the class method are reported.
        """
        func_51 = "f" * 51
        method_51 = "m" * 51
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_file(root, "AGENTS.md", "# Rules\n")
            _write_file(
                root,
                "backend/sample.py",
                (
                    f"def {func_51}() -> None:\n"
                    "    pass\n\n"
                    "class Demo:\n"
                    f"    async def {method_51}(self) -> None:\n"
                    "        pass\n"
                ),
            )
            violations = check_conventions.check_repo(root)
            self.assertEqual(len(violations), 2)
            self.assertIn(func_51, violations[0])
            self.assertIn(method_51, violations[1])

    def test_skips_backend_migrations_directory(self) -> None:
        """Intent: generated migration files are exempt from the 50-char limit.

        Steps:
            1. Create a temp repo with a 60-char function in backend/migrations/.
            2. Run check_repo on the temp repo.

        Verification:
            No violations are reported.
        """
        long_name = "m" * 60
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_file(root, "AGENTS.md", "# Rules\n")
            _write_file(
                root,
                "backend/migrations/0001_initial.py",
                f"def {long_name}() -> None:\n    pass\n",
            )
            self.assertEqual(check_conventions.check_repo(root), [])


class DirectEnvironAccessCheckTest(SimpleTestCase):
    """Test enforcement that app code uses djangovue/env.py instead of os.environ."""

    def test_rejects_os_environ_and_getenv_in_app_code(self) -> None:
        """Intent: direct os.environ, os.getenv, and aliased/submodule imports fail.

        Steps:
            1. Create app modules using os.environ, aliased os.getenv,
               `from os import environ`, and `import os.path` + `os.environ`.
            2. Run check_repo on the temp repo.

        Verification:
            All four direct environment accesses are reported as violations.
        """
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_file(root, "AGENTS.md", "# Rules\n")
            _write_file(
                root,
                "backend/views.py",
                'import os\nVAL = os.environ["SECRET"]\n',
            )
            _write_file(
                root,
                "djangovue/settings.py",
                'import os as _os\nVAL = _os.getenv("DEBUG")\n',
            )
            _write_file(
                root,
                "backend/other.py",
                "from os import environ\n",
            )
            _write_file(
                root,
                "backend/submod.py",
                'import os.path\nVAL = os.environ["SECRET"]\n',
            )
            violations = check_conventions.check_repo(root)
            self.assertEqual(len(violations), 4)
            self.assertTrue(any("backend/other.py:1:" in v for v in violations))
            self.assertTrue(any("backend/submod.py:2:" in v for v in violations))
            self.assertTrue(any("backend/views.py:2:" in v for v in violations))
            self.assertTrue(any("djangovue/settings.py:2:" in v for v in violations))

    def test_allows_env_module_tests_and_entrypoints(self) -> None:
        """Intent: env.py, tests, and Django settings setdefault calls pass.

        Steps:
            1. Create djangovue/env.py, backend/tests/helpers.py, and
               djangovue/wsgi.py calling os.environ.setdefault for
               DJANGO_SETTINGS_MODULE.
            2. Run check_repo on the temp repo.

        Verification:
            No violations are reported.
        """
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_file(root, "AGENTS.md", "# Rules\n")
            _write_file(root, "djangovue/env.py", "import os\nENV = os.environ\n")
            _write_file(
                root,
                "backend/tests/helpers.py",
                "import os\nENV = os.environ\n",
            )
            _write_file(
                root,
                "djangovue/wsgi.py",
                'import os\nos.environ.setdefault("DJANGO_SETTINGS_MODULE", "djangovue.settings")\n',
            )
            self.assertEqual(check_conventions.check_repo(root), [])

    def test_rejects_non_settings_env_in_entrypoint(self) -> None:
        """Intent: entry points cannot read arbitrary keys from os.environ.

        Steps:
            1. Create djangovue/cli.py reading os.environ.get("DEBUG").
            2. Run check_repo on the temp repo.

        Verification:
            The direct os.environ access in djangovue/cli.py is reported.
        """
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_file(root, "AGENTS.md", "# Rules\n")
            _write_file(
                root,
                "djangovue/cli.py",
                'import os\nX = os.environ.get("DEBUG")\n',
            )
            violations = check_conventions.check_repo(root)
            self.assertEqual(len(violations), 1)
            self.assertIn("djangovue/cli.py:2:", violations[0])


class TopLevelTestFunctionCheckTest(SimpleTestCase):
    """Test enforcement that backend/tests/ uses TestCase methods, not bare defs."""

    def test_rejects_module_level_test_function(self) -> None:
        """Intent: bare def test_* functions in backend/tests/ are flagged.

        Steps:
            1. Create backend/tests/test_sample.py with a module-level test_foo.
            2. Run check_repo on the temp repo.

        Verification:
            One violation is reported referencing test_foo.
        """
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_file(root, "AGENTS.md", "# Rules\n")
            _write_file(
                root,
                "backend/tests/test_sample.py",
                "def test_foo() -> None:\n    assert True\n",
            )
            violations = check_conventions.check_repo(root)
            self.assertEqual(len(violations), 1)
            self.assertIn("test_foo", violations[0])

    def test_allows_test_methods_and_helper_functions(self) -> None:
        """Intent: TestCase methods and non-test_* helpers in backend/tests/ pass.

        Steps:
            1. Create backend/tests/test_sample.py with a helper function and a
               TestCase class containing test_ok.
            2. Run check_repo on the temp repo.

        Verification:
            No violations are reported.
        """
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_file(root, "AGENTS.md", "# Rules\n")
            _write_file(
                root,
                "backend/tests/test_sample.py",
                (
                    "def _helper() -> int:\n"
                    "    return 1\n\n"
                    "class SampleTest:\n"
                    "    def test_ok(self) -> None:\n"
                    "        _helper()\n"
                ),
            )
            self.assertEqual(check_conventions.check_repo(root), [])


class SingleAgentsFileCheckTest(SimpleTestCase):
    """Test enforcement of the single root AGENTS.md rule."""

    def test_rejects_missing_root_agents_file(self) -> None:
        """Intent: a repository without root AGENTS.md fails the check.

        Steps:
            1. Create an empty temp repo directory.
            2. Run check_repo on the temp repo.

        Verification:
            A missing AGENTS.md violation is reported.
        """
        with tempfile.TemporaryDirectory() as tmp:
            violations = check_conventions.check_repo(Path(tmp))
            self.assertEqual(len(violations), 1)
            self.assertIn("AGENTS.md", violations[0])

    def test_rejects_duplicate_and_tool_agent_files(self) -> None:
        """Intent: nested AGENTS.md and tool-specific instruction files fail.

        Steps:
            1. Create root AGENTS.md plus CLAUDE.md, backend/AGENTS.md,
               .github/copilot-instructions.md, and .github/instructions/py.md.
            2. Run check_repo on the temp repo.

        Verification:
            All four extra instruction files are reported as violations.
        """
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_file(root, "AGENTS.md", "# Rules\n")
            _write_file(root, "CLAUDE.md", "# Extra\n")
            _write_file(root, "backend/AGENTS.md", "# Nested\n")
            _write_file(root, ".github/copilot-instructions.md", "# Copilot\n")
            _write_file(root, ".github/instructions/py.instructions.md", "# Py\n")
            violations = check_conventions.check_repo(root)
            self.assertEqual(len(violations), 4)
            self.assertTrue(any("CLAUDE.md" in v for v in violations))
            self.assertTrue(any("backend/AGENTS.md" in v for v in violations))
            self.assertTrue(
                any(".github/copilot-instructions.md" in v for v in violations)
            )
            self.assertTrue(
                any(".github/instructions/py.instructions.md" in v for v in violations)
            )


class ConventionsCliTest(SimpleTestCase):
    """Test the check_conventions CLI entry point and real repository status."""

    def test_main_returns_zero_on_current_repo(self) -> None:
        """Intent: the real repository passes all convention checks cleanly.

        Steps:
            1. Invoke check_conventions.main([]) while capturing stdout/stderr.

        Verification:
            Exit code is 0, stdout confirms ok, and stderr is empty.
        """
        stdout = io.StringIO()
        stderr = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = check_conventions.main([])
        self.assertEqual(code, 0, stderr.getvalue())
        self.assertIn("conventions-check: ok", stdout.getvalue())
        self.assertEqual(stderr.getvalue(), "")

    def test_main_returns_one_on_violations(self) -> None:
        """Intent: main exits 1 and writes violations to stderr on failure.

        Steps:
            1. Create a temp repo missing AGENTS.md.
            2. Run check_conventions.main(["--root", tmp]).

        Verification:
            Exit code is 1 and stderr mentions AGENTS.md.
        """
        with tempfile.TemporaryDirectory() as tmp:
            stdout = io.StringIO()
            stderr = io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                code = check_conventions.main(["--root", tmp])
            self.assertEqual(code, 1)
            self.assertIn("AGENTS.md", stderr.getvalue())
