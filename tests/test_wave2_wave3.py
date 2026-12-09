"""
Comprehensive offline verification suite for JAMES Wave 2 + Wave 3:
- Wave 2 cross-domain candidate cap & promotion coherence validation
- Wave 2 Uvicorn ?token= access log redaction filter
- Wave 3 Canonical alias registry & retrieval normalization
- Wave 3 Evidence-gated Stable User Memory on user_profiles (derive, recall, supersede sync, forget)
- Wave 3 Episode/Stable management tools (merge, split, move, stable list/pin/forget/alias)
"""

import logging
import os
import shutil
import sys
import tempfile

TMP_MEM = tempfile.mkdtemp(prefix="james_wave23_test_")
os.environ["JAMES_MEMORY_PATH"] = TMP_MEM
os.environ["GROQ_API_KEY"] = ""
os.environ["DATABASE_URL"] = ""
os.environ["JAMES_USER_ID"] = "wave23_main"

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import mcp_server  # noqa: E402
from core.candidate import CAND_CROSS_DOMAIN_CAP, calculate_score, check_candidate_coherence, promote_candidate  # noqa: E402
from core.observation import create_observation  # noqa: E402
from core.retrieval import tokenize  # noqa: E402
from core.stable_memory import list_stable_memory  # noqa: E402
from storage.db import (  # noqa: E402
    append_candidate,
    append_episode,
    append_observation,
    load_all_candidates,
    load_all_episodes,
    load_all_observations,
    load_user_profile,
    reset_current_user_id,
    set_current_user_id,
)


def _run_wave23_tests():
    # 1. Wave 2 Uvicorn access log ?token= redaction filter (remote HTTP hosts only)
    if hasattr(mcp_server, "_RedactQueryTokenFilter"):
        rec = logging.LogRecord(
            name="uvicorn.access",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg='%s - "%s %s HTTP/%s" %d',
            args=("127.0.0.1", "POST", "/mcp?token=jm_super_secret_token_xyz&access_token=abc123", "1.1", 200),
            exc_info=None,
        )
        flt = mcp_server._RedactQueryTokenFilter()
        assert flt.filter(rec) is True
        rendered = rec.getMessage()
        assert "jm_super_secret_token_xyz" not in rendered and "abc123" not in rendered
        assert "token=[REDACTED]" in rendered and "access_token=[REDACTED]" in rendered

    # 2. Wave 2 cross-domain candidate cap & coherence gate
    t_w2 = set_current_user_id("wave2_coherence")
    try:
        cand = {
            "candidate_id": "cand_900",
            "title": "cooking / sourdough",
            "status": "candidate",
            "topics": ["cooking", "sourdough"],
            "participants": ["KitchenAid"],
            "summary": "Baking artisan sourdough loaves every weekend.",
            "related_observations": [],
        }
        unrelated_obs = {
            "id": "obj_900",
            "text": "Configuring Kubernetes horizontal pod autoscaler metrics.",
            "timestamp": "2026-12-08 10:00:00",
            "topics": ["kubernetes", "devops"],
            "entities": ["GKE"],
            "intent": "statement",
            "metadata": {},
        }
        cross_score = calculate_score(unrelated_obs, cand)
        assert cross_score <= CAND_CROSS_DOMAIN_CAP, f"Expected <= {CAND_CROSS_DOMAIN_CAP}, got {cross_score}"

        # Create 3 completely disjoint random observations and force them into a candidate
        o1 = create_observation("Bought watercolor paint brushes at the art store.", {"topics": ["watercolor"], "entities": ["Winsor"], "intent": "statement"})
        o2 = create_observation("Configured Nginx gzip compression buffers for Linux.", {"topics": ["nginx"], "entities": ["Ubuntu"], "intent": "statement"})
        o3 = create_observation("Fed the neighborhood golden retriever near the park.", {"topics": ["pets"], "entities": ["GoldenRetriever"], "intent": "statement"})
        for o in (o1, o2, o3):
            append_observation(o)
        bad_cand = {
            "candidate_id": "cand_incoherent",
            "title": "mixed",
            "status": "candidate",
            "topics": ["watercolor", "nginx", "pets"],
            "participants": ["Winsor", "Ubuntu", "GoldenRetriever"],
            "summary": o1["text"],
            "related_observations": [o1["id"], o2["id"], o3["id"]],
            "created_at": o1["timestamp"],
            "last_updated": o3["timestamp"],
        }
        append_candidate(bad_cand)
        ok_coh, coh_val = check_candidate_coherence([o1, o2, o3])
        assert ok_coh is False, f"Disjoint observations should fail coherence check (coh={coh_val})"
        assert promote_candidate(bad_cand) is None
        assert any(c["candidate_id"] == "cand_incoherent" for c in load_all_candidates())
    finally:
        reset_current_user_id(t_w2)

    # 3. Wave 3 Canonical aliases & Stable Memory lifecycle (derive, recall, supersede, forget)
    t_w3 = set_current_user_id("wave3_stable")
    try:
        assert "kubernetes" in tokenize("Deploying service on k8s cluster")
        assert "postgres" in tokenize("Using pg for vector storage")

        res_alias = mcp_server.james_stable_memory(action="alias", alias_from="j2", alias_to="james_v2")
        assert res_alias["status"] == "alias_saved"
        assert "james_v2" in tokenize("Updating j2 deployment")

        # Uncertain note MUST NOT enter Stable Memory
        r_unc = mcp_server.james_remember(
            text="Maybe I will try Deno instead of Node, not sure yet.",
            topics=["runtime"],
            entities=["Deno"],
            intent="statement",
        )
        assert r_unc["status"] == "recorded_ineligible"
        assert not any("Deno" in x.get("text", "") for x in list_stable_memory())

        # Explicit preference DOES enter Stable Memory while still starting in Candidate layer (no 1-obs Episode)
        r_pref = mcp_server.james_remember(
            text="Remember that I always prefer PostgreSQL over MySQL for backend services.",
            topics=["database", "architecture"],
            entities=["PostgreSQL"],
            intent="preference",
            attribute="stack",
        )
        assert r_pref["status"] == "candidate"
        assert len(load_all_episodes()) == 0
        stable_now = list_stable_memory()
        assert any("PostgreSQL" in item["text"] for item in stable_now), stable_now
        prof = load_user_profile()
        assert any("PostgreSQL" in p for p in prof.get("preferences", [])), prof

        # Recall surfaces Stable User Memory even while observation is still in Candidate
        rec_pref = mcp_server.james_recall(query="Should we use PostgreSQL or MySQL?")
        assert "Stable User Memory" in rec_pref["context"] and "PostgreSQL" in rec_pref["context"], rec_pref
        assert len(rec_pref["stable_memory"]) >= 1

        # Forget removes backing derived Stable Memory entry cleanly
        mcp_server.james_forget(obs_id=r_pref["obs_id"])
        assert not any("PostgreSQL" in item["text"] for item in list_stable_memory())

        # Pin / list / forget directly via james_stable_memory
        pin_res = mcp_server.james_stable_memory(
            action="pin",
            text="Primary production timezone is Asia/Kolkata (IST).",
            category="fact",
            entities=["Asia/Kolkata"],
            attribute="timezone",
        )
        assert pin_res["status"] == "pinned"
        pinned_id = pin_res["item"]["id"]
        assert any(i["id"] == pinned_id for i in mcp_server.james_stable_memory(action="list")["items"])
        assert mcp_server.james_stable_memory(action="forget", item_id=pinned_id)["status"] == "deleted"

        # 4. Episode management tools: merge, split, move + supersession sync
        for txt in (
            "Atlas API service uses FastAPI and Python.",
            "Atlas API service deadline is March 10.",
            "Atlas API team consists of Arjun and Meera.",
        ):
            mcp_server.james_remember(text=txt, topics=["atlas", "api"], entities=["Atlas", "Arjun", "Meera"])

        # Seed a second episode manually to test merge/split cleanly
        eps = load_all_episodes()
        assert len(eps) == 1
        ep1 = eps[0]

        extra_obs = create_observation(
            "Solaris mobile frontend uses React Native.",
            {"topics": ["solaris", "mobile"], "entities": ["Solaris", "ReactNative"], "intent": "statement"},
        )
        append_observation(extra_obs)
        ep2 = {
            "episode_id": "ep_merge_src",
            "title": "solaris / mobile",
            "status": "active",
            "topics": ["solaris", "mobile"],
            "participants": ["Solaris", "ReactNative"],
            "related_observations": [extra_obs["id"]],
            "created_at": extra_obs["timestamp"],
            "last_updated": extra_obs["timestamp"],
            "metadata": {"summary": extra_obs["text"], "past_participants": ["OldContractor"]},
        }
        append_episode(ep2)

        # Merge ep2 -> ep1
        m_res = mcp_server.james_merge_episodes(target_episode_id=ep1["episode_id"], source_episode_id="ep_merge_src")
        assert m_res["status"] == "merged"
        assert extra_obs["id"] in m_res["episode"]["related_observations"]
        assert "OldContractor" in m_res["episode"]["metadata"].get("past_participants", [])

        # Split Solaris observation back out into its own episode
        s_res = mcp_server.james_split_episode(
            episode_id=ep1["episode_id"],
            obs_ids=[extra_obs["id"]],
            new_title="solaris / mobile",
        )
        assert s_res["status"] == "split"
        assert extra_obs["id"] not in s_res["source_episode"]["related_observations"]
        assert extra_obs["id"] in s_res["new_episode"]["related_observations"]

        # Move Solaris observation back via james_move_observation
        mv_res = mcp_server.james_move_observation(obs_id=extra_obs["id"], target_episode_id=ep1["episode_id"])
        assert mv_res["status"] == "moved"
        assert extra_obs["id"] in mv_res["target_episode"]["related_observations"]

        # Update deadline -> supersedes old deadline observation AND updates Stable Memory
        dl_old = mcp_server.james_remember(
            text="Atlas API release deadline is April 1.",
            topics=["atlas", "api"],
            entities=["Atlas"],
            intent="update",
        )
        dl_new = mcp_server.james_remember(
            text="Atlas API release deadline is May 5.",
            topics=["atlas", "api"],
            entities=["Atlas"],
            intent="update",
        )
        assert dl_old["obs_id"] in dl_new["supersedes"], dl_new
        active_sm = list_stable_memory()
        assert any("May 5" in i["text"] for i in active_sm)
        assert not any("April 1" in i["text"] for i in active_sm)

        # 5. Tenant-scoped james_reset_memory safety & cross-tenant isolation
        other_tok = set_current_user_id("wave3_other_tenant")
        try:
            mcp_server.james_remember(text="Other user keeps this secret note.", topics=["other"], entities=["KeepMe"])
            assert len(load_all_observations()) == 1
        finally:
            reset_current_user_id(other_tok)

        refused = mcp_server.james_reset_memory()
        assert refused["status"] == "confirmation_required"
        assert len(load_all_observations()) > 0

        wiped = mcp_server.james_reset_memory(confirm="RESET ALL MEMORY")
        assert wiped["status"] == "reset"
        assert len(load_all_observations()) == 0
        assert len(load_all_episodes()) == 0
        assert len(load_all_candidates()) == 0
        assert len(list_stable_memory()) == 0

        other_tok2 = set_current_user_id("wave3_other_tenant")
        try:
            assert len(load_all_observations()) == 1
        finally:
            reset_current_user_id(other_tok2)

    finally:
        reset_current_user_id(t_w3)

    print("ALL_WAVE2_WAVE3_TESTS_PASSED")


if __name__ == "__main__":
    try:
        _run_wave23_tests()
    finally:
        shutil.rmtree(TMP_MEM, ignore_errors=True)
