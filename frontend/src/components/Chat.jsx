import { useCallback, useEffect, useRef, useState } from "react";
import {
    sendMessage,
    confirmEpisodeMatch,
    getAvailableModels,
    getGeminiModels,
    getOllamaModels,
    loadOllamaModel,
} from "../services/api";
import FormattedMessage from "./FormattedMessage";
import { useVoiceChat } from "../hooks/useVoiceChat";

const DEFAULT_MODEL_TIERS = [
    { tier: "fast", label: "Fast", reasoning_level: "Low", model: "openai/gpt-oss-20b", description: "Fastest response (20B GPT-OSS, low reasoning)" },
    { tier: "balanced", label: "Qwen", reasoning_level: "Medium", model: "qwen/qwen3.8-27b", description: "Fresher 2025 knowledge & extraction (27B Qwen3.8)" },
    { tier: "deep", label: "Deep", reasoning_level: "High", model: "qwen/qwen3.8-27b", description: "Deepest synthesis (27B Qwen3.8, high depth)" },
];

const STARTER_PROMPTS = [
    "What's the status of my project?",
    "Who is currently on my team?",
    "What do you remember about my preferences?",
];

function extractMemoryChips(result = {}) {
    const episode = result.episode || result.pending_episode || null;
    const candidate = result.candidate || result.pending_candidate || null;
    const retrieved = Array.isArray(result.retrieved) ? result.retrieved : [];
    const retrievedNotes = [];
    for (const entry of retrieved) {
        if (entry?.text) {
            retrievedNotes.push({ id: entry.id || entry.obs_id || "", text: entry.text, title: entry.episode_title || "" });
        } else if (Array.isArray(entry?.observations)) {
            for (const o of entry.observations) {
                if (o?.text) retrievedNotes.push({ id: o.id || "", text: o.text, title: entry.title || "" });
            }
        } else if (entry?.summary || entry?.title) {
            retrievedNotes.push({ id: entry.episode_id || "", text: entry.summary || entry.title, title: entry.title || "" });
        }
    }
    return {
        savedEpisodeId: episode?.episode_id || null,
        savedEpisodeTitle: episode?.title || null,
        savedCandidateTitle: !episode && candidate?.title ? candidate.title : null,
        retrievedNotes,
    };
}

function Chat({
    conversation,
    setConversation,
    onProcessed,
    onOpenEpisode,
    onProcessingChange,
    onTypingActivity,
}){
    const [message,setMessage]=useState("");
    
    const [loading,setLoading]=useState(false);
    const [loadingStep,setLoadingStep]=useState("Retrieving memories…");
    const [expandedSourcesIdx,setExpandedSourcesIdx]=useState(null);
    const [error,setError]=useState("");
    const [modelTier, setModelTier] = useState("fast");
    const [modelTiers, setModelTiers] = useState(DEFAULT_MODEL_TIERS);
    const [llmProvider, setLlmProvider] = useState("groq");
    const [ollamaStatus, setOllamaStatus] = useState({
        reachable: false,
        models: [],
        loaded_models: [],
        error: null,
    });
    const [selectedOllamaModel, setSelectedOllamaModel] = useState("");
    const [refreshingOllama, setRefreshingOllama] = useState(false);
    const [loadingOllama, setLoadingOllama] = useState(false);
    const [geminiStatus, setGeminiStatus] = useState({
        configured: false,
        models: [],
        default_model: "gemini-3.5-flash",
        error: null,
    });
    const [selectedGeminiModel, setSelectedGeminiModel] = useState("");
    const [refreshingGemini, setRefreshingGemini] = useState(false);
    const [pendingAmbiguity, setPendingAmbiguity] = useState(null);
    const [confirming, setConfirming] = useState(false);
    const messagesEndRef = useRef(null);

    const selectedOllamaEntry = (ollamaStatus.models || []).find(
        (m) => m.name === selectedOllamaModel
    ) || null;
    const ollamaGpuReady = Boolean(selectedOllamaEntry?.gpu_loaded);
    const geminiReady = Boolean(geminiStatus.configured && selectedGeminiModel);
    const canPrompt =
        llmProvider === "groq" ||
        (llmProvider === "gemini" && geminiReady) ||
        (llmProvider === "ollama" && ollamaGpuReady);

    const refreshGemini = useCallback(async (forceRefresh = false) => {
        setRefreshingGemini(true);
        try {
            const data = await getGeminiModels(forceRefresh);
            setGeminiStatus(data);
            const models = data.models || [];
            setSelectedGeminiModel((prev) => {
                if (prev && models.some((m) => m.name === prev)) return prev;
                return data.default_model || models[0]?.name || "";
            });
        } catch (err) {
            setGeminiStatus({
                configured: false,
                models: [],
                default_model: "gemini-3.5-flash",
                error: err.message,
            });
        } finally {
            setRefreshingGemini(false);
        }
    }, []);

    const refreshOllama = useCallback(async () => {
        setRefreshingOllama(true);
        try {
            const data = await getOllamaModels();
            setOllamaStatus(data);
            const models = data.models || [];
            setSelectedOllamaModel((prev) => {
                if (prev && models.some((m) => m.name === prev)) return prev;
                const gpuFirst = models.find((m) => m.gpu_loaded);
                return gpuFirst ? gpuFirst.name : (models[0]?.name || "");
            });
        } catch (err) {
            setOllamaStatus({
                reachable: false,
                models: [],
                loaded_models: [],
                error: err.message,
            });
        } finally {
            setRefreshingOllama(false);
        }
    }, []);

    useEffect(() => {
        if (llmProvider === "ollama") {
            refreshOllama();
        } else if (llmProvider === "gemini") {
            refreshGemini(false);
        }
    }, [llmProvider, refreshOllama, refreshGemini]);

    async function handleLoadOllamaGpu() {
        if (!selectedOllamaModel || loadingOllama) return;
        setLoadingOllama(true);
        setError("");
        try {
            await loadOllamaModel(selectedOllamaModel);
            await refreshOllama();
        } catch (err) {
            setError(err.message);
        } finally {
            setLoadingOllama(false);
        }
    }

        const {
        voiceActive,
        voiceState,
        voiceError,
        liveTranscript,
        toggleRecognition,
        toggleVoice,
    } = useVoiceChat({
        conversation,
        modelTier,
        llmProvider,
        ollamaModel: selectedOllamaModel,
        geminiModel: selectedGeminiModel,
        onTranscript: (spokenCommand) => {
            setConversation((previous) => [
                ...previous,
                { role: "user", content: spokenCommand },
            ]);
        },
        onResponse: (payload) => {
            const result = payload.result || {};
            setConversation((previous) => [
                ...previous,
                {
                    role: "assistant",
                    content: payload.text || "JAMES processed the message.",
                    modelInfo: result.model_info || null,
                    latencyMs: result.timings?.total_ms ?? null,
                    memoryMeta: extractMemoryChips(result),
                },
            ]);
            if (payload.result) {
                onProcessed(payload.result);
            }
        },
        onMemoryResult: (result) => {
            if (result) {
                onProcessed(result);
            }
        },
    });

    useEffect(() => {
        getAvailableModels()
            .then((data) => {
                if (Array.isArray(data) && data.length > 0) {
                    setModelTiers(data);
                }
            })
            .catch(() => {});
    }, []);

    useEffect(() => {
        onProcessingChange?.(loading);
        if (!loading) return;
        const t0 = window.setTimeout(() => setLoadingStep("Retrieving memories…"), 0);
        const t1 = window.setTimeout(() => setLoadingStep("Linking context…"), 750);
        const t2 = window.setTimeout(() => setLoadingStep("Writing reply…"), 1800);
        return () => {
            window.clearTimeout(t0);
            window.clearTimeout(t1);
            window.clearTimeout(t2);
        };
    }, [loading, onProcessingChange]);

    useEffect(() => {
        messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
    }, [conversation]);

    async function handleSend(overrideText){
        const textToSend = (typeof overrideText === "string" ? overrideText : message).trim();
        if(!textToSend || loading || !canPrompt){
            return;
        }
        const userMessage = textToSend;
        setLoading(true);
        setLoadingStep("Retrieving memories…");
        setError("");
        setPendingAmbiguity(null);

        try{
            const apiConversation = conversation.map(({ role, content }) => ({ role, content }));
            const result=await sendMessage(
                userMessage,
                apiConversation,
                modelTier,
                llmProvider,
                selectedOllamaModel,
                selectedGeminiModel
            );

            setConversation((previous)=>[
                ...previous,
                {
                    role:"user",
                    content:userMessage,
                },
                {
                    role:"assistant",
                    content:
                    result.extracted?.response ||
                    "JAMES processed the message.",
                    modelInfo: result.model_info || null,
                    latencyMs: result.timings?.total_ms ?? null,
                    memoryMeta: extractMemoryChips(result),
                },
            ]);
            setMessage("");

            if (
                result.status === "ambiguous" &&
                (result.pending_episode || result.pending_candidate) &&
                result.observation
            ) {
                setPendingAmbiguity({
                    obsId: result.observation.id,
                    episode: result.pending_episode || null,
                    candidate: result.pending_candidate || null,
                    score: result.match_score,
                    baseResult: result,
                });
            }

            onProcessed(result);
        } catch(err)
        {
            console.error(err);
            setError(err.message);
        } finally{
            setLoading(false);
        }
    }

    async function handleAmbiguityDecision(linkToTarget) {
        if (!pendingAmbiguity || confirming) return;
        setConfirming(true);
        setError("");
        try {
            const episodeId = linkToTarget && pendingAmbiguity.episode
                ? pendingAmbiguity.episode.episode_id
                : null;
            const candidateId = linkToTarget && pendingAmbiguity.candidate
                ? pendingAmbiguity.candidate.candidate_id
                : null;
            const resolved = await confirmEpisodeMatch(
                pendingAmbiguity.obsId,
                episodeId,
                candidateId
            );
            onProcessed({
                ...pendingAmbiguity.baseResult,
                status: resolved.status,
                episode: resolved.episode || null,
                candidate: resolved.candidate || null,
                pending_episode: null,
                pending_candidate: null,
                decision_log: resolved.decision_log || pendingAmbiguity.baseResult.decision_log,
            });
            setPendingAmbiguity(null);
        } catch (err) {
            console.error(err);
            setError(err.message);
        } finally {
            setConfirming(false);
        }
    }
    function handleKeyDown(event){
        if(event.key==="Enter" && !event.shiftKey){
            event.preventDefault();
            handleSend();
        }
    }

    return (
    <section className="chat-view">

        <div className="chat-container">

            <div className="chat-header chat-header-compact">
                <div className="chat-header-controls">
                    <div className="provider-switch" role="group" aria-label="LLM Mode">
                        <button
                            type="button"
                            className={`provider-btn ${llmProvider === "groq" ? "active" : ""}`}
                            onClick={() => setLlmProvider("groq")}
                            disabled={loading}
                            title="Online mode using Groq Cloud API (GPT-OSS 20B & Qwen 3.8 27B)"
                        >
                            Groq
                        </button>
                        <button
                            type="button"
                            className={`provider-btn ${llmProvider === "gemini" ? "active" : ""}`}
                            onClick={() => setLlmProvider("gemini")}
                            disabled={loading}
                            title="Online mode using Google AI Studio free tier (Gemini Flash)"
                        >
                            Gemini
                        </button>
                        <button
                            type="button"
                            className={`provider-btn ${llmProvider === "ollama" ? "active" : ""}`}
                            onClick={() => setLlmProvider("ollama")}
                            disabled={loading}
                            title="Full offline mode using local Ollama GPU models"
                        >
                            Ollama
                        </button>
                    </div>

                    {llmProvider === "groq" && (
                        <div className="model-tier-switch" role="group" aria-label="Model reasoning tier">
                            {modelTiers.map((m) => (
                                <button
                                    key={m.tier}
                                    type="button"
                                    className={`model-tier-btn ${modelTier === m.tier ? "active" : ""}`}
                                    onClick={() => setModelTier(m.tier)}
                                    title={`${m.description} (${m.model})`}
                                    disabled={loading}
                                >
                                    {m.label}
                                    <span className="model-tier-level">{m.reasoning_level}</span>
                                </button>
                            ))}
                        </div>
                    )}

                    <button
                        type="button"
                        className={`wake-toggle-btn ${voiceActive ? "active" : ""}`}
                        onClick={toggleRecognition}
                        disabled={loading || !canPrompt}
                        title={
                            !canPrompt
                                ? llmProvider === "gemini"
                                    ? "Add GEMINI_API_KEY to .env first"
                                    : "Load a local Ollama model into GPU first"
                                : voiceActive
                                ? "Turn off JAMES speech recognition"
                                : "Turn on JAMES speech recognition (say 'Hey JAMES' to speak)"
                        }
                    >
                        <span className={`wake-dot ${voiceActive ? `state-${voiceState}` : ""}`}></span>
                        {voiceActive ? "Voice: ON" : "Hey Voice"}
                    </button>
                </div>

                <div className="chat-header-status-right">
                    <span className="message-count">
                        {conversation.length}{" "}
                        {conversation.length === 1
                            ? "msg"
                            : "msgs"}
                    </span>
                    <div className="view-indicator view-indicator-compact">
                        <span className="indicator-dot"></span>
                        {loading ? loadingStep : "Active"}
                    </div>
                </div>
            </div>

            {llmProvider === "gemini" && (
                <div className="ollama-bar">
                    <div className="ollama-bar-left">
                        <span className="ollama-label">Gemini Model:</span>
                        <select
                            className="ollama-select"
                            value={selectedGeminiModel}
                            onChange={(e) => setSelectedGeminiModel(e.target.value)}
                            disabled={!geminiStatus.configured || (geminiStatus.models || []).length === 0 || refreshingGemini}
                        >
                            {!geminiStatus.configured ? (
                                <option value="">Add GEMINI_API_KEY to .env</option>
                            ) : (geminiStatus.models || []).length === 0 ? (
                                <option value="">No Flash models available</option>
                            ) : (
                                (geminiStatus.models || []).map((m) => (
                                    <option key={m.name} value={m.name}>
                                        {m.display_name || m.name} ({m.name})
                                    </option>
                                ))
                            )}
                        </select>
                        <button
                            type="button"
                            className="ollama-refresh-btn"
                            onClick={() => refreshGemini(true)}
                            disabled={refreshingGemini}
                            title="Refresh live Gemini Flash models from your Google AI Studio key"
                        >
                            {refreshingGemini ? "..." : "Refresh"}
                        </button>
                    </div>
                    <span className={`gpu-status-pill ${geminiReady ? "ready" : "not-ready"}`}>
                        {geminiReady
                            ? "Ready · Free Tier (avoid secrets)"
                            : geminiStatus.error
                            ? geminiStatus.error
                            : "GEMINI_API_KEY missing — prompting locked"}
                    </span>
                </div>
            )}

            {llmProvider === "ollama" && (
                <div className="ollama-bar">
                    <div className="ollama-bar-left">
                        <span className="ollama-label">Local Model:</span>
                        <select
                            className="ollama-select"
                            value={selectedOllamaModel}
                            onChange={(e) => setSelectedOllamaModel(e.target.value)}
                            disabled={!ollamaStatus.reachable || (ollamaStatus.models || []).length === 0 || loadingOllama}
                        >
                            {!ollamaStatus.reachable ? (
                                <option value="">Ollama offline (start Ollama)</option>
                            ) : (ollamaStatus.models || []).length === 0 ? (
                                <option value="">No local models installed</option>
                            ) : (
                                (ollamaStatus.models || []).map((m) => (
                                    <option key={m.name} value={m.name}>
                                        {m.name} {m.parameter_size ? `(${m.parameter_size})` : ""} {m.gpu_loaded ? "— GPU Ready" : ""}
                                    </option>
                                ))
                            )}
                        </select>
                        <button
                            type="button"
                            className="ollama-load-btn"
                            onClick={handleLoadOllamaGpu}
                            disabled={!ollamaStatus.reachable || !selectedOllamaModel || loadingOllama || ollamaGpuReady}
                        >
                            {loadingOllama ? "Loading GPU..." : ollamaGpuReady ? "Loaded in GPU" : "Load into GPU"}
                        </button>
                        <button
                            type="button"
                            className="ollama-refresh-btn"
                            onClick={refreshOllama}
                            disabled={refreshingOllama || loadingOllama}
                            title="Refresh installed Ollama models and GPU status"
                        >
                            {refreshingOllama ? "..." : "Refresh"}
                        </button>
                    </div>
                    <span className={`gpu-status-pill ${ollamaGpuReady ? "ready" : "not-ready"}`}>
                        {ollamaGpuReady
                            ? `GPU Ready (${(selectedOllamaEntry.size_vram / (1024 ** 3)).toFixed(2)} GB VRAM)`
                            : ollamaStatus.reachable
                            ? "Not loaded in GPU — prompting locked"
                            : "Ollama offline — prompting locked"}
                    </span>
                </div>
            )}

            {voiceActive && (
                <div className={`wake-status-banner state-${voiceState}`} role="status" aria-live="polite">
                    <span className={`wake-dot state-${voiceState}`}></span>
                    <span>
                        {voiceState === "wake_listening"
                            ? "JAMES Speech Recognition ON — Say \"Hey JAMES\" to wake and record your observation."
                            : voiceState === "listening"
                            ? "Hey JAMES activated — Speak now (auto-sends to LLM when you pause)."
                            : voiceState === "thinking"
                            ? "Processing prompt & querying JAMES memory..."
                            : voiceState === "speaking"
                            ? "JAMES is speaking — speak anytime to interrupt."
                            : "Voice session active."}
                    </span>
                </div>
            )}


            <div className="chat-messages">

                {conversation.length === 0 && (
                    <div className="empty-conversation">

                        <div className="empty-symbol">
                            J
                        </div>

                        <h3>Ask anything</h3>

                        <p>
                            Try a prompt below or type a message to test persistent memory.
                        </p>

                        <div className="starter-prompt-row">
                            {STARTER_PROMPTS.map((prompt) => (
                                <button
                                    key={prompt}
                                    type="button"
                                    className="starter-prompt-chip"
                                    disabled={loading || !canPrompt}
                                    onClick={() => handleSend(prompt)}
                                >
                                    {prompt}
                                </button>
                            ))}
                        </div>

                    </div>
                )}


                {conversation.map((msg, index) => {
                    const meta = msg.memoryMeta;
                    const hasSaved = meta && (meta.savedEpisodeTitle || meta.savedCandidateTitle);
                    const hasRetrieved = meta && meta.retrievedNotes && meta.retrievedNotes.length > 0;
                    const isSourcesOpen = expandedSourcesIdx === index;

                    return (
                        <div
                            key={index}
                            className={`message-wrapper ${
                                msg.role === "user"
                                    ? "user-message"
                                    : "james-message"
                            }`}
                        >
                            <div className="message-label">
                                {msg.role === "user" ? "YOU" : "JAMES"}
                            </div>

                            <div className="message-bubble">
                                {msg.role === "assistant" ? (
                                    <FormattedMessage text={msg.content} />
                                ) : (
                                    msg.content
                                )}
                            </div>

                            {msg.role === "assistant" && (hasSaved || hasRetrieved) && (
                                <div className="reply-memory-chips">
                                    {hasSaved && (
                                        <button
                                            type="button"
                                            className="reply-chip saved"
                                            onClick={() => onOpenEpisode?.(meta.savedEpisodeId)}
                                            title="Open this memory in Memory & History"
                                        >
                                            <span>Saved to {meta.savedEpisodeTitle || meta.savedCandidateTitle}</span>
                                            <span aria-hidden="true">&rarr;</span>
                                        </button>
                                    )}
                                    {hasRetrieved && (
                                        <button
                                            type="button"
                                            className={`reply-chip used ${isSourcesOpen ? "open" : ""}`}
                                            onClick={() => setExpandedSourcesIdx(isSourcesOpen ? null : index)}
                                            aria-expanded={isSourcesOpen}
                                        >
                                            <span>Based on {meta.retrievedNotes.length} {meta.retrievedNotes.length === 1 ? "note" : "notes"}</span>
                                            <span aria-hidden="true">{isSourcesOpen ? "\u25B4" : "\u25BE"}</span>
                                        </button>
                                    )}
                                </div>
                            )}

                            {msg.role === "assistant" && isSourcesOpen && hasRetrieved && (
                                <div className="reply-sources-drawer">
                                    {meta.retrievedNotes.map((n, ni) => (
                                        <div className="reply-source-item" key={`${n.id}-${ni}`}>
                                            <span className="reply-source-num">Note {ni + 1}</span>
                                            <span className="reply-source-text">{n.text}</span>
                                        </div>
                                    ))}
                                </div>
                            )}
                        </div>
                    );
                })}

                {loading && (
                    <div className="message-wrapper james-message">
                        <div className="message-label">JAMES</div>
                        <div className="message-bubble thinking-bubble">
                            <span className="thinking-dots" aria-hidden="true"><i /><i /><i /></span>
                            <span>{loadingStep}</span>
                        </div>
                    </div>
                )}

                <div ref={messagesEndRef} />

            </div>


            {pendingAmbiguity && (
                <div
                    className="ambiguity-banner"
                    style={{
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        gap: "12px",
                        padding: "10px 14px",
                        marginBottom: "10px",
                        borderRadius: "8px",
                        background: "#f8fafc",
                        border: "1px solid #cbd5e1",
                        fontSize: "0.9rem",
                    }}
                >
                    <span>
                        {pendingAmbiguity.episode ? (
                            <>
                                Link this to existing episode{" "}
                                <strong>{pendingAmbiguity.episode.title}</strong>{" "}
                                ({pendingAmbiguity.episode.episode_id}, match{" "}
                                {Math.round((pendingAmbiguity.score || 0) * 100)}%)?
                            </>
                        ) : (
                            <>
                                Is this the same project as candidate{" "}
                                <strong>{pendingAmbiguity.candidate?.title}</strong>{" "}
                                ({pendingAmbiguity.candidate?.participants?.join(", ") || pendingAmbiguity.candidate?.candidate_id}, match{" "}
                                {Math.round((pendingAmbiguity.score || 0) * 100)}%)?
                            </>
                        )}
                    </span>
                    <div style={{ display: "flex", gap: "8px", flexShrink: 0 }}>
                        <button
                            type="button"
                            onClick={() => handleAmbiguityDecision(true)}
                            disabled={confirming}
                            style={{
                                padding: "6px 12px",
                                borderRadius: "6px",
                                border: "none",
                                background: "#059669",
                                color: "#fff",
                                fontWeight: 600,
                                cursor: "pointer",
                            }}
                        >
                            Yes, Link
                        </button>
                        <button
                            type="button"
                            onClick={() => handleAmbiguityDecision(false)}
                            disabled={confirming}
                            style={{
                                padding: "6px 12px",
                                borderRadius: "6px",
                                border: "1px solid #cbd5e1",
                                background: "#fff",
                                color: "#334155",
                                cursor: "pointer",
                            }}
                        >
                            No, Keep Separate
                        </button>
                    </div>
                </div>
            )}

            {error && (
                <div className="chat-error">
                    <strong>Error:</strong>
                    <span>{error}</span>
                </div>
            )}
            {voiceError && (
                <div className="chat-error">
                    <strong>Voice Error:</strong>
                    <span>{voiceError}</span>
                </div>
            )}

            {voiceActive && liveTranscript && (
                <div className="live-transcript-preview" aria-live="polite">
                    <span className="live-transcript-badge">LIVE</span>
                    <span>{liveTranscript}</span>
                </div>
            )}


            <div className="chat-input-section">

                <textarea
                    value={message}
                    onChange={(event) => {
                        setMessage(event.target.value);
                        onTypingActivity?.();
                    }}
                    onKeyDown={handleKeyDown}
                    placeholder={
                        canPrompt
                            ? "Type a message..."
                            : llmProvider === "gemini"
                            ? "Add GEMINI_API_KEY to .env and click Refresh above..."
                            : "Load a local Ollama model into GPU above before prompting..."
                    }
                    rows={3}
                    disabled={loading || !canPrompt}
                />

                <div className="input-footer">

                    <span className="input-hint">
                        {!canPrompt
                            ? llmProvider === "gemini"
                                ? "Gemini locked: set GEMINI_API_KEY in .env (free Google AI Studio key) and refresh."
                                : "Offline mode locked: select an Ollama model and click 'Load into GPU'."
                            : voiceActive
                            ? voiceState === "wake_listening"
                                ? "Voice: wake listening (say 'Hey James' or click mic)"
                                : `Voice: ${voiceState.replace("_", " ")}`
                            : "Enter to send · Shift + Enter for new line"}
                    </span>

                    <div className="input-actions">
                        <button
                            type="button"
                            className={`voice-icon-btn state-${voiceActive ? voiceState : "idle"}`}
                            onClick={toggleVoice}
                            disabled={loading || !canPrompt}
                            aria-label={
                                voiceActive && voiceState !== "wake_listening" && voiceState !== "idle"
                                    ? `Stop active reply and return to wake listening (${voiceState.replace("_", " ")})`
                                    : "Start active voice conversation"
                            }
                            title={
                                voiceActive
                                    ? voiceState === "wake_listening"
                                        ? "Ready for 'Hey James' — click to speak immediately"
                                        : `Voice active: ${voiceState.replace("_", " ")} (click to stop & return to wake listening)`
                                    : "Voice muted — click to start active voice"
                            }
                        >
                            {voiceActive && voiceState !== "idle" ? (
                                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                                    <path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z" />
                                    <path d="M19 10v2a7 7 0 0 1-14 0v-2" />
                                    <line x1="12" x2="12" y1="19" y2="22" />
                                </svg>
                            ) : (
                                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                                    <path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z" />
                                    <path d="M19 10v2a7 7 0 0 1-14 0v-2" />
                                    <line x1="12" x2="12" y1="19" y2="22" />
                                </svg>
                            )}
                        </button>

                        <button
                            className="send-button"
                            onClick={() => handleSend()}
                            disabled={
                                loading || !message.trim() || !canPrompt
                            }
                        >
                            {loading ? loadingStep : "Send"}
                        </button>
                    </div>

                </div>

            </div>

        </div>

    </section>
);
    
}

export default Chat;