"""Try the agent from the terminal — no server needed.

Usage (from the ``backend/`` directory):

    uv run python demo.py "cheapest reliable Sony WH-1000XM6 under RM1500"

If you don't pass a query, it uses the example above.
"""

from __future__ import annotations

import sys

from agent import run_agent

DEFAULT_QUERY = "cheapest reliable Sony WH-1000XM6 under RM1500"


def main() -> None:
    query = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_QUERY
    print(run_agent(query))


if __name__ == "__main__":
    main()
