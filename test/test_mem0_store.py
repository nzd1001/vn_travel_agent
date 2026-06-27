"""Unit tests for the Mem0 profiling helpers (Mem0 instance mocked — no live DB)."""

from unittest.mock import MagicMock, patch

from ai_travel_agent.memory import mem0_store


def _fake_mem():
    return MagicMock()


# ── WRITE ───────────────────────────────────────────────────────────────────

def test_remember_conversation_adds_cleaned_messages():
    mem = _fake_mem()
    with patch.object(mem0_store, "get_memory", return_value=mem):
        mem0_store.remember_conversation("u1", [
            {"role": "user", "content": "I love beaches"},
            {"role": "assistant", "content": "Noted!"},
            {"role": "system", "content": "ignore me"},
            {"role": "user", "content": ""},  # dropped: empty
        ])
    mem.add.assert_called_once()
    msgs = mem.add.call_args.args[0]
    assert {m["role"] for m in msgs} == {"user", "assistant"}
    assert mem.add.call_args.kwargs["user_id"] == "u1"


def test_remember_conversation_noop_without_user():
    mem = _fake_mem()
    with patch.object(mem0_store, "get_memory", return_value=mem):
        mem0_store.remember_conversation(None, [{"role": "user", "content": "hi"}])
    mem.add.assert_not_called()


def test_remember_hitl_builds_statements():
    mem = _fake_mem()
    packet = {
        "hotels": [{"id": "h1", "name": "Sea View", "preference": "must_have"}],
        "attractions": [{"id": "a1", "name": "Old Temple", "preference": "rejected", "notes": "too crowded"}],
        "activities": [{"id": "x1", "name": "Skip me", "preference": "unknown"}],  # dropped
    }
    discovery = {"hotels": [{"id": "h1", "description": "Beachfront resort"}]}
    with patch.object(mem0_store, "get_memory", return_value=mem):
        mem0_store.remember_hitl("u1", "Da Nang", packet, discovery)
    mem.add.assert_called_once()
    content = mem.add.call_args.args[0][0]["content"]
    assert "Loved Sea View (Beachfront resort) in Da Nang" in content
    assert "Rejected Old Temple in Da Nang" in content
    assert "too crowded" in content
    assert "Skip me" not in content
    assert mem.add.call_args.kwargs["metadata"]["source"] == "hitl"


def test_remember_hitl_noop_when_no_reactions():
    mem = _fake_mem()
    with patch.object(mem0_store, "get_memory", return_value=mem):
        mem0_store.remember_hitl("u1", "Hue", {"hotels": []}, None)
    mem.add.assert_not_called()


# ── READ ────────────────────────────────────────────────────────────────────

def test_recall_normalizes_dict_results():
    mem = _fake_mem()
    mem.search.return_value = {"results": [
        {"memory": "Loves beaches"}, {"memory": "Avoids crowds"}, {"memory": ""},
    ]}
    with patch.object(mem0_store, "get_memory", return_value=mem):
        out = mem0_store.recall("u1", "preferences", limit=5)
    assert out == ["Loves beaches", "Avoids crowds"]
    # Mem0 >=2.x requires filters={user_id} + top_k, NOT top-level user_id/limit.
    assert mem.search.call_args.kwargs == {"filters": {"user_id": "u1"}, "top_k": 5}


def test_recall_normalizes_list_results():
    mem = _fake_mem()
    mem.search.return_value = [{"memory": "Loves street food"}]
    with patch.object(mem0_store, "get_memory", return_value=mem):
        out = mem0_store.recall("u1", "food")
    assert out == ["Loves street food"]


def test_recall_profile_text_formats_bullets():
    mem = _fake_mem()
    mem.search.return_value = {"results": [{"memory": "Loves beaches"}, {"memory": "Avoids crowds"}]}
    with patch.object(mem0_store, "get_memory", return_value=mem):
        text = mem0_store.recall_profile_text("u1", "Da Nang")
    assert text == "- Loves beaches\n- Avoids crowds"


def test_recall_profile_text_none_when_empty():
    mem = _fake_mem()
    mem.search.return_value = {"results": []}
    with patch.object(mem0_store, "get_memory", return_value=mem):
        assert mem0_store.recall_profile_text("u1") is None


def test_all_helpers_noop_when_memory_unavailable():
    with patch.object(mem0_store, "get_memory", return_value=None):
        # Must not raise, and reads return empties.
        mem0_store.remember_conversation("u1", [{"role": "user", "content": "hi"}])
        mem0_store.remember_hitl("u1", "Hue", {"hotels": [{"id": "h", "name": "X", "preference": "must_have"}]}, None)
        assert mem0_store.recall("u1", "q") == []
        assert mem0_store.recall_profile_text("u1") is None


def test_parse_pg_rejects_non_postgres():
    assert mem0_store._parse_pg("sqlite:///data/x.db") is None
    pg = mem0_store._parse_pg("postgresql://bob:secret@db.host:6543/travel")
    assert pg == {"user": "bob", "password": "secret", "host": "db.host", "port": "6543", "dbname": "travel"}
