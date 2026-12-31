"""
tests/test_user_model.py
------------------------
End-to-end verification of the redesigned Dual-Horizon User Model architecture:
- Strict Episode vs User Model boundary (rejects project specs, deadlines, momentary tasks, unavailability)
- Pure User Model identity updates without creating stray Waiting Groups
- Explicit & implicit cue extraction + LoGo corroboration buffer (>= 2 independent signals)
- Sleep-time consolidation (alias merging, interest decay, legacy chatter cleanup)
- Bi-temporal history, forget/remove cleanup, and PII protection
- Two-Tier retrieval & prompt assembly (Core Dossier + Episode isolation)
- REST endpoints (/user-model, PATCH /user-model, POST /user-model/consolidate, /graph)
"""

import os
import shutil
import sys
import tempfile

TMP_MEM = tempfile.mkdtemp(prefix="james_user_model_")
os.environ["JAMES_MEMORY_PATH"] = TMP_MEM
os.environ["GROQ_API_KEY"] = ""
os.environ["DATABASE_URL"] = ""

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from fastapi.testclient import TestClient  # noqa: E402

import api  # noqa: E402
from core.embeddings import reset_in_memory_vectors  # noqa: E402
from core.episode import append_episode, create_episode  # noqa: E402
from core.graph import build_memory_graph  # noqa: E402
from core.observation import create_observation  # noqa: E402
from core.processor import process_input  # noqa: E402
from core.registry import register_alias  # noqa: E402
from core.retrieval import format_retrieved_context_for_prompt, prepare_query, retrieve_context  # noqa: E402
from core.stable_memory import (  # noqa: E402
    forget_stable_memory,
    get_core_dossier_text,
    get_user_model,
    invalidate_stable_vector_cache,
    list_stable_memory,
    patch_user_model,
    pin_stable_memory,
    retrieve_stable_memory,
)
from core.user_consolidator import consolidate_user_model  # noqa: E402
from storage.db import (  # noqa: E402
    clear_all_memory,
    load_all_candidates,
    load_user_profile,
    save_user_profile,
)


def run_user_model_tests() -> None:
    try:
        clear_all_memory()
        reset_in_memory_vectors()
        invalidate_stable_vector_cache()

        # 1. Pure User Model identity updates User Profile directly WITHOUT creating a stray Waiting Group
        res_id = process_input(
            "My name is Sukanth",
            pre_extracted={
                "topics": ["identity"],
                "entities": ["Sukanth"],
                "intent": "statement",
                "user_signals": [
                    {"dimension": "identity", "action": "update", "target": "name", "value": "Sukanth", "explicit": True}
                ],
                "summary": "User's name is Sukanth.",
                "response": "Nice to meet you, Sukanth.",
            },
        )
        assert res_id["status"] == "user_model_updated", res_id
        assert len(load_all_candidates()) == 0, "Identity intro must not spawn a stray Waiting Group"
        um = get_user_model()
        assert um["identity"]["name"] == "Sukanth"
        assert "Name: Sukanth" in um["core_dossier"]
        assert load_user_profile()["name"] == "Sukanth"

        # 2. Explicit cross-project signals: relationship, long-term goal, interest, global rule
        process_input(
            "Reihan is my college friend and robotics teammate, and my long-term goal is to build JAMES like JARVIS.",
            pre_extracted={
                "topics": ["robotics", "personal assistant"],
                "entities": ["Reihan", "JAMES"],
                "intent": "goal",
                "user_signals": [
                    {
                        "dimension": "relationship",
                        "action": "add",
                        "target": "Reihan",
                        "relation_type": "friend",
                        "value": "Reihan is my college friend and robotics teammate",
                        "explicit": True,
                    },
                    {
                        "dimension": "goal",
                        "action": "add",
                        "target": "",
                        "value": "Build JAMES into a personal JARVIS-like assistant",
                        "explicit": True,
                    },
                ],
                "summary": "Reihan is user's friend/teammate and user aims to build JAMES like JARVIS.",
                "response": "Got it!",
            },
        )
        process_input(
            "Always keep explanations concise and code-first across all projects.",
            pre_extracted={
                "topics": ["communication"],
                "entities": [],
                "intent": "preference",
                "user_signals": [
                    {
                        "dimension": "global_rule",
                        "action": "add",
                        "target": "",
                        "value": "Always keep explanations concise and code-first",
                        "explicit": True,
                    }
                ],
                "summary": "User prefers concise code-first replies.",
                "response": "Will do.",
            },
        )
        um2 = get_user_model()
        assert um2["stats"]["goals"] >= 1
        assert um2["stats"]["relationships"] >= 1
        assert um2["stats"]["global_rules"] >= 1
        assert any(r["person"] == "Reihan" and r["relation_type"] == "friend" for r in um2["relationships"])
        assert "Build JAMES" in get_core_dossier_text()
        assert "concise and code-first" in get_core_dossier_text()

        # 3. Project chatter, deadlines, specs, and temporary absence must NOT pollute User Model
        ep_proj = create_episode(
            create_observation("Shoplifting CCTV vision system with OpenCV", {"topics": ["cctv", "computer vision"], "entities": ["OpenCV"], "intent": "building"})
        )
        append_episode(ep_proj)
        for chatter, attr, intent, ents, etypes in [
            ("me and sid are going to start soldering the perfboard right now", "", "statement", ["Sid", "eyantra"], {"Sid": "person"}),
            ("deadline for eyantra task 4 has been extended to March 15", "deadline", "update", ["eyantra"], {}),
            ("User prefers 1080p resolution, 30fps, ethernet streaming, and IR sensors for cameras", "resolution", "preference", ["eyantra"], {}),
            ("Vikram is out of station for a while", "availability", "update", ["Vikram"], {"Vikram": "person"}),
        ]:
            process_input(
                chatter,
                pre_extracted={
                    "topics": ["eyantra", "cctv"],
                    "entities": ents,
                    "intent": intent,
                    "attribute": attr,
                    "entity_types": etypes,
                    "summary": chatter,
                    "response": "Noted.",
                },
            )

        active_texts = [f["text"].lower() for f in list_stable_memory(include_inactive=False)]
        assert not any("soldering" in t for t in active_texts), active_texts
        assert not any("march 15" in t or "deadline" in t for t in active_texts), active_texts
        assert not any("1080p" in t or "30fps" in t or "ethernet" in t for t in active_texts), active_texts
        assert not any("out of station" in t for t in active_texts), active_texts

        # 4. LoGo Corroboration Buffer: 1st implicit collaborator/interest cue stays pending; 2nd promotes!
        um_after_one = get_user_model()
        assert not any(r["person"].lower() in {"sid", "sidhdharth"} for r in um_after_one["relationships"]), (
            "Single implicit mention should stay in staging hypothesis buffer, not promote immediately"
        )
        assert any(h["value"].lower() == "sid" and h["signal_count"] == 1 for h in um_after_one["implicit_hypotheses"])

        # Second independent signal mentioning Sid promotes collaborator cleanly WITHOUT storing momentary text
        process_input(
            "me and Sid finished testing the motor driver board",
            pre_extracted={
                "topics": ["eyantra", "motor control"],
                "entities": ["Sid", "motor driver"],
                "intent": "building",
                "entity_types": {"Sid": "person"},
                "summary": "Finished testing motor driver board with Sid.",
                "response": "Awesome progress!",
            },
        )
        um_after_two = get_user_model()
        assert any(r["person"].lower() == "sid" and r["status"] == "active" for r in um_after_two["relationships"]), um_after_two

        # 5. Sleep-Time Consolidation + Alias Merge (sid -> sidhdharth) + Stale Interest Decay
        register_alias("sid", "Sidhdharth")
        prof = load_user_profile()
        # Inject an explicit alias duplicate + a 90-day-old interest to verify both merge & decay
        prof["user_model"]["relationships"].append({
            "id": "rel_dup_sidhdharth",
            "person": "Sidhdharth",
            "aliases": [],
            "relation_type": "teammate",
            "shared_episodes": ["ep_extra"],
            "source_obs_ids": [],
            "notes": "Handles sourcing & PCB layout",
            "confidence": 0.9,
            "status": "active",
            "pinned": False,
            "valid_from": "2026-01-01 00:00:00",
            "invalid_at": None,
            "updated_at": "2026-01-01 00:00:00",
        })
        prof["user_model"]["interests"].append({
            "id": "int_old_fpga",
            "topic": "Verilog FPGA",
            "affinity": 0.80,
            "signal_count": 2,
            "evidence_episodes": [],
            "source_obs_ids": [],
            "status": "active",
            "pinned": False,
            "valid_from": "2025-01-01 00:00:00",
            "invalid_at": None,
            "last_seen_at": "2025-02-01 00:00:00",
        })
        save_user_profile(prof)

        cons_out = consolidate_user_model(use_llm=False, purge_legacy_project_chatter=True)
        assert cons_out["changes"]["aliases_merged"] >= 1, cons_out
        assert cons_out["changes"]["interests_decayed"] >= 1, cons_out
        um_cons = cons_out["user_model"]
        sid_rels = [r for r in um_cons["relationships"] if r["status"] == "active" and "sid" in r["person"].lower()]
        assert len(sid_rels) == 1 and sid_rels[0]["relation_type"] == "teammate", sid_rels
        assert "ep_extra" in sid_rels[0]["shared_episodes"]
        fpga_int = next(i for i in um_cons["interests"] if i["id"] == "int_old_fpga")
        assert fpga_int["affinity"] < 0.80

        # 6. Two-Tier Prompt Assembly: Always-on Core Dossier + Tier-2 selective facets + zero Episode leakage
        pq_pasta = prepare_query("How do I cook tomato pasta?")
        pasta_ret = retrieve_context("How do I cook tomato pasta?", prepared_query=pq_pasta)
        pasta_stable = retrieve_stable_memory(pq_pasta["tokens"], pq_pasta["vector"], top_k=6)
        pasta_prompt = format_retrieved_context_for_prompt(
            pasta_ret,
            stable_items=pasta_stable,
            core_dossier=get_core_dossier_text(),
        )
        assert "Core User Profile (Always-On Dossier):" in pasta_prompt
        assert "Sukanth" in pasta_prompt
        assert "1080p" not in pasta_prompt and "ethernet" not in pasta_prompt

        pq_friend = prepare_query("Who is my friend on robotics?")
        rel_hits = retrieve_stable_memory(pq_friend["tokens"], pq_friend["vector"], top_k=6)
        assert any("Reihan" in h["text"] for h in rel_hits), rel_hits

        # 7. PII Rejection across pin + patch
        for bad_fn in (
            lambda: pin_stable_memory("My API key is sk-proj-1234567890abcdef12345678", category="fact"),
            lambda: patch_user_model({"identity": {"name": "sk-proj-1234567890abcdef12345678"}}),
        ):
            raised = False
            try:
                bad_fn()
            except ValueError:
                raised = True
            assert raised, "Sensitive data must always be rejected from User Model"

        # 8. REST Endpoints + Graph integration + Cleanup
        client = TestClient(api.app)
        g_res = client.get("/user-model")
        assert g_res.status_code == 200 and g_res.json()["identity"]["name"] == "Sukanth"
        p_res = client.patch("/user-model", json={"identity": {"role": "Robotics & AI Engineer"}})
        assert p_res.status_code == 200 and p_res.json()["identity"]["role"] == "Robotics & AI Engineer"
        c_res = client.post("/user-model/consolidate", json={"use_llm": False})
        assert c_res.status_code == 200 and c_res.json()["status"] == "consolidated"

        graph_payload = build_memory_graph()
        assert graph_payload["user_model"]["identity"]["name"] == "Sukanth"
        assert any(n["type"] == "stable" and n["category"] == "person" for n in graph_payload["nodes"])
        assert not any(n["type"] == "observation" and n.get("label", "").lower() == "my name is sukanth" for n in graph_payload["nodes"]), (
            "Pure identity user_model_only observations must not show up as UNLINKED NOTES in Visualiser"
        )

        # 9. Ambiguous collaborative mention still records tentative collaborator (1/2) & typo question skips storage
        from core.stable_memory import derive_stable_memory_from_observation
        amb_obs = create_observation(
            "me and Arun started wiring the LiDAR sensor to the AMR",
            {"topics": ["robotics", "lidar"], "entities": ["Arun", "AMR"], "intent": "statement"},
        )
        derive_stable_memory_from_observation(amb_obs, routing_status="ambiguous")
        assert any(h["value"] == "Arun" and h["dimension"] == "relationship" for h in get_user_model()["implicit_hypotheses"])
        pq_typo = prepare_query("whoa re my teamates now")
        rel_typo_hits = retrieve_stable_memory(pq_typo["tokens"], pq_typo["vector"], top_k=6)
        assert any("Arun" in h["text"] for h in rel_typo_hits), rel_typo_hits

        from core.processor import _PURE_WH_QUESTION_RE
        assert _PURE_WH_QUESTION_RE.search("whoa re my teamates now"), "Typo WH question must be recognized as read-only inquiry"
        assert _PURE_WH_QUESTION_RE.search("Is Reihan still on my team?"), "Aux yes/no question must be recognized"
        assert _PURE_WH_QUESTION_RE.search("Tell me the camera deadline"), "Imperative query must be recognized"

        # 10. Regression coverage for logic-audit fixes:
        # (a) Mixed identity + project turn is NOT dropped from Candidate/Episode pipeline
        res_mixed = process_input(
            "Hi, I live in Bangalore and me and Priya started building a drone",
            pre_extracted={
                "topics": ["drones", "robotics"],
                "entities": ["Priya", "drone"],
                "intent": "building",
                "user_signals": [
                    {"dimension": "identity", "action": "update", "target": "location", "value": "Bangalore", "explicit": True}
                ],
                "summary": "User lives in Bangalore and builds a drone with Priya.",
                "response": "Cool!",
            },
        )
        assert res_mixed["status"] != "user_model_updated" and res_mixed["observation"] is not None
        assert get_user_model()["identity"]["location"] == "Bangalore"

        # (b) Technical nouns/acronyms ("working with Python, React, AMR") must NOT register as human collaborators
        tech_obs = create_observation(
            "I am working with Python and React and AMR right now",
            {"topics": ["python", "react", "amr"], "entities": ["Python", "React", "AMR"], "intent": "building"},
        )
        derive_stable_memory_from_observation(tech_obs, routing_status="candidate")
        hyp_vals = {h["value"].lower() for h in get_user_model()["implicit_hypotheses"] if h["dimension"] == "relationship"}
        assert not (hyp_vals & {"python", "react", "amr"}), f"Non-person tech nouns leaked into collaborators: {hyp_vals}"

        # (c) Goals with bare counts ("launch 2 startups") must NOT be rejected as project hardware specs
        process_input(
            "My long-term goal is to launch 2 robotics startups",
            pre_extracted={
                "topics": ["startups"],
                "entities": [],
                "intent": "goal",
                "user_signals": [
                    {"dimension": "goal", "action": "add", "target": "", "value": "Launch 2 robotics startups", "explicit": True}
                ],
                "summary": "Goal to launch 2 robotics startups.",
                "response": "Ambitious!",
            },
        )
        assert any("2 robotics startups" in g["text"].lower() for g in get_user_model()["long_term_goals"])

        # (d) Contradictory user_signals rule supersedes old rule cleanly in BOTH user_model and facts[]
        process_input(
            "Switched globally from concise code-first to always give detailed deep explanations across all projects",
            pre_extracted={
                "topics": ["communication"],
                "entities": [],
                "intent": "update",
                "user_signals": [
                    {
                        "dimension": "global_rule",
                        "action": "update",
                        "target": "",
                        "value": "Switched from concise code-first to detailed deep explanations",
                        "explicit": True,
                    }
                ],
                "summary": "Updated style preference to detailed deep explanations.",
                "response": "Updated!",
            },
        )
        active_rules = [r["text"].lower() for r in get_user_model()["global_rules"] if r.get("status", "active") == "active"]
        assert any("detailed deep explanations" in t for t in active_rules) and not any(t == "always keep explanations concise and code-first" for t in active_rules), active_rules

        # (e) patch_user_model(delete_ids) on User Model ID removes mirrored facts[] card cleanly too
        reihan_rel = next(r for r in get_user_model()["relationships"] if r["person"] == "Reihan" and r["status"] == "active")
        patch_user_model({"delete_ids": [reihan_rel["id"]]})
        assert not any(r["person"] == "Reihan" and r["status"] == "active" for r in get_user_model()["relationships"])
        assert not any("reihan" in f["text"].lower() for f in list_stable_memory(include_inactive=False))

        # (f) Alias merge in consolidator also supersedes old alias mirror card in facts[]
        assert not any(f.get("entities") == ["Sid"] and f.get("status") == "active" for f in list_stable_memory(include_inactive=False))

        # (g) Casual feeling/clause text ("I am a little confused", "I love how fast...") must NOT corrupt role/interest
        casual_obs = create_observation(
            "I am a little confused about this wiring, though I love how fast JAMES responds",
            {"topics": ["wiring"], "entities": [], "intent": "statement"},
        )
        derive_stable_memory_from_observation(casual_obs, routing_status="candidate")
        assert get_user_model()["identity"]["role"] == "Robotics & AI Engineer", get_user_model()["identity"]
        assert not any("how fast" in i["topic"].lower() for i in get_user_model()["interests"])

        # (h) Already-promoted interests keep reinforcing affinity & evidence_episodes on new mentions
        ep_new = create_episode(
            create_observation("Autonomous rover control", {"topics": ["rover"], "entities": ["Rover"], "intent": "building"})
        )
        append_episode(ep_new)
        rob1 = create_observation("Designing kinematics for rover", {"topics": ["robotics"], "entities": [], "intent": "building"})
        rob2 = create_observation("Testing PID loops on rover", {"topics": ["robotics"], "entities": [], "intent": "building"})
        rob3 = create_observation("Validating IMU fusion on rover", {"topics": ["robotics"], "entities": [], "intent": "building"})
        derive_stable_memory_from_observation(rob1, routing_status="candidate")
        derive_stable_memory_from_observation(rob2, routing_status="candidate")
        aff_before = next(i["affinity"] for i in get_user_model()["interests"] if i["topic"].lower() == "robotics")
        derive_stable_memory_from_observation(rob3, routing_status="matched", episode=ep_new)
        rob_entry = next(i for i in get_user_model()["interests"] if i["topic"].lower() == "robotics")
        assert rob_entry["affinity"] > aff_before and ep_new["episode_id"] in rob_entry["evidence_episodes"], rob_entry

        # (i) Semantic delete signal ("Stop giving detailed deep explanations") deletes BOTH user_model and facts[]
        process_input(
            "Stop using detailed deep explanations",
            pre_extracted={
                "topics": ["communication"],
                "entities": [],
                "intent": "update",
                "user_signals": [
                    {
                        "dimension": "global_rule",
                        "action": "delete",
                        "target": "",
                        "value": "Stop using detailed deep explanations",
                        "explicit": True,
                    }
                ],
                "summary": "Removed detailed deep explanations rule.",
                "response": "Got it.",
            },
        )
        assert not any("detailed deep explanations" in r["text"].lower() and r.get("status", "active") == "active" for r in get_user_model()["global_rules"])
        assert not any("detailed deep explanations" in f["text"].lower() for f in list_stable_memory(include_inactive=False))

        # (j) Deleting an episode scrubs dangling episode_id references without wiping user traits
        from core.graph import flush_episode, flush_observation
        from core.episode import merge_episodes, update_episode_with_observation
        from storage.db import (
            append_observation,
            delete_observation,
            load_all_episodes,
            load_all_observations,
            update_episode,
            update_observation,
        )
        flush_episode(ep_new["episode_id"], delete_observations=False)
        rob_after_flush = next(i for i in get_user_model()["interests"] if i["topic"].lower() == "robotics")
        assert ep_new["episode_id"] not in rob_after_flush["evidence_episodes"]

        # (k) flush_observation restores wrongly superseded note + reclaims participant + drops 1-note zombie episode
        obs_orig = create_observation(
            "Rover team includes Vikram and Neha",
            {"topics": ["rover"], "entities": ["Vikram", "Neha"], "intent": "building"},
        )
        obs_bad = create_observation(
            "Remove Vikram from rover team",
            {"topics": ["rover"], "entities": ["Neha"], "remove_entities": ["Vikram"], "intent": "updating"},
        )
        append_observation(obs_orig)
        append_observation(obs_bad)
        ep_rov = create_episode(obs_orig)
        ep_rov = update_episode_with_observation(ep_rov, obs_bad, extracted={"remove_entities": ["Vikram"]})
        append_episode(ep_rov)
        obs_orig["metadata"]["status"] = "superseded"
        obs_orig["metadata"]["superseded_by"] = obs_bad["id"]
        update_observation(obs_orig)

        flush_res = flush_observation(obs_bad["id"])
        assert obs_orig["id"] in flush_res["restored_observations"], flush_res
        obs_orig_after = next(o for o in load_all_observations() if o["id"] == obs_orig["id"])
        assert obs_orig_after["metadata"].get("status") == "active" and "superseded_by" not in obs_orig_after["metadata"]
        ep_rov_after = next(e for e in load_all_episodes() if e["episode_id"] == ep_rov["episode_id"])
        assert "Vikram" in ep_rov_after["participants"] and "Vikram" not in (ep_rov_after.get("metadata", {}).get("past_participants") or [])

        # Direct delete_observation on a sole-note episode must not leave an empty zombie episode
        assert delete_observation(obs_orig["id"]) is True
        assert all(e["episode_id"] != ep_rov["episode_id"] for e in load_all_episodes())

        # (l) merge_episodes cleans dangling source_episode_id references from user_model
        o_m1 = create_observation("Arm kinematics V1", {"topics": ["arm"], "entities": ["Karan"], "intent": "building"})
        o_m2 = create_observation("Arm kinematics V2", {"topics": ["arm"], "entities": ["Karan"], "intent": "building"})
        append_observation(o_m1)
        append_observation(o_m2)
        ep_t = create_episode(o_m1)
        ep_s = create_episode(o_m2)
        append_episode(ep_t)
        append_episode(ep_s)
        prof_m = load_user_profile()
        prof_m["user_model"]["relationships"].append({
            "id": "rel_test_merge",
            "person": "Karan",
            "relation_type": "collaborator",
            "status": "active",
            "shared_episodes": [ep_s["episode_id"]],
            "pinned": False,
        })
        save_user_profile(prof_m)
        merge_episodes(ep_t["episode_id"], ep_s["episode_id"])
        karan_rel = next(r for r in get_user_model()["relationships"] if r["person"] == "Karan")
        assert ep_s["episode_id"] not in karan_rel["shared_episodes"], karan_rel

        print("ALL_USER_MODEL_TESTS_PASSED")
    finally:
        shutil.rmtree(TMP_MEM, ignore_errors=True)


if __name__ == "__main__":
    run_user_model_tests()
