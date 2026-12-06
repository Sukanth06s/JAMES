const API_BASE_URL =
    import.meta.env.VITE_API_BASE_URL ??
    (import.meta.env.DEV ? "http://127.0.0.1:8000" : "");

const TOKEN_KEY = "james_auth_token";
const USER_KEY = "james_auth_user";

export function getAuthToken() {
    try {
        return localStorage.getItem(TOKEN_KEY) || "";
    } catch {
        return "";
    }
}

export function getStoredAuthUser() {
    try {
        const raw = localStorage.getItem(USER_KEY);
        return raw ? JSON.parse(raw) : null;
    } catch {
        return null;
    }
}

export function saveAuthSession(token, user) {
    try {
        localStorage.setItem(TOKEN_KEY, token);
        localStorage.setItem(USER_KEY, JSON.stringify(user));
        if (user?.user_id) {
            localStorage.setItem("james_user_id", user.user_id);
        }
    } catch {}
}

export function clearAuthSession() {
    try {
        localStorage.removeItem(TOKEN_KEY);
        localStorage.removeItem(USER_KEY);
    } catch {}
}

// Generates and persists a stable per-browser user ID for multi-user isolation
export function getUserId() {
    const authUser = getStoredAuthUser();
    if (authUser?.user_id) {
        return authUser.user_id;
    }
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
    const token = getAuthToken();
    const headers = {
        ...(options.headers || {}),
        "X-User-Id": getUserId(),
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
    };
    return fetch(`${API_BASE_URL}${path}`, {
        ...options,
        headers,
    });
}

export async function fetchHealth() {
    const response = await apiFetch("/health");
    if (!response.ok) {
        throw new Error(`Health check failed: ${response.status}`);
    }
    return response.json();
}

export async function registerUser(email, password) {
    const response = await apiFetch("/auth/register", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password }),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
        throw new Error(data.detail || `Registration failed: ${response.status}`);
    }
    saveAuthSession(data.token, data.user);
    return data;
}

export async function loginUser(email, password) {
    const response = await apiFetch("/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password }),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
        throw new Error(data.detail || `Login failed: ${response.status}`);
    }
    saveAuthSession(data.token, data.user);
    return data;
}

export async function sendLoginOtp(email) {
    const redirect_to = typeof window !== "undefined" ? window.location.origin : undefined;
    const response = await apiFetch("/auth/otp", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, redirect_to }),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
        throw new Error(data.detail || `Failed to send login link: ${response.status}`);
    }
    return data;
}

export async function verifyLoginOtp(email, code) {
    const response = await apiFetch("/auth/otp/verify", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, code }),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
        throw new Error(data.detail || `Verification failed: ${response.status}`);
    }
    saveAuthSession(data.token, data.user);
    return data;
}

export async function fetchCurrentUser(tokenOverride) {
    const response = await apiFetch(
        "/auth/me",
        tokenOverride ? { headers: { Authorization: `Bearer ${tokenOverride}` } } : {}
    );
    if (!response.ok) {
        return null;
    }
    const data = await response.json().catch(() => null);
    if (data?.user && tokenOverride) {
        saveAuthSession(tokenOverride, data.user);
    }
    return data?.user || null;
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
