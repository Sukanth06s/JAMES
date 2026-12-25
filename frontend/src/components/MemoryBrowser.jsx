import { useEffect, useState } from "react";
import {
    getEpisode,
    getEpisodeById,
    getCandidates,
    getEpisodeObservations,
    getStableMemory,
    pinStableMemory,
    deleteStableMemory,
} from "../services/api";

function MemoryBrowser() {
    const [activeTab, setActiveTab] = useState("episodes");
    const [episodes, setEpisodes] = useState([]);
    const [candidates, setCandidates] = useState([]);
    const [stableItems, setStableItems] = useState([]);
    const [stableStats, setStableStats] = useState(null);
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

    useEffect(() => {
        loadAll(true);
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []);

    useEffect(() => {
        if (loading) return;
        loadStable(showStableHistory);
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [showStableHistory]);

    async function loadStable(includeHistory = showStableHistory) {
        try {
            const data = await getStableMemory(includeHistory);
            setStableItems(Array.isArray(data?.items) ? data.items : []);
            setStableStats(data?.stats || null);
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

    async function loadAll(initial = false) {
        try {
            if (initial) setLoading(true);
            else setRefreshing(true);
            setError("");
            const [epData, candData, stableData] = await Promise.all([
                getEpisode(),
                getCandidates(),
                getStableMemory(showStableHistory),
            ]);
            const epList = Array.isArray(epData) ? epData : [];
            setEpisodes(epList);
            setCandidates(Array.isArray(candData) ? candData : []);
            setStableItems(Array.isArray(stableData?.items) ? stableData.items : []);
            setStableStats(stableData?.stats || null);
            if (epList.length > 0) {
                const targetId =
                    selectedEpisode && epList.some((ep) => ep.episode_id === selectedEpisode.episode_id)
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

    if (loading) {
        return (
            <section className="memory-view">
                <div className="page-empty-card">
                    <div className="empty-symbol">M</div>
                    <h3>Loading Memory &amp; History...</h3>
                    <p>Fetching episodes, provisional candidates, and recorded observations.</p>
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
                    <span className="section-label">LONG-TERM MEMORY</span>
                    <h2>Memory &amp; History</h2>
                    <p>Clean, full-width view of your permanent episodes, tentative candidates, and core facts.</p>
                </div>

                <div className="mem-header-actions">
                    <button
                        type="button"
                        className="refresh-button"
                        onClick={() => loadAll(false)}
                        disabled={refreshing}
                    >
                        {refreshing ? "Refreshing…" : "Refresh All"}
                    </button>
                </div>
            </div>

            {error && (
                <div className="memory-error">
                    <strong>Memory service error:</strong>
                    <span>{error}</span>
                </div>
            )}

            {/* Intentional 3-tab switcher eliminates competing columns & nested scrollbars */}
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
                    <span>Waiting Candidates</span>
                    <span className="mem-tab-count">{candidates.length}</span>
                </button>
                <button
                    type="button"
                    role="tab"
                    aria-selected={activeTab === "stable"}
                    className={`mem-subtab ${activeTab === "stable" ? "active" : ""}`}
                    onClick={() => setActiveTab("stable")}
                >
                    <span>Core Facts (Stable)</span>
                    <span className="mem-tab-count">{activeStableCount}</span>
                </button>
            </div>

            {/* TAB 1: EPISODES (Full-width when 1 episode, clean sidebar when multiple; ZERO inner scrollbars) */}
            {activeTab === "episodes" && (
                episodes.length === 0 ? (
                    <div className="memory-empty mem-compact-empty">
                        <div className="empty-symbol">M</div>
                        <strong>No episodes stored yet</strong>
                        <p>Promoted episodes appear here once 3 supporting observations align.</p>
                    </div>
                ) : (
                    <div className={`mem-episodes-layout ${episodes.length === 1 ? "single" : ""}`}>
                        {episodes.length > 1 && (
                            <aside className="mem-ep-rail">
                                <span className="card-label">STORED EPISODES ({episodes.length})</span>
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
                                                    {episode.episode_id} · {episode.related_observations?.length || 0} obs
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
                                <div className="memory-detail-header">
                                    <div style={{ minWidth: 0 }}>
                                        <span className="card-label">SELECTED EPISODE</span>
                                        <h3>{selectedEpisode.title || "Untitled Episode"}</h3>
                                    </div>
                                    <div className="memory-detail-badges">
                                        {selectedEpisode.last_updated && (
                                            <span className="memory-date-pill">
                                                {selectedEpisode.last_updated.split(" ")[0]}
                                            </span>
                                        )}
                                        <span className="memory-episode-id">
                                            {selectedEpisode.episode_id}
                                        </span>
                                    </div>
                                </div>

                                {episodeSummary && (
                                    <div className="memory-summary-strip">
                                        <span className="mini-field-label">EVOLVING SUMMARY</span>
                                        <p>{episodeSummary}</p>
                                    </div>
                                )}

                                <div className="mem-meta-row">
                                    <div className="memory-meta-item mem-meta-card">
                                        <span>TOPICS</span>
                                        <strong>
                                            {selectedEpisode.topics?.length
                                                ? selectedEpisode.topics.join(", ")
                                                : "None"}
                                        </strong>
                                    </div>
                                    <div className="memory-meta-item mem-meta-card">
                                        <span>ACTIVE PARTICIPANTS</span>
                                        <strong>
                                            {selectedEpisode.participants?.length
                                                ? selectedEpisode.participants.join(", ")
                                                : "None"}
                                        </strong>
                                    </div>
                                    {pastParticipants.length > 0 && (
                                        <div className="memory-meta-item mem-meta-card">
                                            <span>PAST PARTICIPANTS (REPLACED)</span>
                                            <strong>{pastParticipants.join(", ")}</strong>
                                        </div>
                                    )}
                                    {selectedEpisode?.metadata?.promotion_evidence && (
                                        <div className="memory-meta-item mem-meta-card">
                                            <span>PROMOTION CORRELATION</span>
                                            <strong>
                                                mean {Number(selectedEpisode.metadata.promotion_evidence.mean_sim || 0).toFixed(2)}
                                                {" · "}min {Number(selectedEpisode.metadata.promotion_evidence.min_sim || 0).toFixed(2)}
                                                {" · "}{selectedEpisode.metadata.promotion_evidence.connected ? "connected" : "semantic"}
                                            </strong>
                                        </div>
                                    )}
                                </div>

                                <div className="observations-section">
                                    <div className="observations-header">
                                        <div>
                                            <span className="card-label">RECORDED OBSERVATIONS</span>
                                            <h4>Conversation Memory</h4>
                                        </div>
                                        <span className="observation-count">
                                            {observations.length}
                                        </span>
                                    </div>

                                    {observations.length === 0 ? (
                                        <p className="empty-value">No observations found for this episode.</p>
                                    ) : (
                                        <div className="mem-obs-grid">
                                            {observations.map((observation, index) => (
                                                <div className="observation-item" key={observation.id}>
                                                    <span className="observation-index">
                                                        {String(index + 1).padStart(2, "0")}
                                                    </span>
                                                    <div style={{ minWidth: 0 }}>
                                                        <span className="observation-id">
                                                            {observation.id}
                                                        </span>
                                                        <p>{observation.text}</p>
                                                    </div>
                                                </div>
                                            ))}
                                        </div>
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
                                        {candidate.related_observations?.length || 0}/3 obs
                                    </span>
                                </div>
                                <span className="episode-list-id">{candidate.candidate_id}</span>

                                <div className="candidate-details">
                                    <div className="candidate-detail-row">
                                        <span className="candidate-detail-label">TOPICS</span>
                                        <span className="candidate-detail-val">
                                            {candidate.topics?.length ? candidate.topics.join(", ") : "None"}
                                        </span>
                                    </div>
                                    <div className="candidate-detail-row">
                                        <span className="candidate-detail-label">PARTICIPANTS</span>
                                        <span className="candidate-detail-val">
                                            {candidate.participants?.length ? candidate.participants.join(", ") : "None"}
                                        </span>
                                    </div>
                                    <div className="candidate-detail-row">
                                        <span className="candidate-detail-label">STATUS</span>
                                        <span className="candidate-status-pill">
                                            {candidate.status || "candidate"}
                                        </span>
                                    </div>
                                </div>
                            </div>
                        ))}
                    </div>
                )
            )}

            {/* TAB 3: CORE FACTS / STABLE USER MEMORY */}
            {activeTab === "stable" && (
                <div className="stable-memory-panel mem-stable-full">
                    <div className="stable-memory-header">
                        <div>
                            <span className="card-label">LAYER 3 · STABLE USER MEMORY</span>
                            <h3>Durable Preferences, Goals &amp; Facts</h3>
                            <p className="stable-subtitle">
                                Evidence-gated with AUDN conflict resolution and non-destructive bi-temporal history.
                            </p>
                        </div>
                        <div className="stable-header-actions">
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

                    <form className="stable-pin-form" onSubmit={handlePinStable}>
                        <input
                            type="text"
                            placeholder="Pin a durable fact or preference (e.g., Always use PostgreSQL over MySQL)"
                            value={pinText}
                            onChange={(e) => setPinText(e.target.value)}
                        />
                        <select value={pinCategory} onChange={(e) => setPinCategory(e.target.value)}>
                            <option value="preference">Preference</option>
                            <option value="goal">Goal</option>
                            <option value="decision">Decision</option>
                            <option value="fact">Fact</option>
                            <option value="person">Person</option>
                            <option value="interest">Interest</option>
                        </select>
                        <input
                            type="text"
                            className="stable-entities-input"
                            placeholder="Entities (comma-sep)"
                            value={pinEntities}
                            onChange={(e) => setPinEntities(e.target.value)}
                        />
                        <button type="submit" className="stable-pin-btn" disabled={pinning || !pinText.trim()}>
                            {pinning ? "Pinning..." : "Pin Memory"}
                        </button>
                    </form>

                    {stableItems.length === 0 ? (
                        <div className="memory-empty mem-compact-empty">
                            <strong>No stable user memories yet</strong>
                            <p>Durable preferences, goals, decisions, and facts from promoted episodes will appear here automatically.</p>
                        </div>
                    ) : (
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
                                                    title="Soft-delete (preserves bi-temporal history)"
                                                >
                                                    Forget
                                                </button>
                                            )}
                                        </div>
                                        <p className="stable-item-text">{item.text}</p>
                                        <div className="stable-item-meta">
                                            <span>{item.id}</span>
                                            {item.evidence_tier && <span>· {item.evidence_tier}</span>}
                                            <span>· {item.confirmations || 1}x confirmed</span>
                                            {item.attribute && <span>· attr: {item.attribute}</span>}
                                            {item.invalid_at && <span>· invalid: {item.invalid_at}</span>}
                                        </div>
                                        {item.last_audn_reason && (
                                            <div className="stable-item-reason">{item.last_audn_reason}</div>
                                        )}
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
