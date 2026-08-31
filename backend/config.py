"""Configuration loaded from environment / ``.env``."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

# Load backend/.env if present, so this works regardless of the working dir.
load_dotenv(Path(__file__).resolve().parent / ".env")

ANTHROPIC_API_KEY: str = os.getenv("ANTHROPIC_API_KEY", "")
# Any Claude model id. Override via ANTHROPIC_MODEL. Defaults to Haiku, the
# cheapest/fastest current model.
MODEL: str = os.getenv("ANTHROPIC_MODEL", "claude-haiku-4-5")
# Only needed for "identity-linked" API keys (orgs with multiple workspaces),
# which the API rejects with a 400 unless this header is sent. Find it in the
# Anthropic console URL when viewing your workspace. Leave blank otherwise.
ANTHROPIC_WORKSPACE_ID: str = os.getenv("ANTHROPIC_WORKSPACE_ID", "")
