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

from core import agent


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

    def test_no_web_tools_are_offered(self):
        """BuyWise reasons over its own catalog and says so.

        web_search was dropped: shopee/lazada/taobao are JS apps behind bot
        protection, so search snippets were the only thing reachable and they
        lag the listing they claim to describe. An agent that can't reach
        stale prices can't quote them as current ones — and every tool here
        is now backed by data the repo actually contains.
        """
        for gone in ("web_search", "web_fetch"):
            assert not any(t.get("name") == gone for t in agent.TOOLS)
        assert all("input_schema" in t for t in agent.TOOLS), (
            "every tool is a local function now — none run server-side"
        )

    def test_nothing_in_the_toolset_buys_anything(self):
        """The scope boundary the whole design rests on. A checkout tool
        reappearing would change what the product is, quietly."""
        for gone in ("place_order", "checkout", "list_orders", "get_order_status"):
            assert gone not in agent._HANDLERS

    def test_the_agent_can_file_a_gift_under_a_person(self):
        """The shortlist is one list per recipient, and the agent is the one
        that knows who a listing is for — it heard "for my girlfriend" three
        messages ago. If it can't pass that through, everything it adds lands
        in Unassigned and the user re-files it by hand."""
        add = next(t for t in agent.TOOLS if t["name"] == "add_to_cart")
        assert "recipient" in add["input_schema"]["properties"]
        assert "recipient" not in add["input_schema"]["required"], (
            "shopping for yourself is a normal thing to do"
        )
        assert "set_cart_recipient" in agent._HANDLERS

    def test_who_its_for_is_free_text_everywhere(self):
        """An enum here was a real bug with a clear failure: told the lists
        were girlfriend/friends/parents/grandparents, the model had nowhere to
        put "for my dad" and filed it under whichever of the four it liked
        best. People are not a closed set."""
        browse = next(t for t in agent.TOOLS if t["name"] == "browse_products")
        add = next(t for t in agent.TOOLS if t["name"] == "add_to_cart")
        move = next(t for t in agent.TOOLS if t["name"] == "set_cart_recipient")

        for tool in (browse, add, move):
            field = tool["input_schema"]["properties"]["recipient"]
            assert field["type"] == "string"
            assert "enum" not in field, f"{tool['name']} still restricts who it's for"

    def test_the_prompt_says_the_user_outranks_the_catalog(self):
        """The tags are a prior, and the model has to be told to drop them the
        moment the user is specific — otherwise "a PS5 for my girlfriend" gets
        argued with instead of answered."""
        prompt = agent.SYSTEM_PROMPT
        assert "THE USER DECIDES WHO IT'S FOR, NOT THE CATALOG" in prompt
        assert "only reorders" in prompt, "and that the parameter is not a filter"

        browse = next(t for t in agent.TOOLS if t["name"] == "browse_products")
        described = browse["input_schema"]["properties"]["recipient"]["description"]
        assert "does not exclude" in described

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


def test_a_turn_with_no_text_and_no_tool_call_is_retried(monkeypatch):
    """A thinking-only turn is not an answer. Returning it would surface an
    empty message; the loop asks again instead."""
    responses = [
        FakeResponse([], "end_turn"),
        FakeResponse([FakeBlock("text", text="Here's what I'd get.")], "end_turn"),
    ]
    fake_client = _patch_client(monkeypatch, responses)

    events = list(agent.run_agent_stream("anything"))

    assert [e["type"] for e in events] == ["text"]
    assert events[0]["text"] == "Here\'s what I\'d get."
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
