import { useEffect, useMemo, useRef, useState } from "react";
import {
    getEpisode,
    getEpisodeById,
    getCandidates,
    getEpisodeObservations,
    deleteObservation,
    getStableMemory,
    pinStableMemory,
    deleteStableMemory,
    getUserModel,
    patchUserModel,
    consolidateUserModel,
} from "../services/api";

function formatDayHeading(obs, fallbackDate) {
    const raw = obs?.timestamp || obs?.created_at || fallbackDate || "";
    const datePart = typeof raw === "string" ? raw.split(" ")[0].split("T")[0] : "";
    if (!datePart) return "Recent notes";
    const parsed = new Date(`${datePart}T00:00:00`);
    if (Number.isNaN(parsed.getTime())) return datePart;
    const today = new Date();
    const sameDay =
        parsed.getFullYear() === today.getFullYear() &&
        parsed.getMonth() === today.getMonth() &&
        parsed.getDate() === today.getDate();
    const label = parsed.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
    return sameDay ? `Today · ${label}` : label;
}

function MemoryBrowser({ initialEpisodeId = null, onClearTargetEpisode }) {
    const [activeTab, setActiveTab] = useState("episodes");
    const [episodes, setEpisodes] = useState([]);
    const [candidates, setCandidates] = useState([]);
    const [stableItems, setStableItems] = useState([]);
    const [stableStats, setStableStats] = useState(null);
    const [userModel, setUserModel] = useState(null);
    const [identityDraft, setIdentityDraft] = useState({ name: "", role: "", location: "" });
    const [savingIdentity, setSavingIdentity] = useState(false);
    const [consolidating, setConsolidating] = useState(false);
    const [showStableHistory, setShowStableHistory] = useState(false);
    const [pinText, setPinText] = useState("");
    const [pinCategory, setPinCategory] = useState("preference");
    const [pinEntities, setPinEntities] = useState("");
    const [pinning, setPinning] = useState(false);
    const [selectedEpisode, setSelectedEpisodeState] = useState(null);
    const [observations, setObservations] = useState([]);
    const [loading, setLoading] = useState(true);
    const [refreshing, setRefreshing] = useState(false);
    const [error, setError] = useState("");
    // Lossless 5-second Undo buffer before sending DELETE /observations/{id}
    const [pendingDelete, setPendingDelete] = useState(null);
    const deleteTimerRef = useRef(0);

    useEffect(() => {
        loadAll(true);
        return () => window.clearTimeout(deleteTimerRef.current);
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []);

    useEffect(() => {
        if (!initialEpisodeId || loading) return;
        setActiveTab("episodes");
        handleEpisodeClick(initialEpisodeId);
        onClearTargetEpisode?.();
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [initialEpisodeId, loading]);

    useEffect(() => {
        if (loading) return;
        loadStable(showStableHistory);
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [showStableHistory]);

    function syncIdentityDraft(umData) {
        const id = umData?.identity || {};
        setIdentityDraft({
            name: id.name || "",
            role: id.role || "",
            location: id.location || "",
        });
    }

    async function loadStable(includeHistory = showStableHistory) {
        try {
            const [data, umData] = await Promise.all([
                getStableMemory(includeHistory),
                getUserModel(),
            ]);
            setStableItems(Array.isArray(data?.items) ? data.items : []);
            setStableStats(data?.stats || null);
            setUserModel(umData || null);
            syncIdentityDraft(umData);
        } catch (err) {
            console.error(err);
            setError(err.message);
        }
    }

    async function handlePinStable(e) {
        e.preventDefault();
        if (!pinText.trim() || pinning) return;
        setPinning(true);
        setError("");
        try {
            const entities = pinEntities
                .split(",")
                .map((s) => s.trim())
                .filter(Boolean);
            await pinStableMemory({
                text: pinText.trim(),
                category: pinCategory,
                entities,
                relation_type: pinCategory === "person" ? "friend" : "",
            });
            setPinText("");
            setPinEntities("");
            await loadStable(showStableHistory);
        } catch (err) {
            setError(err.message);
        } finally {
            setPinning(false);
        }
    }

    async function handleForgetStable(itemId) {
        try {
            setError("");
            await deleteStableMemory(itemId);
            await loadStable(showStableHistory);
        } catch (err) {
            setError(err.message);
        }
    }

    async function handleSaveIdentity(e) {
        e.preventDefault();
        if (savingIdentity) return;
        setSavingIdentity(true);
        setError("");
        try {
            const updated = await patchUserModel({ identity: identityDraft });
            setUserModel(updated);
            syncIdentityDraft(updated);
        } catch (err) {
            setError(err.message);
        } finally {
            setSavingIdentity(false);
        }
    }

    async function handleUserModelAction(updates) {
        try {
            setError("");
            await patchUserModel(updates);
            await loadStable(showStableHistory);
        } catch (err) {
            setError(err.message);
        }
    }

    async function handleConsolidateNow() {
        if (consolidating) return;
        setConsolidating(true);
        setError("");
        try {
            await consolidateUserModel({ useLlm: true, purgeLegacyProjectChatter: true });
            await loadStable(showStableHistory);
        } catch (err) {
            setError(err.message);
        } finally {
            setConsolidating(false);
        }
    }

    async function loadAll(initial = false) {
        try {
            if (initial) setLoading(true);
            else setRefreshing(true);
            setError("");
            const [epData, candData, stableData, umData] = await Promise.all([
                getEpisode(),
                getCandidates(),
                getStableMemory(showStableHistory),
                getUserModel(),
            ]);
            const epList = Array.isArray(epData) ? epData : [];
            setEpisodes(epList);
            setCandidates(Array.isArray(candData) ? candData : []);
            setStableItems(Array.isArray(stableData?.items) ? stableData.items : []);
            setStableStats(stableData?.stats || null);
            setUserModel(umData || null);
            syncIdentityDraft(umData);
            if (epList.length > 0) {
                const targetId =
                    initialEpisodeId && epList.some((ep) => ep.episode_id === initialEpisodeId)
                        ? initialEpisodeId
                        : selectedEpisode && epList.some((ep) => ep.episode_id === selectedEpisode.episode_id)
                        ? selectedEpisode.episode_id
                        : epList[0].episode_id;
                await handleEpisodeClick(targetId);
            } else {
                setSelectedEpisodeState(null);
                setObservations([]);
            }
        } catch (err) {
            console.error(err);
            setError(err.message);
        } finally {
            setLoading(false);
            setRefreshing(false);
        }
    }

    async function handleEpisodeClick(episodeId) {
        try {
            setError("");
            const [episode, episodeObservations] = await Promise.all([
                getEpisodeById(episodeId),
                getEpisodeObservations(episodeId),
            ]);
            setSelectedEpisodeState(episode);
            setObservations(Array.isArray(episodeObservations) ? episodeObservations : []);
        } catch (err) {
            console.error(err);
            setError(err.message);
        }
    }

    function scheduleDeleteNote(obs, label) {
        // Flush any previously queued delete immediately before replacing it
        if (pendingDelete) {
            window.clearTimeout(deleteTimerRef.current);
            deleteObservation(pendingDelete.obs.id).catch(() => {});
        }
        setPendingDelete({ obs, label });
        setObservations((prev) => prev.filter((o) => o.id !== obs.id));
        deleteTimerRef.current = window.setTimeout(async () => {
            try {
                await deleteObservation(obs.id);
                if (selectedEpisode?.episode_id) {
                    const freshEp = await getEpisodeById(selectedEpisode.episode_id);
                    setSelectedEpisodeState(freshEp);
                }
            } catch (err) {
                setError(err.message || "Could not delete note.");
                setObservations((prev) => [...prev, obs]);
            } finally {
                setPendingDelete(null);
            }
        }, 5000);
    }

    function handleUndoDelete() {
        if (!pendingDelete) return;
        window.clearTimeout(deleteTimerRef.current);
        const restored = pendingDelete.obs;
        setObservations((prev) => [...prev, restored]);
        setPendingDelete(null);
    }

    const timelineGroups = useMemo(() => {
        const fallbackDate = selectedEpisode?.last_updated || "";
        const map = new Map();
        observations.forEach((obs, idx) => {
            const heading = formatDayHeading(obs, fallbackDate);
            if (!map.has(heading)) map.set(heading, []);
            map.get(heading).push({ obs, friendlyNum: idx + 1 });
        });
        return Array.from(map.entries());
    }, [observations, selectedEpisode]);

    if (loading) {
        return (
            <section className="memory-view">
                <div className="page-empty-card">
                    <div className="empty-symbol">M</div>
                    <h3>Loading Memory &amp; History...</h3>
                    <p>Fetching episodes, candidates, and recorded notes.</p>
                </div>
            </section>
        );
    }

    const pastParticipants = selectedEpisode?.metadata?.past_participants || [];
    const episodeSummary = selectedEpisode?.metadata?.summary || "";
    const activeStableCount = stableStats?.active ?? stableItems.length;
    const historyCount = (stableStats?.superseded || 0) + (stableStats?.deleted || 0) + (stableStats?.archived || 0);

    return (
        <section className="memory-view mem-clean-view">
            <div className="page-header">
                <div>
                    <h2>Memory &amp; History</h2>
                    <p>Follow changes over time as a calm vertical timeline, or inspect candidates and core facts.</p>
                </div>

                <div className="mem-header-actions">
                    <button
                        type="button"
                        className="refresh-button"
                        onClick={() => loadAll(false)}
                        disabled={refreshing}
                    >
                        {refreshing ? "Refreshing…" : "Refresh"}
                    </button>
                </div>
            </div>

            {error && (
                <div className="memory-error">
                    <strong>Memory service error:</strong>
                    <span>{error}</span>
                </div>
            )}

            {pendingDelete && (
                <div className="mem-undo-toast" role="status" aria-live="polite">
                    <span>Removed {pendingDelete.label}.</span>
                    <button type="button" className="mem-undo-btn" onClick={handleUndoDelete}>
                        Undo
                    </button>
                </div>
            )}

            {/* Clean border-light sub-tab strip */}
            <div className="mem-subtabs" role="tablist" aria-label="Memory layers">
                <button
                    type="button"
                    role="tab"
                    aria-selected={activeTab === "episodes"}
                    className={`mem-subtab ${activeTab === "episodes" ? "active" : ""}`}
                    onClick={() => setActiveTab("episodes")}
                >
                    <span>Episodes</span>
                    <span className="mem-tab-count">{episodes.length}</span>
                </button>
                <button
                    type="button"
                    role="tab"
                    aria-selected={activeTab === "candidates"}
                    className={`mem-subtab ${activeTab === "candidates" ? "active" : ""}`}
                    onClick={() => setActiveTab("candidates")}
                >
                    <span>Waiting</span>
                    <span className="mem-tab-count">{candidates.length}</span>
                </button>
                <button
                    type="button"
                    role="tab"
                    aria-selected={activeTab === "stable"}
                    className={`mem-subtab ${activeTab === "stable" ? "active" : ""}`}
                    onClick={() => setActiveTab("stable")}
                >
                    <span>User Model</span>
                    <span className="mem-tab-count">{activeStableCount}</span>
                </button>
            </div>

            {/* TAB 1: EPISODES — vertical day-grouped timeline with fewer nested boxes! */}
            {activeTab === "episodes" && (
                episodes.length === 0 ? (
                    <div className="memory-empty mem-compact-empty">
                        <div className="empty-symbol">M</div>
                        <strong>No episodes stored yet</strong>
                        <p>Promoted episodes appear here once 3 supporting notes align.</p>
                    </div>
                ) : (
                    <div className={`mem-episodes-layout ${episodes.length === 1 ? "single" : ""}`}>
                        {episodes.length > 1 && (
                            <aside className="mem-ep-rail">
                                <div className="mem-ep-rail-list">
                                    {episodes.map((episode) => (
                                        <button
                                            key={episode.episode_id}
                                            type="button"
                                            className={`episode-list-item mem-rail-btn ${
                                                selectedEpisode?.episode_id === episode.episode_id ? "selected" : ""
                                            }`}
                                            onClick={() => handleEpisodeClick(episode.episode_id)}
                                        >
                                            <div className="episode-list-content">
                                                <span className="episode-list-title">
                                                    {episode.title || "Untitled Episode"}
                                                </span>
                                                <span className="episode-list-id">
                                                    {episode.related_observations?.length || 0} notes &middot; {episode.episode_id}
                                                </span>
                                            </div>
                                            <span className="episode-arrow">&rarr;</span>
                                        </button>
                                    ))}
                                </div>
                            </aside>
                        )}

                        {selectedEpisode && (
                            <article className="mem-detail-surface">
                                <div className="mem-detail-top">
                                    <div style={{ minWidth: 0 }}>
                                        <h3>{selectedEpisode.title || "Untitled Episode"}</h3>
                                        <div className="mem-secondary-meta">
                                            {selectedEpisode.last_updated && (
                                                <span>Updated {selectedEpisode.last_updated.split(" ")[0]}</span>
                                            )}
                                            <span className="mem-id-muted">{selectedEpisode.episode_id}</span>
                                        </div>
                                    </div>
                                    <span className="observation-count">
                                        {observations.length} {observations.length === 1 ? "note" : "notes"}
                                    </span>
                                </div>

                                {episodeSummary && (
                                    <p className="mem-summary-plain">{episodeSummary}</p>
                                )}

                                <div className="mem-meta-strip">
                                    <div>
                                        <span className="mem-meta-label">Topics</span>
                                        <div className="mem-meta-text">
                                            {selectedEpisode.topics?.length ? selectedEpisode.topics.join(", ") : "None"}
                                        </div>
                                    </div>
                                    <div>
                                        <span className="mem-meta-label">Active people &amp; items</span>
                                        <div className="mem-meta-text">
                                            {selectedEpisode.participants?.length ? selectedEpisode.participants.join(", ") : "None"}
                                        </div>
                                    </div>
                                    {pastParticipants.length > 0 && (
                                        <div>
                                            <span className="mem-meta-label">Replaced</span>
                                            <div className="mem-meta-text">{pastParticipants.join(", ")}</div>
                                        </div>
                                    )}
                                </div>

                                <div className="mem-timeline-wrap">
                                    {observations.length === 0 ? (
                                        <p className="empty-value">No notes found for this episode.</p>
                                    ) : (
                                        timelineGroups.map(([dayLabel, entries]) => (
                                            <div className="mem-day-group" key={dayLabel}>
                                                <div className="mem-day-heading">{dayLabel}</div>
                                                <div className="mem-timeline-list">
                                                    {entries.map(({ obs, friendlyNum }) => (
                                                        <div className="mem-timeline-item" key={obs.id}>
                                                            <span className="mem-timeline-dot" aria-hidden="true" />
                                                            <div className="mem-timeline-content">
                                                                <div className="mem-timeline-top">
                                                                    <div className="mem-note-title-row">
                                                                        <strong>Note {friendlyNum}</strong>
                                                                        <span className="mem-id-muted">{obs.id}</span>
                                                                    </div>
                                                                    <button
                                                                        type="button"
                                                                        className="mem-note-delete"
                                                                        onClick={() => scheduleDeleteNote(obs, `Note ${friendlyNum}`)}
                                                                        title="Remove note (with 5-second Undo)"
                                                                    >
                                                                        Remove
                                                                    </button>
                                                                </div>
                                                                <p>{obs.text}</p>
                                                            </div>
                                                        </div>
                                                    ))}
                                                </div>
                                            </div>
                                        ))
                                    )}
                                </div>
                            </article>
                        )}
                    </div>
                )
            )}

            {/* TAB 2: WAITING CANDIDATES */}
            {activeTab === "candidates" && (
                candidates.length === 0 ? (
                    <div className="memory-empty mem-compact-empty">
                        <div className="empty-symbol">C</div>
                        <strong>No candidates waiting right now</strong>
                        <p>New tentative topics sit here temporarily until 3 related notes promote them into an episode.</p>
                    </div>
                ) : (
                    <div className="mem-cards-grid">
                        {candidates.map((candidate) => (
                            <div className="candidate-item-card mem-card-standalone" key={candidate.candidate_id}>
                                <div className="candidate-card-top">
                                    <span className="episode-list-title">
                                        {candidate.title || "Untitled Candidate"}
                                    </span>
                                    <span className="candidate-progress-pill">
                                        {candidate.related_observations?.length || 0}/3 notes
                                    </span>
                                </div>
                                <span className="mem-id-muted">{candidate.candidate_id}</span>

                                <div className="candidate-details">
                                    <div className="candidate-detail-row">
                                        <span className="candidate-detail-label">Topics</span>
                                        <span className="candidate-detail-val">
                                            {candidate.topics?.length ? candidate.topics.join(", ") : "None"}
                                        </span>
                                    </div>
                                    <div className="candidate-detail-row">
                                        <span className="candidate-detail-label">People</span>
                                        <span className="candidate-detail-val">
                                            {candidate.participants?.length ? candidate.participants.join(", ") : "None"}
                                        </span>
                                    </div>
                                </div>
                            </div>
                        ))}
                    </div>
                )
            )}

            {/* TAB 3: USER MODEL DOSSIER & DURABLE PROFILE */}
            {activeTab === "stable" && (
                <div className="stable-memory-panel mem-stable-full">
                    <div className="stable-memory-header">
                        <div>
                            <h3>User Model &amp; Durable Profile</h3>
                            <p className="stable-subtitle">
                                Your cross-project identity, long-term goals, interests, relationships, and global rules.
                            </p>
                        </div>
                        <div className="stable-header-actions">
                            <button
                                type="button"
                                className="um-consolidate-btn"
                                onClick={handleConsolidateNow}
                                disabled={consolidating}
                                title="Run Sleep-Time Consolidation across episodes and implicit cues"
                            >
                                {consolidating ? "Consolidating…" : "Consolidate Now"}
                            </button>
                            <label className="stable-history-toggle">
                                <input
                                    type="checkbox"
                                    checked={showStableHistory}
                                    onChange={(e) => setShowStableHistory(e.target.checked)}
                                />
                                Show history ({historyCount})
                            </label>
                        </div>
                    </div>

                    {/* Editable Identity Card */}
                    <form className="um-identity-bar" onSubmit={handleSaveIdentity}>
                        <input
                            type="text"
                            placeholder="Your name (e.g., Sukanth)"
                            value={identityDraft.name}
                            onChange={(e) => setIdentityDraft((d) => ({ ...d, name: e.target.value }))}
                        />
                        <input
                            type="text"
                            placeholder="Role / Focus (e.g., Robotics & AI Builder)"
                            value={identityDraft.role}
                            onChange={(e) => setIdentityDraft((d) => ({ ...d, role: e.target.value }))}
                        />
                        <input
                            type="text"
                            placeholder="Location (optional)"
                            value={identityDraft.location}
                            onChange={(e) => setIdentityDraft((d) => ({ ...d, location: e.target.value }))}
                        />
                        <button type="submit" className="stable-pin-btn" disabled={savingIdentity}>
                            {savingIdentity ? "Saving…" : "Save Identity"}
                        </button>
                    </form>

                    {Object.keys(userModel?.identity?.expertise_domains || {}).length > 0 && (
                        <div className="um-skills-strip">
                            <span className="um-strip-label">Strengths:</span>
                            {Object.entries(userModel.identity.expertise_domains).map(([dom, meta]) => (
                                <span key={dom} className="stable-badge category">
                                    {dom} · {meta?.level || "familiar"}
                                </span>
                            ))}
                        </div>
                    )}

                    {/* 4-Quadrant Structured User Model */}
                    {(() => {
                        const goals = (userModel?.long_term_goals || []).filter((x) => (x.status || "active") === "active");
                        const interests = (userModel?.interests || []).filter((x) => (x.status || "active") === "active");
                        const rels = (userModel?.relationships || []).filter((x) => (x.status || "active") === "active");
                        const rules = (userModel?.global_rules || []).filter((x) => (x.status || "active") === "active");
                        const pendingHyps = userModel?.implicit_hypotheses || [];
                        return (
                            <>
                                <div className="um-quad-grid">
                                    <div className="um-quad-card">
                                        <h4>Long-Term Goals ({goals.length})</h4>
                                        {goals.length === 0 ? (
                                            <p className="um-empty-hint">No long-term goals yet.</p>
                                        ) : (
                                            <ul className="um-item-list">
                                                {goals.map((g) => (
                                                    <li key={g.id}>
                                                        <span>{g.text}</span>
                                                        <button
                                                            type="button"
                                                            className="stable-forget-btn"
                                                            onClick={() => handleUserModelAction({ delete_ids: [g.id] })}
                                                        >
                                                            Remove
                                                        </button>
                                                    </li>
                                                ))}
                                            </ul>
                                        )}
                                    </div>

                                    <div className="um-quad-card">
                                        <h4>People &amp; Relationships ({rels.length})</h4>
                                        {rels.length === 0 ? (
                                            <p className="um-empty-hint">Teammates and personal friends appear here.</p>
                                        ) : (
                                            <ul className="um-item-list">
                                                {rels.map((r) => (
                                                    <li key={r.id}>
                                                        <div>
                                                            <strong>{r.person}</strong>{" "}
                                                            <span className="stable-badge category">{r.relation_type}</span>
                                                            {r.shared_episodes?.length > 0 && (
                                                                <span className="mem-id-muted"> · {r.shared_episodes.join(", ")}</span>
                                                            )}
                                                        </div>
                                                        <button
                                                            type="button"
                                                            className="stable-forget-btn"
                                                            onClick={() => handleUserModelAction({ delete_ids: [r.id] })}
                                                        >
                                                            Remove
                                                        </button>
                                                    </li>
                                                ))}
                                            </ul>
                                        )}
                                    </div>

                                    <div className="um-quad-card">
                                        <h4>Interests &amp; Domains ({interests.length})</h4>
                                        {interests.length === 0 ? (
                                            <p className="um-empty-hint">Topics you repeatedly explore crystallize here.</p>
                                        ) : (
                                            <ul className="um-item-list">
                                                {interests.map((it) => (
                                                    <li key={it.id}>
                                                        <div>
                                                            <span>{it.topic}</span>{" "}
                                                            <span className="stable-badge">
                                                                {Math.round((it.affinity || 0.6) * 100)}%
                                                            </span>
                                                        </div>
                                                        <button
                                                            type="button"
                                                            className="stable-forget-btn"
                                                            onClick={() => handleUserModelAction({ delete_ids: [it.id] })}
                                                        >
                                                            Remove
                                                        </button>
                                                    </li>
                                                ))}
                                            </ul>
                                        )}
                                    </div>

                                    <div className="um-quad-card">
                                        <h4>Global Rules &amp; Preferences ({rules.length})</h4>
                                        {rules.length === 0 ? (
                                            <p className="um-empty-hint">Standing coding &amp; response rules live here.</p>
                                        ) : (
                                            <ul className="um-item-list">
                                                {rules.map((rl) => (
                                                    <li key={rl.id}>
                                                        <span>{rl.text}</span>
                                                        <button
                                                            type="button"
                                                            className="stable-forget-btn"
                                                            onClick={() => handleUserModelAction({ delete_ids: [rl.id] })}
                                                        >
                                                            Remove
                                                        </button>
                                                    </li>
                                                ))}
                                            </ul>
                                        )}
                                    </div>
                                </div>

                                {pendingHyps.length > 0 && (
                                    <div className="um-hypotheses-bar">
                                        <span className="um-strip-label">Emerging Patterns (confirm to promote early):</span>
                                        <div className="um-hyp-chips">
                                            {pendingHyps.map((h) => (
                                                <div className="um-hyp-chip" key={h.id}>
                                                    <span>
                                                        {h.dimension}: <strong>{h.value}</strong> ({h.signal_count}/2 signals)
                                                    </span>
                                                    <button
                                                        type="button"
                                                        className="um-hyp-btn accept"
                                                        onClick={() => handleUserModelAction({ approve_hypothesis_ids: [h.id] })}
                                                    >
                                                        Confirm
                                                    </button>
                                                    <button
                                                        type="button"
                                                        className="um-hyp-btn"
                                                        onClick={() => handleUserModelAction({ dismiss_hypothesis_ids: [h.id] })}
                                                    >
                                                        Dismiss
                                                    </button>
                                                </div>
                                            ))}
                                        </div>
                                    </div>
                                )}
                            </>
                        );
                    })()}

                    <form className="stable-pin-form" onSubmit={handlePinStable}>
                        <input
                            type="text"
                            placeholder="Pin a global rule, long-term goal, interest, or person (e.g., Always use PostgreSQL over MySQL)"
                            value={pinText}
                            onChange={(e) => setPinText(e.target.value)}
                        />
                        <select value={pinCategory} onChange={(e) => setPinCategory(e.target.value)}>
                            <option value="preference">Global Rule / Pref</option>
                            <option value="goal">Long-Term Goal</option>
                            <option value="person">Person / Friend</option>
                            <option value="interest">Interest</option>
                            <option value="decision">Decision</option>
                            <option value="fact">Identity Fact</option>
                        </select>
                        <input
                            type="text"
                            className="stable-entities-input"
                            placeholder="Names / topics (comma-sep)"
                            value={pinEntities}
                            onChange={(e) => setPinEntities(e.target.value)}
                        />
                        <button type="submit" className="stable-pin-btn" disabled={pinning || !pinText.trim()}>
                            {pinning ? "Pinning..." : "Pin to Profile"}
                        </button>
                    </form>

                    {stableItems.length > 0 && (showStableHistory || stableItems.some((s) => (s.status || "active") !== "active")) && (
                        <div className="stable-memory-grid">
                            {stableItems.map((item) => {
                                const isActive = (item.status || "active") === "active";
                                return (
                                    <div className={`stable-item-card ${isActive ? "" : "inactive"}`} key={item.id}>
                                        <div className="stable-item-top">
                                            <div className="stable-badges">
                                                <span className="stable-badge category">{item.category || "fact"}</span>
                                                {item.pinned && <span className="stable-badge pinned">pinned</span>}
                                                {item.last_audn_action && (
                                                    <span className="stable-badge audn">{item.last_audn_action}</span>
                                                )}
                                                <span className="stable-badge version">v{item.version || 1}</span>
                                                {!isActive && <span className="stable-badge status-old">{item.status}</span>}
                                            </div>
                                            {isActive && (
                                                <button
                                                    type="button"
                                                    className="stable-forget-btn"
                                                    onClick={() => handleForgetStable(item.id)}
                                                    title="Soft-delete (preserves history)"
                                                >
                                                    Forget
                                                </button>
                                            )}
                                        </div>
                                        <p className="stable-item-text">{item.text}</p>
                                        <div className="stable-item-meta">
                                            <span className="mem-id-muted">{item.id}</span>
                                            {item.evidence_tier && <span>&middot; {item.evidence_tier}</span>}
                                            <span>&middot; {item.confirmations || 1}x confirmed</span>
                                        </div>
                                    </div>
                                );
                            })}
                        </div>
                    )}
                </div>
            )}
        </section>
    );
}

export default MemoryBrowser;
