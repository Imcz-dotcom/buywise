"""HTTP client for the BuyWise backend.

Every call the UI makes to the backend goes through here, so the rest of the
frontend never sees a URL, a timeout or a ``requests`` exception. Two reasons
that matters beyond tidiness:

* The frontend is a separate deployable that talks to the backend purely over
  HTTP (the same contract a Next.js app would have). Keeping the wire format
  in one module makes that boundary obvious rather than incidental.
* Streamlit reruns the whole script on every interaction, so a page that
  scattered ``requests`` calls through its layout would fire them in an order
  that's hard to reason about. Here they're named operations with one
  failure mode: :class:`BackendError`.
"""

from __future__ import annotations

import json
import os
from typing import Any, Iterator

import requests

BACKEND_URL = os.getenv("BACKEND_URL", "http://localhost:8000").rstrip("/")

# Reads are fast and local; a long agent turn is not. A web-search-heavy
# query can legitimately run for minutes, and cutting it off at 30s would
# make the agent look broken when it was working.
READ_TIMEOUT = 10
AGENT_TIMEOUT = 300


class BackendError(RuntimeError):
    """The backend was unreachable, or answered with an error."""


def _request(method: str, path: str, **kwargs: Any) -> dict:
    try:
        response = requests.request(
            method, f"{BACKEND_URL}{path}", timeout=READ_TIMEOUT, **kwargs
        )
        response.raise_for_status()
        return response.json()
    except requests.exceptions.ConnectionError as exc:
        raise BackendError(f"Can't reach the backend at {BACKEND_URL}.") from exc
    except requests.exceptions.Timeout as exc:
        raise BackendError("The backend took too long to answer.") from exc
    except requests.exceptions.HTTPError as exc:
        raise BackendError(f"Backend returned {exc.response.status_code}.") from exc
    except ValueError as exc:  # not JSON
        raise BackendError("Backend returned something that wasn't JSON.") from exc


# --- reads -------------------------------------------------------------------

def health() -> bool:
    """True if the backend is up. Used to show one clear banner instead of
    an error on every panel that happens to need data."""
    try:
        _request("GET", "/")
        return True
    except BackendError:
        return False


def get_cart() -> dict:
    return _request("GET", "/cart")


def get_orders() -> dict:
    return _request("GET", "/orders")


def get_order(order_ref: str) -> dict:
    return _request("GET", f"/orders/{order_ref}")


def get_alerts() -> dict:
    return _request("GET", "/alerts")


def get_product(product_id: str) -> dict:
    return _request("GET", f"/products/{product_id}")


def browse(query: str = "", **filters: Any) -> dict:
    params = {"query": query, **{k: v for k, v in filters.items() if v is not None}}
    return _request("GET", "/products", params=params)


# --- writes ------------------------------------------------------------------
# These are the actions the user confirms. They deliberately do NOT go through
# the agent: once someone has clicked "Confirm", running an LLM turn to carry
# it out would add latency, cost and a chance of the model doing something
# other than what was on the button.

def add_to_cart(product_id: str, quantity: int = 1) -> dict:
    return _request(
        "POST", "/cart/items", json={"product_id": product_id, "quantity": quantity}
    )


def set_quantity(product_id: str, quantity: int) -> dict:
    return _request(
        "PATCH", f"/cart/items/{product_id}", json={"quantity": quantity}
    )


def remove_from_cart(product_id: str) -> dict:
    return _request("DELETE", f"/cart/items/{product_id}")


def checkout() -> dict:
    return _request("POST", "/cart/checkout")


def create_alert(product_id: str, target_price: float) -> dict:
    return _request(
        "POST", "/alerts", json={"product_id": product_id, "target_price": target_price}
    )


def delete_alert(product_id: str) -> dict:
    return _request("DELETE", f"/alerts/{product_id}")


def acknowledge_alerts() -> dict:
    """Stop announcing alerts that have already fired."""
    return _request("POST", "/alerts/seen")


def refresh_market() -> dict:
    """Ask the backend to move the market on and re-check every alert.

    Stands in for the scheduled price feed a real deployment would have —
    here it's a button, so a price drop is something you can watch happen.
    """
    return _request("POST", "/market/refresh")


def reset_demo() -> dict:
    return _request("POST", "/reset")


# --- the agent ---------------------------------------------------------------

def stream_agent(query: str, history: list[dict]) -> Iterator[dict]:
    """Run one agent turn, yielding trace events as they arrive.

    The backend streams newline-delimited JSON, one event per line, so the UI
    can show each tool call as it happens instead of a spinner that sits
    there for a minute. ``confirm_writes`` is what turns cart and order
    actions into proposals: the agent stops short of performing them and
    emits a ``confirm_required`` event for us to put in front of the user.
    """
    try:
        with requests.post(
            f"{BACKEND_URL}/recommend/stream",
            json={"query": query, "history": history, "confirm_writes": True},
            stream=True,
            timeout=AGENT_TIMEOUT,
        ) as response:
            response.raise_for_status()
            for line in response.iter_lines(decode_unicode=True):
                if line:
                    yield json.loads(line)
    except requests.exceptions.ConnectionError as exc:
        raise BackendError(f"Can't reach the backend at {BACKEND_URL}.") from exc
    except requests.exceptions.Timeout as exc:
        raise BackendError("The agent took too long and the request timed out.") from exc
    except requests.exceptions.HTTPError as exc:
        raise BackendError(f"Backend returned {exc.response.status_code}.") from exc
