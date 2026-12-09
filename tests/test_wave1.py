"""
Comprehensive offline verification suite for JAMES Wave 1:
- Security guard across MCP & FastAPI /chat + Fernet AEAD & legacy XOR decryption
- Per-tenant locking, concurrent ID generation, LRU vector cache + revision tracking
- Observation lifecycle metadata, idempotency deduplication, valid_until expiry
- Hybrid skipped-message rule (drop pure filler, record borderline as eligible=False)
- Attribute-aware narrowed supersession (no cross-attribute wipes)
- Removal-cue false-positive fix, generic-token Jaccard fix, Candidate recall exclusion, shadow fast-promotion
"""

import base64
import concurrent.futures
import os
import shutil
import sys
import tempfile

TMP_MEM = tempfile.mkdtemp(prefix="james_wave1_test_")
os.environ["JAMES_MEMORY_PATH"] = TMP_MEM
os.environ["GROQ_API_KEY"] = ""
os.environ["DATABASE_URL"] = ""
os.environ["JAMES_SERVER_SECRET"] = "wave1_test_server_secret_key_for_fernet"
os.environ["JAMES_USER_ID"] = "wave1_main"

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from fastapi import HTTPException  # noqa: E402
import api  # noqa: E402
import mcp_server  # noqa: E402
import core.embeddings as emb  # noqa: E402
from core.candidate import ENABLE_FAST_EPISODE_PROMOTION  # noqa: E402
from core.retrieval import token_jaccard_similarity  # noqa: E402
from core.security import has_sensitive_data, redact_sensitive_text  # noqa: E402
from storage.db import (  # noqa: E402
    generate_id,
    get_tenant_revision,
    load_all_candidates,
    load_all_episodes,
    load_all_observations,
    load_decision_logbook,
    reset_current_user_id,
    set_current_user_id,
)
try:
    from storage.tenants import _decrypt_str, _encrypt_str, _get_machine_secret, _xor_crypt  # noqa: E402
    HAS_TENANTS = True
except ImportError:
    HAS_TENANTS = False


def _run_wave1_tests():
    # 1. Security & secret rejection across MCP + FastAPI /chat
    for bad in (
        "My key is sk-proj-abcdefghijklmnopqrstuvwxyz1234",
        "Token ghp_abcdefghijklmnopqrstuvwxyz123456",
        "DB postgres://admin:supersecret@db.example.com:5432/postgres",
    ):
        assert has_sensitive_data(bad), f"Expected sensitive match for {bad}"
        assert "[REDACTED]" in redact_sensitive_text(bad)

        r_mcp = mcp_server.james_remember(text=bad, topics=["secret"], entities=["Key"])
        assert r_mcp["status"] == "rejected", r_mcp

        try:
            api.chat(api.ChatRequest(message=bad))
            raise AssertionError("api.chat should reject sensitive input")
        except HTTPException as he:
            assert he.status_code == 400

    # 2. Fernet AEAD + legacy XOR backward compatibility (when remote multi-tenant registry is present)
    if HAS_TENANTS:
        secret_url = "postgresql://user:pass@db.example.com:5432/postgres?sslmode=require"
        enc = _encrypt_str(secret_url)
        assert enc.startswith("fernet:"), enc
        assert _decrypt_str(enc) == secret_url

        legacy_ct = base64.urlsafe_b64encode(_xor_crypt(secret_url.encode("utf-8"), _get_machine_secret())).decode("ascii")
        assert _decrypt_str(legacy_ct) == secret_url

    # 3. Removal cue false-positive fix & generic Jaccard non-fallback
    w_tools = mcp_server.james_remember(
        text="We should replace the collection of tools with a unified suite.",
        topics=["tooling"],
        entities=["Suite"],
        intent="decision",
    )
    assert not any("remove_entities" in w for w in w_tools.get("warnings", [])), w_tools

    w_person = mcp_server.james_remember(
        text="Pawan left the backend squad today.",
        topics=["backend"],
        entities=["BackendSquad"],
        intent="update",
        remove_entities=[],
    )
    assert any("remove_entities" in w for w in w_person.get("warnings", [])), w_person
    assert token_jaccard_similarity(["Smart Project"], ["Smart System"], ignore_generic_entities=True) == 0.0

    # 4. Concurrent ID generation safety under tenant lock
    tok_uid = set_current_user_id("wave1_conc")
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            ids = list(pool.map(lambda _: generate_id("obj"), range(20)))
        assert len(ids) == len(set(ids)) == 20, ids
    finally:
        reset_current_user_id(tok_uid)

    # 5. LRU vector cache bounded + revision counter sync
    emb._OBS_VECTOR_STORES.clear()
    for i in range(emb.MAX_CACHED_TENANTS + 5):
        t = set_current_user_id(f"lru_user_{i}")
        try:
            rev_before = get_tenant_revision()
            emb.store_observation_vector(obs_id="obj_001", text=f"sample memory {i}")
            assert get_tenant_revision() > rev_before
        finally:
            reset_current_user_id(t)
    assert len(emb._OBS_VECTOR_STORES) <= emb.MAX_CACHED_TENANTS

    # 6. Hybrid skipped-message rule + idempotency + valid_until + fast-promotion off
    tok_life = set_current_user_id("wave1_life")
    try:
        assert ENABLE_FAST_EPISODE_PROMOTION is False

        # Pure filler/read-only -> skipped (not stored)
        r_skip = mcp_server.james_remember(text="hi there", topics=[], entities=[], intent="none")
        assert r_skip["status"] == "skipped" and r_skip["obs_id"] is None

        # Borderline uncertain -> stored eligible=False, excluded from recall & candidates
        r_border = mcp_server.james_remember(
            text="Maybe I might explore Erlang next summer, not sure yet.",
            topics=["erlang", "languages"],
            entities=["Erlang"],
            intent="statement",
        )
        assert r_border["status"] == "recorded_ineligible"
        all_obs = load_all_observations()
        border_obs = next(o for o in all_obs if o["id"] == r_border["obs_id"])
        assert border_obs["metadata"]["eligible"] is False
        assert len(load_all_candidates()) == 0
        rec_border = mcp_server.james_recall(query="Erlang languages next summer")
        assert "Erlang" not in rec_border["context"], rec_border

        # Idempotency dedup with explicit idempotency_key
        r_d1 = mcp_server.james_remember(
            text="Always use uv for local Python packaging.",
            topics=["python", "uv"],
            entities=["uv"],
            intent="preference",
            idempotency_key="pref-uv-001",
        )
        r_d2 = mcp_server.james_remember(
            text="Always use uv for local Python packaging.",
            topics=["python", "uv"],
            entities=["uv"],
            intent="preference",
            idempotency_key="pref-uv-001",
        )
        assert r_d2["status"] == "idempotent_duplicate"
        assert r_d2["obs_id"] == r_d1["obs_id"]
        uv_obs = [o for o in load_all_observations() if o["id"] == r_d1["obs_id"]][0]
        assert uv_obs["metadata"]["confirmations"] == 2
        assert uv_obs["metadata"]["surface"] != ""

        # Expired vs active valid_until
        mcp_server.james_remember(
            text="Temporary Q1 discount code EXPIRED_XYZ on AcmeCloud.",
            topics=["acmecloud", "discount"],
            entities=["AcmeCloud"],
            intent="fact",
            valid_until="2020-01-01",
        )
        rec_exp = mcp_server.james_recall(query="EXPIRED_XYZ AcmeCloud discount")
        assert "EXPIRED_XYZ" not in rec_exp["context"], rec_exp["context"]

        # Candidate recall exclusion + shadow fast promotion telemetry
        logs = load_decision_logbook()
        assert any((l.get("shadow_fast_promotion") or {}).get("fast_promotion_enabled") is False for l in logs)

        # Narrowed attribute-aware supersession: budget stays active when deadline updates!
        mcp_server.james_remember(
            text="Orion satellite project kickoff with Maya and Leo.",
            topics=["orion", "aerospace"],
            entities=["Orion", "Maya", "Leo"],
            intent="goal",
        )
        r_budget = mcp_server.james_remember(
            text="Orion project budget is approved at 50000 USD.",
            topics=["orion", "aerospace"],
            entities=["Orion"],
            intent="fact",
        )
        r_dl1 = mcp_server.james_remember(
            text="Orion project launch deadline is Jan 15.",
            topics=["orion", "aerospace"],
            entities=["Orion"],
            intent="statement",
        )
        assert len(load_all_episodes()) >= 1
        r_dl2 = mcp_server.james_remember(
            text="Orion project launch deadline moved to Feb 20.",
            topics=["orion", "aerospace"],
            entities=["Orion"],
            intent="update",
        )
        assert r_dl1["obs_id"] in r_dl2["supersedes"], r_dl2
        assert r_budget["obs_id"] not in r_dl2["supersedes"], f"Budget should NOT be superseded by deadline update: {r_dl2}"

    finally:
        reset_current_user_id(tok_life)

    print("ALL_WAVE1_TESTS_PASSED")


if __name__ == "__main__":
    try:
        _run_wave1_tests()
    finally:
        shutil.rmtree(TMP_MEM, ignore_errors=True)
