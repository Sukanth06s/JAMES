const API_BASE_URL =
    import.meta.env.VITE_API_BASE_URL ??
    (import.meta.env.DEV ? "http://127.0.0.1:8000" : "");

// Generates and persists a stable per-browser user ID for multi-user isolation
export function getUserId() {
    try {
        let uid = localStorage.getItem("james_user_id");
        if (!uid) {
            uid =
                typeof crypto !== "undefined" && crypto.randomUUID
                    ? `usr_${crypto.randomUUID().replace(/-/g, "").slice(0, 16)}`
                    : `usr_${Math.random().toString(36).slice(2, 14)}`;
            localStorage.setItem("james_user_id", uid);
        }
        return uid;
    } catch {
        return "default";
    }
}

function apiFetch(path, options = {}) {
    const headers = {
        ...(options.headers || {}),
        "X-User-Id": getUserId(),
    };
    return fetch(`${API_BASE_URL}${path}`, {
        ...options,
        headers,
    });
}

export async function sendMessage(message, conversation = [], modelTier = "balanced") {
    const response = await apiFetch("/chat", {
        method: "POST",
        headers: {
            "Content-Type": "application/json",
        },
        body: JSON.stringify({
            message,
            conversation,
            model_tier: modelTier,
        }),
    });
    if (!response.ok) {
        throw new Error(`Chat request failed: ${response.status}`);
    }
    return response.json();
}

export async function getEpisode() {
    const response = await apiFetch("/episodes");
    if (!response.ok) {
        throw new Error(`Failed to load episodes: ${response.status}`);
    }
    return response.json();
}

export async function getEpisodeById(episodeId) {
    const response = await apiFetch(`/episodes/${episodeId}`);
    if (!response.ok) {
        throw new Error(`Failed to load episode: ${response.status}`);
    }
    return response.json();
}

export async function getEpisodeObservations(episodeId) {
    const response = await apiFetch(`/episodes/${episodeId}/observations`);
    if (!response.ok) {
        throw new Error(`Failed to load observations: ${response.status}`);
    }
    return response.json();
}

export async function checkHealth() {
    const response = await apiFetch("/health");
    if (!response.ok) {
        throw new Error("Backend unavailable");
    }
    return response.json();
}

export async function getCandidates() {
    const response = await apiFetch("/candidates");
    if (!response.ok) {
        throw new Error(`Failed to load candidates: ${response.status}`);
    }
    return response.json();
}

export async function retrieveContext(query, conversation = []) {
    const response = await apiFetch("/retrieve", {
        method: "POST",
        headers: {
            "Content-Type": "application/json",
        },
        body: JSON.stringify({
            query,
            conversation,
        }),
    });
    if (!response.ok) {
        throw new Error(`Failed to retrieve context: ${response.status}`);
    }
    return response.json();
}

export async function confirmEpisodeMatch(obsId, episodeId = null, candidateId = null) {
    const response = await apiFetch("/episodes/confirm", {
        method: "POST",
        headers: {
            "Content-Type": "application/json",
        },
        body: JSON.stringify({
            obs_id: obsId,
            episode_id: episodeId,
            candidate_id: candidateId,
        }),
    });
    if (!response.ok) {
        throw new Error(`Failed to confirm episode match: ${response.status}`);
    }
    return response.json();
}

export async function mergeEpisodes(targetEpisodeId, sourceEpisodeId) {
    const response = await apiFetch("/episodes/merge", {
        method: "POST",
        headers: {
            "Content-Type": "application/json",
        },
        body: JSON.stringify({
            target_episode_id: targetEpisodeId,
            source_episode_id: sourceEpisodeId,
        }),
    });
    if (!response.ok) {
        throw new Error(`Failed to merge episodes: ${response.status}`);
    }
    return response.json();
}

export async function getQueryTimings(limit = 50) {
    const response = await apiFetch(`/timings?limit=${limit}`);
    if (!response.ok) {
        throw new Error(`Failed to load query timings: ${response.status}`);
    }
    return response.json();
}

export async function clearQueryTimings() {
    const response = await apiFetch("/timings/clear", {
        method: "POST",
    });
    if (!response.ok) {
        throw new Error(`Failed to clear query timings: ${response.status}`);
    }
    return response.json();
}

export async function clearAllMemory() {
    const response = await apiFetch("/memory/clear", {
        method: "POST",
    });
    if (!response.ok) {
        throw new Error(`Failed to clear memory: ${response.status}`);
    }
    return response.json();
}

export async function getAvailableModels() {
    const response = await apiFetch("/models");
    if (!response.ok) {
        throw new Error(`Failed to load models: ${response.status}`);
    }
    return response.json();
}
