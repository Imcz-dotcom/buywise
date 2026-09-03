"""The seam between the app and its interface.

BuyWise used to be two processes: Streamlit made an HTTP request, FastAPI
unpacked it, called a function, and serialised the answer back to the same
machine. ``core/services.py`` is what's left after removing the transport —
the one named place listing everything the interface may do.

These tests hold the line on that. Not because a stray ``import requests``
would crash anything, but because the way this regresses is by accident: one
module reaches for HTTP "just for this bit", and the second service quietly
grows back.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from core import db, services
from core.catalog import loader

REPO_ROOT = Path(__file__).resolve().parent.parent

# Packages that only make sense if something is talking over a network.
_NETWORK_IMPORTS = {"requests", "httpx", "fastapi", "uvicorn", "aiohttp", "urllib3"}


def _source_files() -> list[Path]:
    return [
        path
        for path in REPO_ROOT.rglob("*.py")
        if ".venv" not in path.parts and "__pycache__" not in path.parts
    ]


def _imported_names(path: Path) -> set[str]:
    tree = ast.parse(path.read_text())
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module.split(".")[0])
    return names


class TestOneProcess:
    def test_nothing_talks_to_itself_over_http(self):
        offenders = {
            str(path.relative_to(REPO_ROOT)): sorted(found)
            for path in _source_files()
            if (found := _imported_names(path) & _NETWORK_IMPORTS)
        }
        assert not offenders, (
            f"BuyWise is one process; these reach for a network stack: {offenders}"
        )

    def test_the_interface_only_reaches_the_app_through_services(self):
        """The UI is allowed to import ``core.services`` and nothing else from
        the app. Reaching past it — into ``core.db``, or a tool module — is how
        a UI ends up with its own half of the business rules."""
        allowed = {"core.services", "core"}
        reached: dict[str, set[str]] = {}
        for path in (REPO_ROOT / "ui").rglob("*.py"):
            tree = ast.parse(path.read_text())
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and (node.module or "").startswith(
                    "core"
                ):
                    if node.module not in allowed:
                        reached.setdefault(
                            str(path.relative_to(REPO_ROOT)), set()
                        ).add(node.module)
        assert not reached, f"ui/ reached past services.py: {reached}"


class TestTheDatabaseLandsInTheRepo:
    """Where the SQLite file goes, pinned.

    It is derived from ``__file__``, so moving db.py silently moves the
    database — which is how it briefly ended up in the *parent* of the repo,
    outside .gitignore and outside anything `docker compose down` would clean
    up. Nothing failed; the shortlist just quietly persisted somewhere nobody
    would look for it.
    """

    def test_the_default_path_is_the_repo_root(self):
        assert db._DEFAULT_DB.parent == REPO_ROOT
        assert db._DEFAULT_DB.name == "buywise.db"

    def test_the_ignore_file_covers_it(self):
        ignored = (REPO_ROOT / ".gitignore").read_text().split()
        assert db._DEFAULT_DB.name in ignored


class TestShortlistOperations:
    def test_add_view_move_and_clear(self):
        product = next(p for p in loader.all_products() if p["in_stock"])

        assert services.add_to_cart(product["id"], 1, "Mum")["ok"] is True
        cart = services.get_cart()
        assert cart["items"][0]["recipient"] == "Mum"
        assert cart["groups"][0]["recipient"] == "Mum"

        assert services.set_recipient(product["id"], "Dad")["ok"] is True
        assert services.get_cart()["items"][0]["recipient"] == "Dad"

        services.clear_cart()
        assert services.get_cart()["empty"] is True

    def test_recipients_are_offered_as_group_labels(self):
        """The catalog's gift tags are lowercase; the shortlist shows names."""
        assert "Girlfriend" in services.recipients()
        assert all(name[0].isupper() for name in services.recipients())

    def test_lists_the_user_made_come_before_the_catalogs_suggestions(self):
        """The dropdown is a shortcut, not a vocabulary. A list someone named
        themselves is the one they will reach for again, so it goes first —
        and the catalog's tags follow as suggestions rather than as the set of
        people BuyWise is willing to believe in."""
        product = next(p for p in loader.all_products() if p["in_stock"])
        services.add_to_cart(product["id"], 1, "Ali")

        offered = services.recipients()
        assert offered[0] == "Ali"
        assert "Girlfriend" in offered
        assert len(offered) == len(set(offered))

    def test_the_unassigned_pile_is_not_offered_as_a_person(self):
        product = next(p for p in loader.all_products() if p["in_stock"])
        services.add_to_cart(product["id"], 1)
        assert "Unassigned" not in services.recipients()

    def test_switching_shops_goes_through_the_seam(self):
        product = next(
            p for p in loader.all_products()
            if p["in_stock"] and any(
                q["id"] != p["id"] and q["in_stock"]
                for q in loader.same_product(p["id"])
            )
        )
        other = next(
            q for q in loader.same_product(product["id"])
            if q["id"] != product["id"] and q["in_stock"]
        )
        services.add_to_cart(product["id"], 1, "Ali")

        assert services.switch_store(product["id"], other["id"])["ok"] is True
        assert services.get_cart()["items"][0]["product_id"] == other["id"]

    def test_browse_thins_duplicate_storefronts(self):
        found = services.browse("headphones", limit=6)
        assert found["listings"]
        assert len(found["listings"]) <= 6
        assert found["total_matches"] >= found["count"]


class TestRankingGuard:
    def test_one_listing_is_not_a_ranking(self):
        """Refused here rather than sent to the model, which would dutifully
        rank a set of one and charge for the privilege."""
        events = list(services.stream_comparison(["only-one"]))
        assert events[0]["type"] == "error"

    def test_duplicate_ids_do_not_pad_a_comparison(self):
        events = list(services.stream_comparison(["a", "a"]))
        assert events[0]["type"] == "error"


class TestAgentFailuresBecomeEvents:
    def test_a_crash_arrives_as_an_error_event(self, monkeypatch):
        """A traceback halfway through rendering a page leaves the user with a
        half-drawn chat message and no explanation. The stream ends in an
        error event instead, which the page knows how to show."""

        def boom(*_args, **_kwargs):
            raise RuntimeError("no API key")

        monkeypatch.setattr(services, "run_agent_stream", boom)
        events = list(services.stream_agent("anything"))
        assert events == [{"type": "error", "message": "RuntimeError: no API key"}]

    def test_events_are_plain_json_data(self, monkeypatch):
        """Session state has to survive a rerun, so nothing that comes out of
        here may be an SDK object pretending to be a dict."""

        class NotSerialisable:
            def __repr__(self) -> str:
                return "<sdk object>"

        monkeypatch.setattr(
            services,
            "run_agent_stream",
            lambda *_a, **_k: iter([{"type": "text", "text": NotSerialisable()}]),
        )
        event = next(iter(services.stream_agent("anything")))
        assert event == {"type": "text", "text": "<sdk object>"}


@pytest.mark.parametrize(
    "name",
    ["get_cart", "add_to_cart", "set_recipient", "switch_store", "storefronts",
     "get_alerts", "create_alert", "stream_agent", "stream_comparison"],
)
def test_the_operations_the_interface_needs_all_exist(name):
    assert callable(getattr(services, name))
