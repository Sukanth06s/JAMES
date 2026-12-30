"""
Regression tests for context-aware multi-turn retrieval, temporal/superseded history
expansion, spec/value update supersession, Stable Memory AUDN diffing, conversational
disambiguation filtering, and prompt Truth Hierarchy.

Runs completely inside an isolated temp JAMES_MEMORY_PATH directory.
"""

import os
import shutil
import sys
import tempfile

TMP_MEM = tempfile.mkdtemp(prefix="james_ctx_super_")
os.environ["JAMES_MEMORY_PATH"] = TMP_MEM
os.environ["GROQ_API_KEY"] = ""
os.environ["DATABASE_URL"] = ""

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.processor import ingest_observation, process_input  # noqa: E402
from core.retrieval import (  # noqa: E402
    format_retrieved_context_for_prompt,
    prepare_query,
    retrieve_context,
    wants_history_context,
)
from core.stable_memory import list_stable_memory, retrieve_stable_memory  # noqa: E402
from llm.prompts import build_prompt  # noqa: E402
from storage.db import load_all_episodes, load_all_observations  # noqa: E402


def _seed_shoplifting_episode() -> tuple[dict, dict, dict, dict]:
    r1 = ingest_observation(
        text="we have to create a visual analyser for the stores to prevent shop-lifting using cctv camera and opencv technology.",
        topics=["security", "computer vision", "surveillance"],
        entities=["cctv cameras", "opencv", "neural network"],
        intent="planning",
        attribute="stack",
        stable_fact="User wants to build a visual analyser for stores to prevent shoplifting using CCTV cameras and OpenCV technology.",
        stable_action="add",
    )
    r2 = ingest_observation(
        text="lets go with the following features: 4k resolution, 60fps, streaming over ethernet cables, and ir sensitivity sensors",
        topics=["cctv", "camera", "shoplifting", "opencv"],
        entities=[],
        intent="preference",
        attribute="preference",
        stable_fact="User prefers 4k resolution, 60fps, ethernet streaming, and IR sensors for cameras",
        stable_action="add",
    )
    # Force intent="update" + attribute="resolution" vs r2's attribute="preference" (reproduces real mismatch)
    r3 = ingest_observation(
        text="change the requirement for the camera to be 1080p and not 4k res",
        topics=["cctv", "camera", "shoplifting", "opencv"],
        entities=[],
        intent="update",
        attribute="resolution",
        stable_fact="User prefers 1080p resolution, 60fps, ethernet streaming, and IR sensors for cameras",
        stable_action="update",
    )
    # Also seed an unrelated Eyantra episode to verify topic-switch isolation
    r_ey = ingest_observation(
        text="sri charan has finished task 4A and the deadline for eyantra task 4 is May 20",
        topics=["eyantra", "deadline"],
        entities=["Sri Charan", "eyantra"],
        intent="update",
        attribute="deadline",
    )
    assert r3["status"] == "promoted" and r3["episode"] is not None, r3
    return r1["observation"], r2["observation"], r3["observation"], r3["episode"]


def _test_supersession_and_stable_audn(obs_4k: dict, obs_1080p: dict, ep: dict) -> None:
    obs_by_id = {o["id"]: o for o in load_all_observations()}
    assert obs_by_id[obs_4k["id"]]["metadata"]["status"] == "superseded", (
        "4k preference observation must be superseded by 1080p update despite preference vs resolution attribute naming"
    )
    assert obs_by_id[obs_4k["id"]]["metadata"]["superseded_by"] == obs_1080p["id"]
    assert obs_by_id[obs_1080p["id"]]["metadata"]["status"] == "active"

    # Project camera specs must live strictly inside Episode memory — NEVER pollute global User Model!
    active_sm = list_stable_memory(include_inactive=False)
    all_sm = list_stable_memory(include_inactive=True)
    assert not any("1080p" in (s.get("text") or "").lower() or "4k" in (s.get("text") or "").lower() for s in all_sm), (
        f"Project camera specs leaked into global User Model: {all_sm}"
    )

    # Verify Stable Memory AUDN still cleanly supersedes cross-project global rules despite high cosine similarity
    ingest_observation(
        text="Always use 4 spaces indentation across all my Python projects.",
        topics=["python", "style"],
        entities=["Python"],
        intent="preference",
        attribute="preference",
    )
    ingest_observation(
        text="Changed global preference: always use 2 spaces indentation across all my Python projects.",
        topics=["python", "style"],
        entities=["Python"],
        intent="update",
        attribute="preference",
    )
    all_global = list_stable_memory(include_inactive=True)
    active_global = list_stable_memory(include_inactive=False)
    indent_active = [s for s in active_global if "indentation" in s["text"].lower()]
    indent_super = [s for s in all_global if s.get("status") == "superseded" and "4 spaces" in s["text"].lower()]
    assert len(indent_active) == 1 and "2 spaces" in indent_active[0]["text"].lower(), indent_active
    assert len(indent_super) >= 1, f"Expected historical 4-spaces rule in superseded User Model history: {all_global}"

    # Verify unrelated budget vs deadline distinction remains strict (no over-supersession)
    ingest_observation(
        text="Orion project kickoff with Maya.",
        topics=["orion", "aerospace"],
        entities=["Orion", "Maya"],
        intent="statement",
    )
    ingest_observation(
        text="Orion budget is approved at 50000 USD.",
        topics=["orion", "aerospace"],
        entities=["Orion"],
        intent="statement",
        attribute="budget",
    )
    r_dl = ingest_observation(
        text="Orion deadline moved to June 15.",
        topics=["orion", "aerospace"],
        entities=["Orion"],
        intent="update",
        attribute="deadline",
    )
    obs_all = load_all_observations()
    budget_o = next(o for o in obs_all if "50000 USD" in o["text"])
    assert budget_o["id"] not in r_dl["supersedes"], "Budget must never be superseded by a deadline update"


def _test_multiturn_retrieval_and_history_mode(obs_4k: dict, obs_1080p: dict, ep: dict) -> None:
    # Exact reproduction of screenshots:
    # Turn 1 establishes thread, Turn 2 is 12 words with "its" + "res", Turn 3 is "check the memory again"
    conv_turn2 = [
        {"role": "user", "content": "what is the camera res req for my shop-lifting prevention system"},
        {"role": "assistant", "content": "The camera resolution requirement for your shop-lifting prevention system is 1080p."},
    ]
    q2 = "what was the earlier res and why was the reason for its replacement"
    assert wants_history_context(q2, conv_turn2) is True
    pq2 = prepare_query(q2, conversation=conv_turn2)
    ret2 = retrieve_context(q2, conversation=conv_turn2, prepared_query=pq2, include_history=True)
    assert any(e["episode_id"] == ep["episode_id"] for e in ret2), f"Turn 2 missed {ep['episode_id']}: {ret2}"
    ep_hit2 = next(e for e in ret2 if e["episode_id"] == ep["episode_id"])
    hit_ids2 = {o["id"] for o in ep_hit2["observations"]}
    assert obs_4k["id"] in hit_ids2 and obs_1080p["id"] in hit_ids2, hit_ids2

    sm2 = retrieve_stable_memory(pq2["tokens"], pq2["vector"], top_k=4, include_history=True)
    fmt2 = format_retrieved_context_for_prompt(ret2, include_history=True, stable_items=sm2)
    assert "Superseded History" in fmt2 and f"SUPERSEDED by {obs_1080p['id']}" in fmt2, fmt2
    assert "4k resolution" in fmt2.lower() and "1080p" in fmt2.lower(), fmt2

    # Turn 3: meta retry even AFTER a poisoned assistant reply ("The earlier camera resolution was 720p.")
    conv_turn3 = conv_turn2 + [
        {"role": "user", "content": q2},
        {"role": "assistant", "content": "The earlier camera resolution was 720p."},
    ]
    q3 = "check the memory again"
    assert wants_history_context(q3, conv_turn3) is True
    pq3 = prepare_query(q3, conversation=conv_turn3)
    assert "720p" not in pq3["text"].lower(), "Assistant hallucinations must NEVER enter retrieval query!"
    ret3 = retrieve_context(q3, conversation=conv_turn3, prepared_query=pq3, include_history=True)
    assert any(e["episode_id"] == ep["episode_id"] for e in ret3), f"Meta retry missed episode: {ret3}"

    # Topic-switch guard: switching to eyantra with pronoun/cue must NOT bleed shoplifting
    q_switch = "now check this eyantra deadline again"
    ret_switch = retrieve_context(q_switch, conversation=conv_turn3)
    assert any("eyantra" in (e.get("title") or "").lower() for e in ret_switch) or any(
        any("eyantra" in (o.get("text") or "").lower() for o in e.get("observations", []))
        for e in ret_switch
    ), ret_switch

    # Standalone unrelated topic after shoplifting must NOT trigger shoplifting retrieval
    ret_pasta = retrieve_context("How do I make homemade tomato pasta?", conversation=conv_turn3)
    assert ret_pasta == [], f"Standalone pasta query leaked shoplifting context: {ret_pasta}"

    # Turn-chain continuity & partial-supersession multi-spec recovery (the ethernet transfer bug):
    # obj_008 contains 4 specs (4k, 60fps, ethernet streaming, IR sensors); obj_009 replaced ONLY 4k -> 1080p.
    # Unreplaced details ("ethernet", "IR sensors") MUST remain visible & searchable across follow-ups!
    req_conv = []
    q_reqs = "give me the requirements for the shop-lifting system we discussed"
    ret_reqs = retrieve_context(q_reqs, conversation=req_conv)
    fmt_reqs = format_retrieved_context_for_prompt(
        ret_reqs,
        include_history=False,
        stable_items=retrieve_stable_memory(
            prepare_query(q_reqs)["tokens"],
            prepare_query(q_reqs)["vector"],
            top_k=6,
            boost_episode_ids={ep["episode_id"]},
            boost_obs_ids={obs_4k["id"], obs_1080p["id"]},
        ),
    )
    assert "ethernet" in fmt_reqs.lower() and "1080p" in fmt_reqs.lower(), fmt_reqs

    req_conv += [{"role": "user", "content": q_reqs}, {"role": "assistant", "content": "1080p, CCTV, OpenCV."}]
    q_transfer = "how weere we planning to transfer the data"
    pq_tr = prepare_query(q_transfer, conversation=req_conv)
    ret_tr = retrieve_context(q_transfer, conversation=req_conv, prepared_query=pq_tr)
    assert any(e["episode_id"] == ep["episode_id"] for e in ret_tr), f"Missed ep on data transfer query: {ret_tr}"
    fmt_tr = format_retrieved_context_for_prompt(
        ret_tr,
        stable_items=retrieve_stable_memory(
            pq_tr["tokens"], pq_tr["vector"], top_k=6, boost_episode_ids={e["episode_id"] for e in ret_tr}
        ),
    )
    assert "ethernet" in fmt_tr.lower(), fmt_tr

    req_conv += [{"role": "user", "content": q_transfer}, {"role": "assistant", "content": "Not sure."}]
    q_eth = "did I not tell transfer data over ethernet ?"
    pq_eth = prepare_query(q_eth, conversation=req_conv)
    ret_eth = retrieve_context(q_eth, conversation=req_conv, prepared_query=pq_eth)
    assert any(e["episode_id"] == ep["episode_id"] for e in ret_eth), f"Missed ep on ethernet query: {ret_eth}"
    fmt_eth = format_retrieved_context_for_prompt(ret_eth)
    assert "ethernet" in fmt_eth.lower(), f"Missed ethernet in episode retrieval: {fmt_eth}"
    assert not any("1080p" in (s.get("text") or "").lower() or "ethernet" in (s.get("text") or "").lower() for s in list_stable_memory(include_inactive=True)), (
        "Project hardware specs (1080p/ethernet) should live inside Episode memory, not leak into global User Model"
    )

    req_conv += [{"role": "user", "content": q_eth}, {"role": "assistant", "content": "Yes, Ethernet."}]
    q_why = "then why didnt u tell that"
    pq_why = prepare_query(q_why, conversation=req_conv)
    ret_why = retrieve_context(q_why, conversation=req_conv, prepared_query=pq_why)
    assert any(e["episode_id"] == ep["episode_id"] for e in ret_why), (
        f"Lost episode topic anchor across 3 follow-up turns: {pq_why['text']}"
    )


def _test_clarification_anti_pollution_and_prompt(ep: dict) -> None:
    res_clar = process_input(
        "I meant for my shop-lifting system",
        conversation=[{"role": "user", "content": "check the memory again"}],
        pre_extracted={
            "topics": ["shoplifting", "camera resolution"],
            "entities": [],
            "intent": "fact",
            "summary": "User confirms clarification for shop-lifting system.",
            "response": "Got it.",
            "contains_new_fact": False,
        },
    )
    assert res_clar["status"] == "matched"
    assert not any("i meant" in (s.get("text") or "").lower() for s in list_stable_memory(include_inactive=True)), (
        "Conversational disambiguation must not be promoted into Stable Memory"
    )

    # Wait: even if a weak model mislabels a pure WH-question as intent="fact" + attribute="resolution",
    # it must still be skipped as read-only and never supersede the active 1080p observation!
    from unittest.mock import patch
    from llm.extractor import Extractor

    fake_weak_extract = {
        "topics": ["cctv", "camera resolution"],
        "entities": ["cctv cameras"],
        "remove_entities": [],
        "intent": "fact",
        "attribute": "resolution",
        "valid_until": None,
        "eligible": True,
        "contains_new_fact": False,
        "stable_fact": "",
        "stable_action": "none",
        "summary": "",
        "takeaway": "",
        "response": "1080p.",
        "model_receipt": {"tier": "fast", "served_model": "mock-20b", "verified": True},
    }
    with patch.object(Extractor, "extract", return_value=fake_weak_extract):
        res_wh = process_input(
            "what is the camera res req for my shop-lifting prevention system",
            conversation=[],
            model_tier="fast",
        )
    assert res_wh["status"] == "skipped" and res_wh["observation"] is None, res_wh

    # Check prompt truth hierarchy & bounded size
    prompt = build_prompt(
        "check the memory again",
        conversation=[
            {"role": "user", "content": "what was the earlier res?"},
            {"role": "assistant", "content": "The earlier camera resolution was 720p."},
        ],
        retrieved_info="Episode: shoplifting",
    )
    assert "NOT memory proof" in prompt
    assert "Truth Hierarchy" in prompt
    assert "NEVER treat prior Assistant replies" in prompt


def run_all() -> None:
    obs_intro, obs_4k, obs_1080p, ep = _seed_shoplifting_episode()
    _test_supersession_and_stable_audn(obs_4k, obs_1080p, ep)
    _test_multiturn_retrieval_and_history_mode(obs_4k, obs_1080p, ep)
    _test_clarification_anti_pollution_and_prompt(ep)
    print("ALL_CONTEXT_AND_SUPERSESSION_TESTS_PASSED")


if __name__ == "__main__":
    try:
        run_all()
    finally:
        shutil.rmtree(TMP_MEM, ignore_errors=True)
