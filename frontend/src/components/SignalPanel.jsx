function SignalPanel({ result }) {
    if (!result) {
        return (
            <section className="signals-view">
                <div className="page-empty-card">
                    <div className="empty-symbol">S</div>
                    <h3>No message analyzed yet</h3>
                    <p>Send a message in Conversation to inspect extracted topics, entities, intent, summary, and takeaway.</p>
                </div>
            </section>
        );
    }

    const extracted = result.extracted || {};

    return (
        <section className="signals-view">
            <div className="page-header">
                <div>
                    <span className="section-label">EXTRACTED SIGNALS</span>
                    <h2>Signal Analysis</h2>
                    <p>Structured semantics extracted from your latest message.</p>
                </div>

                <div className="view-indicator">
                    <span className="indicator-dot"></span>
                    {result.status || "Processed"}
                </div>
            </div>

            <div className="signals-grid bento-2x2">
                {/* 01 TOPICS & ENTITIES */}
                <div className="signal-card">
                    <div className="card-heading">
                        <span className="card-number">01</span>
                        <div>
                            <span className="card-label">TOPIC &amp; ENTITY SIGNALS</span>
                            <h3>Topics &amp; Entities</h3>
                        </div>
                    </div>

                    <div className="signal-subblock">
                        <span className="mini-field-label">TOPICS</span>
                        {extracted.topics?.length > 0 ? (
                            <div className="signal-tags">
                                {extracted.topics.map((topic, index) => (
                                    <span className="signal-tag" key={index}>{topic}</span>
                                ))}
                            </div>
                        ) : (
                            <p className="empty-value">None detected.</p>
                        )}
                    </div>

                    <div className="signal-subblock">
                        <span className="mini-field-label">ENTITIES</span>
                        {extracted.entities?.length > 0 ? (
                            <div className="signal-tags">
                                {extracted.entities.map((ent, index) => (
                                    <span className="signal-tag entity" key={index}>{ent}</span>
                                ))}
                            </div>
                        ) : (
                            <p className="empty-value">None detected.</p>
                        )}
                    </div>
                </div>

                {/* 02 INTENT */}
                <div className="signal-card">
                    <div className="card-heading">
                        <span className="card-number">02</span>
                        <div>
                            <span className="card-label">INTENT SIGNAL</span>
                            <h3>Primary Intent</h3>
                        </div>
                    </div>

                    <div className="signal-value">
                        {extracted.intent || "None"}
                    </div>

                    {extracted.remove_entities?.length > 0 && (
                        <div className="signal-subblock" style={{ marginTop: "14px" }}>
                            <span className="mini-field-label">REMOVED / REPLACED</span>
                            <div className="signal-tags">
                                {extracted.remove_entities.map((ent, idx) => (
                                    <span className="signal-tag removed" key={idx}>{ent}</span>
                                ))}
                            </div>
                        </div>
                    )}
                </div>

                {/* 03 SUMMARY */}
                <div className="signal-card">
                    <div className="card-heading">
                        <span className="card-number">03</span>
                        <div>
                            <span className="card-label">MESSAGE INTERPRETATION</span>
                            <h3>Summary</h3>
                        </div>
                    </div>

                    <div className="signal-text">
                        {extracted.summary || "None"}
                    </div>
                </div>

                {/* 04 TAKEAWAY */}
                <div className="signal-card">
                    <div className="card-heading">
                        <span className="card-number">04</span>
                        <div>
                            <span className="card-label">RETAINED INSIGHT</span>
                            <h3>Takeaway</h3>
                        </div>
                    </div>

                    <div className="signal-text">
                        {extracted.takeaway || "None"}
                    </div>
                </div>
            </div>
        </section>
    );
}

export default SignalPanel;
