"""Thin WebSocket Protocol v1 entrypoint for pele-solver-harness."""

from __future__ import annotations

import os
import sys

sys.dont_write_bytecode = True
os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")

import taskbridge  # noqa: E402


async def _solve_entry(session: taskbridge.Session) -> str:
  """Lazily imports harness so serve.py binds `$PORT` in <1s."""
  import harness  # noqa: E402  # pylint: disable=import-outside-toplevel

  return await harness.solve(session)


def main() -> None:
  """Starts the Serve Protocol v1 WebSocket server on `$PORT`."""
  taskbridge.run(_solve_entry)


if __name__ == "__main__":
  main()
