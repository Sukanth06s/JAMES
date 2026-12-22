const API_BASE_URL="http://127.0.0.1:8000"

export async function sendMessage(
    message,
    conversation = [],
    modelTier = "balanced",
    llmProvider = "groq",
    ollamaModel = ""
){
    const response=await fetch(`${API_BASE_URL}/chat`,{
        method:"POST",
        headers:{
            "Content-Type":"application/json",
        },
        body:JSON.stringify({
            message,
            conversation,
            model_tier: modelTier,
            llm_provider: llmProvider,
            ollama_model: ollamaModel,
        }),
    });
    if(!response.ok)
    {
        const errData = await response.json().catch(() => ({}));
        throw new Error(errData.detail || `Chat request failed: ${response.status}`);
    }
    return response.json();
}

export async function getOllamaModels() {
    const response = await fetch(`${API_BASE_URL}/ollama/models`);
    if (!response.ok) {
        throw new Error(`Failed to query Ollama models: ${response.status}`);
    }
    return response.json();
}

export async function loadOllamaModel(model) {
    const response = await fetch(`${API_BASE_URL}/ollama/load`, {
        method: "POST",
        headers: {
            "Content-Type": "application/json",
        },
        body: JSON.stringify({ model }),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
        throw new Error(data.detail || `Failed to load Ollama model: ${response.status}`);
    }
    return data;
}

export async function getEpisode(){
    const response=await fetch(`${API_BASE_URL}/episodes`);

    if (!response.ok) {
    throw new Error(`Failed to load episodes: ${response.status}`);
  }

  return response.json();
}

export async function getEpisodeById(episodeId) {
  const response = await fetch(
    `${API_BASE_URL}/episodes/${episodeId}`
  );

  if (!response.ok) {
    throw new Error(`Failed to load episode: ${response.status}`);
  }

  return response.json();
}

export async function getEpisodeObservations(episodeId) {
  const response = await fetch(
    `${API_BASE_URL}/episodes/${episodeId}/observations`
  );

  if (!response.ok) {
    throw new Error(
      `Failed to load observations: ${response.status}`
    );
  }

  return response.json();
}

export async function checkHealth() {
  const response = await fetch(`${API_BASE_URL}/health`);

  if (!response.ok) {
    throw new Error("Backend unavailable");
  }

  return response.json();
}

export async function getCandidates(){
    const response=await fetch(`${API_BASE_URL}/candidates`);

    if (!response.ok) {
        throw new Error(`Failed to load candidates: ${response.status}`);
    }

    return response.json();
}


export async function retrieveContext(query, conversation=[]){
    const response = await fetch(`${API_BASE_URL}/retrieve`, {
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
    const response = await fetch(`${API_BASE_URL}/episodes/confirm`, {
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
    const response = await fetch(`${API_BASE_URL}/episodes/merge`, {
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
    const response = await fetch(`${API_BASE_URL}/timings?limit=${limit}`);

    if (!response.ok) {
        throw new Error(`Failed to load query timings: ${response.status}`);
    }

    return response.json();
}

export async function clearQueryTimings() {
    const response = await fetch(`${API_BASE_URL}/timings/clear`, {
        method: "POST",
    });

    if (!response.ok) {
        throw new Error(`Failed to clear query timings: ${response.status}`);
    }

    return response.json();
}

export async function clearAllMemory() {
    const response = await fetch(`${API_BASE_URL}/memory/clear`, {
        method: "POST",
    });

    if (!response.ok) {
        throw new Error(`Failed to clear memory: ${response.status}`);
    }

    return response.json();
}

export async function getAvailableModels() {
    const response = await fetch(`${API_BASE_URL}/models`);

    if (!response.ok) {
        throw new Error(`Failed to load models: ${response.status}`);
    }

    return response.json();
}

export async function getStableMemory(includeHistory = false) {
    const response = await fetch(`${API_BASE_URL}/stable-memory?include_history=${includeHistory ? "true" : "false"}`);

    if (!response.ok) {
        throw new Error(`Failed to load stable memory: ${response.status}`);
    }

    return response.json();
}

export async function pinStableMemory({ text, category = "fact", entities = [], attribute = "" }) {
    const response = await fetch(`${API_BASE_URL}/stable-memory/pin`, {
        method: "POST",
        headers: {
            "Content-Type": "application/json",
        },
        body: JSON.stringify({ text, category, entities, attribute }),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
        throw new Error(data.detail || `Failed to pin stable memory: ${response.status}`);
    }
    return data;
}

export async function deleteStableMemory(itemId) {
    const response = await fetch(`${API_BASE_URL}/stable-memory/${encodeURIComponent(itemId)}`, {
        method: "DELETE",
    });
    if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        throw new Error(data.detail || `Failed to delete stable memory: ${response.status}`);
    }
    return response.json();
}
