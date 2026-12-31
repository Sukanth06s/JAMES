"""
tests/test_adversarial_edge_cases.py
------------------------------------
Red-team adversarial edge-case suite designed to expose real bugs in:
- Query preparation & anaphora stitching
- Disjoint-team guards when common owner/domain tokens overlap
- Case/whitespace deduplication in episodes & candidates
- Duplicate observation IDs in candidate promotion
- Automatic superseding & evolution across promote_candidate / processor
- Acronym homonyms, micro-number retrieval, negations, and corrupted inputs

Runs completely in-memory or in temporary directories (never touches ./memory/).
"""

import os
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

import storage.db as db
import core.embeddings as emb
import core.episode as ep_mod
import core.candidate as cand_mod
import core.processor as proc_mod
from core.retrieval import (
    prepare_query,
    score_observation,
    retrieve_relevant_observations,
    token_jaccard_similarity,
)
from core.episode import (
    create_episode,
    update_episode_with_observation,
    evaluate_episode_match,
)
from core.candidate import update_candidate_with_observation, promote_candidate


def run_edge_case_audit():
    findings = []

    def record(test_id: str, name: str, ok: bool, detail: str):
        findings.append((test_id, name, ok, detail))
        status = "PASS" if ok else "FAIL"
        print(f"  [{status}] {test_id:<8} {name:<54} | {detail}")

    # ── EDGE-01: Long self-contained message containing "this" must NOT stitch prior unrelated topic
    conv_hist = [
        {"role": "user", "content": "My autonomous flooded-zone drone battery overheated on pin 4"},
        {"role": "assistant", "content": "Check your LiPo discharge rating."},
    ]
    self_contained_q = "How does this SCARA robotic arm inverse kinematics matrix work?"
    pq = prepare_query(self_contained_q, conversation=conv_hist)
    edge1_ok = "drone" not in pq["text"].lower() and "battery" not in pq["text"].lower()
    record(
        "EDGE-01",
        "Self-contained query w/ 'this' rejects prior topic bleed",
        edge1_ok,
        f"resolved='{pq['text'][:65]}'",
    )

    # ── EDGE-02: Owner/domain token ("Sukanth" or "drone") shared across two conflicting teams
    ep_team1 = {
        "episode_id": "ep_t1",
        "title": "drone project (Sukanth)",
        "status": "active",
        "topics": ["drone project", "autonomous flight"],
        "participants": ["Sukanth", "Vijay", "Suraj"],
        "related_observations": [],
        "last_updated": "2026-12-05 18:00:00",
        "metadata": {"summary": "Flooded-zone search drone built with Vijay and Suraj."},
    }
    obs_team2 = {
        "id": "obs_t2",
        "text": "Starting a separate agricultural drone project with Sukanth, Sneha, and Gouri",
        "timestamp": "2026-12-05 18:05:00",
        "topics": ["drone project", "agriculture"],
        "entities": ["Sukanth", "Sneha", "Gouri"],
    }
    ev2 = evaluate_episode_match(obs_team2, [ep_team1])
    edge2_ok = ev2["decision"] != "matched"
    record(
        "EDGE-02",
        "Conflicting team w/ shared owner stops blind merge",
        edge2_ok,
        f"decision={ev2['decision']} (score={ev2['score']})",
    )

    # ── EDGE-03: Case/whitespace deduplication in episode & candidate lists
    ep_case = create_episode({
        "id": "o_c1",
        "text": "Started robotics project with Vijay",
        "timestamp": "2026-12-05 18:00:00",
        "topics": ["Robotics", "Motor Control"],
        "entities": ["Vijay", "ESP32"],
        "intent": "planning",
        "metadata": {},
    })
    update_episode_with_observation(ep_case, {
        "id": "o_c2",
        "text": "Still working with vijay and esp32 on robotics",
        "timestamp": "2026-12-05 18:02:00",
        "topics": ["robotics", " motor control "],
        "entities": ["vijay ", "esp32"],
        "intent": "building",
        "metadata": {},
    })
    edge3_ok = (
        len(ep_case["participants"]) == 2
        and len(ep_case["topics"]) == 2
    )
    record(
        "EDGE-03",
        "Case/whitespace dedup in episode topics & participants",
        edge3_ok,
        f"participants={ep_case['participants']}, topics={ep_case['topics']}",
    )

    # ── EDGE-04: Duplicate observation ID appended to candidate
    with tempfile.TemporaryDirectory() as tmpdir:
        cand_file = os.path.join(tmpdir, "candidates.json")
        obs_file = os.path.join(tmpdir, "observations.json")
        ep_file = os.path.join(tmpdir, "episodes.json")
        id_file = os.path.join(tmpdir, "id_counters.json")
        vec_file = os.path.join(tmpdir, "vectors.npz")
        log_file = os.path.join(tmpdir, "decision_logbook.json")
        time_file = os.path.join(tmpdir, "query_timings.json")

        with (
            patch.object(db, "CANDIDATES_FILE", cand_file),
            patch.object(db, "OBSERVATIONS_FILE", obs_file),
            patch.object(db, "EPISODES_FILE", ep_file),
            patch.object(db, "ID_COUNTERS_FILE", id_file),
            patch.object(db, "VECTORS_FILE", vec_file),
            patch.object(db, "DECISION_LOGBOOK_FILE", log_file),
            patch.object(db, "QUERY_TIMINGS_FILE", time_file),
        ):
            emb.reset_in_memory_vectors()
            c1 = cand_mod.create_candidate({
                "id": "obs_d1",
                "text": "Designing robotic gripper claw",
                "topics": ["robotics"],
                "entities": ["servo"],
            })
            c1 = update_candidate_with_observation(c1, {
                "id": "obs_d2",
                "text": "Added aluminum linkage",
                "topics": ["robotics"],
                "entities": ["aluminum"],
            })
            c1 = update_candidate_with_observation(c1, {
                "id": "obs_d2",  # duplicate!
                "text": "Added aluminum linkage",
                "topics": ["robotics"],
                "entities": ["aluminum"],
            })
            edge4_ok = len(c1["related_observations"]) == 2
            record(
                "EDGE-04",
                "Duplicate obs_id blocked in candidate update",
                edge4_ok,
                f"obs_count={len(c1['related_observations'])} ({c1['related_observations']})",
            )

            # ── EDGE-08: Pre-promotion remove_entities preserved on promote_candidate
            o1 = {
                "id": "obs_p1",
                "text": "Drones project with Vijay and Reihan",
                "timestamp": "2026-12-05 18:00:00",
                "topics": ["drones"],
                "entities": ["Vijay", "Reihan"],
                "intent": "planning",
                "metadata": {},
            }
            o2 = {
                "id": "obs_p2",
                "text": "Remove Vijay and add Sid to the drone team",
                "timestamp": "2026-12-05 18:02:00",
                "topics": ["drones"],
                "entities": ["Sid"],
                "intent": "updating",
                "metadata": {"remove_entities": ["Vijay"], "summary": "Sid replaced Vijay."},
            }
            o3 = {
                "id": "obs_p3",
                "text": "Testing brushless motors on the drone frame",
                "timestamp": "2026-12-05 18:04:00",
                "topics": ["drones"],
                "entities": ["BLDC"],
                "intent": "testing",
                "metadata": {},
            }
            for o in (o1, o2, o3):
                db.append_observation(o)
            c_promo = cand_mod.create_candidate(o1)
            c_promo = update_candidate_with_observation(c_promo, o2)
            c_promo = update_candidate_with_observation(c_promo, o3)
            promoted = promote_candidate(c_promo)
            edge8_ok = (
                promoted is not None
                and "Vijay" not in promoted["participants"]
                and "Sid" in promoted["participants"]
                and "Vijay" in promoted.get("metadata", {}).get("past_participants", [])
            )
            record(
                "EDGE-08",
                "Candidate promotion preserves pre-promotion removal",
                edge8_ok,
                f"participants={promoted['participants'] if promoted else None}, past={promoted['metadata'].get('past_participants') if promoted else None}",
            )

            # ── EDGE-05 & EDGE-09: Live process_input marks superseded + logs exact 0.50/0.35 thresholds
            def make_fake_groq(payload_json: str):
                return SimpleNamespace(
                    id="chatcmpl-edge",
                    model="openai/gpt-oss-20b",
                    system_fingerprint="fp_edge",
                    usage=SimpleNamespace(prompt_tokens=100, completion_tokens=40, total_tokens=140),
                    choices=[SimpleNamespace(message=SimpleNamespace(content=payload_json))],
                )

            with patch("llm.extractor.get_groq_client") as mock_get_client:
                mock_groq = mock_get_client.return_value.chat.completions.create
                # Seed an active drone episode with Reihan and Vijay
                ep_seed = create_episode({
                    "id": "obj_seed",
                    "text": "My flooded-zone drone project teammates are Reihan and Vijay",
                    "timestamp": "2026-12-05 18:00:00",
                    "topics": ["autonomous drone", "team composition"],
                    "entities": ["Reihan", "Vijay"],
                    "intent": "planning",
                    "metadata": {},
                })
                obs_seed = {
                    "id": "obj_seed",
                    "text": "My flooded-zone drone project teammates are Reihan and Vijay",
                    "timestamp": "2026-12-05 18:00:00",
                    "topics": ["autonomous drone", "team composition"],
                    "entities": ["Reihan", "Vijay"],
                    "intent": "planning",
                    "metadata": {},
                }
                db.append_observation(obs_seed)
                emb.store_observation_vector("obj_seed", obs_seed["text"], obs_seed["topics"], obs_seed["entities"])
                db.append_episode(ep_seed)

                mock_groq.return_value = make_fake_groq(
                    '{"topics":["autonomous drone","team composition"],"entities":["Sid"],"remove_entities":["Vijay"],"intent":"updating","summary":"Sid replaced Vijay on drone team.","takeaway":"Drone team is Reihan and Sid.","response":"Updated team."}'
                )
                res_update = proc_mod.process_input("Remove Vijay and add Sid to my flooded-zone drone team", model_tier="fast")

            all_obs_after = db.load_all_observations()
            seed_after = next(o for o in all_obs_after if o["id"] == "obj_seed")
            edge5_ok = seed_after.get("metadata", {}).get("status") == "superseded"
            record(
                "EDGE-05",
                "Team removal marks replaced observation superseded",
                edge5_ok,
                f"seed_meta={seed_after.get('metadata')}",
            )

            logs = db.load_decision_logbook()
            last_log = logs[-1] if logs else {}
            edge9_ok = (
                last_log.get("thresholds") == {"high": 0.50, "low": 0.35}
                and "0.52" not in (last_log.get("reason") or "")
            )
            record(
                "EDGE-09",
                "Decision logbook thresholds & reason text consistent",
                edge9_ok,
                f"thresholds={last_log.get('thresholds')}, reason='{str(last_log.get('reason'))[:55]}'",
            )

        emb.reset_in_memory_vectors()

    # ── EDGE-06: Contrastive negation pivot ("Unlike agricultural drone, starting herb garden")
    obs_neg = {
        "id": "obs_neg",
        "text": "Unlike the agricultural drone, I am starting an indoor basil herb garden",
        "timestamp": "2026-12-05 19:00:00",
        "topics": ["gardening", "plants"],
        "entities": [],
    }
    ev6 = evaluate_episode_match(obs_neg, [ep_team1])
    edge6_ok = ev6["decision"] != "matched"
    record(
        "EDGE-06",
        "Negation contrast pivot rejects wrong project merge",
        edge6_ok,
        f"decision={ev6['decision']} (score={ev6['score']})",
    )

    # ── EDGE-07: Minimal-context rush message between two overheating motors
    ep_bldc = {
        "episode_id": "ep_bldc",
        "title": "hybrid car / drivetrain",
        "topics": ["hybrid car", "motor hardware"],
        "participants": ["BLDC", "inverter"],
        "related_observations": [],
        "last_updated": "2026-12-01 10:00:00",
        "metadata": {"summary": "Hybrid car BLDC motor overheating under load."},
    }
    ep_servo = {
        "episode_id": "ep_servo",
        "title": "robotic arm / actuators",
        "topics": ["robotic arm", "motor hardware"],
        "participants": ["MG995", "servo"],
        "related_observations": [],
        "last_updated": "2026-12-01 10:00:00",
        "metadata": {"summary": "Robotic arm MG995 servo motor overheating during lift."},
    }
    obs_rush = {
        "id": "obs_rush",
        "text": "my motor is overheating again",
        "topics": ["motor hardware"],
        "entities": [],
    }
    ev7 = evaluate_episode_match(obs_rush, [ep_bldc, ep_servo])
    edge7_ok = ev7["decision"] == "ambiguous"
    record(
        "EDGE-07",
        "Rush query between twin-domain episodes asks user",
        edge7_ok,
        f"decision={ev7['decision']} (reason={ev7.get('ambiguous_reason')}, score={ev7['score']})",
    )

    # ── EDGE-10: Acronym homonym trap ("ROS" Robotics vs "ROS" Reactive Oxygen Species)
    ep_ros_robot = {
        "episode_id": "ep_ros",
        "title": "robotics / ROS navigation",
        "topics": ["robotics", "navigation"],
        "participants": ["ROS", "Nav2"],
        "related_observations": [],
        "last_updated": "2026-12-05 18:00:00",
        "metadata": {"summary": "Autonomous robot Nav2 path planning stack in ROS."},
    }
    obs_ros_bio = {
        "id": "obs_bio",
        "text": "Studying how reactive oxygen species ROS damage mitochondrial membranes",
        "topics": ["biochemistry", "cellular respiration"],
        "entities": ["ROS", "mitochondria"],
    }
    ev10 = evaluate_episode_match(obs_ros_bio, [ep_ros_robot])
    edge10_ok = ev10["decision"] != "matched"
    record(
        "EDGE-10",
        "Acronym homonym ('ROS' robot vs biology) isolated",
        edge10_ok,
        f"decision={ev10['decision']} (score={ev10['score']})",
    )

    # ── EDGE-11: Micro-token pin/protocol discrimination in retrieval
    obs_pwm = {"id": "m1", "text": "ESP32 GPIO 18 drives servo PWM signal", "topics": ["electronics"], "entities": ["ESP32", "GPIO 18", "PWM"], "intent": "building", "metadata": {}}
    obs_spi = {"id": "m2", "text": "ESP32 GPIO 23 runs MOSI SPI display bus", "topics": ["electronics"], "entities": ["ESP32", "GPIO 23", "SPI"], "intent": "building", "metadata": {}}
    pq_pwm = prepare_query("Which GPIO pin handles PWM?")
    pq_spi = prepare_query("Which GPIO pin runs SPI?")
    s_pwm_on_pwm = score_observation(pq_pwm, obs_pwm)
    s_spi_on_pwm = score_observation(pq_pwm, obs_spi)
    s_spi_on_spi = score_observation(pq_spi, obs_spi)
    s_pwm_on_spi = score_observation(pq_spi, obs_pwm)
    edge11_ok = (s_pwm_on_pwm > s_spi_on_pwm) and (s_spi_on_spi > s_pwm_on_spi)
    record(
        "EDGE-11",
        "Micro-token discrimination (GPIO 18 PWM vs GPIO 23 SPI)",
        edge11_ok,
        f"PWM_q: {s_pwm_on_pwm}>{s_spi_on_pwm} | SPI_q: {s_spi_on_spi}>{s_pwm_on_spi}",
    )

    # ── EDGE-12: Missing sidecar vector + None/malformed fields recovery
    malformed_obs = [
        {"id": "x1", "text": "Calibrated lidar scanner on autonomous boat", "topics": [None, "lidar"], "entities": [None], "intent": "testing", "metadata": None},
        {"id": "x2", "text": "", "topics": [], "entities": [], "intent": "", "metadata": {}},
    ]
    hits = retrieve_relevant_observations("lidar boat calibration", observations=malformed_obs, top_k=2, threshold=0.25)
    edge12_ok = len(hits) == 1 and hits[0]["id"] == "x1"
    record(
        "EDGE-12",
        "Fallback embed + None field resilience during retrieval",
        edge12_ok,
        f"hits={[h['id'] for h in hits]}",
    )

    passed = sum(1 for _, _, ok, _ in findings if ok)
    total = len(findings)
    print(f"\nSUMMARY: {passed}/{total} adversarial edge-case assertions passed ({total - passed} real bugs caught).")
    return findings


if __name__ == "__main__":
    run_edge_case_audit()
