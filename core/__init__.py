"""BuyWise — the application.

Everything that isn't the interface lives here, and the interface reaches all
of it through exactly one module:

    services.py    the operations the UI may perform — the whole seam
    agent.py       the agent loop, the tool schemas, the system prompt
    config.py      .env
    db.py          SQLite: the shortlist (grouped by recipient) and the alerts
    catalog/       the marketplace: a committed JSON file and read-only access
    tools/         the functions the agent is allowed to call

The package is named ``core`` rather than ``buywise`` on purpose: the repo is
already called buywise, and a ``buywise/buywise/`` nesting reads as a mistake
every time you see it.
"""
