from server.agents.context import ContextManager, TokenInfo
from server.config.constants import DEFAULT_CONTEXT_WINDOW, HARD_STOP_USAGE_RATIO
from server.config.settings import AppSettings
from server.domain.message import Message, ToolCall


class TestContextManager:
    def test_count_messages_skips_non_dict_entries(self):
        config = AppSettings(max_context_tokens=DEFAULT_CONTEXT_WINDOW, repo_map_enabled=False)
        ctx = ContextManager(config)
        mixed = [
            {"role": "user", "content": "hello world"},
            "stray raw string",
            {"role": "assistant", "content": "hi"},
        ]
        assert ctx.usage_tokens(mixed, "gpt-4") > 0
        count = ctx.token_counter.count_messages(mixed, "gpt-4")
        assert count > 0

    def test_build_messages_basic(self):
        config = AppSettings(max_context_tokens=DEFAULT_CONTEXT_WINDOW, repo_map_enabled=False)
        ctx = ContextManager(config)
        history = [
            Message(session_id="s1", role="user", content="Hello"),
            Message(session_id="s1", role="assistant", content="Hi there!"),
        ]
        messages = ctx.build_messages(history, "You are helpful.", "How are you?", "gpt-4")
        assert messages[0]["role"] == "system"
        assert messages[0]["content"] == "You are helpful."
        assert messages[-1]["role"] == "user"
        assert messages[-1]["content"] == "How are you?"
        # Multi-turn dialogue: all previous user prompts and assistant replies are preserved.
        assert len(messages) == 4
        contents = [m["content"] for m in messages]
        assert "Hello" in contents
        assert contents[1] == "Hello"
        assert contents[2] == "Hi there!"
        assert contents[3] == "How are you?"

    def test_build_messages_preserves_multi_turn_dialogue(self):
        config = AppSettings(max_context_tokens=DEFAULT_CONTEXT_WINDOW, repo_map_enabled=False)
        ctx = ContextManager(config)
        history = [
            Message(session_id="s1", role="user", content="OLD prompt 1"),
            Message(session_id="s1", role="assistant", content="Interim assistant"),
            Message(session_id="s1", role="user", content="OLD prompt 2"),
            Message(session_id="s1", role="assistant", content="worker hand-off"),
        ]
        messages = ctx.build_messages(history, "System.", "LATEST.", "gpt-4")
        contents = [m["content"] for m in messages]
        assert "OLD prompt 1" in contents
        assert "Interim assistant" in contents
        assert "OLD prompt 2" in contents
        assert "worker hand-off" in contents
        assert contents[-1] == "LATEST."
        assert len(messages) == 6

    def test_build_messages_keeps_tool_result_that_is_role_user(self):
        config = AppSettings(max_context_tokens=DEFAULT_CONTEXT_WINDOW, repo_map_enabled=False)
        ctx = ContextManager(config)
        history = [
            Message(session_id="s1", role="user", content="OLD prompt"),
            Message(session_id="s1", role="user", content="[Tool: bash | Status: SUCCESS] done"),
        ]
        messages = ctx.build_messages(history, "System.", "Continue.", "gpt-4")
        joined = " ".join(str(m.get("content")) for m in messages)
        assert "[Tool: bash" in joined  # tool result preserved
        assert "OLD prompt" in joined  # real prompt preserved

    def test_build_messages_does_not_duplicate_when_prompt_already_in_history(self):
        config = AppSettings(max_context_tokens=DEFAULT_CONTEXT_WINDOW, repo_map_enabled=False)
        ctx = ContextManager(config)
        history = [
            Message(session_id="s1", role="user", content="Hello"),
            Message(session_id="s1", role="assistant", content="Hi!"),
            Message(session_id="s1", role="user", content="Latest question"),
        ]
        messages = ctx.build_messages(history, "System.", "Latest question", "gpt-4")
        contents = [m["content"] for m in messages]
        # "Latest question" must appear exactly once at the end:
        assert contents.count("Latest question") == 1
        assert contents[-1] == "Latest question"
        assert len(messages) == 4

    def test_build_messages_with_summary(self):
        config = AppSettings(max_context_tokens=DEFAULT_CONTEXT_WINDOW, repo_map_enabled=False)
        ctx = ContextManager(config)
        history = [Message(session_id="s1", role="user", content="Hello")]
        messages = ctx.build_messages(
            history, "System.", "New prompt.", "gpt-4", summary="Previous topic was Python."
        )
        assert messages[0]["role"] == "system"
        assert "Previous topic was Python." in messages[1]["content"]
        assert messages[-1]["content"] == "New prompt."

    def test_build_messages_respects_token_budget(self):
        config = AppSettings(max_context_tokens=1000, repo_map_enabled=False)
        ctx = ContextManager(config)
        history = [
            Message(session_id="s1", role="user", content="x " * 500),
            Message(session_id="s1", role="assistant", content="y " * 500),
            Message(session_id="s1", role="user", content="z " * 500),
        ]
        messages = ctx.build_messages(history, "System.", "New.", "gpt-4")
        assert messages[0]["role"] == "system"
        assert messages[-1]["content"] == "New."

    def test_build_messages_empty_history(self):
        config = AppSettings(max_context_tokens=DEFAULT_CONTEXT_WINDOW, repo_map_enabled=False)
        ctx = ContextManager(config)
        messages = ctx.build_messages([], "System.", "Hello.", "gpt-4")
        assert len(messages) == 2

    def test_build_messages_keeps_tool_call_with_results(self):
        config = AppSettings(max_context_tokens=DEFAULT_CONTEXT_WINDOW, repo_map_enabled=False)
        ctx = ContextManager(config)
        tc = ToolCall(id="call_1", name="bash", arguments={"command": "ls"})
        history = [
            Message(session_id="s1", role="assistant", content="", tool_calls=[tc]),
            Message(session_id="s1", role="tool", content="file.txt"),
        ]
        messages = ctx.build_messages(history, "System.", "Next.", "gpt-4")
        roles = [m["role"] for m in messages]
        assert "tool" in roles
        idx = roles.index("tool")
        assert roles[idx - 1] == "assistant"
        assert messages[idx]["content"] == "file.txt"

    def test_build_messages_never_orphans_tool_result(self):
        config = AppSettings(max_context_tokens=8000, repo_map_enabled=False)
        ctx = ContextManager(config)
        tc = ToolCall(id="call_2", name="file_read", arguments={"filepath": "a.py"})
        history = [
            Message(session_id="s1", role="assistant", content="x " * 12000, tool_calls=[tc]),
            Message(session_id="s1", role="tool", content="tiny result"),
            Message(session_id="s1", role="user", content="next"),
            Message(session_id="s1", role="assistant", content="done"),
        ]
        messages = ctx.build_messages(history, "System.", "More.", "gpt-4")
        roles = [m["role"] for m in messages]
        assert "tool" not in roles
        for i, role in enumerate(roles):
            if role == "tool":
                assert roles[i - 1] == "assistant"

    def test_should_summarize(self):
        config = AppSettings(max_context_tokens=100, context_compaction_threshold=0.5)
        ctx = ContextManager(config)
        messages = [{"role": "user", "content": "x " * 200}]
        assert ctx.should_summarize(messages, "gpt-4") is True

    def test_should_not_summarize_small_context(self):
        config = AppSettings(max_context_tokens=DEFAULT_CONTEXT_WINDOW)
        ctx = ContextManager(config)
        messages = [{"role": "user", "content": "Hello"}]
        assert ctx.should_summarize(messages, "gpt-4") is False

    def test_get_token_info(self):
        config = AppSettings(max_context_tokens=DEFAULT_CONTEXT_WINDOW)
        ctx = ContextManager(config)
        messages = [{"role": "user", "content": "Hello, World!"}]
        info = ctx.get_token_info(messages, "unknown-model")
        assert isinstance(info, TokenInfo)
        assert info.used > 0
        assert info.remaining < DEFAULT_CONTEXT_WINDOW
        assert info.total == DEFAULT_CONTEXT_WINDOW
        assert 0 < info.percent < 1

    def test_count_tokens(self):
        config = AppSettings(max_context_tokens=DEFAULT_CONTEXT_WINDOW)
        ctx = ContextManager(config)
        tokens = ctx.count_tokens("Hello, World!", "gpt-4")
        assert tokens > 0

    def test_local_runtime_context_window_overrides_catalog_default(self, monkeypatch):
        from server.config.providers import ProviderConfig
        from server.providers import runtime_context

        config = AppSettings(
            providers={
                "local_llm": ProviderConfig(
                    model="oss-20b-Q8_0.gguf",
                    base_url="http://127.0.0.1:8080/v1",
                    max_tokens=32768,
                    temperature=0.3,
                )
            },
            active_provider="local_llm",
            max_context_tokens=128000,
        )
        ctx = ContextManager(config)
        monkeypatch.setattr(
            runtime_context,
            "get_runtime_context_window",
            lambda base_url, model: 36864,
        )

        assert ctx.resolve_context_window("oss-20b-Q8_0.gguf") == 36864
        assert ctx.context_window_estimated is False


class _FakeUsageProvider:
    def __init__(self, total_tokens: int = 0):
        self._cumulative_usage = {"total_tokens": total_tokens}

    def get_token_usage(self, model: str) -> int:
        return self._cumulative_usage["total_tokens"]


class TestUsageBasedTriggers:
    def test_usage_tokens_is_composed_and_deterministic(self):
        """Context occupancy is the deterministic composed count, never provider cumulative usage."""
        ctx = ContextManager(AppSettings(max_context_tokens=DEFAULT_CONTEXT_WINDOW))
        provider = _FakeUsageProvider(total_tokens=9999)
        tokens = ctx.usage_tokens([], "gpt-4")
        assert tokens != 9999
        assert tokens != provider.get_token_usage("gpt-4")

    def test_usage_tokens_estimates_content(self):
        ctx = ContextManager(AppSettings(max_context_tokens=DEFAULT_CONTEXT_WINDOW))
        tokens = ctx.usage_tokens([{"role": "user", "content": "x " * 100}], "gpt-4")
        assert 0 < tokens < 9999

    def test_usage_tokens_matches_empty_report(self):
        ctx = ContextManager(AppSettings(max_context_tokens=DEFAULT_CONTEXT_WINDOW))
        provider = _FakeUsageProvider(total_tokens=0)
        tokens = ctx.usage_tokens([{"role": "user", "content": "y " * 100}], "gpt-4")
        assert tokens > 0
        assert tokens != provider.get_token_usage("gpt-4")

    def test_usage_tokens_composed_is_stable(self):
        """The composed count is stable regardless of any provider usage report."""
        ctx = ContextManager(AppSettings(max_context_tokens=DEFAULT_CONTEXT_WINDOW))
        messages = [{"role": "user", "content": "z " * 500}]
        provider = _FakeUsageProvider(total_tokens=129_956)
        assert ctx.usage_tokens(messages, "gpt-4") != provider.get_token_usage("gpt-4")

    def test_should_summarize_when_composed_context_large(self):
        config = AppSettings(
            max_context_tokens=DEFAULT_CONTEXT_WINDOW, context_compaction_threshold=0.5
        )
        ctx = ContextManager(config)
        # Push the composed count over the 50% watermark cheaply via aux tokens.
        ctx.set_aux_tokens(70000)
        assert ctx.should_summarize([{"role": "user", "content": "hi"}], "gpt-4") is True
        # A provider usage report alone must never trigger summarization.
        ctx2 = ContextManager(config)
        provider = _FakeUsageProvider(total_tokens=120000)
        assert ctx2.should_summarize([], "gpt-4") is False
        assert ctx2.usage_tokens([], "gpt-4") != provider.get_token_usage("gpt-4")

    def test_should_summarize_false_when_low_usage(self):
        config = AppSettings(max_context_tokens=DEFAULT_CONTEXT_WINDOW)
        ctx = ContextManager(config)
        provider = _FakeUsageProvider(total_tokens=1000)
        assert ctx.should_summarize([], "gpt-4") is False
        assert ctx.usage_tokens([], "gpt-4") != provider.get_token_usage("gpt-4")

    def test_get_token_info_uses_composed_context(self):
        config = AppSettings(max_context_tokens=DEFAULT_CONTEXT_WINDOW)
        ctx = ContextManager(config)
        info = ctx.get_token_info([], "no-such-model")
        assert info.used == ctx.usage_tokens([], "no-such-model")
        assert info.remaining == info.total - info.used


class TestCompactionWatermark:
    def test_should_summarize_follows_config_threshold(self):
        config = AppSettings(
            max_context_tokens=DEFAULT_CONTEXT_WINDOW, context_compaction_threshold=0.5
        )
        ctx = ContextManager(config)
        ctx.set_aux_tokens(70000)  # > 50% watermark of 64K
        assert ctx.should_summarize([{"role": "user", "content": "hi"}], "gpt-4") is True

    def test_should_not_summarize_below_config_threshold(self):
        config = AppSettings(
            max_context_tokens=DEFAULT_CONTEXT_WINDOW, context_compaction_threshold=0.9
        )
        ctx = ContextManager(config)
        ctx.set_aux_tokens(10000)  # well under the 90% watermark of ~115K
        assert ctx.should_summarize([{"role": "user", "content": "hi"}], "gpt-4") is False

    def test_is_context_exhausted_at_hard_stop_ratio(self):
        config = AppSettings(max_context_tokens=DEFAULT_CONTEXT_WINDOW)
        ctx = ContextManager(config)
        # An empty composed context must NOT signal exhaustion.
        assert ctx.is_context_exhausted([], "gpt-4") is False
        # A genuinely oversized composed context does.
        assert (
            ctx.is_context_exhausted(
                [
                    {
                        "role": "user",
                        "content": "x " * int(DEFAULT_CONTEXT_WINDOW * HARD_STOP_USAGE_RATIO * 4),
                    }
                ],
                "gpt-4",
            )
            is True
        )

    def test_is_context_exhausted_false_without_provider_report(self):
        config = AppSettings(max_context_tokens=DEFAULT_CONTEXT_WINDOW)
        ctx = ContextManager(config)
        assert ctx.is_context_exhausted([{"role": "user", "content": "hi"}], "gpt-4") is False
