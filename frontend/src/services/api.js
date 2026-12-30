const API_BASE_URL="http://127.0.0.1:8000"

export async function sendMessage(
    message,
    conversation = [],
    modelTier = "balanced",
    llmProvider = "groq",
    ollamaModel = "",
    geminiModel = ""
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
            gemini_model: geminiModel,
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

export async function getGeminiModels(refresh = false) {
    const url = refresh ? `${API_BASE_URL}/gemini/models?refresh=true` : `${API_BASE_URL}/gemini/models`;
    const response = await fetch(url);
    if (!response.ok) {
        throw new Error(`Failed to query Gemini models: ${response.status}`);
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

export async function pinStableMemory({ text, category = "fact", entities = [], attribute = "", relation_type = "" }) {
    const response = await fetch(`${API_BASE_URL}/stable-memory/pin`, {
        method: "POST",
        headers: {
            "Content-Type": "application/json",
        },
        body: JSON.stringify({ text, category, entities, attribute, relation_type }),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
        throw new Error(data.detail || `Failed to pin stable memory: ${response.status}`);
    }
    return data;
}

export async function getUserModel() {
    const response = await fetch(`${API_BASE_URL}/user-model`);
    if (!response.ok) {
        throw new Error(`Failed to load user model: ${response.status}`);
    }
    return response.json();
}

export async function patchUserModel(updates) {
    const response = await fetch(`${API_BASE_URL}/user-model`, {
        method: "PATCH",
        headers: {
            "Content-Type": "application/json",
        },
        body: JSON.stringify(updates || {}),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
        throw new Error(data.detail || `Failed to update user model: ${response.status}`);
    }
    return data;
}

export async function consolidateUserModel({
    useLlm = true,
    modelTier = "fast",
    llmProvider = "groq",
    purgeLegacyProjectChatter = true,
} = {}) {
    const response = await fetch(`${API_BASE_URL}/user-model/consolidate`, {
        method: "POST",
        headers: {
            "Content-Type": "application/json",
        },
        body: JSON.stringify({
            use_llm: useLlm,
            model_tier: modelTier,
            llm_provider: llmProvider,
            purge_legacy_project_chatter: purgeLegacyProjectChatter,
        }),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
        throw new Error(data.detail || `Failed to consolidate user model: ${response.status}`);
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

export async function getMemoryGraph({ includeSuperseded = true, includeStableHistory = false } = {}) {
    const params = new URLSearchParams({
        include_superseded: includeSuperseded ? "true" : "false",
        include_stable_history: includeStableHistory ? "true" : "false",
    });
    const response = await fetch(`${API_BASE_URL}/graph?${params.toString()}`);
    if (!response.ok) {
        throw new Error(`Failed to load memory graph: ${response.status}`);
    }
    return response.json();
}

export async function getObservationImpact(obsId) {
    const response = await fetch(`${API_BASE_URL}/observations/${encodeURIComponent(obsId)}/impact`);
    if (!response.ok) {
        throw new Error(`Failed to preview impact: ${response.status}`);
    }
    return response.json();
}

export async function deleteObservation(obsId) {
    const response = await fetch(`${API_BASE_URL}/observations/${encodeURIComponent(obsId)}`, {
        method: "DELETE",
    });
    if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        throw new Error(data.detail || `Failed to delete note: ${response.status}`);
    }
    return response.json();
}

export async function detachObservation(obsId) {
    const response = await fetch(`${API_BASE_URL}/observations/${encodeURIComponent(obsId)}/detach`, {
        method: "POST",
    });
    if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        throw new Error(data.detail || `Failed to detach note: ${response.status}`);
    }
    return response.json();
}

export async function moveObservationToEpisode(obsId, targetEpisodeId) {
    const response = await fetch(`${API_BASE_URL}/episodes/move`, {
        method: "POST",
        headers: {
            "Content-Type": "application/json",
        },
        body: JSON.stringify({
            obs_id: obsId,
            target_episode_id: targetEpisodeId,
        }),
    });
    if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        throw new Error(data.detail || `Failed to move note: ${response.status}`);
    }
    return response.json();
}

export async function moveObservationToGroup(obsId, targetId) {
    const response = await fetch(`${API_BASE_URL}/graph/move-observation`, {
        method: "POST",
        headers: {
            "Content-Type": "application/json",
        },
        body: JSON.stringify({
            obs_id: obsId,
            target_id: targetId,
        }),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
        throw new Error(data.detail || `Failed to move note: ${response.status}`);
    }
    return data;
}

export async function mergeGroups(sourceId, targetId) {
    const response = await fetch(`${API_BASE_URL}/graph/merge-groups`, {
        method: "POST",
        headers: {
            "Content-Type": "application/json",
        },
        body: JSON.stringify({
            source_id: sourceId,
            target_id: targetId,
        }),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
        throw new Error(data.detail || `Failed to merge groups: ${response.status}`);
    }
    return data;
}

export async function promoteCandidate(candidateId) {
    const response = await fetch(`${API_BASE_URL}/candidates/${encodeURIComponent(candidateId)}/promote`, {
        method: "POST",
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
        throw new Error(data.detail || `Failed to promote waiting group: ${response.status}`);
    }
    return data;
}

export async function deleteCandidate(candidateId, deleteObservations = false) {
    const response = await fetch(
        `${API_BASE_URL}/candidates/${encodeURIComponent(candidateId)}?delete_observations=${deleteObservations ? "true" : "false"}`,
        { method: "DELETE" }
    );
    if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        throw new Error(data.detail || `Failed to flush candidate: ${response.status}`);
    }
    return response.json();
}

export async function deleteEpisode(episodeId, deleteObservations = false) {
    const response = await fetch(
        `${API_BASE_URL}/episodes/${encodeURIComponent(episodeId)}?delete_observations=${deleteObservations ? "true" : "false"}`,
        { method: "DELETE" }
    );
    if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        throw new Error(data.detail || `Failed to flush episode: ${response.status}`);
    }
    return response.json();
}
