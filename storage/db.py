"""
storage/db.py
-------------
every read and write to disk goes through this file
no other modules  should open files directly - they always call these functions.
(swap json for sql lite later)

functions exported:
    load_json(path,default)    -> load file or return default
    save_json(path,data)       -> overwrite a file safely
    append_json(path,item)     -> add one item to json array file
    generate_id(prefix)        -> "obj_001", "epi_002" , etc
    ensure_memory_dir()        -> create ./memory/ if missing
    load_all_vectors()         -> load sidecar vectors from vectors.npz
    save_all_vectors()         -> persist sidecar vectors to vectors.npz
    append_vector()            -> append one vector to vectors.npz
"""

import json       #reading and writing json
import os         #checking whether files / directories exists
import numpy as np
from config import(
    MEMORY_PATH, OBSERVATIONS_FILE, CANDIDATES_FILE, EPISODES_FILE, USER_PROFILE_FILE, ID_COUNTERS_FILE, VECTORS_FILE, DECISION_LOGBOOK_FILE, QUERY_TIMINGS_FILE
)

# ── ensure_memory_dir ────────────────────────────────────────────────────────

def ensure_memory_dir():
    """
    create ./memory/ folder if it does not exists
    called once at start in main.py so every other function can assume the folder is there
    """
    os.makedirs(MEMORY_PATH,exist_ok=True)
    # exist_ok=True means: don't crash if the folder already exists.
 
 
# ── load_json ────────────────────────────────────────────────────────────────
 
def load_json(path:str,default):
    """
    safely loads a json file from disk

    args:
    path    : file path to load
    default : value to return whn file is missing or empty
              (pass [] for array and {} for object)

    it returns parsed Python object (list or dict)

    y 'default' coz on 1st run no memory files exist . so instead of crashing we return default so as to rest of code can run normally
    """
    
    if not os.path.exists(path):
        #file doesn't exists
        return default
    try:
        with open(path,"r",encoding="utf-8") as f:
            content=f.read().strip()
        if not content:
            # file exists but empty 
            return default
        
        return json.loads(content)
    except json.JSONDecodeError:
        # file is corrupted
        print(f"[db] WARNING: could not parse {path} - using default.")
        return default

# ── save_json ────────────────────────────────────────────────────────────────
 
def save_json(path:str,data):
    """
    overwrite a json file with new data

    the write  is done a temp file 1st then renamed
    this is called as atomic write-
    if process crashes halfway through, the original file doesn't get corrupted

    args:
        path : destination file path
        data : any JSON-serialisable Python object (list or dict) 
    """

    tmp_path = path+".tmp"
    try:
        with open(tmp_path,"w",encoding="utf-8") as f:
            # indent 4 makes file readable 
            json.dump(data,f,indent=4)
        
        # safely replaces the original file
        os.replace(tmp_path,path)
    except Exception as e:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise e
 
 
# ── append_json ──────────────────────────────────────────────────────────────

def append_json(path:str,item:dict):
     """
    Add a single dict to a JSON array file.
 
    If the file does not exist yet, it is created with [item] as
    its sole contents.
 
    Args:
        path : path to a JSON file whose top-level value is an array
        item : the dict to append
    """
     existing=load_json(path,default=[])
     if isinstance(existing, dict):
         existing = [existing]
     #load what's already there
     existing.append(item)
     #add the new item in the end of the list
     save_json(path,existing)
     #write the updated list in disk

# ── User profile helpers ─────────────────────────────────────────────────────
 
def load_user_profile()->dict:
     """
    Load the stable user memory object.
    Returns a dict with empty defaults if the file doesn't exist yet.
    """
     default_profile={
         "name":"",
         "interests":[],
         "goals":[],
         "preferences":[],
         "important_people":[],
     }
     return load_json(USER_PROFILE_FILE,default=default_profile)

def save_user_profile(profile:dict):
    """
    Persist the user profile dict back to disk.
    """
    save_json(USER_PROFILE_FILE, profile)

# ── ID generator ─────────────────────────────────────────────────────────────
 
def generate_id(prefix:str)->str:
    """
    return next sequential id for a given prefix
    IDs are stored in memory/id_counters.json so they survive restarts
    """
    counters=load_json(ID_COUNTERS_FILE,default={})
    #load existing counters (or empty dict on 1st run)
    current=counters.get(prefix,0)
    new_count=current+1
    counters[prefix]=new_count
    #update count in memory
    save_json(ID_COUNTERS_FILE,counters)
    #persist the update counter to disk 
    return f"{prefix}_{str(new_count).zfill(3)}"
    #zfill(3) ->pads to 3 digits: 1->"001" 12->"012" 100->"100"

# ── Observation helpers ───────────────────────────────────────────────────────
 
def append_observation(observation:dict):
    """
    saves one observation in observation file
    called by processor.py after building an observation object
    """
    append_json(OBSERVATIONS_FILE,observation)

def load_all_observations()->list:
    """
    return every observation stored
    """
    result = load_json(OBSERVATIONS_FILE,default=[])
    if isinstance(result, dict):
        return [result]
    return result if isinstance(result, list) else []

def update_observation(updated_observation:dict):
    """
    Replace an existing observation in observations.json by id.
    """
    observations = load_all_observations()
    for i, obs in enumerate(observations):
        if obs.get("id") == updated_observation.get("id"):
            observations[i] = updated_observation
            save_json(OBSERVATIONS_FILE, observations)
            return
    observations.append(updated_observation)
    save_json(OBSERVATIONS_FILE, observations)

# ── Episode helpers ───────────────────────────────────────────────────────────
 
def append_episode(episode:dict):
    """
    save a brand new episode to episode file
    """
    append_json(EPISODES_FILE,episode)

def load_all_episodes()->list:
    """
    return every episode
    """
    result = load_json(EPISODES_FILE,default=[])
    if isinstance(result, dict):
        return [result]
    return result if isinstance(result, list) else []

def update_episode(updated_episode:dict):
    """
    replace an existing episode with updated version
    args:
    updated_episode: the full episode dict with changes
    """
    episodes=load_all_episodes()
    # find the index of episode to replace
    for i,ep in enumerate(episodes):
        if ep.get("episode_id")==updated_episode.get("episode_id"):
            episodes[i]=updated_episode
            #swap old episode out , new one in
            save_json(EPISODES_FILE,episodes)
            return 
    #fallback: episode_id not found thenjust append
    print(f"[db]WARNING: episode {updated_episode.get('episode_id')} not found - appending instead")
    episodes.append(updated_episode)
    save_json(EPISODES_FILE,episodes)

def delete_episode(episode_id: str):
    """
    Remove an episode from episodes.json by episode_id.
    """
    episodes = load_all_episodes()
    episodes = [ep for ep in episodes if ep.get("episode_id") != episode_id]
    save_json(EPISODES_FILE, episodes)

def load_all_candidates():
    result = load_json(CANDIDATES_FILE,default=[])
    if isinstance(result, dict):
        return [result]
    return result if isinstance(result, list) else []

def append_candidate(candidate):
    append_json(CANDIDATES_FILE,candidate)

def update_candidate(updated_candidate):
    candidates=load_all_candidates()

    for i,candidate in enumerate(candidates):
        if candidate.get("candidate_id")==updated_candidate.get("candidate_id"):
            candidates[i]=updated_candidate
            save_json(CANDIDATES_FILE,candidates)
            return
    print(
         f"[db] WARNING: candidate "
        f"{updated_candidate.get('candidate_id')} not found - appending instead"
    )

    candidates.append(updated_candidate)
    save_json(CANDIDATES_FILE,candidates)
    

def delete_candidate(candidate_id):
    candidates=load_all_candidates()
    candidates=[
        candidate
        for candidate in candidates
        if candidate.get("candidate_id")!=candidate_id
    ]
    save_json(CANDIDATES_FILE,candidates)

# ── Dense Vector Sidecar storage (Option B) ──────────────────────────────────

def load_all_vectors() -> dict:
    """
    Load all observation vectors from the binary sidecar file (memory/vectors.npz).
    Returns a dictionary mapping {obs_id: np.ndarray}.
    """
    if not os.path.exists(VECTORS_FILE):
        return {}
    try:
        data = np.load(VECTORS_FILE)
        return {key: data[key] for key in data.files}
    except Exception as e:
        print(f"[db] WARNING: could not load vectors from {VECTORS_FILE}: {e}")
        return {}

def save_all_vectors(vectors_dict: dict):
    """
    Safely saves all vectors to memory/vectors.npz using atomic write.
    """
    if not vectors_dict:
        return
    tmp_path = VECTORS_FILE + ".tmp.npz"
    try:
        np.savez_compressed(tmp_path, **vectors_dict)
        os.replace(tmp_path, VECTORS_FILE)
    except Exception as e:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        print(f"[db] ERROR: failed to save vectors: {e}")

def append_vector(obs_id: str, vector: np.ndarray):
    """
    Appends or updates a single vector in the sidecar storage file.
    """
    vectors = load_all_vectors()
    vectors[obs_id] = vector
    save_all_vectors(vectors)


# ── Permanent Decision Logbook ───────────────────────────────────────────────

def append_decision_log(entry: dict):
    """
    Appends a permanent reasoning & metric breakdown entry to memory/decision_logbook.json.
    """
    append_json(DECISION_LOGBOOK_FILE, entry)

def load_decision_logbook(limit: int = None) -> list:
    """
    Loads entries from memory/decision_logbook.json (optionally returning the most recent `limit`).
    """
    result = load_json(DECISION_LOGBOOK_FILE, default=[])
    if isinstance(result, dict):
        result = [result]
    if not isinstance(result, list):
        return []
    if limit is not None and limit > 0:
        return result[-limit:]
    return result


# ── Query Timings ────────────────────────────────────────────────────────────

def append_query_timing(entry: dict):
    """
    Appends a per-query timing breakdown entry to memory/query_timings.json.
    """
    append_json(QUERY_TIMINGS_FILE, entry)

def load_query_timings(limit: int = None) -> list:
    """
    Loads per-query timing entries from memory/query_timings.json.
    """
    result = load_json(QUERY_TIMINGS_FILE, default=[])
    if isinstance(result, dict):
        result = [result]
    if not isinstance(result, list):
        return []
    if limit is not None and limit > 0:
        return result[-limit:]
    return result


# ── Reset / Clear Helpers ────────────────────────────────────────────────────

def clear_query_timings():
    """
    Clears all recorded query timings and resets the 'time' ID counter to 0.
    """
    save_json(QUERY_TIMINGS_FILE, [])
    counters = load_json(ID_COUNTERS_FILE, default={})
    if isinstance(counters, dict):
        counters["time"] = 0
        save_json(ID_COUNTERS_FILE, counters)

def clear_all_memory():
    """
    Resets all memory layers (observations, candidates, episodes, decision logbook,
    user profile, dense vectors) and resets memory ID counters to 0.
    """
    ensure_memory_dir()
    save_json(OBSERVATIONS_FILE, [])
    save_json(CANDIDATES_FILE, [])
    save_json(EPISODES_FILE, [])
    save_json(DECISION_LOGBOOK_FILE, [])
    save_json(USER_PROFILE_FILE, {
        "name": "",
        "interests": [],
        "goals": [],
        "preferences": [],
        "important_people": [],
    })

    counters = load_json(ID_COUNTERS_FILE, default={})
    time_count = counters.get("time", 0) if isinstance(counters, dict) else 0
    save_json(ID_COUNTERS_FILE, {
        "obj": 0,
        "ep": 0,
        "cand": 0,
        "log": 0,
        "time": time_count,
    })

    if os.path.exists(VECTORS_FILE):
        os.remove(VECTORS_FILE)
