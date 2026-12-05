import { useEffect, useState } from "react";
import { clearQueryTimings, getQueryTimings } from "../services/api";

function formatDuration(ms) {
    if (ms === null || ms === undefined) return "0 ms";
    if (ms >= 1000) return `${(ms / 1000).toFixed(2)} s`;
    return `${ms.toFixed(0)} ms`;
}

const STAGES = [
    { key: "retrieval_ms", label: "Context Retrieval", color: "#0d9488" },
    { key: "llm_extraction_ms", label: "LLM Extraction & Reply", color: "#059669" },
    { key: "observation_storage_ms", label: "Observation & Vector Save", color: "#10b981" },
    { key: "episode_matching_ms", label: "Episode / Candidate Match", color: "#65a30d" },
];

function QueryTimingsPanel({ lastResult }) {
    const [timings, setTimings] = useState([]);
    const [loading, setLoading] = useState(true);
    const [clearing, setClearing] = useState(false);
    const [expandedId, setExpandedId] = useState(null);

    useEffect(() => {
        loadTimings();
    }, []);

    useEffect(() => {
        const latest = lastResult?.timings;
        if (!latest) return;
        setTimings((prev) => {
            if (prev.some((t) => t.timing_id === latest.timing_id)) {
                return prev;
            }
            return [latest, ...prev];
        });
    }, [lastResult]);

    async function loadTimings() {
        try {
            setLoading(true);
            const data = await getQueryTimings(50);
            setTimings(Array.isArray(data) ? [...data].reverse() : []);
        } catch (err) {
            console.error(err);
        } finally {
            setLoading(false);
        }
    }

    async function handleClearTimings() {
        if (clearing || timings.length === 0) return;
        setClearing(true);
        try {
            await clearQueryTimings();
            setTimings([]);
            setExpandedId(null);
        } catch (err) {
            console.error(err);
        } finally {
            setClearing(false);
        }
    }

    function toggleExpand(key) {
        setExpandedId((prev) => (prev === key ? null : key));
    }

    const latestItem = timings[0] || null;
    const latestProof = lastResult?.model_info || latestItem?.model_info || (
        latestItem?.model_id
            ? { tier: latestItem.model_tier, served_model: latestItem.model_id, verified: false }
            : null
    );

    return (
        <aside className="timings-panel">
            <div className="timings-header">
                <div>
                    <span className="section-label">PERFORMANCE TELEMETRY</span>
                    <h3>Time to Process Query</h3>
                    <p>Select a query to inspect its stage-by-stage breakdown.</p>
                </div>

                <div className="timings-header-actions">
                    <span className="message-count">
                        {timings.length} {timings.length === 1 ? "query" : "queries"}
                    </span>
                    <button
                        type="button"
                        className="subtle-danger-btn"
                        onClick={handleClearTimings}
                        disabled={clearing || timings.length === 0}
                        title="Clear all recorded query timings"
                    >
                        {clearing ? "Clearing..." : "Clear Timings"}
                    </button>
                </div>
            </div>

            <div className="timings-list">
                {loading && timings.length === 0 ? (
                    <p className="empty-value">Loading query timings...</p>
                ) : timings.length === 0 ? (
                    <div className="timings-empty">
                        <strong>No queries recorded</strong>
                        <p>Send a message in Conversation to log its processing time.</p>
                    </div>
                ) : (
                    timings.map((item, idx) => {
                        const rowKey = item.timing_id || `${item.timestamp}-${idx}`;
                        const isOpen = expandedId === rowKey;
                        const total = item.total_ms || 0;
                        const breakdown = item.breakdown || {};

                        return (
                            <div
                                key={rowKey}
                                className={`timing-card ${isOpen ? "expanded" : ""}`}
                            >
                                <button
                                    type="button"
                                    className="timing-summary-btn"
                                    onClick={() => toggleExpand(rowKey)}
                                    aria-expanded={isOpen}
                                >
                                    <span className="timing-chevron">
                                        {isOpen ? "▾" : "▸"}
                                    </span>
                                    <span className="timing-query-text" title={item.query}>
                                        {item.query || "(empty query)"}
                                    </span>
                                    <span className="timing-total-badge">
                                        {formatDuration(total)}
                                    </span>
                                </button>

                                {isOpen && (
                                    <div className="timing-dropdown-body">
                                        <div className="timing-meta-row">
                                            <span>{item.timestamp}</span>
                                            <div style={{ display: "flex", gap: "6px", alignItems: "center" }}>
                                                {item.model_tier && (
                                                    <span className="timing-status-pill">
                                                        {item.model_tier}
                                                    </span>
                                                )}
                                                <span className="timing-status-pill">
                                                    {item.status || "processed"}
                                                </span>
                                            </div>
                                        </div>

                                        {(item.model_id || item.model_info) && (
                                            <div className="timing-receipt-box">
                                                <div>
                                                    <span>Model:</span>{" "}
                                                    <code>{item.model_info?.served_model || item.model_id}</code>
                                                </div>
                                                {item.model_info?.total_tokens != null && (
                                                    <div>
                                                        <span>Tokens Used:</span>{" "}
                                                        <strong>{item.model_info.total_tokens.toLocaleString()} tokens</strong>
                                                    </div>
                                                )}
                                            </div>
                                        )}

                                        <div className="timing-stages">
                                            {STAGES.map((stage) => {
                                                const val = breakdown[stage.key] ?? 0;
                                                const pct = total > 0 ? Math.min(100, (val / total) * 100) : 0;
                                                return (
                                                    <div key={stage.key} className="timing-stage-row">
                                                        <div className="timing-stage-labels">
                                                            <span>{stage.label}</span>
                                                            <strong>
                                                                {val.toFixed(1)} ms ({pct.toFixed(0)}%)
                                                            </strong>
                                                        </div>
                                                        <div className="timing-bar-track">
                                                            <div
                                                                className="timing-bar-fill"
                                                                style={{
                                                                    width: `${pct}%`,
                                                                    backgroundColor: stage.color,
                                                                }}
                                                            />
                                                        </div>
                                                    </div>
                                                );
                                            })}
                                        </div>
                                    </div>
                                )}
                            </div>
                        );
                    })
                )}
            </div>

            {latestProof && (
                <div className="side-model-proof-card">
                    <div className="side-proof-header">
                        <span className="section-label" style={{ marginBottom: 0 }}>
                            ACTIVE MODEL
                        </span>
                        <span className={`receipt-status ${latestProof.verified ? "ok" : "warn"}`}>
                            {latestProof.verified ? "Verified" : (latestProof.error ? "Error" : "Pending")}
                        </span>
                    </div>

                    <div className="side-proof-rows">
                        <div className="side-proof-row">
                            <span>Model</span>
                            <code>{latestProof.served_model}</code>
                        </div>
                        <div className="side-proof-row">
                            <span>Reasoning</span>
                            <strong>
                                {latestProof.label || latestProof.tier} ({latestProof.reasoning_level || latestProof.reasoning_effort || "default"})
                            </strong>
                        </div>
                        {latestProof.total_tokens != null && (
                            <div className="side-proof-row">
                                <span>Tokens Used</span>
                                <strong className="token-highlight">
                                    {latestProof.total_tokens.toLocaleString()} tokens
                                </strong>
                            </div>
                        )}
                        {latestProof.error && (
                            <div className="side-proof-row" style={{ color: "#b91c1c" }}>
                                <span>Error</span>
                                <strong>{latestProof.error}</strong>
                            </div>
                        )}
                    </div>
                </div>
            )}
        </aside>
    );
}

export default QueryTimingsPanel;
