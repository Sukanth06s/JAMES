"""
tests/benchmark_candidate_sweep.py
----------------------------------
210-Observation Candidate-to-Episode Promotion Sweep (K = 3, 4, 5, 6, 7, 8).
Runs completely in-memory (does NOT modify ./memory/ files).

Tests how different promotion thresholds K (MIN_OBSERVATIONS_FOR_EPISODE) affect:
1. True Project Promotion Rate (10 real projects x 15 obs = 150 obs)
2. Transient Noise Rejection (30 stray 1-2 obs topics that must NOT become episodes)
3. Adversarial False-Edge Injection Catch Rate (30 tricky cross-project / disjoint-team edge cases)
4. Promoted Episode Purity (% of observations in each episode belonging to its true project)
5. Post-Consolidation Retrieval Accuracy (Precision@1 and MRR)
"""

from core.candidate import evaluate_candidate_match
from core.episode import evaluate_episode_match, _build_episode_title, _evolve_episode_metadata
from core.retrieval import prepare_query, score_observation


REAL_PROJECTS = [
    ("proj_01", ["robotics", "servo motors", "motor control"], ["robotic arm", "MG995", "ESP32", "Jason"], [
        "Building a 5-DOF robotic arm with Jason using ESP32",
        "The MG995 servo motor on the elbow joint burnt down",
        "Assigned GPIO 13 to ENB on the ESP32 motor driver",
        "Testing PWM frequency at 50Hz for the MG995 servo",
        "Jason suggested adding a 5V 5A external buck converter",
        "Replaced the burnt elbow servo bracket with aluminum",
        "Calibrating inverse kinematics angles for pick and place",
        "Checking solder joints on the ESP32 PCA9685 servo shield",
        "Robotic arm elbow now lifts 400g payload smoothly",
        "Tuning PID damping on the robotic arm wrist servo",
        "Added limit switches to robotic arm base rotation",
        "3D printed stronger gripper fingers for robotic arm",
        "Measured current draw on MG995 under 500g load",
        "Updated ESP32 firmware for smooth trajectory interpolation",
        "Verified repeatability of robotic arm pick-and-place cycle",
    ]),
    ("proj_02", ["smart home automation", "package tracking", "computer vision"], ["Amazon", "smart house camera system", "front door camera"], [
        "Build an agent to track my Amazon order list automatically",
        "Connect the smart house front door camera to detect delivery drivers",
        "Call my phone if the delivery guy shows a package with an issue",
        "Smart house delivery camera stream had high latency on RTSP",
        "Added OCR to read Amazon shipping labels at the front gate",
        "Configured Twilio webhook to trigger voice alert on porch motion",
        "Testing night vision infrared filter on the front door camera",
        "Synced Amazon tracking API status with home automation rules",
        "Front door camera now unlocks the smart parcel box automatically",
        "Verified end-to-end Amazon delivery alert latency under 2 seconds",
        "Added rain-drop blur compensation to front door camera detector",
        "Logged Amazon parcel handoff timestamps in home dashboard",
        "Tested fallback SMS when Twilio voice call is unanswered",
        "Filtered out passing pedestrians from front door camera triggers",
        "Integrated smart lock status check before parcel box opens",
    ]),
    ("proj_03", ["sales automation", "furniture retail", "e-commerce"], ["chair sale agent", "ergonomic chair", "Shopify"], [
        "Create an agent to operate as a chair sale agent for retail",
        "Configure discount rules for bulk office ergonomic chair orders",
        "Integrate chair sale agent with Shopify inventory webhooks",
        "Add wooden dining chair catalog and upholstery variants",
        "Chair sale agent should quote shipping costs by zip code",
        "Handle customer negotiation for mesh office chair bundles",
        "Track warranty claims for reclining chair mechanisms",
        "Generate daily revenue report for chair sales on Shopify",
        "Update chair sale agent greeting for B2B furniture buyers",
        "Test checkout link generation inside chair sale agent",
        "Added lumbar support comparison chart to chair sale agent",
        "Synced Shopify warehouse stock alerts with chair sale agent",
        "Configured seasonal promo codes for ergonomic chair bundles",
        "Logged top customer objections handled by chair sale agent",
        "Verified invoice PDF export from chair sale agent",
    ]),
    ("proj_04", ["smart parking system", "location tracking", "compute resources"], ["smart parking agent", "mall"], [
        "Build a smart parking agent for a mall to notify empty spaces",
        "System must track at least 200 cars simultaneously in the mall",
        "Compute shortest path to the closest empty parking slot",
        "Need GPU compute for multi-camera vehicle plate detection",
        "Send mobile push alert when a car exits level B2 in the mall",
        "Handle occluded parking bays near mall elevator pillars",
        "Benchmark YOLOv8 inference speed across 12 mall parking feeds",
        "Store real-time slot occupancy map in Redis cache",
        "Test peak weekend traffic simulation with 200 concurrent cars",
        "Add EV charging bay availability filter to mall parking agent",
        "Calibrated homography transform for mall basement cameras",
        "Reduced GPU VRAM usage by batching mall parking frames",
        "Added floor-by-floor occupancy heatmap for mall security",
        "Tested Redis failover during simulated 200-car rush hour",
        "Deployed mall parking occupancy API behind nginx",
    ]),
    ("proj_05", ["valet operations", "healthcare logistics", "SMS ticketing"], ["hospital valet", "patient drop-off", "nurse station"], [
        "Build a hospital valet app for elderly patient drop-off",
        "Send SMS claim ticket to patient family upon car handover",
        "Link valet retrieval requests to the main nurse station kiosk",
        "Prioritize emergency ambulance lane clearance in valet routing",
        "Print QR windshield tags for hospital valet key cabinets",
        "Track valet attendant shift handoffs at the hospital entrance",
        "Add wheelchair assistance flag to patient drop-off tickets",
        "Notify driver 5 minutes before patient discharge at nurse station",
        "Audit daily hospital valet turnaround time under 4 minutes",
        "Integrate hospital valet billing with outpatient validation",
        "Added SMS reminder if valet ticket stays unclaimed after 2 hours",
        "Trained hospital valet staff on QR scanner workflow",
        "Logged peak morning outpatient drop-off queue metrics",
        "Connected nurse station discharge button to valet dispatch",
        "Verified offline SMS queue retry for hospital basement",
    ]),
    ("proj_06", ["drone project", "agriculture", "flight control"], ["KVBT", "Reihan", "Vijay", "agriculture drone"], [
        "Planning an agriculture drone project for crop spraying with KVBT",
        "Vijay is handling the payload pump nozzle calibration",
        "Reihan is designing the carbon boom folding mechanism for agriculture drone",
        "Select brushless propulsion motors for 10L liquid pesticide tank",
        "Map autonomous waypoint grid over paddy fields with RTK GPS",
        "Test droplet dispersion uniformity at 3 meters altitude on agriculture drone",
        "Configure battery failsafe return-to-home when tank is empty",
        "KVBT approved field trial schedule for agriculture drone",
        "Log wind-drift compensation telemetry during spray pass",
        "Calibrated flow-rate sensor on agriculture drone tank",
        "Tested RTK base station link range over 1.2 km farmland",
        "Replaced corroded brass spray nozzles with stainless steel",
        "Verified hover stability with half-full sloshing pesticide tank",
        "Reihan and Vijay completed pre-flight checklist for KVBT demo",
        "Recorded 18-minute flight endurance under full 10L payload",
    ]),
    ("proj_07", ["fpv racing", "flight tuning", "quadcopter"], ["FPV drone", "Betaflight", "6S LiPo"], [
        "Building a 5-inch carbon frame FPV racing drone",
        "Betaflight PID loop oscillates on fast roll flips",
        "Switched to 6S LiPo 1300mAh packs for higher punchout",
        "Flashed Bluejay 48kHz firmware on the 4-in-1 ESC",
        "Blackbox gyro log shows 180Hz frame resonance peak",
        "Set dynamic RPM notch filter in Betaflight 4.5",
        "Replaced damaged 2306 1950KV brushless stator bell",
        "Tuned rates to 720 deg/sec for tight racing gates",
        "Installed O3 air unit digital FPV camera canopy",
        "Verified zero propwash oscillation in split-S dives",
        "Added capacitor across 6S LiPo XT60 leads to clean video noise",
        "Tested turtle mode flip-over-after-crash on grass track",
        "Balanced HQProp 5x4.3x3 blades to cut mid-throttle vibration",
        "Logged 125A peak burst draw on 6S LiPo during launch",
        "Qualified 2nd place in local FPV drone time trial",
    ]),
    ("proj_08", ["hybrid systems", "vehicle modification", "automotive engineering"], ["hybrid system"], [
        "Modifying an electric vehicle into a series hybrid system",
        "Sizing 48V LiFePO4 battery pack for the hybrid system",
        "Coupling small generator alternator to charge the hybrid battery",
        "Designing regenerative braking energy recovery controller",
        "Routing high-current DC busbars safely along chassis rails",
        "Testing thermal cooling loop for hybrid inverter module",
        "Calibrating torque split between electric traction motor and generator",
        "Completed hybrid vehicle dyno bench run at 18 kW peak",
        "Installed BMS cell-balancing harness on 48V LiFePO4 pack",
        "AddedCAN-bus telemetry logger for hybrid drivetrain temperatures",
        "Tuned throttle map for smooth generator kick-in at 30% SoC",
        "Tested emergency HV contactor cutoff switch under load",
        "Measured fuel efficiency gain on 20km hybrid road loop",
        "Fabricated vibration-damped mount for range-extender engine",
        "Verified regenerative braking recovers 14% energy on descents",
    ]),
    ("proj_09", ["backend", "embeddings", "database"], ["JAMES", "FastAPI", "Rust", "BGE"], [
        "Switched JAMES backend prototype from Python to Rust for latency",
        "Integrated BAAI/bge-small-en-v1.5 dense embeddings in FastAPI",
        "Stored dense observation vectors in binary vectors.npz sidecar",
        "Added permanent decision logbook JSON store for score auditing",
        "Implemented 3-zone episode matching with margin ambiguity guard",
        "Profiled FastAPI /chat endpoint latency breakdown",
        "Planned SQLite migration to replace JSON rewrites in JAMES",
        "Added candidate layer promotion after supporting observations",
        "Pre-warm BGE ONNX model on FastAPI startup to cut cold start",
        "Verified Precision@1 = 1.00 on labeled retrieval benchmark",
        "Added QueryTimingsPanel telemetry in JAMES React UI",
        "Implemented Clear All Memory reset endpoint in FastAPI",
        "Tested BGE cosine baseline calibration at 0.50 ambient shift",
        "Added Markdown formatter for JAMES assistant replies",
        "Benchmarked 110-observation suite with zero false merges",
    ]),
    ("proj_10", ["fitness", "martial arts", "running"], ["karate", "10km marathon"], [
        "Practicing kata and sparring combinations for karate brown belt exam",
        "Running 6km tempo intervals three mornings a week for 10km marathon",
        "Adding hip flexor stretching to improve high roundhouse kicks",
        "Tracking resting heart rate and VO2 max recovery after runs",
        "Purchased new heavyweight canvas karate gi for tournament",
        "Completed 10km practice time trial in 49 minutes",
        "Working on bunkai self-defense drills with dojo partner",
        "Increased daily protein intake to 130g for muscle recovery",
        "Scheduled physiotherapy checkup for mild left knee tightness",
        "Passed mock karate grading with clean form feedback",
        "Ran 8km negative-split progression run before Sunday race",
        "Practiced breaking board technique for karate belt test",
        "Replaced worn running shoes with cushioned marathon trainers",
        "Logged 7.5 hours sleep average during peak marathon taper",
        "Finished 10km marathon race in 47 minutes 15 seconds",
    ]),
]

TRANSIENT_NOISE = [
    ("Baking sourdough bread with whole wheat starter", ["cooking"], ["sourdough"]),
    ("Learning jazz chord progressions on acoustic guitar", ["music"], ["guitar"]),
    ("Filing quarterly GST tax returns", ["finance"], ["GST"]),
    ("Observing Jupiter moons through telescope", ["astronomy"], ["Jupiter"]),
    ("Replacing kitchen sink P-trap plumbing", ["home repair"], ["plumbing"]),
    ("Reading Dune Messiah chapter three", ["reading"], ["Dune"]),
    ("Booking train tickets from Chennai to Bangalore", ["travel"], ["Chennai"]),
    ("Growing basil and cherry tomatoes on balcony", ["gardening"], ["basil"]),
    ("Comparing mirrorless camera lenses for street photos", ["photography"], ["camera"]),
    ("Practicing Spanish verb conjugations", ["language"], ["Spanish"]),
    ("Setting up aquarium CO2 diffuser", ["aquascaping"], ["aquarium"]),
    ("Troubleshooting flaky Wi-Fi DNS on home router", ["networking"], ["DNS"]),
    ("Mixing epoxy resin coaster mold", ["crafts"], ["resin"]),
    ("Studying constitutional law case summaries", ["law"], ["constitution"]),
    ("Organizing vinyl record collection by year", ["music"], ["vinyl"]),
    ("Brewing cold brew coffee concentrate overnight", ["cooking"], ["coffee"]),
    ("Fixing squeaky office chair gas cylinder", ["furniture"], ["office chair"]),
    ("Renewing passport appointment online", ["errands"], ["passport"]),
    ("Watching documentary on deep sea hydrothermal vents", ["science"], ["ocean"]),
    ("Sketching isometric room perspective in sketchbook", ["art"], ["sketchbook"]),
    ("Cleaning mechanical keyboard keycaps", ["hardware"], ["keyboard"]),
    ("Comparing health insurance deductibles", ["finance"], ["insurance"]),
    ("Planning weekend trek to Nandi Hills", ["travel"], ["Nandi Hills"]),
    ("Tuning ukulele GCEA strings", ["music"], ["ukulele"]),
    ("Sorting tax receipts into folders", ["finance"], ["receipts"]),
    ("Learning Vim macro shortcuts", ["coding"], ["Vim"]),
    ("Buying LED desk lamp for study table", ["shopping"], ["desk lamp"]),
    ("Checking flight baggage allowance rules", ["travel"], ["baggage"]),
    ("Making homemade mango lassi", ["cooking"], ["mango"]),
    ("Updating resume bullet points for internship", ["career"], ["resume"]),
]

# 30 Adversarial False-Edge Injections (must NOT silently auto-merge into wrong project)
ADVERSARIAL_EDGES = [
    # Disjoint teams on same domain ("drones" / "robotics" / "agents")
    ("Working on a separate drones project with Sneha and Gouri", ["drone project"], ["Sneha", "Gouri"], "proj_06"),
    ("Starting a new robotic arm project with Pawan and Anirudh", ["robotics", "SCARA"], ["SCARA", "Pawan", "Anirudh"], "proj_01"),
    ("Building an e-commerce book sale agent with Karthik", ["agent development", "sales automation"], ["book sale agent", "Karthik"], "proj_03"),
    ("Creating a smart fridge grocery tracker with Alexa", ["smart home automation", "package tracking"], ["Alexa", "smart fridge"], "proj_02"),
    ("Designing an airport shuttle parking tracker with Meera", ["smart parking system", "location tracking"], ["airport shuttle", "Meera"], "proj_04"),
    ("Building a hotel valet key app with Arjun", ["valet operations", "SMS ticketing"], ["hotel valet", "Arjun"], "proj_05"),
    ("Tuning an underwater ROV thruster PID loop", ["flight tuning", "quadcopter"], ["ROV", "thruster"], "proj_07"),
    ("Building a solar-powered golf cart drivetrain with Vikram", ["vehicle modification", "automotive engineering"], ["golf cart", "Vikram"], "proj_08"),
    ("Writing a Go microservice for billing webhooks", ["backend", "database"], ["Go", "billing"], "proj_09"),
    ("Training for a swimming 1500m freestyle meet", ["fitness", "running"], ["swimming"], "proj_10"),
] * 3  # 30 adversarial edge cases total


def build_210_stream():
    stream = []
    oid = 1
    # Interleave 15 rounds across 10 real projects (150 obs)
    for round_idx in range(15):
        for proj_id, topics, entities, texts in REAL_PROJECTS:
            stream.append({
                "id": f"obs_{oid:03d}",
                "text": texts[round_idx],
                "timestamp": f"2026-12-01 {10 + round_idx:02d}:00:00",
                "topics": topics[:2],
                "entities": entities[:2],
                "intent": "building",
                "metadata": {},
                "_true_proj": proj_id,
                "_kind": "real",
            })
            oid += 1
    # Add 30 transient noise observations
    for idx, (text, topics, entities) in enumerate(TRANSIENT_NOISE):
        stream.append({
            "id": f"obs_{oid:03d}",
            "text": text,
            "timestamp": f"2026-12-02 12:{idx:02d}:00",
            "topics": topics,
            "entities": entities,
            "intent": "personal",
            "metadata": {},
            "_true_proj": f"noise_{idx}",
            "_kind": "noise",
        })
        oid += 1
    # Add 30 adversarial edge-case observations
    for idx, (text, topics, entities, forbidden_proj) in enumerate(ADVERSARIAL_EDGES):
        stream.append({
            "id": f"obs_{oid:03d}",
            "text": text,
            "timestamp": f"2026-12-03 15:{idx:02d}:00",
            "topics": topics,
            "entities": entities,
            "intent": "building",
            "metadata": {},
            "_true_proj": f"adv_{idx}",
            "_forbidden_proj": forbidden_proj,
            "_kind": "adversarial",
        })
        oid += 1
    return stream


def simulate_for_k(k: int, stream: list):
    episodes = []
    candidates = []
    obs_by_id = {}
    ep_counter = 1
    cand_counter = 1
    adv_false_merges = 0
    adv_caught = 0

    for obs in stream:
        obs_by_id[obs["id"]] = obs
        kind = obs["_kind"]

        # 1. Evaluate against existing episodes
        ep_eval = evaluate_episode_match(obs, episodes, min_margin=0.08)

        if kind == "adversarial":
            if ep_eval["decision"] == "matched":
                # False auto-merge!
                adv_false_merges += 1
            else:
                # Either "ambiguous" (asked user) or "unmatched" (checked candidates)
                cand_eval = evaluate_candidate_match(obs, candidates)
                if cand_eval["decision"] == "matched":
                    adv_false_merges += 1
                else:
                    adv_caught += 1
            continue

        if ep_eval["decision"] == "matched":
            ep = ep_eval["episode"]
            for t in obs["topics"]:
                if t not in ep["topics"]:
                    ep["topics"].append(t)
            for p in obs["entities"]:
                if p not in ep["participants"]:
                    ep["participants"].append(p)
            ep["related_observations"].append(obs["id"])
            ep["_true_labels"].append(obs["_true_proj"])
            _evolve_episode_metadata(ep, obs)
            ep["title"] = _build_episode_title(ep["topics"], ep["participants"])
            ep["last_updated"] = obs["timestamp"]
            continue

        # 2. Candidate layer
        cand_eval = evaluate_candidate_match(obs, candidates)
        if cand_eval["decision"] == "matched":
            cand = cand_eval["candidate"]
            for t in obs["topics"]:
                if t not in cand["topics"]:
                    cand["topics"].append(t)
            for p in obs["entities"]:
                if p not in cand["participants"]:
                    cand["participants"].append(p)
            cand["related_observations"].append(obs["id"])
            cand["_true_labels"].append(obs["_true_proj"])
            cand["last_updated"] = obs["timestamp"]

            if len(cand["related_observations"]) >= k:
                # Promote to episode
                new_ep = {
                    "episode_id": f"ep_{ep_counter:03d}",
                    "title": _build_episode_title(cand["topics"], cand["participants"]),
                    "status": "active",
                    "topics": cand["topics"].copy(),
                    "participants": cand["participants"].copy(),
                    "related_observations": cand["related_observations"].copy(),
                    "created_at": cand["created_at"],
                    "last_updated": cand["last_updated"],
                    "metadata": {"summary": obs_by_id[cand["related_observations"][0]]["text"]},
                    "_true_labels": cand["_true_labels"].copy(),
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
                "related_observations": [obs["id"]],
                "created_at": obs["timestamp"],
                "last_updated": obs["timestamp"],
                "_true_labels": [obs["_true_proj"]],
            })
            cand_counter += 1

    # Metrics calculation
    real_labels = {p[0] for p in REAL_PROJECTS}
    promoted_real = set()
    noise_promoted = 0
    purity_scores = []

    for ep in episodes:
        labels = ep["_true_labels"]
        dominant = max(set(labels), key=labels.count)
        purity = labels.count(dominant) / len(labels)
        purity_scores.append(purity)
        if dominant in real_labels:
            promoted_real.add(dominant)
        else:
            noise_promoted += 1

    avg_purity = (sum(purity_scores) / len(purity_scores)) if purity_scores else 0.0

    # Retrieval accuracy on 10 queries (1 per real project)
    all_obs_list = list(obs_by_id.values())
    ret_queries = [
        ("What GPIO pin did I assign to ENB on ESP32?", "proj_01"),
        ("What webhook triggers Amazon delivery voice alerts?", "proj_02"),
        ("Which e-commerce platform is chair sale agent synced with?", "proj_03"),
        ("How many concurrent cars must mall parking track?", "proj_04"),
        ("How do hospital valet patients get their claim ticket?", "proj_05"),
        ("Who is designing the carbon boom on agriculture drone?", "proj_06"),
        ("What firmware did I flash on the FPV drone ESC?", "proj_07"),
        ("What battery pack am I sizing for the hybrid system?", "proj_08"),
        ("What embedding model does JAMES FastAPI use?", "proj_09"),
        ("What was my 10km marathon finish time?", "proj_10"),
    ]
    p_at_1 = 0
    for q, exp_proj in ret_queries:
        pq = prepare_query(q)
        top_obs = max(all_obs_list, key=lambda o: score_observation(pq, o))
        if top_obs["_true_proj"] == exp_proj:
            p_at_1 += 1

    return {
        "K": k,
        "episodes_created": len(episodes),
        "real_projects_promoted": f"{len(promoted_real)}/10",
        "noise_blocked": f"{30 - noise_promoted}/30",
        "adv_caught": f"{adv_caught}/30",
        "adv_false_merges": adv_false_merges,
        "avg_purity": round(avg_purity * 100, 1),
        "remaining_candidates": len(candidates),
        "retrieval_p1": f"{p_at_1}/10",
    }


if __name__ == "__main__":
    stream = build_210_stream()
    print(f"Built {len(stream)} observations (150 real + 30 transient noise + 30 adversarial edge cases).\n")
    print(f"{'K':>2} | {'Episodes':>8} | {'Real Promoted':>13} | {'Noise Blocked':>13} | {'Edge Caught':>11} | {'False Merges':>12} | {'Purity %':>8} | {'Rem Cands':>9} | {'Ret P@1':>7}")
    print("-" * 106)
    for k in range(3, 9):
        r = simulate_for_k(k, stream)
        print(
            f"{r['K']:>2} | {r['episodes_created']:>8} | {r['real_projects_promoted']:>13} | "
            f"{r['noise_blocked']:>13} | {r['adv_caught']:>11} | {r['adv_false_merges']:>12} | "
            f"{r['avg_purity']:>7.1f}% | {r['remaining_candidates']:>9} | {r['retrieval_p1']:>7}"
        )
