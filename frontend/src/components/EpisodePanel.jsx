import { useState } from "react";

function EpisodePanel({ result }) {
  const [showReasoning, setShowReasoning] = useState(false);

  if (!result) {
    return (
      <section className="episode-view">
        <div className="page-empty-card">
          <div className="empty-symbol">E</div>
          <h3>No episode cycle yet</h3>
          <p>Send a message in Conversation to inspect how JAMES routes it into episodes or candidates.</p>
        </div>
      </section>
    );
  }

  const episode = result.episode;
  const candidate = result.candidate;
  const pendingEpisode = result.pending_episode;
  const pendingCandidate = result.pending_candidate;
  const observation = result.observation;
  const retrieved = result.retrieved || [];
  const decisionLog = result.decision_log || null;

  return (
    <section className="episode-view">

        <div className="page-header">
            <div>
                <span className="section-label">
                    CURRENT MEMORY STATE
                </span>

                <h2>Current Episode & Retrieval</h2>

                <p>
                    Inspect how JAMES handled the most recently
                    processed message and what memories were retrieved.
                </p>
            </div>

            <div className="view-indicator">
                <span className="indicator-dot"></span>
                {result.status || "Unknown"}
            </div>
        </div>


        <div className="episode-grid bento-2x2">

            {/* CURRENT OBSERVATION */}
            <div className="episode-card">

                <div className="card-heading">
                    <span className="card-number">
                        01
                    </span>

                    <div>
                        <span className="card-label">
                            CURRENT OBSERVATION
                        </span>

                        <h3>
                            What JAMES recorded
                        </h3>
                    </div>
                </div>


                {observation ? (
                    <div className="episode-details">

                        <div className="detail-row">
                            <span>ID</span>
                            <strong>
                                {observation.id}
                            </strong>
                        </div>

                        <div className="detail-row">
                            <span>TEXT</span>
                            <strong>
                                {observation.text}
                            </strong>
                        </div>

                        <div className="detail-row">
                            <span>INTENT</span>
                            <strong>
                                {observation.intent || "None"}
                            </strong>
                        </div>

                        <div className="detail-row">
                            <span>TOPICS</span>
                            <strong>
                                {observation.topics?.join(", ") || "None"}
                            </strong>
                        </div>

                        <div className="detail-row">
                            <span>ENTITIES</span>
                            <strong>
                                {observation.entities?.join(", ") || "None"}
                            </strong>
                        </div>

                        {observation.metadata?.attribute && (
                            <div className="detail-row">
                                <span>ATTRIBUTE</span>
                                <strong>{observation.metadata.attribute}</strong>
                            </div>
                        )}

                    </div>
                ) : (
                    <p className="empty-value">
                        No observation was created.
                    </p>
                )}

            </div>


            {/* SELECTED EPISODE */}
            <div className="episode-card">

                <div className="card-heading">
                    <span className="card-number">
                        02
                    </span>

                    <div>
                        <span className="card-label">
                            SELECTED EPISODE
                        </span>

                        <h3>
                            Where JAMES placed it
                        </h3>
                    </div>
                </div>


                {!episode ? (
                    candidate ? (
                        <div className="episode-details">
                            <div className="detail-row">
                                <span>CANDIDATE ID</span>
                                <strong>{candidate.candidate_id}</strong>
                            </div>
                            <div className="detail-row">
                                <span>STATUS</span>
                                <strong>Provisional Candidate ({candidate.related_observations?.length || 1}/3 obs)</strong>
                            </div>
                            <div className="detail-row">
                                <span>TOPICS</span>
                                <strong>{candidate.topics?.join(", ") || "None"}</strong>
                            </div>
                        </div>
                    ) : pendingEpisode || pendingCandidate ? (
                        <div className="episode-details">
                            <div className="detail-row">
                                <span>PENDING MATCH</span>
                                <strong>
                                    {pendingEpisode
                                        ? `${pendingEpisode.episode_id} — ${pendingEpisode.title}`
                                        : `${pendingCandidate.candidate_id} — ${pendingCandidate.title}`}
                                </strong>
                            </div>
                            <div className="detail-row">
                                <span>STATUS</span>
                                <strong>Awaiting user confirmation in Chat</strong>
                            </div>
                        </div>
                    ) : (
                        <p className="empty-value">
                            No episode was created or matched.
                        </p>
                    )
                ) : (
                    <div className="episode-details">

                        <div className="detail-row">
                            <span>EPISODE ID</span>
                            <strong>
                                {episode.episode_id}
                            </strong>
                        </div>

                        <div className="detail-row">
                            <span>TITLE</span>
                            <strong>
                                {episode.title || "Untitled"}
                            </strong>
                        </div>

                        <div className="detail-row">
                            <span>TOPICS</span>
                            <strong>
                                {episode.topics?.length
                                    ? episode.topics.join(", ")
                                    : "None"}
                            </strong>
                        </div>

                        <div className="detail-row">
                            <span>PARTICIPANTS</span>
                            <strong>
                                {episode.participants?.length
                                    ? episode.participants.join(", ")
                                    : "None"}
                            </strong>
                        </div>

                        <div className="detail-row">
                            <span>OBSERVATIONS</span>
                            <strong>
                                {episode.related_observations?.length || 0}
                            </strong>
                        </div>

                    </div>
                )}

            </div>


            {/* PROCESSING DECISION */}
            <div className="episode-card">

                <div className="card-heading">
                    <span className="card-number">
                        03
                    </span>

                    <div>
                        <span className="card-label">
                            PROCESSING DECISION
                        </span>

                        <h3>
                            What happened to this message?
                        </h3>
                    </div>
                </div>


                <div className="decision-panel">

                    {result.status === "matched" ? (
                        <>
                            <strong>
                                Existing episode semantically matched
                            </strong>

                            <p>
                                This observation was associated with an existing episode
                                by dense vector similarity, token overlap, and session cohesion.
                            </p>
                        </>
                    ) : result.status === "ambiguous" ? (
                        <>
                            <strong>
                                Ambiguous match — awaiting user confirmation
                            </strong>

                                <p>
                                    Similarity fell in the gray zone (0.35–0.50). Confirm in Chat whether
                                    to link it to the suggested episode or keep it separate.
                                </p>
                        </>
                    ) : result.status === "candidate" ? (
                        <>
                            <strong>
                                Stored in Candidate Memory
                            </strong>

                            <p>
                                No existing episode matched strongly enough (&lt; 0.35), so JAMES placed
                                this observation in Candidate Memory until more supporting observations arrive.
                            </p>
                        </>
                    ) : result.status === "promoted" ? (
                        <>
                            <strong>
                                Candidate promoted to new Episode
                            </strong>

                            <p>
                                Accumulated observations reached the promotion threshold and formed
                                a new permanent episode.
                            </p>
                        </>
                    ) : result.status === "created" ? (
                        <>
                            <strong>
                                New episode created
                            </strong>

                            <p>
                                No existing episode matched with sufficient semantic similarity,
                                so JAMES created a new episode for this observation.
                            </p>
                        </>
                    ) : (
                        <>
                            <strong>
                                Episode selection unavailable
                            </strong>

                            <p>
                                Episode selection information is
                                not available for this result.
                            </p>
                        </>
                    )}

                    {decisionLog && (
                        <div style={{ marginTop: "14px" }}>
                            <button
                                type="button"
                                onClick={() => setShowReasoning((prev) => !prev)}
                                style={{
                                    padding: "7px 14px",
                                    borderRadius: "6px",
                                    border: "1px solid #cbd5e1",
                                    background: showReasoning ? "#0f172a" : "#f8fafc",
                                    color: showReasoning ? "#ffffff" : "#0f172a",
                                    cursor: "pointer",
                                    fontSize: "0.85rem",
                                    fontWeight: 600,
                                }}
                            >
                                {showReasoning ? "Hide Score & Reasoning" : "Inspect Score & Reasoning"}
                            </button>

                            {showReasoning && (
                                <div
                                    style={{
                                        marginTop: "12px",
                                        padding: "14px",
                                        borderRadius: "8px",
                                        background: "#f8fafc",
                                        border: "1px solid #e2e8f0",
                                        fontSize: "0.85rem",
                                    }}
                                >
                                    <div style={{ marginBottom: "8px" }}>
                                        <strong>Reasoning: </strong>
                                        <span>{decisionLog.reason}</span>
                                    </div>
                                    <div style={{ marginBottom: "10px", color: "#475569", fontSize: "0.8rem" }}>
                                        Formula: <code>0.70×dense + 0.20×entity_J + 0.10×topic_J + bonus(≤0.08)</code>
                                        {" · "}
                                        Thresholds: <code>≥ 0.50 match</code>, <code>0.35–0.50 ambiguous</code>, <code>&lt; 0.35 candidate</code>
                                    </div>

                                    {decisionLog.episodes_evaluated?.length > 0 && (
                                        <div style={{ overflowX: "auto" }}>
                                            <table style={{ width: "100%", borderCollapse: "collapse", textAlign: "left", fontSize: "0.8rem" }}>
                                                <thead>
                                                    <tr style={{ borderBottom: "1px solid #cbd5e1", color: "#334155" }}>
                                                        <th style={{ padding: "6px" }}>Episode</th>
                                                        <th style={{ padding: "6px" }}>Final</th>
                                                        <th style={{ padding: "6px" }}>Dense (Meta / Member)</th>
                                                        <th style={{ padding: "6px" }}>Entity J</th>
                                                        <th style={{ padding: "6px" }}>Topic J</th>
                                                        <th style={{ padding: "6px" }}>Base</th>
                                                        <th style={{ padding: "6px" }}>Cohesion</th>
                                                        <th style={{ padding: "6px" }}>Prior</th>
                                                        <th style={{ padding: "6px" }}>Recency</th>
                                                    </tr>
                                                </thead>
                                                <tbody>
                                                    {decisionLog.episodes_evaluated.map((ev) => {
                                                        const m = ev.metrics || {};
                                                        const isTarget = ev.episode_id === decisionLog.target_id;
                                                        return (
                                                            <tr
                                                                key={ev.episode_id}
                                                                style={{
                                                                    borderBottom: "1px solid #e2e8f0",
                                                                    background: isTarget ? "#eff6ff" : "transparent",
                                                                    fontWeight: isTarget ? 600 : 400,
                                                                }}
                                                            >
                                                                <td style={{ padding: "6px" }}>
                                                                    {ev.episode_id} ({ev.title})
                                                                </td>
                                                                <td style={{ padding: "6px" }}>{ev.final_score?.toFixed(4)}</td>
                                                                <td style={{ padding: "6px" }}>
                                                                    {m.dense_sim?.toFixed(3)} ({m.meta_dense_sim?.toFixed(2)} / {m.member_dense_sim?.toFixed(2)}
                                                                    {m.best_member_obs_id ? ` · ${m.best_member_obs_id}` : ""})
                                                                </td>
                                                                <td style={{ padding: "6px" }}>{m.entity_jaccard?.toFixed(3)}</td>
                                                                <td style={{ padding: "6px" }}>{m.topic_jaccard?.toFixed(3)}</td>
                                                                <td style={{ padding: "6px" }}>{m.base_score?.toFixed(3)}</td>
                                                                <td style={{ padding: "6px" }}>+{m.cohesion_bonus?.toFixed(3)}</td>
                                                                <td style={{ padding: "6px" }}>+{m.retrieval_prior?.toFixed(2)}</td>
                                                                <td style={{ padding: "6px" }}>+{m.recency_bonus?.toFixed(2)}</td>
                                                            </tr>
                                                        );
                                                    })}
                                                </tbody>
                                            </table>
                                        </div>
                                    )}
                                </div>
                            )}
                        </div>
                    )}

                </div>

            </div>

            {/* RETRIEVED SEMANTIC CONTEXT */}
            <div className="episode-card">

                <div className="card-heading">
                    <span className="card-number">04</span>
                    <div>
                        <span className="card-label">SEMANTIC RETRIEVAL</span>
                        <h3>Retrieved Memory Context</h3>
                    </div>
                </div>

                {retrieved.length > 0 ? (
                    <div className="retrieved-context-list">
                        {retrieved.map((item, idx) => (
                            <div key={idx} className="retrieved-ep-block">
                                <div className="retrieved-ep-top">
                                    <strong>[{item.episode_id}] {item.title}</strong>
                                    <span className="retrieved-score-pill">
                                        {item.score ? `${(item.score * 100).toFixed(0)}% match` : "N/A"}
                                    </span>
                                </div>
                                {item.topics?.length > 0 && (
                                    <div className="retrieved-ep-topics">
                                        {item.topics.join(" · ")}
                                    </div>
                                )}
                                {item.observations?.length > 0 && (
                                    <ul className="retrieved-obs-list">
                                        {item.observations.map((obs, oIdx) => (
                                            <li key={oIdx}>
                                                <span className="retrieved-obs-id">{obs.id}</span>
                                                <span>&ldquo;{obs.text}&rdquo;</span>
                                            </li>
                                        ))}
                                    </ul>
                                )}
                            </div>
                        ))}
                    </div>
                ) : (
                    <p className="empty-value">
                        No prior memories were retrieved for this message.
                    </p>
                )}

            </div>

        </div>

    </section>
  );
}

export default EpisodePanel;
