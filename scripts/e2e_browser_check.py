#!/usr/bin/env python3
"""Load the page in a headless browser and check that Vue renders it.

The other checks only read the HTML and fetch the assets, so they still pass
when the JavaScript throws and leaves the page blank. This one starts the
server, runs the page in Chromium, and fails on an empty mount point, an
uncaught error, or a console error (which is how CSP violations show up).

Playwright and its browser are optional: `make browser-install` adds them.
Without them the check is skipped with a warning, except when `CI=true`, where
it fails. `make dockerfile-check` treats hadolint the same way.
"""

import argparse
import os
import sys
import tempfile
from collections.abc import Sequence

from scripts.e2e_server_smoke import (
    build_server_url,
    is_port_in_use,
    print_server_log,
    start_server,
    stop_process_group,
    wait_for_server,
)

HOST: str = "127.0.0.1"
# Distinct from the server smoke test (8098) and the Docker smoke test (8099).
PORT: int = 8097
MOUNT_TIMEOUT_MILLISECONDS: float = 10_000
# Any element Vue puts in the mount point, so page content can change freely.
MOUNTED_CONTENT: str = "#app > *"


class BrowserUnavailableError(Exception):
    """Playwright or the browser it drives is not installed."""


def find_page_problems(url: str, browser_path: str | None = None) -> list[str]:
    """Load a page in headless Chromium and report what went wrong.

    Args:
        url: The page to load.
        browser_path: Chrome or Chromium executable to use instead of the
            browser Playwright downloads.

    Returns:
        A description of each problem found; empty when the page renders.

    Raises:
        BrowserUnavailableError: If Playwright or its browser is not installed.

    """
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError as exc:
        raise BrowserUnavailableError("Playwright is not installed") from exc

    problems: list[str] = []
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(executable_path=browser_path)
        except Error as exc:
            if "Executable doesn't exist" in exc.message:
                raise BrowserUnavailableError("Chromium is not installed") from exc
            raise
        page = browser.new_page()
        page.on("pageerror", lambda error: problems.append(f"uncaught error: {error}"))
        page.on(
            "console",
            lambda message: (
                problems.append(f"console error: {message.text}")
                if message.type == "error"
                else None
            ),
        )
        page.goto(url)
        try:
            page.wait_for_selector(MOUNTED_CONTENT, timeout=MOUNT_TIMEOUT_MILLISECONDS)
        except Error:
            problems.append("Vue rendered nothing visible inside #app")
        browser.close()
    return problems


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse command-line options for the browser check.

    Args:
        argv: Optional argument list; defaults to `sys.argv[1:]`.

    Returns:
        Parsed CLI namespace with a `browser_path` attribute.

    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--browser-path",
        help="Chrome or Chromium executable to use instead of Playwright's",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """Run the browser check.

    Args:
        argv: Optional CLI arguments; defaults to `sys.argv[1:]`.

    Returns:
        Exit code 0 when the page renders or the check is skipped, 1 otherwise.

    """
    args = parse_args(argv)
    if is_port_in_use(HOST, PORT):
        print(f"Browser check failed: {HOST}:{PORT} is already in use")
        return 1

    url = build_server_url(HOST, PORT)
    with tempfile.TemporaryFile() as log:
        process = start_server(HOST, PORT, log)
        try:
            failure = wait_for_server(url, process)
            problems = (
                [failure] if failure else find_page_problems(url, args.browser_path)
            )
        except BrowserUnavailableError as exc:
            if os.environ.get("CI") == "true":
                print(f"Browser check failed: {exc}, and it is required when CI=true")
                return 1
            print(f"warning: {exc}; skipping browser check (run: make browser-install)")
            return 0
        finally:
            stop_process_group(process)

        if problems:
            print(f"Browser check failed: {url}")
            print("- " + "\n- ".join(problems))
            print("Server output:")
            print_server_log(log)
            return 1

    print(f"Browser check passed: Vue rendered {url}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
