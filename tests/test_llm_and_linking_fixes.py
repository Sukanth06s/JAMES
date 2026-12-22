"""
Regression suite covering all 10 LLM-phase and memory-linking bugs fixed on `main`.
Run directly with:
    python tests/test_llm_and_linking_fixes.py
"""

import os
import sys
import tempfile
from unittest.mock import patch

TMP_MEM = tempfile.mkdtemp(prefix="james_regression_10_")
os.environ["JAMES_MEMORY_PATH"] = TMP_MEM
os.environ["GROQ_API_KEY"] = ""
os.environ["DATABASE_URL"] = ""

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.candidate import create_candidate, process_observation  # noqa: E402
from core.episode import (  # noqa: E402
    create_episode,
    merge_episodes,
    move_observation_to_episode,
)
from core.observation import create_observation  # noqa: E402
from core.processor import confirm_ambiguous_match, process_input  # noqa: E402
from llm.extractor import Extractor, _normalize_extracted, _parse_json_object  # noqa: E402
from llm.prompts import build_prompt  # noqa: E402
from storage.db import (  # noqa: E402
    append_episode,
    append_observation,
    load_all_episodes,
    update_candidate,
)


def _mk_obs(text: str, topics: list[str], entities: list[str], intent: str = "statement") -> dict:
    return create_observation(text, {"topics": topics, "entities": entities, "intent": intent})


def run_all_tests() -> None:
    # ── LLM Phase Bug 1: Malformed JSON / fences / think tags / trailing commas ──
    raw_messy = (
        "<think>internal reasoning</think>\n"
        "```json\n"
        '{"topics": ["Robotics", "Drones", "a", "b", "c", "extra"], '
        '"entities": ["Maya", "maya"], "intent": "inquiring/debugging", '
        '"attribute": "Stack", "contains_new_fact": true,}\n'
        "```\n"
        "Hope that helps!"
    )
    parsed = _parse_json_object(raw_messy)
    norm = _normalize_extracted(parsed, include_response=True)
    assert norm["topics"] == ["robotics", "drones", "a", "b", "c"], norm
    assert norm["entities"] == ["Maya"], norm
    assert norm["intent"] == "inquiring" and norm["attribute"] == "stack", norm
    assert norm["contains_new_fact"] is True, norm

    # ── LLM Phase Bug 1b: Retry succeeds on second attempt; failure surfaces status='error' ──
    ext = Extractor()
    calls = {"n": 0}

    def _flaky_groq(prompt, model_name, reasoning_effort, max_tokens=1024):
        calls["n"] += 1
        if calls["n"] == 1:
            return "not valid json at all", {"verified": False, "error": None}
        return '{"topics":["skybridge"],"entities":["Maya"],"intent":"fact","response":"Got it"}', {
            "verified": True,
            "error": None,
        }

    with patch.object(ext, "_call_groq", side_effect=_flaky_groq):
        retried = ext.extract("SkyBridge test", model_tier="balanced", llm_provider="groq")
    assert calls["n"] == 2 and retried["response"] == "Got it", retried

    res_err = process_input(
        "hello",
        pre_extracted={"extraction_failed": True, "error": "Invalid JSON", "response": "Sorry, error"},
    )
    assert res_err["status"] == "error", res_err

    # ── LLM Phase Bug 2: Full Wave 1-3 schema in build_prompt() ──
    p_full = build_prompt("deadline moved to May 20", include_response=True)
    for key in ('"attribute"', '"valid_until"', '"eligible"', '"contains_new_fact"', '"update"'):
        assert key in p_full, f"Missing {key} in build_prompt()"

    # ── LLM Phase Bug 3: Hybrid question with new fact is NOT falsely skipped ──
    res_hybrid = process_input(
        "Can you help me debug my SkyBridge drone with Maya?",
        pre_extracted={
            "topics": ["skybridge", "drones"],
            "entities": ["SkyBridge", "Maya"],
            "intent": "inquiring",
            "contains_new_fact": True,
            "summary": "Debugging SkyBridge drone with Maya",
        },
    )
    assert res_hybrid["status"] != "skipped" and res_hybrid["observation"] is not None, res_hybrid

    res_pure_lookup = process_input(
        "What is the SkyBridge deadline?",
        pre_extracted={
            "topics": ["skybridge"],
            "entities": ["SkyBridge"],
            "intent": "inquiring",
            "contains_new_fact": False,
        },
    )
    assert res_pure_lookup["status"] == "skipped", res_pure_lookup

    # ── LLM Phase Bug 4: Bounded, XML-delimited conversation & retrieved context ──
    long_conv = [{"role": "user", "content": "x" * 1000} for _ in range(15)]
    p_bounded = build_prompt("hi", conversation=long_conv, retrieved_info="r" * 5000)
    assert "<conversation>" in p_bounded and "<retrieved_memory>" in p_bounded and "<user_message>" in p_bounded
    assert len(p_bounded) < 9500, len(p_bounded)

    # ── LLM Phase Bug 5: Extraction-only mode omits duplicate response generation ──
    p_extract_only = build_prompt("hi", include_response=False)
    assert "Extraction-Only Mode" in p_extract_only and '"response": ""' not in p_extract_only

    # ── LLM Phase Bug 6: Generalized non-student persona ──
    assert "engineering students" not in p_full

    # ── Memory-Linking Bug 7: Deferred promotion in process_observation() ──
    o1 = _mk_obs("Baking sourdough bread at home", ["baking"], ["Sourdough"])
    o2 = _mk_obs("Quantum entanglement equations study", ["physics"], ["Qubit"])
    o3 = _mk_obs("Watercolor painting landscapes", ["art"], ["Watercolor"])
    for o in (o1, o2, o3):
        append_observation(o)

    cand = create_candidate(o1)
    cand["related_observations"].append(o2["id"])
    update_candidate(cand)
    with patch("core.candidate.find_matching_candidate", return_value=cand):
        cand_res = process_observation(o3)
    assert cand_res["status"] == "candidate" and cand_res["candidate"] is not None and cand_res["episode"] is None

    # ── Memory-Linking Bug 8: Deferred promotion in confirm_ambiguous_match() ──
    o4 = _mk_obs("Origami paper crane folding", ["crafts"], ["Origami"])
    append_observation(o4)
    confirm_res = confirm_ambiguous_match(o4["id"], target_candidate_id=cand["candidate_id"])
    assert confirm_res["status"] == "candidate" and confirm_res["candidate"] is not None and confirm_res["episode"] is None

    # ── Memory-Linking Bug 9: merge_episodes() must not resurrect target past_participants ──
    oa = _mk_obs("IndiGo project with Pawan", ["indigo"], ["IndiGo", "Pawan"])
    oc = _mk_obs("IndiGo dashboard with Suraj", ["indigo"], ["IndiGo", "Suraj"])
    append_observation(oa)
    append_observation(oc)
    ep_t = create_episode(oa)
    ep_t["participants"] = ["IndiGo", "Pawan"]
    ep_t["metadata"]["past_participants"] = ["Suraj"]
    ep_s = create_episode(oc)
    append_episode(ep_t)
    append_episode(ep_s)
    merged = merge_episodes(ep_t["episode_id"], ep_s["episode_id"])
    assert "Suraj" not in merged["participants"], merged["participants"]
    assert "Suraj" in merged["metadata"]["past_participants"], merged["metadata"]

    # ── Memory-Linking Bug 10: move_observation_to_episode() rebuilds source episode ──
    od = _mk_obs("Robotics servo calibration", ["robotics"], ["Arduino"])
    oe = _mk_obs("Piano chord practice", ["music"], ["Yamaha"])
    append_observation(od)
    append_observation(oe)
    ep_src = create_episode(od)
    ep_src["related_observations"].append(oe["id"])
    ep_src["topics"] = ["robotics", "music"]
    ep_src["participants"] = ["Arduino", "Yamaha"]
    ep_dst = create_episode(oa)
    append_episode(ep_src)
    append_episode(ep_dst)
    move_observation_to_episode(oe["id"], ep_dst["episode_id"])
    src_after = {e["episode_id"]: e for e in load_all_episodes()}[ep_src["episode_id"]]
    assert "music" not in src_after["topics"], src_after["topics"]
    assert "Yamaha" not in src_after["participants"], src_after["participants"]

    print("ALL_10_REGRESSION_TESTS_PASSED")


if __name__ == "__main__":
    run_all_tests()
