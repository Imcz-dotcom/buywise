"""Configuration loaded from environment / ``.env``."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

# ``.env`` lives at the repo root, next to pyproject.toml. Resolved from this
# file rather than the working directory so `streamlit run app.py`, `pytest`
# and `pytest` all find the same one.
REPO_ROOT = Path(__file__).resolve().parent.parent

load_dotenv(REPO_ROOT / ".env")

ANTHROPIC_API_KEY: str = os.getenv("ANTHROPIC_API_KEY", "")
# Any Claude model id. Override via ANTHROPIC_MODEL. Defaults to Haiku, the
# cheapest/fastest current model.
MODEL: str = os.getenv("ANTHROPIC_MODEL", "claude-haiku-4-5")
# Only needed for "identity-linked" API keys (orgs with multiple workspaces),
# which the API rejects with a 400 unless this header is sent. Find it in the
# Anthropic console URL when viewing your workspace. Leave blank otherwise.
ANTHROPIC_WORKSPACE_ID: str = os.getenv("ANTHROPIC_WORKSPACE_ID", "")
