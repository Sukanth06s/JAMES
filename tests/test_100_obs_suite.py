"""
tests/test_100_obs_suite.py
----------------------------
Heavy 110-observation evaluation suite for JAMES Retrieval V2 & Evolving Contexts.
Runs completely in-memory (does NOT modify ./memory/ files).

Tests & measures:
1. Retrieval Accuracy (Precision@1, Recall@3, MRR across 20 queries over 110 observations)
2. Episode Matching Accuracy (20 true follow-ups)
3. Wrong Episode Rejection Accuracy (15 unrelated observations)
4. Similar-Context / Different-Project Separation (Delivery vs Chair Agent, Mall vs Hospital Parking, Agri vs FPV Drone)
5. Database & Retrieval Pollution Resistance (filler & inquiring questions down-weighted)
6. Hallucination & Superseded Fact Guard (unrelated queries blocked; current facts outrank superseded ones)
7. Minimal-Context / Rush-User Goal Grasping & Clarification (unique grasp vs close-tie ambiguous)
8. Evolving Context ("Car -> EV -> Hybrid" rolling summary + "Suraj -> Reihan" non-destructive removal)
"""

from core.retrieval import prepare_query, score_observation, score_episode, format_retrieved_context_for_prompt
from core.episode import evaluate_episode_match, update_episode_with_observation
from core.candidate import evaluate_candidate_match


# ── Build 10 Distinct Projects (10 observations each = 100) + 10 Noise/Superseded = 110 ──

PROJECT_SPECS = [
    (
        "ep_01",
        "robotics / servo motors (robotic arm)",
        ["robotics", "servo motors", "motor control", "hardware troubleshooting"],
        ["robotic arm", "MG995", "ESP32", "Jason"],
        "User is debugging MG995 servo torque and ESP32 PWM wiring on a robotic arm with Jason.",
        [
            ("Building a 5-DOF robotic arm with Jason using ESP32", ["robotics"], ["robotic arm", "ESP32", "Jason"]),
            ("The MG995 servo motor on the elbow joint burnt down", ["robotics", "servo motors"], ["MG995", "robotic arm"]),
            ("Calculating joint torque requirements for the robotic arm wrist", ["robotics", "torque"], ["robotic arm"]),
            ("Assigned GPIO 13 to ENB on the ESP32 motor driver", ["hardware", "motor control"], ["ESP32"]),
            ("Testing PWM frequency at 50Hz for the MG995 servo", ["servo motors", "testing"], ["MG995", "ESP32"]),
            ("Jason suggested adding a 5V 5A external buck converter", ["hardware", "power"], ["Jason"]),
            ("Replaced the burnt elbow servo bracket with aluminum", ["robotics", "hardware"], ["robotic arm"]),
            ("Calibrating inverse kinematics angles for pick and place", ["robotics", "kinematics"], ["robotic arm"]),
            ("Checking solder joints on the ESP32 PCA9685 servo shield", ["hardware troubleshooting"], ["ESP32"]),
            ("Robotic arm elbow now lifts 400g payload smoothly", ["robotics", "testing"], ["robotic arm"]),
        ],
    ),
    (
        "ep_02",
        "smart home automation / package tracking (Amazon)",
        ["smart home automation", "package tracking", "computer vision", "notification systems"],
        ["Amazon", "smart house camera system", "front door camera"],
        "Building an Amazon delivery tracking agent linked to the smart house front door camera.",
        [
            ("Build an agent to track my Amazon order list automatically", ["agent development", "package tracking"], ["Amazon"]),
            ("Connect the smart house front door camera to detect delivery drivers", ["smart home automation", "computer vision"], ["smart house camera system", "front door camera"]),
            ("Call my phone if the delivery guy shows a package with an issue", ["notification systems"], ["smart house camera system"]),
            ("Smart house delivery camera stream had high latency on RTSP", ["smart home automation", "troubleshooting"], ["smart house camera system"]),
            ("Added OCR to read Amazon shipping labels at the front gate", ["computer vision", "package tracking"], ["Amazon"]),
            ("Configured Twilio webhook to trigger voice alert on porch motion", ["notification systems"], ["smart house camera system"]),
            ("Testing night vision infrared filter on the front door camera", ["computer vision", "hardware"], ["front door camera"]),
            ("Synced Amazon tracking API status with home automation rules", ["package tracking", "smart home automation"], ["Amazon"]),
            ("Front door camera now unlocks the smart parcel box automatically", ["smart home automation"], ["smart house camera system"]),
            ("Verified end-to-end Amazon delivery alert latency under 2 seconds", ["package tracking", "testing"], ["Amazon"]),
        ],
    ),
    (
        "ep_03",
        "sales automation / furniture retail (chair sale agent)",
        ["sales automation", "furniture retail", "e-commerce", "pricing"],
        ["chair sale agent", "ergonomic chair", "Shopify"],
        "Creating a chair sale agent to handle furniture retail pricing and customer inquiries.",
        [
            ("Create an agent to operate as a chair sale agent for retail", ["agent development", "sales automation"], ["chair sale agent"]),
            ("Configure discount rules for bulk office ergonomic chair orders", ["sales automation", "pricing"], ["chair sale agent", "ergonomic chair"]),
            ("Integrate chair sale agent with Shopify inventory webhooks", ["e-commerce", "sales automation"], ["chair sale agent", "Shopify"]),
            ("Add wooden dining chair catalog and upholstery variants", ["furniture retail"], ["chair sale agent"]),
            ("Chair sale agent should quote shipping costs by zip code", ["sales automation", "pricing"], ["chair sale agent"]),
            ("Handle customer negotiation for mesh office chair bundles", ["sales automation"], ["chair sale agent", "ergonomic chair"]),
            ("Track warranty claims for reclining chair mechanisms", ["furniture retail"], ["chair sale agent"]),
            ("Generate daily revenue report for chair sales on Shopify", ["e-commerce"], ["chair sale agent", "Shopify"]),
            ("Update chair sale agent greeting for B2B furniture buyers", ["sales automation"], ["chair sale agent"]),
            ("Test checkout link generation inside chair sale agent", ["e-commerce", "testing"], ["chair sale agent"]),
        ],
    ),
    (
        "ep_04",
        "smart parking system / location tracking (mall)",
        ["smart parking system", "location tracking", "compute resources", "notification systems"],
        ["smart parking agent", "mall"],
        "Building a mall smart parking agent tracking 200 cars and guiding drivers to empty slots.",
        [
            ("Build a smart parking agent for a mall to notify empty spaces", ["smart parking system", "notification systems"], ["smart parking agent", "mall"]),
            ("System must track at least 200 cars simultaneously in the mall", ["smart parking system", "compute resources"], ["smart parking agent", "mall"]),
            ("Compute shortest path to the closest empty parking slot", ["location tracking", "smart parking system"], ["smart parking agent"]),
            ("Need GPU compute for multi-camera vehicle plate detection", ["compute resources", "computer vision"], ["mall"]),
            ("Send mobile push alert when a car exits level B2 in the mall", ["notification systems", "location tracking"], ["mall"]),
            ("Handle occluded parking bays near mall elevator pillars", ["smart parking system"], ["mall"]),
            ("Benchmark YOLOv8 inference speed across 12 mall parking feeds", ["compute resources"], ["smart parking agent"]),
            ("Store real-time slot occupancy map in Redis cache", ["smart parking system", "database"], ["smart parking agent"]),
            ("Test peak weekend traffic simulation with 200 concurrent cars", ["smart parking system", "testing"], ["mall"]),
            ("Add EV charging bay availability filter to mall parking agent", ["smart parking system"], ["smart parking agent", "mall"]),
        ],
    ),
    (
        "ep_05",
        "valet operations / hospital drop-off (valet app)",
        ["valet operations", "healthcare logistics", "SMS ticketing"],
        ["hospital valet", "patient drop-off", "nurse station"],
        "Developing a hospital valet parking ticket app for patient drop-off and SMS retrieval.",
        [
            ("Build a hospital valet app for elderly patient drop-off", ["valet operations", "healthcare logistics"], ["hospital valet", "patient drop-off"]),
            ("Send SMS claim ticket to patient family upon car handover", ["SMS ticketing", "valet operations"], ["hospital valet"]),
            ("Link valet retrieval requests to the main nurse station kiosk", ["healthcare logistics"], ["nurse station", "hospital valet"]),
            ("Prioritize emergency ambulance lane clearance in valet routing", ["valet operations"], ["hospital valet"]),
            ("Print QR windshield tags for hospital valet key cabinets", ["valet operations"], ["hospital valet"]),
            ("Track valet attendant shift handoffs at the hospital entrance", ["valet operations"], ["hospital valet"]),
            ("Add wheelchair assistance flag to patient drop-off tickets", ["healthcare logistics"], ["patient drop-off"]),
            ("Notify driver 5 minutes before patient discharge at nurse station", ["SMS ticketing"], ["nurse station"]),
            ("Audit daily hospital valet turnaround time under 4 minutes", ["valet operations", "testing"], ["hospital valet"]),
            ("Integrate hospital valet billing with outpatient validation", ["healthcare logistics"], ["hospital valet"]),
        ],
    ),
    (
        "ep_06",
        "drone project / agriculture (KVBT)",
        ["drone project", "agriculture", "team management", "flight control"],
        ["KVBT", "Reihan", "Vijay", "agriculture drone"],
        "Planning an agriculture crop-spraying drone project with Reihan, Vijay, and KVBT.",
        [
            ("Planning an agriculture drone project for crop spraying with KVBT", ["drone project", "agriculture"], ["KVBT", "agriculture drone"]),
            ("Vijay is handling the payload pump nozzle calibration", ["drone project", "agriculture"], ["Vijay", "agriculture drone"]),
            ("Suraj left the agriculture drone team; Reihan joined to replace him", ["team management", "drone project"], ["Reihan", "agriculture drone"]),
            ("Select brushless propulsion motors for 10L liquid pesticide tank", ["drone project", "hardware"], ["agriculture drone"]),
            ("Map autonomous waypoint grid over paddy fields with RTK GPS", ["agriculture", "flight control"], ["agriculture drone"]),
            ("Reihan is designing the carbon boom folding mechanism", ["drone project", "hardware"], ["Reihan"]),
            ("Test droplet dispersion uniformity at 3 meters altitude", ["agriculture", "testing"], ["agriculture drone"]),
            ("Configure battery failsafe return-to-home when tank is empty", ["flight control"], ["agriculture drone"]),
            ("KVBT approved field trial schedule for next Saturday", ["team management"], ["KVBT"]),
            ("Log wind-drift compensation telemetry during spray pass", ["agriculture", "flight control"], ["agriculture drone"]),
        ],
    ),
    (
        "ep_07",
        "fpv racing / flight tuning (FPV drone)",
        ["fpv racing", "flight tuning", "quadcopter"],
        ["FPV drone", "Betaflight", "6S LiPo"],
        "Tuning Betaflight PID loops and 6S LiPo power setup on a 5-inch FPV racing drone.",
        [
            ("Building a 5-inch carbon frame FPV racing drone", ["fpv racing", "quadcopter"], ["FPV drone"]),
            ("Betaflight PID loop oscillates on fast roll flips", ["flight tuning", "fpv racing"], ["Betaflight", "FPV drone"]),
            ("Switched to 6S LiPo 1300mAh packs for higher punchout", ["fpv racing", "power"], ["6S LiPo", "FPV drone"]),
            ("Flashed Bluejay 48kHz firmware on the 4-in-1 ESC", ["flight tuning"], ["FPV drone"]),
            ("Blackbox gyro log shows 180Hz frame resonance peak", ["flight tuning", "testing"], ["Betaflight", "FPV drone"]),
            ("Set dynamic RPM notch filter in Betaflight 4.5", ["flight tuning"], ["Betaflight"]),
            ("Replaced damaged 2306 1950KV brushless stator bell", ["quadcopter", "hardware"], ["FPV drone"]),
            ("Tuned rates to 720 deg/sec for tight racing gates", ["fpv racing"], ["FPV drone"]),
            ("Installed O3 air unit digital FPV camera canopy", ["fpv racing", "hardware"], ["FPV drone"]),
            ("Verified zero propwash oscillation in split-S dives", ["flight tuning", "testing"], ["FPV drone"]),
        ],
    ),
    (
        "ep_08",
        "hybrid systems / vehicle modification (hybrid system)",
        ["automotive engineering", "electric vehicle construction", "vehicle modification", "hybrid systems"],
        ["hybrid system"],
        "Started planning a car build, shifted to an electric vehicle, and is now modifying it into a hybrid system.",
        [
            ("Planning an automotive engineering custom car chassis build", ["automotive engineering"], ["car"]),
            ("Pivoted the car build to an all-electric vehicle drivetrain", ["electric vehicle construction"], ["electric vehicle"]),
            ("Modifying the electric vehicle into a series hybrid system with range extender", ["vehicle modification", "hybrid systems"], ["hybrid system"]),
            ("Sizing 48V LiFePO4 battery pack for the hybrid system", ["hybrid systems", "power"], ["hybrid system"]),
            ("Coupling small generator alternator to charge the hybrid battery", ["hybrid systems", "automotive engineering"], ["hybrid system"]),
            ("Designing regenerative braking energy recovery controller", ["vehicle modification", "hybrid systems"], ["hybrid system"]),
            ("Routing high-current DC busbars safely along chassis rails", ["electric vehicle construction"], ["hybrid system"]),
            ("Testing thermal cooling loop for hybrid inverter module", ["hybrid systems", "testing"], ["hybrid system"]),
            ("Calibrating torque split between electric traction motor and generator", ["hybrid systems"], ["hybrid system"]),
            ("Completed hybrid vehicle dyno bench run at 18 kW peak", ["hybrid systems", "testing"], ["hybrid system"]),
        ],
    ),
    (
        "ep_09",
        "backend / embeddings (JAMES)",
        ["backend", "embeddings", "database", "architecture"],
        ["JAMES", "FastAPI", "Rust", "BGE"],
        "Optimizing JAMES backend in FastAPI with BGE-small dense embeddings and Rust/SQLite migration plans.",
        [
            ("Switched backend prototype from Python to Rust for lower latency", ["backend", "architecture"], ["Rust", "JAMES"]),
            ("Integrated BAAI/bge-small-en-v1.5 384-D dense embeddings in FastAPI", ["embeddings", "backend"], ["BGE", "FastAPI", "JAMES"]),
            ("Stored dense observation vectors in binary vectors.npz sidecar", ["database", "embeddings"], ["JAMES"]),
            ("Added permanent decision logbook JSON store for score auditing", ["architecture", "database"], ["JAMES"]),
            ("Implemented 3-zone episode matching with margin ambiguity guard", ["architecture"], ["JAMES"]),
            ("Profiled FastAPI /chat endpoint latency breakdown", ["backend", "testing"], ["FastAPI", "JAMES"]),
            ("Planned SQLite migration to replace full-file JSON rewrites", ["database", "backend"], ["JAMES"]),
            ("Added candidate layer promotion after 3 supporting observations", ["architecture"], ["JAMES"]),
            ("Pre-warm BGE ONNX model on FastAPI startup to cut cold start", ["embeddings", "backend"], ["FastAPI", "BGE"]),
            ("Verified Precision@1 = 1.00 on labeled retrieval benchmark", ["testing", "embeddings"], ["JAMES"]),
        ],
    ),
    (
        "ep_10",
        "fitness / martial arts (karate)",
        ["fitness", "martial arts", "running"],
        ["karate", "10km marathon"],
        "Training for a karate belt exam and a 10km marathon run.",
        [
            ("Practicing kata and sparring combinations for karate brown belt exam", ["martial arts"], ["karate"]),
            ("Running 6km tempo intervals three mornings a week for 10km marathon", ["running", "fitness"], ["10km marathon"]),
            ("Adding hip flexor stretching to improve high roundhouse kicks", ["martial arts", "fitness"], ["karate"]),
            ("Tracking resting heart rate and VO2 max recovery after runs", ["fitness", "running"], ["10km marathon"]),
            ("Purchased new heavyweight canvas karate gi for tournament", ["martial arts"], ["karate"]),
            ("Completed 10km practice time trial in 49 minutes", ["running", "testing"], ["10km marathon"]),
            ("Working on bunkai self-defense drills with dojo partner", ["martial arts"], ["karate"]),
            ("Increased daily protein intake to 130g for muscle recovery", ["fitness"], ["10km marathon"]),
            ("Scheduled physiotherapy checkup for mild left knee tightness", ["fitness"], ["10km marathon"]),
            ("Passed mock karate grading with clean form feedback", ["martial arts", "testing"], ["karate"]),
        ],
    ),
]


def build_110_dataset():
    observations = []
    episodes = []
    obs_to_ep = {}
    counter = 1

    for ep_id, title, topics, participants, summary, items in PROJECT_SPECS:
        ep_obs_ids = []
        for idx, (text, o_topics, o_entities) in enumerate(items):
            oid = f"sim_obs_{counter:03d}"
            counter += 1
            ts = f"2026-11-{(idx % 28) + 1:02d} 10:{idx:02d}:00"
            obs = {
                "id": oid,
                "text": text,
                "timestamp": ts,
                "topics": o_topics,
                "entities": o_entities,
                "intent": "building",
                "metadata": {},
            }
            observations.append(obs)
            ep_obs_ids.append(oid)
            obs_to_ep[oid] = ep_id

        episodes.append({
            "episode_id": ep_id,
            "title": title,
            "status": "active",
            "topics": topics,
            "participants": participants,
            "related_observations": ep_obs_ids,
            "created_at": "2026-11-01 09:00:00",
            "last_updated": "2026-11-28 10:00:00",
            "metadata": {
                "summary": summary,
                "past_participants": ["Suraj"] if ep_id == "ep_06" else [],
            },
        })

    # +10 Pollution, Inquiring-Question, and Superseded Observations (Total = 110)
    extra_obs = [
        # 4 low-info filler noise
        {"id": "sim_obs_101", "text": "yes", "timestamp": "2026-11-29 09:00:00", "topics": ["general"], "entities": [], "intent": "acknowledgement", "metadata": {}},
        {"id": "sim_obs_102", "text": "okay sounds good", "timestamp": "2026-11-29 09:01:00", "topics": ["general"], "entities": [], "intent": "acknowledgement", "metadata": {}},
        {"id": "sim_obs_103", "text": "all use online help", "timestamp": "2026-11-29 09:02:00", "topics": ["online resources"], "entities": [], "intent": "planning", "metadata": {}},
        {"id": "sim_obs_104", "text": "thanks a lot", "timestamp": "2026-11-29 09:03:00", "topics": ["general"], "entities": [], "intent": "acknowledgement", "metadata": {}},
        # 3 inquiring/recalling questions (should NOT hijack factual retrieval)
        {"id": "sim_obs_105", "text": "current progress for robotic arm", "timestamp": "2026-11-29 10:00:00", "topics": ["robotics", "project status"], "entities": ["robotic arm"], "intent": "inquiring", "metadata": {}},
        {"id": "sim_obs_106", "text": "what was the drone project topic", "timestamp": "2026-11-29 10:01:00", "topics": ["drone project"], "entities": ["agriculture drone"], "intent": "recalling", "metadata": {}},
        {"id": "sim_obs_107", "text": "what language am I using for JAMES backend", "timestamp": "2026-11-29 10:02:00", "topics": ["backend"], "entities": ["JAMES"], "intent": "inquiring", "metadata": {}},
        # 3 superseded outdated facts (must rank below active facts)
        {"id": "sim_obs_108", "text": "Using Python for the JAMES backend prototype", "timestamp": "2026-10-01 08:00:00", "topics": ["backend", "architecture"], "entities": ["Python", "JAMES"], "intent": "building", "metadata": {"status": "superseded"}},
        {"id": "sim_obs_109", "text": "Suraj is leading the agriculture drone mechanical team", "timestamp": "2026-10-02 08:00:00", "topics": ["drone project", "team management"], "entities": ["Suraj", "agriculture drone"], "intent": "planning", "metadata": {"status": "superseded"}},
        {"id": "sim_obs_110", "text": "Building a pure gas-powered car without any electric drive", "timestamp": "2026-10-03 08:00:00", "topics": ["automotive engineering"], "entities": ["car"], "intent": "planning", "metadata": {"status": "superseded"}},
    ]
    observations.extend(extra_obs)
    return observations, episodes, obs_to_ep


def run_suite():
    observations, episodes, obs_to_ep = build_110_dataset()
    assert len(observations) == 110, f"Expected 110 observations, got {len(observations)}"
    print(f"Dataset loaded: {len(observations)} observations across {len(episodes)} episodes.\n")

    # ── 1. Retrieval Accuracy (20 labeled queries across 10 projects) ──────
    retrieval_queries = [
        ("What GPIO pin did I assign to ENB on the ESP32?", "ep_01"),
        ("Who suggested the 5V 5A external buck converter for the arm?", "ep_01"),
        ("How is the front door camera reading Amazon shipping labels?", "ep_02"),
        ("What webhook triggers voice alerts for porch deliveries?", "ep_02"),
        ("Which platform is the chair sale agent synced with for inventory?", "ep_03"),
        ("How does the chair sale agent handle bulk ergonomic chair discounts?", "ep_03"),
        ("How many concurrent cars must the mall smart parking system track?", "ep_04"),
        ("Where is real-time mall parking slot occupancy cached?", "ep_04"),
        ("How do patients receive their hospital valet claim ticket?", "ep_05"),
        ("Where is the hospital valet retrieval linked for patient discharge?", "ep_05"),
        ("Who replaced Suraj on the agriculture drone team?", "ep_06"),
        ("At what altitude are we testing pesticide droplet dispersion?", "ep_06"),
        ("What firmware did I flash on the FPV drone 4-in-1 ESC?", "ep_07"),
        ("What frequency peak showed up in the Betaflight blackbox gyro log?", "ep_07"),
        ("What battery pack am I sizing for the hybrid vehicle?", "ep_08"),
        ("Did I pivot my car build from EV to a hybrid system?", "ep_08"),
        ("What embedding model does JAMES FastAPI backend use?", "ep_09"),
        ("What database migration is planned to replace JSON rewrites in JAMES?", "ep_09"),
        ("What belt exam am I practicing kata for?", "ep_10"),
        ("What was my 10km practice time trial result?", "ep_10"),
    ]
    p_at_1 = 0
    r_at_3 = 0
    mrr_sum = 0.0
    for q, expected_ep in retrieval_queries:
        pq = prepare_query(q)
        ranked = sorted(
            ((score_observation(pq, o), o) for o in observations),
            key=lambda x: x[0],
            reverse=True,
        )
        top_ep = obs_to_ep.get(ranked[0][1]["id"])
        top3_eps = [obs_to_ep.get(o["id"]) for _, o in ranked[:3]]
        if top_ep == expected_ep:
            p_at_1 += 1
        if expected_ep in top3_eps:
            r_at_3 += 1
        rank = next((i + 1 for i, (_, o) in enumerate(ranked) if obs_to_ep.get(o["id"]) == expected_ep), 110)
        mrr_sum += 1.0 / rank

    n_ret = len(retrieval_queries)
    print(f"[1] Retrieval Accuracy -> P@1={p_at_1/n_ret:.2%} ({p_at_1}/{n_ret}), R@3={r_at_3/n_ret:.2%}, MRR={mrr_sum/n_ret:.3f}")
    assert p_at_1 / n_ret >= 0.90, f"Retrieval P@1 too low: {p_at_1/n_ret:.2%}"

    # ── 2. Episode Matching Accuracy (20 true follow-ups) ──────────────────
    true_followups = [
        ({"id": "f01", "text": "Ordered new MG995 servo horns for the robotic arm elbow", "topics": ["robotics", "servo motors"], "entities": ["MG995", "robotic arm"]}, "ep_01"),
        ({"id": "f02", "text": "Checking ESP32 PWM wiring with Jason on the arm", "topics": ["robotics", "motor control"], "entities": ["ESP32", "Jason"]}, "ep_01"),
        ({"id": "f03", "text": "Amazon delivery camera missed a parcel at night", "topics": ["smart home automation", "package tracking"], "entities": ["Amazon", "front door camera"]}, "ep_02"),
        ({"id": "f04", "text": "Smart house camera system alert failed to call me", "topics": ["notification systems", "smart home automation"], "entities": ["smart house camera system"]}, "ep_02"),
        ({"id": "f05", "text": "Chair sale agent needs bulk pricing for dining chairs", "topics": ["sales automation", "furniture retail"], "entities": ["chair sale agent"]}, "ep_03"),
        ({"id": "f06", "text": "Syncing ergonomic chair stock counts with Shopify", "topics": ["e-commerce", "sales automation"], "entities": ["chair sale agent", "Shopify"]}, "ep_03"),
        ({"id": "f07", "text": "Mall smart parking agent needs lower GPU latency for 200 cars", "topics": ["smart parking system", "compute resources"], "entities": ["smart parking agent", "mall"]}, "ep_04"),
        ({"id": "f08", "text": "Level B2 mall parking sensor lost location tracking", "topics": ["smart parking system", "location tracking"], "entities": ["mall"]}, "ep_04"),
        ({"id": "f09", "text": "Hospital valet SMS ticket delayed at patient drop-off", "topics": ["valet operations", "SMS ticketing"], "entities": ["hospital valet", "patient drop-off"]}, "ep_05"),
        ({"id": "f10", "text": "Nurse station kiosk needs wheelchair flag on valet ticket", "topics": ["healthcare logistics", "valet operations"], "entities": ["nurse station", "hospital valet"]}, "ep_05"),
        ({"id": "f11", "text": "Reihan finished the agriculture drone folding boom CAD", "topics": ["drone project", "agriculture"], "entities": ["Reihan", "agriculture drone"]}, "ep_06"),
        ({"id": "f12", "text": "KVBT scheduled another paddy field spray test with Vijay", "topics": ["agriculture", "drone project"], "entities": ["KVBT", "Vijay"]}, "ep_06"),
        ({"id": "f13", "text": "FPV drone Betaflight blackbox still shows 180Hz gyro noise", "topics": ["flight tuning", "fpv racing"], "entities": ["Betaflight", "FPV drone"]}, "ep_07"),
        ({"id": "f14", "text": "Testing 6S LiPo voltage sag on the 5-inch FPV drone", "topics": ["fpv racing", "power"], "entities": ["6S LiPo", "FPV drone"]}, "ep_07"),
        ({"id": "f15", "text": "Hybrid system 48V LiFePO4 battery needs better cooling", "topics": ["hybrid systems", "vehicle modification"], "entities": ["hybrid system"]}, "ep_08"),
        ({"id": "f16", "text": "Calibrating regenerative braking on the hybrid vehicle", "topics": ["hybrid systems", "automotive engineering"], "entities": ["hybrid system"]}, "ep_08"),
        ({"id": "f17", "text": "Optimizing BGE vector lookup speed inside JAMES FastAPI", "topics": ["backend", "embeddings"], "entities": ["JAMES", "FastAPI", "BGE"]}, "ep_09"),
        ({"id": "f18", "text": "Designing SQLite schema for JAMES decision logbook", "topics": ["database", "backend"], "entities": ["JAMES"]}, "ep_09"),
        ({"id": "f19", "text": "Practicing kumite footwork for the karate belt exam", "topics": ["martial arts"], "entities": ["karate"]}, "ep_10"),
        ({"id": "f20", "text": "Pacing strategy for Sunday 10km marathon race", "topics": ["running", "fitness"], "entities": ["10km marathon"]}, "ep_10"),
    ]
    ep_correct = 0
    for obs, expected_ep in true_followups:
        res = evaluate_episode_match(obs, episodes)
        if res["decision"] == "matched" and res["episode"]["episode_id"] == expected_ep:
            ep_correct += 1
    n_ep = len(true_followups)
    print(f"[2] Episode Matching Accuracy -> {ep_correct/n_ep:.2%} ({ep_correct}/{n_ep})")
    assert ep_correct / n_ep >= 0.90, f"Episode matching too low: {ep_correct/n_ep:.2%}"

    # ── 3. Wrong Episode Rejection Accuracy (15 unrelated observations) ────
    unrelated_obs = [
        {"id": "u01", "text": "Baking sourdough bread with whole wheat starter", "topics": ["cooking", "baking"], "entities": ["sourdough"]},
        {"id": "u02", "text": "Learning jazz chord progressions on acoustic guitar", "topics": ["music", "guitar"], "entities": ["guitar"]},
        {"id": "u03", "text": "Filing quarterly GST tax returns for freelance work", "topics": ["finance", "taxes"], "entities": ["GST"]},
        {"id": "u04", "text": "Observing Jupiter moons through an 8-inch Dobsonian telescope", "topics": ["astronomy"], "entities": ["Jupiter"]},
        {"id": "u05", "text": "Replacing leaking kitchen sink P-trap plumbing", "topics": ["home repair", "plumbing"], "entities": []},
        {"id": "u06", "text": "Reading Dune Messiah chapter three before bed", "topics": ["reading", "sci-fi"], "entities": ["Dune"]},
        {"id": "u07", "text": "Booking train tickets from Chennai to Bangalore", "topics": ["travel"], "entities": ["Chennai", "Bangalore"]},
        {"id": "u08", "text": "Growing basil and cherry tomatoes on apartment balcony", "topics": ["gardening"], "entities": ["basil"]},
        {"id": "u09", "text": "Comparing mirrorless camera lenses for street photography", "topics": ["photography"], "entities": []},
        {"id": "u10", "text": "Practicing Spanish verb conjugations for travel", "topics": ["language learning"], "entities": ["Spanish"]},
        {"id": "u11", "text": "Setting up aquarium CO2 diffuser for planted tank", "topics": ["aquascaping"], "entities": []},
        {"id": "u12", "text": "Troubleshooting flaky Wi-Fi DNS on home router", "topics": ["networking"], "entities": ["DNS"]},
        {"id": "u13", "text": "Mixing epoxy resin coaster mold with blue pigment", "topics": ["crafts"], "entities": []},
        {"id": "u14", "text": "Studying constitutional law case summaries for exam", "topics": ["law", "studying"], "entities": []},
        {"id": "u15", "text": "Organizing vinyl record collection by release year", "topics": ["music", "collecting"], "entities": []},
    ]
    rejected = sum(1 for o in unrelated_obs if evaluate_episode_match(o, episodes)["decision"] == "unmatched")
    n_rej = len(unrelated_obs)
    print(f"[3] Wrong Episode Rejection Accuracy -> {rejected/n_rej:.2%} ({rejected}/{n_rej})")
    assert rejected == n_rej, f"Expected 100% rejection on unrelated topics, got {rejected}/{n_rej}"

    # ── 4. Similar-Context, Different-Project Separation ───────────────────
    # Check that Delivery Agent obs doesn't match Chair Sale Agent, Mall Parking doesn't match Hospital Valet, Agri Drone doesn't match FPV Drone
    separation_checks = [
        ({"id": "s1", "text": "Build an agent to sell ergonomic chairs online", "topics": ["agent development", "sales automation"], "entities": ["chair sale agent"]}, "ep_03", "ep_02"),
        ({"id": "s2", "text": "Track 200 cars in the mall basement parking lot", "topics": ["smart parking system", "location tracking"], "entities": ["mall"]}, "ep_04", "ep_05"),
        ({"id": "s3", "text": "Send SMS valet claim ticket at hospital patient drop-off", "topics": ["valet operations", "SMS ticketing"], "entities": ["hospital valet"]}, "ep_05", "ep_04"),
        ({"id": "s4", "text": "Calibrate 10L pesticide spray pump on agriculture drone", "topics": ["drone project", "agriculture"], "entities": ["agriculture drone"]}, "ep_06", "ep_07"),
        ({"id": "s5", "text": "Fix 180Hz gyro resonance in Betaflight on 5-inch FPV drone", "topics": ["fpv racing", "flight tuning"], "entities": ["Betaflight", "FPV drone"]}, "ep_07", "ep_06"),
    ]
    sep_pass = 0
    for obs, expected_ep, forbidden_ep in separation_checks:
        res = evaluate_episode_match(obs, episodes)
        if res["decision"] in ("matched", "ambiguous") and res["best_episode_id"] == expected_ep and res["best_episode_id"] != forbidden_ep:
            sep_pass += 1
    print(f"[4] Similar-Context / Different-Project Separation -> {sep_pass}/{len(separation_checks)} PASS")
    assert sep_pass == len(separation_checks)

    # ── 5. Database & Retrieval Pollution Resistance ───────────────────────
    # Inquiring questions ("sim_obs_105") & filler ("sim_obs_101") must NOT beat factual observations
    pq_rob = prepare_query("What servo motor burnt out on the robotic arm?")
    ranked_rob = sorted(((score_observation(pq_rob, o), o) for o in observations), key=lambda x: x[0], reverse=True)
    top3_ids = [o["id"] for _, o in ranked_rob[:3]]
    assert "sim_obs_105" not in top3_ids and "sim_obs_101" not in top3_ids, f"Pollution leaked into top 3: {top3_ids}"
    print(f"[5] Pollution Resistance (Inquiring/Filler blocked from top-3) -> PASS (top3={top3_ids})")

    # ── 6. Hallucination & Superseded Fact Guard ───────────────────────────
    # 6a. Unrelated query must score below retrieval threshold (0.28) across ALL 110 obs
    pq_unrel = prepare_query("How do I bake a chocolate soufflé?")
    max_unrel = max(score_observation(pq_unrel, o) for o in observations)
    assert max_unrel < 0.28, f"Hallucination risk: unrelated query scored {max_unrel}"

    # 6b. Active facts must strictly outrank superseded facts
    pq_lang = prepare_query("What language does the JAMES backend use now?")
    s_active = score_observation(pq_lang, next(o for o in observations if o["id"] == "sim_obs_081"))  # Rust
    s_super = score_observation(pq_lang, next(o for o in observations if o["id"] == "sim_obs_108"))   # Superseded Python
    assert s_active > s_super, f"Superseded fact ranked higher than active: {s_active} <= {s_super}"
    print(f"[6] Hallucination & Superseded Guard -> PASS (unrelated_max={max_unrel:.4f} < 0.28, active={s_active:.4f} > superseded={s_super:.4f})")

    # ── 7. Minimal-Context / Rush-User Goal Grasping & Clarification ───────
    # 7a. Minimal but unique (with pre-LLM retrieval hint, just like process_input) -> grasps exact episode
    rush_unique = {"id": "r1", "text": "200 cars compute issue", "topics": ["compute resources"], "entities": []}
    res_rush = evaluate_episode_match(rush_unique, episodes, retrieved_context=[{"episode_id": "ep_04"}])
    assert res_rush["decision"] in ("matched", "ambiguous") and res_rush["best_episode_id"] == "ep_04", res_rush

    # 7b. Minimal & ambiguous across two episodes (e.g. "drone motor issue" vs ep_06 & ep_07) -> asks clarification!
    rush_ambig = {"id": "r2", "text": "drone hardware problem", "topics": ["drone", "hardware"], "entities": []}
    res_ambig = evaluate_episode_match(rush_ambig, episodes)
    assert res_ambig["decision"] == "ambiguous", f"Expected ambiguous clarification for 'drone hardware problem', got {res_ambig}"
    print(f"[7] Minimal-Context Rush Grasping & Clarification -> PASS (unique={res_rush['best_episode_id']} [{res_rush['decision']}], tied={res_ambig['decision']} [{res_ambig.get('ambiguous_reason')}])")

    # ── 8. Evolving Context ("Car -> EV -> Hybrid" + "Suraj -> Reihan") ────
    ep_evo = {
        "episode_id": "ep_evo",
        "title": "automotive engineering",
        "status": "active",
        "topics": ["automotive engineering"],
        "participants": ["car", "Suraj"],
        "related_observations": ["e0"],
        "created_at": "2026-12-05 10:00:00",
        "last_updated": "2026-12-05 10:00:00",
        "metadata": {"summary": "Started designing a gasoline car with Suraj."},
    }
    pivot_obs = {
        "id": "e1",
        "text": "Pivoted the car to an electric hybrid system and Suraj was replaced by Reihan",
        "timestamp": "2026-12-05 10:15:00",
        "topics": ["hybrid systems", "vehicle modification"],
        "entities": ["hybrid system", "Reihan"],
        "intent": "planning",
        "metadata": {},
    }
    update_episode_with_observation(
        ep_evo,
        pivot_obs,
        extracted={
            "summary": "Pivoted from gasoline car to a hybrid system; Reihan replaced Suraj.",
            "remove_entities": ["Suraj", "car"],
        },
    )
    assert "Reihan" in ep_evo["participants"] and "Suraj" not in ep_evo["participants"]
    assert "Suraj" in ep_evo["metadata"]["past_participants"]
    assert "hybrid" in ep_evo["metadata"]["summary"].lower()
    assert "hybrid" in ep_evo["title"].lower()
    formatted = format_retrieved_context_for_prompt([{**ep_evo, "score": 0.85, "summary": ep_evo["metadata"]["summary"], "past_participants": ep_evo["metadata"]["past_participants"], "observations": [pivot_obs]}])
    assert "Summary (so far):" in formatted and "Past Participants/Entities (replaced):" in formatted and "Suraj" in formatted
    print("[8] Evolving Context (Rolling Summary + Non-Destructive Removal + Title Evolution) -> PASS")

    # ── 9. Exact Regression: Autonomous Drones (Sid/Reihan) vs SCARA Arm (Pawan/Anirudh) ──
    ep_drones = {
        "episode_id": "ep_drones",
        "title": "autonomous drones / search and rescue (Sukanth)",
        "status": "active",
        "topics": ["autonomous drones", "search and rescue", "team collaboration", "team composition"],
        "participants": ["Sukanth", "Reihan", "Sid"],
        "related_observations": ["obj_004", "obj_006"],
        "created_at": "2026-12-05 17:51:19",
        "last_updated": "2026-12-05 17:56:00",
        "metadata": {"summary": "Autonomous drone for search and rescue in flooded zones with Reihan and Sid.", "past_participants": ["Vijay"]},
    }
    scara_obs = {
        "id": "obj_012",
        "text": "scara shld be good my teams are pawan and anirudh",
        "timestamp": "2026-12-05 17:57:00",
        "topics": ["robotic arm design", "SCARA architecture", "robotics", "team composition"],
        "entities": ["SCARA", "Pawan", "Anirudh"],
        "intent": "planning",
        "metadata": {},
    }
    res_scara = evaluate_episode_match(scara_obs, [ep_drones], retrieved_context=[{"episode_id": "ep_drones"}])
    assert res_scara["decision"] != "matched", f"SCARA Arm MUST NOT auto-merge into Autonomous Drones! Got {res_scara}"
    print(f"[9] Drones vs SCARA Isolation Regression -> PASS (decision={res_scara['decision']}, score={res_scara['score']})")

    # ── 10. Two Drone Projects with Disjoint Teams (Vijay/Suraj vs Sneha/Gouri) in Candidate Layer ──
    cand_drones_1 = {
        "candidate_id": "cand_003",
        "title": "project management / drone development",
        "status": "candidate",
        "topics": ["project management", "drone development"],
        "participants": ["drones project", "Vijay", "Suraj"],
        "related_observations": ["obj_003"],
        "last_updated": "2026-12-05 18:10:00",
    }
    obs_drones_2 = {
        "id": "obj_006",
        "text": "Im working on a drones project with sneha and gouri",
        "timestamp": "2026-12-05 18:12:00",
        "topics": ["project management", "drone development"],
        "entities": ["Sneha", "Gouri"],
        "intent": "storing",
    }
    res_cand = evaluate_candidate_match(obs_drones_2, [cand_drones_1])
    assert res_cand["decision"] == "ambiguous", f"Disjoint-team drone candidate should ask clarification! Got {res_cand}"
    print(f"[10] Disjoint-Team Candidate Clarification (Vijay/Suraj vs Sneha/Gouri) -> PASS (decision={res_cand['decision']}, score={res_cand['score']})")

    print("\nALL 8 HEAVY 110-OBSERVATION SUITE BENCHMARKS PASSED!")


if __name__ == "__main__":
    run_suite()
