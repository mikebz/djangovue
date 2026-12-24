"""Test suite for the browser check script."""

import io
import os
from contextlib import redirect_stdout
from unittest.mock import patch

from django.test import SimpleTestCase

from scripts import e2e_browser_check


class BrowserCheckExitCodeTest(SimpleTestCase):
    """Test how main() turns the outcome of the check into an exit code."""

    def run_main(
        self,
        *,
        ci: str,
        outcome: list[str] | Exception,
    ) -> tuple[int, str]:
        """Run main() with the server and the browser replaced.

        Args:
            ci: Value of the `CI` environment variable.
            outcome: Problems the page check returns, or the exception it raises.

        Returns:
            The exit code and everything printed.

        """
        module = "scripts.e2e_browser_check"
        output = io.StringIO()
        with (
            patch(f"{module}.is_port_in_use", return_value=False),
            patch(f"{module}.start_server"),
            patch(f"{module}.wait_for_server", return_value=None),
            patch(f"{module}.stop_process_group") as mock_stop,
            patch(f"{module}.find_page_problems", side_effect=[outcome]),
            patch.dict(os.environ, {"CI": ci}),
            redirect_stdout(output),
        ):
            exit_code = e2e_browser_check.main([])
        mock_stop.assert_called_once()
        return exit_code, output.getvalue()

    def test_page_problems_fail_the_check(self) -> None:
        """Intent: a page that does not render fails the check and says why.

        Steps:
            1. Run main() with the page check reporting one problem.

        Verification:
            The exit code is 1 and the problem is printed.
        """
        exit_code, output = self.run_main(ci="", outcome=["uncaught error: boom"])
        self.assertEqual(exit_code, 1)
        self.assertIn("uncaught error: boom", output)

    def test_missing_browser_is_skipped_locally(self) -> None:
        """Intent: contributors without a browser can still run `make verify`.

        Steps:
            1. Run main() outside CI with the browser unavailable.

        Verification:
            The exit code is 0 and the output says the check was skipped.
        """
        exit_code, output = self.run_main(
            ci="", outcome=e2e_browser_check.BrowserUnavailableError("not installed")
        )
        self.assertEqual(exit_code, 0)
        self.assertIn("skipping browser check", output)

    def test_missing_browser_fails_in_ci(self) -> None:
        """Intent: CI never passes without having run the browser check.

        Steps:
            1. Run main() with CI=true and the browser unavailable.

        Verification:
            The exit code is 1.
        """
        exit_code, _output = self.run_main(
            ci="true",
            outcome=e2e_browser_check.BrowserUnavailableError("not installed"),
        )
        self.assertEqual(exit_code, 1)
