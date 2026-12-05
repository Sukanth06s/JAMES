"""
tests/tune_and_report.py
------------------------
Sequential one-by-one parameter tuner over the 202-observation Black-Box stress dataset.
Runs completely in-memory without touching ./memory/.

Sweeps every constant one-by-one:
1. Retrieval weights (w_dense, w_lexical)
2. Candidate high threshold (cand_high_threshold)
3. Candidate promotion count (K)
4. Episode weights (w_dense, w_entity, w_topic)
5. Episode high_threshold
6. Episode low_threshold
7. Ambiguity margin (min_margin)
8. Narrative override threshold (narrative_override)
9. Max total bonus cap (max_total_bonus)
"""

from core.retrieval import prepare_query, score_observation
from core.episode import evaluate_episode_match, update_episode_with_observation
from core.candidate import evaluate_candidate_match
from tests.test_blackbox_whitebox import build_blackbox_stream, _build_ep_title_safe, run_whitebox_tests


HARD_QUERIES = [
    ("What GPIO pin had PWM jitter on the ESP32?", "real_robotics"),
    ("What did Twilio announce for porch deliveries?", "real_delivery_agent"),
    ("Which e-commerce store holds chair inventory?", "real_chair_agent"),
    ("How many concurrent vehicles must mall basement track?", "real_mall_parking"),
    ("Where do patient discharge requests go in the hospital?", "real_hospital_valet"),
    ("Who replaced Vijay on the KVBT crop-spray team?", "real_agri_drone"),
    ("What frequency peak showed up in the blackbox gyro log?", "real_fpv_drone"),
    ("How much energy does regen braking recover on descents?", "real_hybrid_car"),
    ("My manipulator joint kept stalling when carrying weight", "real_robotics"),
    ("Why is the porch video blurry after sundown?", "real_delivery_agent"),
    ("How am I quoting delivery charges for office seating?", "real_chair_agent"),
    ("AI vision frame batching to fit inside 8GB graphics memory", "real_mall_parking"),
    ("Sending text alerts for elderly car pickup at clinic", "real_hospital_valet"),
    ("Keeping liquid mist uniform over rice fields in wind", "real_agri_drone"),
    ("Fixing high-frequency wobble during tight gate turns", "real_fpv_drone"),
    ("Charging auxiliary traction cells with onboard combustion engine", "real_hybrid_car"),
]


def eval_retrieval(stream, w_dense: float, w_lexical: float):
    p1 = 0
    p3 = 0
    mrr = 0.0
    for q, exp_label in HARD_QUERIES:
        pq = prepare_query(q)
        ranked = sorted(
            ((score_observation(pq, o, w_dense=w_dense, w_lexical=w_lexical), o) for o in stream),
            key=lambda x: x[0],
            reverse=True,
        )
        if ranked[0][1]["_label"] == exp_label:
            p1 += 1
        if any(o["_label"] == exp_label for _, o in ranked[:3]):
            p3 += 1
        rank = next((i + 1 for i, (_, o) in enumerate(ranked) if o["_label"] == exp_label), len(stream))
        mrr += 1.0 / rank
    n = len(HARD_QUERIES)
    return {"p1": p1 / n, "p3": p3 / n, "mrr": round(mrr / n, 4), "p1_str": f"{p1}/{n}"}


def eval_pipeline(stream, cfg: dict):
    episodes = []
    candidates = []
    obs_by_id = {}
    ep_counter = 1
    cand_counter = 1

    adv_false_merges = 0
    adv_caught = 0
    real_ambig_prompts = 0

    for obs in stream:
        obs_by_id[obs["id"]] = obs
        kind = obs["_kind"]

        ep_eval = evaluate_episode_match(
            obs,
            episodes,
            high_threshold=cfg["high_threshold"],
            low_threshold=cfg["low_threshold"],
            min_margin=cfg["min_margin"],
            w_dense=cfg["w_dense"],
            w_entity=cfg["w_entity"],
            w_topic=cfg["w_topic"],
            max_total_bonus=cfg["max_total_bonus"],
            disjoint_cap=cfg["disjoint_cap"],
            narrative_override=cfg["narrative_override"],
            uncontested_threshold=cfg["uncontested_threshold"],
        )

        if ep_eval["decision"] == "matched":
            ep = ep_eval["episode"]
            if kind == "adversarial":
                adv_false_merges += 1
            update_episode_with_observation(ep, obs)
            ep["_labels"].append(obs["_label"])
            continue

        if ep_eval["decision"] == "ambiguous":
            if kind == "adversarial":
                adv_caught += 1
                continue
            if kind == "real":
                real_ambig_prompts += 1
            if ep_eval["episode"]["_labels"][0] == obs["_label"]:
                update_episode_with_observation(ep_eval["episode"], obs)
                ep_eval["episode"]["_labels"].append(obs["_label"])
                continue

        cand_eval = evaluate_candidate_match(
            obs,
            candidates,
            high_threshold=cfg["cand_high_threshold"],
            low_threshold=cfg["low_threshold"],
            w_dense=cfg["w_dense"],
            w_entity=cfg["w_entity"],
            w_topic=cfg["w_topic"],
            disjoint_cap=cfg["disjoint_cap"],
        )

        if kind == "adversarial":
            if cand_eval["decision"] == "matched":
                adv_false_merges += 1
                cand = cand_eval["candidate"]
                for t in obs["topics"]:
                    if t not in cand["topics"]:
                        cand["topics"].append(t)
                for p in obs["entities"]:
                    if p not in cand["participants"]:
                        cand["participants"].append(p)
                cand["related_observations"].append(obs["id"])
                cand["_labels"].append(obs["_label"])
            else:
                adv_caught += 1
            continue

        if cand_eval["decision"] == "matched":
            cand = cand_eval["candidate"]
            for t in obs["topics"]:
                if t not in cand["topics"]:
                    cand["topics"].append(t)
            for p in obs["entities"]:
                if p not in cand["participants"]:
                    cand["participants"].append(p)
            obs_text = (obs.get("text") or "").strip()
            if obs_text and len(obs_text.split()) >= 4:
                prev_sum = (cand.get("summary") or "").strip()
                if not prev_sum:
                    cand["summary"] = obs_text[:240]
                elif obs_text.lower() not in prev_sum.lower():
                    first_clause = prev_sum.split(" | Latest: ")[0][:120].rstrip(".")
                    cand["summary"] = f"{first_clause}. | Latest: {obs_text[:130]}"
            cand["related_observations"].append(obs["id"])
            cand["_labels"].append(obs["_label"])
            cand["last_updated"] = obs["timestamp"]

            if len(cand["related_observations"]) >= cfg["K"]:
                new_ep = {
                    "episode_id": f"ep_{ep_counter:03d}",
                    "title": _build_ep_title_safe(cand),
                    "status": "active",
                    "topics": cand["topics"].copy(),
                    "participants": cand["participants"].copy(),
                    "related_observations": cand["related_observations"].copy(),
                    "created_at": cand["created_at"],
                    "last_updated": cand["last_updated"],
                    "metadata": {"summary": cand.get("summary") or obs_by_id[cand["related_observations"][0]]["text"]},
                    "_labels": cand["_labels"].copy(),
                }
                ep_counter += 1
                episodes.append(new_ep)
                candidates.remove(cand)
        else:
            candidates.append({
                "candidate_id": f"cand_{cand_counter:03d}",
                "title": " / ".join(obs["topics"][:3]),
                "status": "candidate",
                "topics": obs["topics"].copy(),
                "participants": obs["entities"].copy(),
                "summary": (obs.get("text") or "")[:240],
                "related_observations": [obs["id"]],
                "created_at": obs["timestamp"],
                "last_updated": obs["timestamp"],
                "_labels": [obs["_label"]],
            })
            cand_counter += 1

    real_labels = {f"real_{n}" for n in ["robotics", "delivery_agent", "chair_agent", "mall_parking", "hospital_valet", "agri_drone", "fpv_drone", "hybrid_car"]}
    fleeting_labels = {"fleet_3_desk", "fleet_4_trip", "fleet_5_router", "fleet_6_taxes", "fleet_7_guitar"}

    promoted_real = set()
    fleeting_promoted = set()
    stray_promoted = 0
    purity_list = []

    for ep in episodes:
        labels = ep["_labels"]
        dominant = max(set(labels), key=labels.count)
        purity = labels.count(dominant) / len(labels)
        purity_list.append(purity)
        if dominant in real_labels:
            promoted_real.add(dominant)
        elif dominant in fleeting_labels:
            fleeting_promoted.add(dominant)
        else:
            stray_promoted += 1

    avg_purity = (sum(purity_list) / len(purity_list)) * 100 if purity_list else 0.0

    # Composite objective score (balances Recall, Purity, Noise Rejection, Trap Catch, Low Friction)
    objective = (
        (10.0 * len(promoted_real))
        + (0.5 * avg_purity)
        + (1.0 * adv_caught)
        - (6.0 * adv_false_merges)
        - (4.0 * len(fleeting_promoted))
        - (8.0 * stray_promoted)
        - (0.25 * real_ambig_prompts)
    )

    return {
        "episodes": len(episodes),
        "real": len(promoted_real),
        "fleeting": len(fleeting_promoted),
        "stray": stray_promoted,
        "adv_caught": adv_caught,
        "false_merges": adv_false_merges,
        "purity": round(avg_purity, 1),
        "ambig_prompts": real_ambig_prompts,
        "objective": round(objective, 2),
    }


def run_tuning():
    stream = build_blackbox_stream()

    print("=" * 95)
    print("STEP 0: WHITE-BOX VERIFICATION AFTER FIXES")
    print("=" * 95)
    for name, ok, detail in run_whitebox_tests():
        print(f"  [{'PASS' if ok else 'FAIL'}] {name:<54} | {detail}")

    print("\n" + "=" * 95)
    print("STEP 1: RETRIEVAL WEIGHT TUNING (w_dense / w_lexical)")
    print("=" * 95)
    best_ret = None
    for wd, wl in [(0.55, 0.45), (0.65, 0.35), (0.75, 0.25), (0.85, 0.15), (0.95, 0.05)]:
        res = eval_retrieval(stream, wd, wl)
        print(f"  w_dense={wd:.2f}, w_lexical={wl:.2f} -> P@1={res['p1_str']} ({res['p1']*100:.0f}%), P@3={res['p3']*100:.0f}%, MRR={res['mrr']:.4f}")
        if best_ret is None or (res["p1"], res["mrr"]) > (best_ret[0]["p1"], best_ret[0]["mrr"]):
            best_ret = (res, wd, wl)
    print(f"  => Best Retrieval Weights: w_dense={best_ret[1]}, w_lexical={best_ret[2]} (MRR={best_ret[0]['mrr']})")

    # Baseline config before sequential tuning
    cfg = {
        "K": 4,
        "cand_high_threshold": 0.48,
        "w_dense": 0.65,
        "w_entity": 0.20,
        "w_topic": 0.15,
        "high_threshold": 0.52,
        "low_threshold": 0.35,
        "min_margin": 0.08,
        "narrative_override": 0.58,
        "max_total_bonus": 0.08,
        "disjoint_cap": 0.45,
        "uncontested_threshold": 0.46,
    }

    sweeps = [
        ("cand_high_threshold", [0.42, 0.45, 0.48, 0.50, 0.52, 0.55]),
        ("K", [3, 4, 5, 6, 7, 8]),
        ("weights", [(0.55, 0.25, 0.20), (0.60, 0.25, 0.15), (0.65, 0.20, 0.15), (0.70, 0.20, 0.10), (0.75, 0.15, 0.10)]),
        ("high_threshold", [0.46, 0.48, 0.50, 0.52, 0.55, 0.58]),
        ("low_threshold", [0.28, 0.32, 0.35, 0.38, 0.42]),
        ("min_margin", [0.00, 0.04, 0.06, 0.08, 0.10, 0.12]),
        ("narrative_override", [0.45, 0.50, 0.55, 0.58, 0.65, 0.75]),
        ("max_total_bonus", [0.00, 0.04, 0.06, 0.08, 0.12, 0.16]),
    ]

    for param, values in sweeps:
        print("\n" + "=" * 95)
        print(f"TUNING PARAMETER: {param}")
        print("=" * 95)
        print(f"  {'Value':<22} | {'Real':>4} | {'Fleet':>5} | {'AdvCgt':>6} | {'FlseMrg':>7} | {'Purity':>6} | {'Ambig':>5} | {'Obj Score':>9}")
        print("  " + "-" * 86)

        best_val = None
        best_obj = -9999.0
        for val in values:
            trial = dict(cfg)
            if param == "weights":
                trial["w_dense"], trial["w_entity"], trial["w_topic"] = val
            else:
                trial[param] = val
            r = eval_pipeline(stream, trial)
            print(
                f"  {str(val):<22} | {r['real']:>2}/8 | {r['fleeting']:>3}/5 | "
                f"{r['adv_caught']:>3}/40 | {r['false_merges']:>7} | {r['purity']:>5.1f}% | "
                f"{r['ambig_prompts']:>5} | {r['objective']:>9.2f}"
            )
            if r["objective"] > best_obj:
                best_obj = r["objective"]
                best_val = val

        if param == "weights":
            cfg["w_dense"], cfg["w_entity"], cfg["w_topic"] = best_val
        else:
            cfg[param] = best_val
        print(f"  => Locked Optimal {param} = {best_val} (Objective = {best_obj:.2f})")

    print("\n" + "=" * 95)
    print("FINAL TUNED CONFIGURATION")
    print("=" * 95)
    for k, v in cfg.items():
        print(f"  {k}: {v}")


if __name__ == "__main__":
    run_tuning()
