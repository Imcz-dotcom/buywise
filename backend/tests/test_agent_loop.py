"""Tests for the agent loop itself (agent.py), independent of the tools.

The loop is what makes this an *agent* rather than a plain chatbot: it has to
notice a tool_use response, run the right Python function, feed the result
back, and keep going until the model produces text. That control flow is
worth testing on its own, without spending real API calls or needing a key —
so we fake the Anthropic client and feed it a scripted sequence of responses,
then assert the loop reacted correctly at each step.
"""

from __future__ import annotations

import pytest

import agent


class FakeBlock:
    """Stand-in for an Anthropic SDK content block (tool_use, text, ...)."""

    def __init__(self, type_, **kwargs):
        self.type = type_
        for key, value in kwargs.items():
            setattr(self, key, value)


class FakeResponse:
    def __init__(self, content, stop_reason):
        self.content = content
        self.stop_reason = stop_reason


class FakeMessages:
    """Returns each queued FakeResponse in order, one per .create() call."""

    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    def create(self, **kwargs):
        # Snapshot `messages` — the loop keeps appending to the same list
        # object, so storing it by reference would show later turns too.
        self.calls.append({**kwargs, "messages": list(kwargs.get("messages", []))})
        if not self._responses:
            raise AssertionError("agent loop asked for more responses than scripted")
        return self._responses.pop(0)


class FakeClient:
    def __init__(self, responses):
        self.messages = FakeMessages(responses)


def _patch_client(monkeypatch, responses):
    fake_client = FakeClient(responses)
    monkeypatch.setattr(agent, "Anthropic", lambda **kwargs: fake_client)
    monkeypatch.setattr(agent, "ANTHROPIC_API_KEY", "sk-ant-test-key")
    return fake_client


def test_calls_tool_then_returns_final_text(monkeypatch):
    tool_call = FakeBlock(
        "tool_use", id="toolu_1", name="calculate_total_cost",
        input={"price": 100, "shipping": 10},
    )
    responses = [
        FakeResponse([tool_call], "tool_use"),
        FakeResponse([FakeBlock("text", text="Buy it for RM110.")], "end_turn"),
    ]
    _patch_client(monkeypatch, responses)

    events = list(agent.run_agent_stream("cheapest option"))

    kinds = [e["type"] for e in events]
    assert kinds == ["tool_call", "tool_result", "text"]
    assert events[0]["name"] == "calculate_total_cost"
    assert events[1]["result"]["total"] == 110
    assert events[2]["text"] == "Buy it for RM110."


class TestToolset:
    """Every declared tool must be wired to a handler, and vice versa.

    This is the boring failure that costs an hour: a tool is described to the
    model but has no implementation, so it works fine until the model finally
    decides to call that one.
    """

    def test_every_declared_tool_has_a_handler(self):
        declared = {t["name"] for t in agent.TOOLS if "input_schema" in t}
        assert declared == set(agent._HANDLERS), "declared tools and handlers disagree"

    def test_web_search_is_declared_as_a_server_side_tool(self):
        web = next(t for t in agent.TOOLS if t["name"] == "web_search")
        assert web["type"].startswith("web_search_")
        assert "web_search" not in agent._HANDLERS, "server-side tools must not have handlers"

    def test_web_fetch_is_not_offered(self):
        """shopee/lazada/taobao are JS apps behind bot protection — fetching
        them returns an empty shell, so the tool is deliberately absent."""
        assert not any(t.get("name") == "web_fetch" for t in agent.TOOLS)

    def test_calculator_runs_locally(self):
        result = agent._run_tool("calculate_total_cost", {"price": 10, "shipping": 5})
        assert result["total"] == 15

    def test_unknown_tool_raises(self):
        with pytest.raises(ValueError, match="Unknown tool"):
            agent._run_tool("definitely_not_a_tool", {})


class TestToolFailuresAreRecoverable:
    """A failing tool must come back to the model as data, not blow up the run.

    The model regularly calls tools with imperfect arguments. If that raises
    out of the loop, the whole request 500s; as a tool_result the model reads
    the error and corrects itself on the next turn.
    """

    def test_bad_arguments_become_a_tool_result_not_an_exception(self, monkeypatch):
        bad_call = FakeBlock(
            "tool_use", id="toolu_1", name="get_product", input={"wrong_arg": "x"}
        )
        responses = [
            FakeResponse([bad_call], "tool_use"),
            FakeResponse([FakeBlock("text", text="Let me try that differently.")], "end_turn"),
        ]
        _patch_client(monkeypatch, responses)

        events = list(agent.run_agent_stream("anything"))

        result = next(e for e in events if e["type"] == "tool_result")
        assert result["result"]["ok"] is False
        assert events[-1]["text"] == "Let me try that differently."


class TestFinalTextExtraction:
    """The answer is the *last* text in the response, not the first.

    When the model uses the server-side web_search tool it narrates
    as it goes, so one response interleaves commentary with tool calls:
    [server_tool_use][text "Let me search..."][server_tool_use][text <answer>].
    Taking the first text block returned the preamble and discarded the real
    recommendation — which looked like "web search is broken" from the UI.
    """

    def test_preamble_before_tool_calls_is_not_the_answer(self, monkeypatch):
        content = [
            FakeBlock("server_tool_use", id="s1", name="web_search", input={"query": "x"}),
            FakeBlock("web_search_tool_result"),
            FakeBlock("text", text="Let me search for current pricing:"),
            FakeBlock("server_tool_use", id="s2", name="web_search", input={"query": "y"}),
            FakeBlock("web_search_tool_result"),
            FakeBlock("text", text="Here is the real recommendation."),
        ]
        _patch_client(monkeypatch, [FakeResponse(content, "end_turn")])

        events = list(agent.run_agent_stream("anything"))

        assert events[-1]["text"] == "Here is the real recommendation."

    def test_consecutive_trailing_text_blocks_are_joined(self, monkeypatch):
        content = [
            FakeBlock("server_tool_use", id="s1", name="web_search", input={}),
            FakeBlock("text", text="First half."),
            FakeBlock("text", text="Second half."),
        ]
        _patch_client(monkeypatch, [FakeResponse(content, "end_turn")])

        events = list(agent.run_agent_stream("anything"))

        assert events[-1]["text"] == "First half.\n\nSecond half."


def test_run_agent_returns_only_final_text(monkeypatch):
    responses = [FakeResponse([FakeBlock("text", text="Final answer.")], "end_turn")]
    _patch_client(monkeypatch, responses)

    assert agent.run_agent("anything") == "Final answer."


class TestConversationMemory:
    """The agent must carry earlier turns into the next request.

    Without this the model answers every message as if it were the first —
    e.g. it forgets "she likes animals" once the user narrows to "a plushy
    toy" — which reads as the model being forgetful but is really the loop
    throwing the conversation away.
    """

    def test_history_is_replayed_before_the_new_message(self, monkeypatch):
        responses = [FakeResponse([FakeBlock("text", text="ok")], "end_turn")]
        fake_client = _patch_client(monkeypatch, responses)

        history = [
            {"role": "user", "content": "gift for my girlfriend, she likes animals"},
            {"role": "assistant", "content": "What kind of gift?"},
        ]
        list(agent.run_agent_stream("a plushy toy", history))

        sent = fake_client.messages.calls[0]["messages"]
        assert [m["content"] for m in sent] == [
            "gift for my girlfriend, she likes animals",
            "What kind of gift?",
            "a plushy toy",
        ]
        assert [m["role"] for m in sent] == ["user", "assistant", "user"]

    def test_no_history_still_sends_just_the_new_message(self, monkeypatch):
        responses = [FakeResponse([FakeBlock("text", text="ok")], "end_turn")]
        fake_client = _patch_client(monkeypatch, responses)

        list(agent.run_agent_stream("hello"))

        assert fake_client.messages.calls[0]["messages"] == [
            {"role": "user", "content": "hello"}
        ]

    def test_blank_turns_are_dropped(self, monkeypatch):
        """An empty assistant turn (e.g. a failed earlier request) would be
        rejected by the API, so it must not be replayed."""
        responses = [FakeResponse([FakeBlock("text", text="ok")], "end_turn")]
        fake_client = _patch_client(monkeypatch, responses)

        history = [
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": ""},
        ]
        list(agent.run_agent_stream("still there?", history))

        sent = fake_client.messages.calls[0]["messages"]
        assert sent == [
            {"role": "user", "content": "hi"},
            {"role": "user", "content": "still there?"},
        ]


def test_missing_api_key_raises_before_calling_anthropic(monkeypatch):
    monkeypatch.setattr(agent, "ANTHROPIC_API_KEY", "")
    with pytest.raises(RuntimeError, match="ANTHROPIC_API_KEY"):
        list(agent.run_agent_stream("anything"))


def test_pause_turn_resends_without_extra_tool_results(monkeypatch):
    """A stalled web_search chain (pause_turn) must be resent as-is,
    not treated like a normal tool_use turn."""
    responses = [
        FakeResponse([FakeBlock("server_tool_use", id="s1", name="web_search", input={"query": "x"})], "pause_turn"),
        FakeResponse([FakeBlock("text", text="Done after resuming.")], "end_turn"),
    ]
    fake_client = _patch_client(monkeypatch, responses)

    events = list(agent.run_agent_stream("anything"))

    assert [e["type"] for e in events] == ["server_tool_call", "text"]
    assert len(fake_client.messages.calls) == 2


def test_gives_up_after_max_iterations(monkeypatch):
    """If the model only ever calls tools and never produces text, the loop
    must not run forever — it should bail out with a fallback message."""
    endless_tool_call = FakeBlock(
        "tool_use", id="toolu_x", name="calculate_total_cost", input={"price": 1}
    )
    responses = [
        FakeResponse([endless_tool_call], "tool_use") for _ in range(agent.MAX_ITERATIONS)
    ]
    _patch_client(monkeypatch, responses)

    events = list(agent.run_agent_stream("anything"))

    assert events[-1] == {
        "type": "text",
        "text": "I couldn't reach a recommendation after several steps.",
    }


class TestConfirmWrites:
    """Human-in-the-loop writes.

    With ``confirm_writes=True`` the loop must not perform ``add_to_cart`` or
    ``place_order``. It describes them, tells the model they're pending, and
    leaves the actual write to whoever is holding the confirmation dialog.
    The failure that matters here is the silent one: a proposal that also
    quietly took effect, so the user is asked to approve something that has
    already happened.
    """

    @staticmethod
    def _add_call(product_id, quantity=1):
        return FakeBlock(
            "tool_use", id="toolu_add", name="add_to_cart",
            input={"product_id": product_id, "quantity": quantity},
        )

    @staticmethod
    def _in_stock_product():
        from catalog import loader

        return next(
            p for p in loader.all_products() if p["in_stock"] and p["stock_qty"] > 2
        )

    def _run(self, monkeypatch, blocks, **kwargs):
        responses = [
            FakeResponse(blocks, "tool_use"),
            FakeResponse([FakeBlock("text", text="Proposed it.")], "end_turn"),
        ]
        _patch_client(monkeypatch, responses)
        return list(agent.run_agent_stream("add it", **kwargs))

    def test_add_to_cart_is_proposed_not_performed(self, monkeypatch):
        from tools import shopping

        product = self._in_stock_product()
        events = self._run(
            monkeypatch, [self._add_call(product["id"], 2)], confirm_writes=True
        )

        kinds = [e["type"] for e in events]
        assert kinds == ["tool_call", "confirm_required", "text"]

        proposal = events[1]["proposal"]
        assert proposal["product"]["id"] == product["id"]
        assert proposal["quantity"] == 2
        assert shopping.view_cart()["empty"] is True, "nothing may be written yet"

    def test_the_model_is_told_it_has_not_happened(self, monkeypatch):
        """The model must not narrate a successful add off the back of a
        proposal — so the tool_result it sees has to say so unambiguously."""
        product = self._in_stock_product()
        fake_client = _patch_client(
            monkeypatch,
            [
                FakeResponse([self._add_call(product["id"])], "tool_use"),
                FakeResponse([FakeBlock("text", text="Proposed it.")], "end_turn"),
            ],
        )
        list(agent.run_agent_stream("add it", None, True))

        tool_result_turn = fake_client.messages.calls[1]["messages"][-1]
        payload = tool_result_turn["content"][0]["content"][0]["text"]
        assert "awaiting_user_confirmation" in payload
        assert '"performed": false' in payload.lower()

    def test_writes_still_run_when_confirmation_is_off(self, monkeypatch):
        """The CLI and /recommend have no way to ask, so they get an agent
        that acts. Defaulting to deferral would silently break them."""
        from tools import shopping

        product = self._in_stock_product()
        events = self._run(monkeypatch, [self._add_call(product["id"])])

        assert [e["type"] for e in events] == ["tool_call", "tool_result", "text"]
        assert shopping.view_cart()["item_count"] == 1

    def test_a_doomed_write_runs_instead_of_prompting(self, monkeypatch):
        """An invented product id would fail whatever the user clicked. Better
        to let it fail now and hand the model an error it can recover from
        than to ask someone to approve a listing that doesn't exist."""
        events = self._run(
            monkeypatch, [self._add_call("shopee-not-a-real-id")], confirm_writes=True
        )

        assert [e["type"] for e in events] == ["tool_call", "tool_result", "text"]
        assert events[1]["result"]["ok"] is False

    def test_checkout_of_an_empty_cart_is_not_put_to_the_user(self, monkeypatch):
        events = self._run(
            monkeypatch,
            [FakeBlock("tool_use", id="toolu_o", name="place_order", input={})],
            confirm_writes=True,
        )

        assert [e["type"] for e in events] == ["tool_call", "tool_result", "text"]
        assert "empty" in events[1]["result"]["error"].lower()

    def test_reads_are_never_deferred(self, monkeypatch):
        """Only writes get a checkpoint. Gating a browse would stop the agent
        dead — it can't recommend anything without looking first."""
        events = self._run(
            monkeypatch,
            [FakeBlock("tool_use", id="toolu_b", name="browse_products", input={"query": "tv"})],
            confirm_writes=True,
        )

        assert [e["type"] for e in events] == ["tool_call", "tool_result", "text"]

    def test_confirm_tools_are_a_subset_of_the_real_toolset(self):
        assert agent.CONFIRM_TOOLS <= set(agent._HANDLERS)
