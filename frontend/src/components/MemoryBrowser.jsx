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
    const [error, setError] = useState("");

    useEffect(() => {
        loadAll();
    }, []);

    useEffect(() => {
        loadStable(showStableHistory);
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

    async function loadAll() {
        try {
            setLoading(true);
            setError("");
            const [epData, candData, stableData] = await Promise.all([
                getEpisode(),
                getCandidates(),
                getStableMemory(showStableHistory),
            ]);
            setEpisodes(Array.isArray(epData) ? epData : []);
            setCandidates(Array.isArray(candData) ? candData : []);
            setStableItems(Array.isArray(stableData?.items) ? stableData.items : []);
            setStableStats(stableData?.stats || null);
            if (Array.isArray(epData) && epData.length > 0 && !selectedEpisode) {
                handleEpisodeClick(epData[0].episode_id);
            }
        } catch (err) {
            console.error(err);
            setError(err.message);
        } finally {
            setLoading(false);
        }
    }

    async function loadEpisodes() {
        try {
            setError("");
            const data = await getEpisode();
            setEpisodes(Array.isArray(data) ? data : []);
        } catch (err) {
            console.error(err);
            setError(err.message);
        }
    }

    async function loadCandidates() {
        try {
            setError("");
            const data = await getCandidates();
            setCandidates(Array.isArray(data) ? data : []);
        } catch (err) {
            console.error(err);
            setError(err.message);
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

    return (
        <section className="memory-view">
            <div className="page-header">
                <div>
                    <span className="section-label">LONG-TERM MEMORY</span>
                    <h2>Memory &amp; History</h2>
                    <p>Browse permanent episodes, active candidates, and chronological observations side by side.</p>
                </div>

                <div className="view-indicator">
                    <span className="indicator-dot"></span>
                    {episodes.length} {episodes.length === 1 ? "Episode" : "Episodes"} · {candidates.length} {candidates.length === 1 ? "Candidate" : "Candidates"} · {stableStats?.active ?? stableItems.length} Stable
                </div>
            </div>

            {error && (
                <div className="memory-error">
                    <strong>Memory service error:</strong>
                    <span>{error}</span>
                </div>
            )}

            <div className="memory-layout-3col">
                {/* COL 1 — STORED EPISODES */}
                <div className="memory-list-card">
                    <div className="memory-list-header">
                        <div>
                            <span className="card-label">STORED EPISODES</span>
                            <h3>Episode History</h3>
                        </div>
                        <button className="refresh-button" onClick={loadEpisodes}>
                            Refresh
                        </button>
                    </div>

                    {episodes.length === 0 ? (
                        <div className="memory-empty">
                            <div className="empty-symbol">M</div>
                            <strong>No episodes found</strong>
                            <p>Promoted episodes will appear here once 3 supporting observations align.</p>
                        </div>
                    ) : (
                        <div className="episode-list scrollable-panel-body">
                            {episodes.map((episode) => (
                                <button
                                    key={episode.episode_id}
                                    className={`episode-list-item ${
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
                    )}
                </div>

                {/* COL 2 — ACTIVE CANDIDATES */}
                <div className="memory-list-card">
                    <div className="memory-list-header">
                        <div>
                            <span className="card-label">ACTIVE CANDIDATES</span>
                            <h3>Candidate Memory</h3>
                        </div>
                        <button className="refresh-button" onClick={loadCandidates}>
                            Refresh
                        </button>
                    </div>

                    {candidates.length === 0 ? (
                        <div className="memory-empty">
                            <div className="empty-symbol">C</div>
                            <strong>No candidates active</strong>
                            <p>New tentative topics start here before promotion to an episode.</p>
                        </div>
                    ) : (
                        <div className="episode-list scrollable-panel-body">
                            {candidates.map((candidate) => (
                                <div className="candidate-item-card" key={candidate.candidate_id}>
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
                    )}
                </div>

                {/* COL 3 — SELECTED EPISODE INSPECTOR */}
                <div className="memory-detail-card">
                    {!selectedEpisode ? (
                        <div className="memory-placeholder">
                            <div className="empty-symbol">01</div>
                            <h3>Select an episode</h3>
                            <p>Choose an episode from the left panel to inspect its stored memory and observations.</p>
                        </div>
                    ) : (
                        <div className="memory-detail-scroll">
                            <div className="memory-detail-header">
                                <div style={{ minWidth: 0 }}>
                                    <span className="card-label">SELECTED MEMORY</span>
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

                            <div className="memory-meta-grid">
                                <div className="memory-meta-item">
                                    <span>TOPICS</span>
                                    <strong>
                                        {selectedEpisode.topics?.length
                                            ? selectedEpisode.topics.join(", ")
                                            : "None"}
                                    </strong>
                                </div>
                                <div className="memory-meta-item">
                                    <span>ACTIVE PARTICIPANTS</span>
                                    <strong>
                                        {selectedEpisode.participants?.length
                                            ? selectedEpisode.participants.join(", ")
                                            : "None"}
                                    </strong>
                                </div>
                                {pastParticipants.length > 0 && (
                                    <div className="memory-meta-item" style={{ gridColumn: "1 / -1" }}>
                                        <span>PAST PARTICIPANTS (REPLACED)</span>
                                        <strong>{pastParticipants.join(", ")}</strong>
                                    </div>
                                )}
                                {selectedEpisode?.metadata?.promotion_evidence && (
                                    <div className="memory-meta-item" style={{ gridColumn: "1 / -1" }}>
                                        <span>PROMOTION CORRELATION</span>
                                        <strong>
                                            mean sim {Number(selectedEpisode.metadata.promotion_evidence.mean_sim || 0).toFixed(2)}
                                            {" · "}min sim {Number(selectedEpisode.metadata.promotion_evidence.min_sim || 0).toFixed(2)}
                                            {" · "}{selectedEpisode.metadata.promotion_evidence.connected ? "connected cluster" : "semantic cluster"}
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
                                    <p className="empty-value">
                                        No observations found for this episode.
                                    </p>
                                ) : (
                                    <div className="observation-list">
                                        {observations.map((observation, index) => (
                                            <div className="observation-item" key={observation.id}>
                                                <span className="observation-index">
                                                    {String(index + 1).padStart(2, "0")}
                                                </span>
                                                <div>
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
                        </div>
                    )}
                </div>
            </div>

            {/* STABLE USER MEMORY LAYER (Mem0 AUDN + Bi-Temporal History) */}
            <div className="stable-memory-panel">
                <div className="stable-memory-header">
                    <div>
                        <span className="card-label">LAYER 3 · STABLE USER MEMORY</span>
                        <h3>Durable Preferences, Goals &amp; Facts</h3>
                        <p className="stable-subtitle">
                            Evidence-gated with AUDN conflict resolution (ADD / UPDATE / SUPERSEDE / DELETE / NOOP) and non-destructive history.
                        </p>
                    </div>
                    <div className="stable-header-actions">
                        <label className="stable-history-toggle">
                            <input
                                type="checkbox"
                                checked={showStableHistory}
                                onChange={(e) => setShowStableHistory(e.target.checked)}
                            />
                            Show history ({(stableStats?.superseded || 0) + (stableStats?.deleted || 0) + (stableStats?.archived || 0)})
                        </label>
                        <button className="refresh-button" onClick={() => loadStable(showStableHistory)}>
                            Refresh
                        </button>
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
                    <div className="memory-empty" style={{ padding: "24px 16px" }}>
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
        </section>
    );
}

export default MemoryBrowser;
