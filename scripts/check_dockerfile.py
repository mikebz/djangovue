#!/usr/bin/env python3
"""Validate Dockerfile digest pinning and non-root runtime USER invariants.

Checks two security invariants with the Python standard library alone:
- Every external `FROM` image (other than `scratch` or an earlier stage) is
  pinned by an `@sha256:` digest.
- Any `runtime` stage, any stage derived from it, and the final stage specify a
  static non-root `USER`.
"""

import re
import sys
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

SHA256_RE: re.Pattern[str] = re.compile(r"@sha256:[0-9a-f]{64}$")
ZERO_UID_RE: re.Pattern[str] = re.compile(r"0+")


@dataclass
class Stage:
    """Build stage metadata tracked while scanning a Dockerfile."""

    name: str
    user: str = ""
    is_runtime: bool = False


def _logical_lines(text: str) -> Iterator[tuple[int, str]]:
    """Yield `(start_line_no, instruction)` pairs with continuations joined.

    Args:
        text: Raw Dockerfile content.

    Yields:
        Tuples of 1-based starting line number and joined logical instruction.

    """
    parts: list[str] = []
    start_line = 0
    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        trimmed = raw_line.strip()
        if not parts:
            if not trimmed or trimmed.startswith("#"):
                continue
            start_line = line_no
        elif trimmed.startswith("#"):
            # Skip comment lines embedded inside a backslash continuation.
            continue

        if trimmed.endswith("\\"):
            parts.append(trimmed[:-1].rstrip())
            continue

        parts.append(trimmed)
        yield start_line, " ".join(part for part in parts if part)
        parts = []
        start_line = 0

    if parts:
        yield start_line, " ".join(part for part in parts if part)


def _is_root_user(spec: str) -> bool:
    """Return True when a `USER` spec is unset, dynamic (`$`), root, or UID 0.

    Args:
        spec: Raw argument to a Dockerfile `USER` instruction.

    Returns:
        True if the user cannot be verified as non-root.

    """
    user = spec.split(":", 1)[0]
    return (
        not user
        or "$" in spec
        or user.lower() == "root"
        or bool(ZERO_UID_RE.fullmatch(user))
    )


def check_dockerfile(path: Path) -> tuple[list[str], int]:
    """Validate `FROM` digest pinning and non-root `USER` rules for `path`.

    Args:
        path: Path to the Dockerfile to inspect.

    Returns:
        A `(errors, stage_count)` tuple; `errors` is empty when valid.

    """
    if not path.is_file():
        return [f"Dockerfile not found: {path}"], 0

    stages: list[Stage] = []
    by_name: dict[str, Stage] = {}
    errors: list[str] = []

    for line_no, line in _logical_lines(path.read_text(encoding="utf-8")):
        tokens = line.split()
        if not tokens:
            continue
        instr = tokens[0].lower()

        if instr == "from":
            idx = 1
            while idx < len(tokens) and tokens[idx].startswith("--"):
                idx += 1
            if idx >= len(tokens):
                errors.append(f"{path}:{line_no}: malformed FROM instruction")
                continue

            image = tokens[idx]
            stage_name = ""
            if idx + 1 < len(tokens) and tokens[idx + 1].lower() == "as":
                if idx + 2 >= len(tokens):
                    errors.append(f"{path}:{line_no}: malformed FROM instruction")
                    continue
                stage_name = tokens[idx + 2]

            parent = by_name.get(image.lower())
            if parent is not None:
                user = parent.user
                is_runtime = parent.is_runtime
            else:
                user = ""
                is_runtime = False
                if image.lower() != "scratch" and not SHA256_RE.search(image):
                    errors.append(
                        f"{path}:{line_no}: external FROM image must be pinned "
                        f"by @sha256: digest: {image}"
                    )

            if stage_name.lower() == "runtime":
                is_runtime = True

            stage = Stage(
                name=stage_name or f"<stage-{len(stages)}>",
                user=user,
                is_runtime=is_runtime,
            )
            stages.append(stage)
            if stage_name:
                by_name[stage_name.lower()] = stage

        elif instr == "user":
            if not stages:
                errors.append(f"{path}:{line_no}: USER before FROM")
                continue
            stages[-1].user = tokens[1] if len(tokens) > 1 else ""

    if not stages:
        errors.append(f"{path}: no FROM stages found")
        return errors, 0

    last_idx = len(stages) - 1
    for idx, stage in enumerate(stages):
        if (stage.is_runtime or idx == last_idx) and _is_root_user(stage.user):
            shown = stage.user or "<unset>"
            errors.append(
                f"{path}: stage '{stage.name}' must run as a non-root USER "
                f"(got '{shown}')"
            )

    return errors, len(stages)


def main(argv: Sequence[str] | None = None) -> int:
    """Run Dockerfile invariant checks from the command line.

    Args:
        argv: Optional argument list; accepts an optional Dockerfile path.

    Returns:
        Exit code `0` on success, `1` on validation or usage errors.

    """
    args = list(sys.argv[1:] if argv is None else argv)
    if args in (["-h"], ["--help"]):
        print("usage: check_dockerfile.py [DOCKERFILE]")
        return 0
    if len(args) > 1 or (args and args[0].startswith("-")):
        print("usage: check_dockerfile.py [DOCKERFILE]", file=sys.stderr)
        return 1

    path = Path(args[0] if args else "Dockerfile")
    errors, stage_count = check_dockerfile(path)
    if errors:
        for error in errors:
            print(f"error: {error}", file=sys.stderr)
        return 1

    print(f"dockerfile-check: {path} ok ({stage_count} stages)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
