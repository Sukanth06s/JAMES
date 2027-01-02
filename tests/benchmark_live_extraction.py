"""
tests/benchmark_live_extraction.py
----------------------------------
Opt-in live-LLM evaluation suite checking real Groq / Gemini extraction,
retrieval topic-switch isolation, User Model boundaries, and end-to-end
pipeline accuracy against messy natural-language turns.

Run manually with:
    python -m tests.benchmark_live_extraction --provider groq --tier fast
    python -m tests.benchmark_live_extraction --provider gemini
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def _norm_words(val: str) -> str:
    return " ".join(str(val or "").strip().lower().split())


def run_benchmark(provider: str = "groq", tier: str = "fast") -> tuple[int, int]:
    tmp_mem = tempfile.mkdtemp(prefix="james_live_eval_")
    os.environ["JAMES_MEMORY_PATH"] = tmp_mem
    os.environ["DATABASE_URL"] = ""

    from dotenv import load_dotenv
    load_dotenv()

    from core.embeddings import reset_in_memory_vectors
    from core.processor import process_input
    from core.retrieval import is_inquiry_intent, prepare_query, wants_history_context
    from core.stable_memory import get_user_model, invalidate_stable_vector_cache
    from llm.extractor import Extractor
    from storage.db import clear_all_memory

    clear_all_memory()
    reset_in_memory_vectors()
    invalidate_stable_vector_cache()

    ext = Extractor()
    results: list[tuple[str, bool, str]] = []

    def check(name: str, ok: bool, detail: str) -> None:
        results.append((name, bool(ok), detail))
        tag = "PASS" if ok else "FAIL"
        print(f"  [{tag}] {name:<54} | {detail}")

    try:
        # 1. Pure User Identity (must stay out of Waiting Groups and populate identity)
        r1 = process_input(
            "My name is Sukanth and I live in Chennai",
            llm_provider=provider,
            model_tier=tier,
        )
        um = get_user_model()
        id_ok = (
            "sukanth" in _norm_words(um["identity"].get("name", ""))
            and "chennai" in _norm_words(um["identity"].get("location", ""))
        )
        check("LIVE-01 Identity name+location captured", id_ok, f"identity={um['identity']}")

        # 2. Casual emotional feeling must NOT pollute identity.role
        r2 = process_input(
            "I am a little confused about how CORS headers work in FastAPI",
            llm_provider=provider,
            model_tier=tier,
        )
        um = get_user_model()
        role_val = _norm_words(um["identity"].get("role", ""))
        check("LIVE-02 Casual confusion does NOT set role", "confused" not in role_val and "little" not in role_val, f"role={role_val!r}")

        # 3. Casual reaction ("I love how fast...") must NOT add bogus clause interest
        r3 = process_input(
            "I love how fast Vite hot reloads when editing React",
            llm_provider=provider,
            model_tier=tier,
        )
        um = get_user_model()
        bad_ints = [i["topic"] for i in um["interests"] if "how fast" in i["topic"].lower()]
        check("LIVE-03 Casual 'love how fast' rejects bogus interest", not bad_ints, f"interests={[i['topic'] for i in um['interests']]}")

        # 4. Momentary project action must NOT enter global goals or global rules
        r4 = process_input(
            "Me and Reihan are going to start soldering the eyantra perfboard right now",
            llm_provider=provider,
            model_tier=tier,
        )
        um = get_user_model()
        leaked_solder = any("solder" in g["text"].lower() or "perfboard" in g["text"].lower() for g in (um["long_term_goals"] + um["global_rules"]))
        check("LIVE-04 Momentary task stays out of goals/rules", not leaked_solder and r4.get("status") not in {"error", "skipped"}, f"status={r4.get('status')}")

        # 5. Temporary absence must NOT mark permanent remove_entities
        r5 = process_input(
            "Sidharth is going out of station for a week on the eyantra team",
            llm_provider=provider,
            model_tier=tier,
        )
        e5 = r5.get("extracted") or {}
        no_perm_rem = not any("sid" in x.lower() for x in (e5.get("remove_entities") or []))
        check("LIVE-05 Temp absence does NOT populate remove_entities", no_perm_rem and (r5["observation"] or {}).get("metadata", {}).get("attribute") == "availability", f"attr={e5.get('attribute')}, rem={e5.get('remove_entities')}")

        # 6. Availability return + question MUST store an observation and mark availability
        r6 = process_input(
            "Sidharth is back in town now, can you help me assign him eyantra tasks?",
            llm_provider=provider,
            model_tier=tier,
        )
        e6 = r6.get("extracted") or {}
        check("LIVE-06 Mixed return + task question is stored", r6.get("observation") is not None and (r6["observation"].get("metadata") or {}).get("attribute") == "availability", f"status={r6.get('status')}, attr={e6.get('attribute')}, new_fact={e6.get('contains_new_fact')}")

        # 7. Permanent removal populates remove_entities
        e7 = ext.extract(
            "Remove Vijay from the drone project and add Arjun",
            llm_provider=provider,
            model_tier=tier,
            include_response=False,
        )
        rem7 = [x.lower() for x in (e7.get("remove_entities") or [])]
        ent7 = [x.lower() for x in (e7.get("entities") or [])]
        check("LIVE-07 Permanent team swap sets remove+add", any("vijay" in x for x in rem7) and any("arjun" in x for x in ent7), f"rem={e7.get('remove_entities')}, ent={e7.get('entities')}")

        # 8. Pure WH inquiry must be classified as inquiry without durable side effects
        e8 = ext.extract(
            "What is the camera resolution requirement for my shoplifting system?",
            llm_provider=provider,
            model_tier=tier,
            include_response=False,
        )
        check("LIVE-08 Pure WH question classified read-only", is_inquiry_intent(e8.get("intent")) and not e8.get("contains_new_fact") and not e8.get("remove_entities"), f"intent={e8.get('intent')}, new_fact={e8.get('contains_new_fact')}")

        # 9. Global rule add & semantic delete
        process_input(
            "Always remember to keep my explanations concise and code-first across all projects",
            llm_provider=provider,
            model_tier=tier,
        )
        has_rule = any("concise" in r["text"].lower() or "code" in r["text"].lower() for r in get_user_model()["global_rules"] if r.get("status", "active") == "active")
        process_input(
            "Stop using brief explanations and give deep walkthroughs instead",
            llm_provider=provider,
            model_tier=tier,
        )
        still_concise = any("concise" in r["text"].lower() and r.get("status", "active") == "active" for r in get_user_model()["global_rules"])
        check("LIVE-09 Global rule add -> semantic retire", has_rule and not still_concise, f"added={has_rule}, active_concise_after_delete={still_concise}")

        # 10. Short clarification must NOT corrupt memory with fake attributes/traits
        r10 = process_input(
            "I meant for my shoplifting camera project",
            conversation=[{"role": "user", "content": "Change fps to 30"}, {"role": "assistant", "content": "Which project?"}],
            llm_provider=provider,
            model_tier=tier,
        )
        um10 = get_user_model()
        check("LIVE-10 Conversational clarification clean", "error" not in (r10.get("status") or ""), f"status={r10.get('status')}, attr={(r10.get('extracted') or {}).get('attribute')}")

        # 11. Spec update preserves sibling clause keywords in extraction summary
        e11 = ext.extract(
            "Switch the camera resolution from 4k to 1080p, keep Ethernet data transfer and IR sensors",
            llm_provider=provider,
            model_tier=tier,
            include_response=False,
        )
        sum11 = f"{e11.get('summary', '')} {' '.join(e11.get('entities', []))} {' '.join(e11.get('topics', []))}".lower()
        check("LIVE-11 Partial spec update preserves Ethernet", "1080p" in sum11 and "ethernet" in sum11, f"attr={e11.get('attribute')}, summary={e11.get('summary')!r}")

        # 12. Retrieval topic switch isolation & history follow-up detection
        conv_drone = [
            {"role": "user", "content": "My autonomous drone battery overheated on pin 4"},
            {"role": "assistant", "content": "Got it, noted the battery overheating on pin 4."},
        ]
        pq_switch = prepare_query("How does this SCARA robotic arm inverse kinematics matrix work?", conversation=conv_drone)
        pq_hist = prepare_query("what was it earlier and why did we change it?", conversation=conv_drone)
        hist_flag = wants_history_context("what was it earlier and why did we change it?", conversation=conv_drone)
        check(
            "LIVE-12 Retrieval isolates switch & catches history",
            ("drone" not in pq_switch["text"].lower()) and ("drone" in pq_hist["text"].lower()) and hist_flag,
            f"switch_used_ctx={pq_switch['used_thread_context']}, hist_flag={hist_flag}",
        )

    finally:
        shutil.rmtree(tmp_mem, ignore_errors=True)

    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    print(f"\nLIVE_BENCHMARK_SUMMARY ({provider}/{tier}): {passed}/{total} passed")
    return passed, total


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--provider", default="groq", choices=["groq", "gemini", "ollama"])
    parser.add_argument("--tier", default="fast")
    args = parser.parse_args()
    t0 = time.perf_counter()
    passed, total = run_benchmark(provider=args.provider, tier=args.tier)
    print(f"Elapsed: {time.perf_counter() - t0:.1f}s")
    if passed < total:
        sys.exit(1)


if __name__ == "__main__":
    main()
