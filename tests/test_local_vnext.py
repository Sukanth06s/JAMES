"""
Offline verification suite for Local JAMES (`main` branch):
Verifies Wave 1-3 core engine & FastAPI endpoints without MCP or Supabase Auth.
"""

import concurrent.futures
import os
import shutil
import sys
import tempfile

TMP_MEM = tempfile.mkdtemp(prefix="james_main_vnext_")
os.environ["JAMES_MEMORY_PATH"] = TMP_MEM
os.environ["GROQ_API_KEY"] = ""
os.environ["DATABASE_URL"] = ""

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from fastapi import HTTPException  # noqa: E402
import api  # noqa: E402
from core.candidate import CAND_CROSS_DOMAIN_CAP, ENABLE_FAST_EPISODE_PROMOTION, calculate_score, check_candidate_coherence, promote_candidate  # noqa: E402
from core.observation import create_observation  # noqa: E402
from core.processor import ingest_observation  # noqa: E402
from core.retrieval import format_retrieved_context_for_prompt, prepare_query, retrieve_context, token_jaccard_similarity, tokenize  # noqa: E402
from core.stable_memory import list_stable_memory, retrieve_stable_memory  # noqa: E402
from storage.db import (  # noqa: E402
    append_candidate,
    append_observation,
    clear_all_memory,
    generate_id,
    load_all_candidates,
    load_all_episodes,
    load_all_observations,
)


def _run_local_vnext_tests():
    # 1. Secret filter on FastAPI /chat
    try:
        api.chat(api.ChatRequest(message="Use key sk-proj-abcdefghijklmnopqrstuvwxyz1234"))
        raise AssertionError("api.chat should reject sensitive keys")
    except HTTPException as he:
        assert he.status_code == 400

    # 2. Thread-safe concurrent local ID generation
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        ids = list(pool.map(lambda _: generate_id("obj"), range(12)))
    assert len(ids) == len(set(ids)) == 12

    assert ENABLE_FAST_EPISODE_PROMOTION is False
    assert token_jaccard_similarity(["Smart Project"], ["Smart System"], ignore_generic_entities=True) == 0.0
    assert "kubernetes" in tokenize("Scaling k8s workers")

    # 3. Hybrid skipped-message rule + idempotency + valid_until expiry
    r_skip = ingest_observation(text="ok thanks", topics=[], entities=[], intent="none")
    assert r_skip["status"] == "skipped"

    r_unc = ingest_observation(
        text="Maybe I might try Elixir sometime, not sure.",
        topics=["elixir"],
        entities=["Elixir"],
        intent="statement",
    )
    assert r_unc["status"] == "recorded_ineligible"
    assert r_unc["observation"]["metadata"]["eligible"] is False

    r_exp = ingest_observation(
        text="Old promo EXPIRED_PROMO_99",
        topics=["promo"],
        entities=["Promo"],
        intent="fact",
        valid_until="2020-01-01",
    )
    assert r_exp["observation"]["metadata"]["valid_until"] == "2020-01-01"
    ctx_exp = format_retrieved_context_for_prompt(retrieve_context("EXPIRED_PROMO_99 Promo"))
    assert "EXPIRED_PROMO_99" not in ctx_exp and "Elixir" not in ctx_exp

    d1 = ingest_observation(text="Prefer uv for Python builds.", topics=["python"], entities=["uv"], intent="preference", idempotency_key="k-uv")
    d2 = ingest_observation(text="Prefer uv for Python builds.", topics=["python"], entities=["uv"], intent="preference", idempotency_key="k-uv")
    assert d2["status"] == "idempotent_duplicate" and d2["observation"]["id"] == d1["observation"]["id"]

    # 4. Coherence gate + Attribute-aware supersession + Stable Memory + REST episode ops
    for txt in (
        "Orion project kickoff with Maya and Leo.",
        "Orion budget is approved at 50000 USD.",
        "Orion project deadline is Jan 15.",
    ):
        ingest_observation(text=txt, topics=["orion", "aerospace"], entities=["Orion", "Maya", "Leo"], intent="statement")

    eps = api.get_episodes()
    assert len(eps) == 1
    ep_id = eps[0]["episode_id"]

    r_dl2 = ingest_observation(
        text="Orion project deadline moved to Feb 20.",
        topics=["orion", "aerospace"],
        entities=["Orion"],
        intent="update",
    )
    obs_list = load_all_observations()
    budget_obs = next(o for o in obs_list if "50000" in o["text"])
    dl1_obs = next(o for o in obs_list if "Jan 15" in o["text"])
    assert dl1_obs["id"] in r_dl2["supersedes"]
    assert budget_obs["id"] not in r_dl2["supersedes"]

    # Episode deadline resolves accurately in Episode retrieval (NOT polluted into User Model)
    pq = prepare_query("What is the Orion deadline?")
    ret_orion = format_retrieved_context_for_prompt(retrieve_context("What is the Orion deadline?", prepared_query=pq))
    assert "Feb 20" in ret_orion, ret_orion
    assert not any("Feb 20" in i["text"] for i in list_stable_memory())

    # Cross-project User Model preference ("Prefer uv for Python builds.") IS queryable via REST & Stable Memory
    pq_uv = prepare_query("Which tool should I use for Python builds?")
    sm_hits = retrieve_stable_memory(pq_uv["tokens"], pq_uv["vector"])
    assert any("uv" in h["text"].lower() for h in sm_hits), sm_hits
    assert api.get_stable_memory_endpoint()["count"] >= 1
    assert api.get_user_model_endpoint()["stats"]["global_rules"] >= 1

    # Split + Move endpoints
    split_out = api.split_episode_endpoint(
        api.SplitEpisodeRequest(episode_id=ep_id, obs_ids=[budget_obs["id"]], new_title="Orion Budget")
    )
    assert budget_obs["id"] in split_out["new_episode"]["related_observations"]
    mv_out = api.move_observation_endpoint(
        api.MoveObservationRequest(obs_id=budget_obs["id"], target_episode_id=ep_id)
    )
    assert budget_obs["id"] in mv_out["target_episode"]["related_observations"]

    # Delete observation cleans derived stable memory
    del_out = api.delete_observation_endpoint(r_dl2["observation"]["id"])
    assert del_out["status"] == "deleted"
    assert not any("Feb 20" in i["text"] for i in list_stable_memory())

    # Coherence check blocks disjoint candidate promotion
    o1 = create_observation("Watercolor paper pad", {"topics": ["watercolor"], "entities": ["Arches"], "intent": "statement"})
    o2 = create_observation("Nginx reverse proxy", {"topics": ["nginx"], "entities": ["Linux"], "intent": "statement"})
    o3 = create_observation("Golden retriever walk", {"topics": ["pets"], "entities": ["Dog"], "intent": "statement"})
    for o in (o1, o2, o3):
        append_observation(o)
    bad = {"candidate_id": "c_bad", "title": "bad", "status": "candidate", "topics": ["watercolor", "nginx", "pets"], "participants": ["Arches", "Linux", "Dog"], "summary": o1["text"], "related_observations": [o1["id"], o2["id"], o3["id"]], "created_at": o1["timestamp"], "last_updated": o3["timestamp"]}
    append_candidate(bad)
    ok_coh, _ = check_candidate_coherence([o1, o2, o3])
    assert ok_coh is False and promote_candidate(bad) is None
    assert calculate_score(o2, {"topics": ["watercolor"], "participants": ["Arches"], "summary": o1["text"]}) <= CAND_CROSS_DOMAIN_CAP

    # Local memory clear endpoint resets everything
    api.clear_memory_endpoint()
    assert len(load_all_observations()) == 0 and len(load_all_episodes()) == 0 and len(load_all_candidates()) == 0

    print("ALL_MAIN_LOCAL_VNEXT_TESTS_PASSED")


if __name__ == "__main__":
    try:
        _run_local_vnext_tests()
    finally:
        shutil.rmtree(TMP_MEM, ignore_errors=True)
