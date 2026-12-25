import { useState } from "react";

const PIPELINE_STEPS = [
    {
        id: "msg",
        badge: "Step 1",
        title: "You speak or type",
        shape: "msg",
        summary: "Say something naturally in Conversation (or type it into the chat box).",
        example: "\"We switched the Atlas API deadline to May 5 and Priya joined the team.\"",
        detail: "JAMES automatically skips casual greetings like \"hey\" and blocks sensitive passwords or card numbers.",
    },
    {
        id: "obs",
        badge: "Step 2",
        title: "Note (Observation)",
        shape: "obs",
        summary: "JAMES extracts the key meaning, people, and topic into one small dot called a Note.",
        example: "Note: Atlas deadline → May 5 (People: Priya · Field: deadline)",
        detail: "If it conflicts with an older note, the older dot fades out and gets a dotted arrow pointing to the new one.",
    },
    {
        id: "ce",
        badge: "Step 3",
        title: "Waiting Group (CE)",
        shape: "ce",
        summary: "New topics sit in a dashed Waiting Group until 3 related notes agree.",
        example: "Waiting Group: \"Atlas API\" (1/3 notes collected)",
        detail: "Why wait? So one random off-hand remark or typo never pollutes your permanent memory.",
    },
    {
        id: "ep",
        badge: "Step 4",
        title: "Episode (E)",
        shape: "ep",
        summary: "Once 3 strong notes align, they graduate into a solid Episode bubble.",
        example: "Episode: \"atlas / api\" (3+ linked notes, growing over time)",
        detail: "Future related notes attach straight to this bubble. You can click any Episode to fan out its notes.",
    },
    {
        id: "stable",
        badge: "Bonus Layer",
        title: "Core Fact (Stable)",
        shape: "stable",
        summary: "Durable preferences and decisions become glowing amber diamonds.",
        example: "★ Core Fact: \"Always prefer PostgreSQL over MySQL.\"",
        detail: "You can pin your own Core Facts anytime from the Visualiser (+ Add) or Memory & History tab.",
    },
];

const INITIAL_DEMO = {
    nodes: [
        {
            id: "d_ep",
            type: "episode",
            label: "atlas / api",
            x: 170,
            y: 120,
            health: "conflict",
            desc: "Confirmed Episode containing 3 notes — notice the red ring warning you two active notes disagree.",
        },
        {
            id: "d_n1",
            type: "obs",
            label: "Deadline Apr 1",
            x: 92,
            y: 52,
            health: "conflict",
            desc: "Old deadline note that never got replaced. Click \"Try Flush\" to resolve the conflict!",
            fixHint: "Flushing the outdated note turns the red conflict back to healthy green.",
        },
        {
            id: "d_n2",
            type: "obs",
            label: "Deadline May 5",
            x: 245,
            y: 52,
            health: "conflict",
            desc: "Newer deadline note — conflicts with \"Deadline Apr 1\" because both are still marked active.",
            fixHint: "Keep this one and flush \"Deadline Apr 1\" instead!",
        },
        {
            id: "d_n3",
            type: "obs",
            label: "Bought green tea",
            x: 170,
            y: 205,
            health: "weak",
            desc: "Stray note sharing zero people or topics with Atlas API — landed in the wrong episode!",
            fixHint: "In the real Visualiser, drag this dot to the right episode or flush it.",
        },
        {
            id: "d_ce",
            type: "candidate",
            label: "drones (1/3)",
            x: 390,
            y: 118,
            health: "weak",
            desc: "Waiting Group created from a question (\"What's my drones status?\") instead of a real fact.",
            fixHint: "Questions trapped in waiting groups are always safe to flush.",
        },
    ],
};

function Tutorial({ onOpenVisualiser }) {
    const [activeStep, setActiveStep] = useState("msg");
    const [demoSelected, setDemoSelected] = useState("d_n1");
    const [demoRemoved, setDemoRemoved] = useState(() => new Set());

    const stepObj = PIPELINE_STEPS.find((s) => s.id === activeStep) || PIPELINE_STEPS[0];

    const hasConflict = !demoRemoved.has("d_n1") && !demoRemoved.has("d_n2");
    const liveDemoNodes = INITIAL_DEMO.nodes
        .filter((n) => !demoRemoved.has(n.id))
        .map((n) => {
            if (n.id === "d_ep") {
                const stillWeak = !demoRemoved.has("d_n3");
                return {
                    ...n,
                    health: hasConflict ? "conflict" : stillWeak ? "weak" : "healthy",
                };
            }
            if ((n.id === "d_n1" || n.id === "d_n2") && !hasConflict) {
                return { ...n, health: "healthy", desc: "Conflict resolved! This deadline is now clean and unambiguous." };
            }
            return n;
        });

    const selectedDemo = liveDemoNodes.find((n) => n.id === demoSelected) || liveDemoNodes[0];

    const healthColor = (h) => {
        if (h === "conflict") return "var(--vis-conflict, #dc2626)";
        if (h === "weak") return "var(--vis-weak, #d97706)";
        if (h === "orphan") return "var(--vis-orphan, #64748b)";
        if (h === "superseded") return "var(--vis-muted, #94a3b8)";
        return "var(--primary, #059669)";
    };

    const flushDemoNode = (id) => {
        if (id === "d_ep") return;
        setDemoRemoved((prev) => new Set(prev).add(id));
        setDemoSelected("d_ep");
    };

    const resetDemo = () => {
        setDemoRemoved(new Set());
        setDemoSelected("d_n1");
    };

    return (
        <section className="tut-view">
            <div className="page-header">
                <div>
                    <span className="section-label">INTERACTIVE GUIDE</span>
                    <h2>How to Read Your Memory Graph</h2>
                    <p>No jargon, no guessing — learn what every shape, color, and dotted line means in two minutes.</p>
                </div>
                <button type="button" className="tut-cta-btn" onClick={onOpenVisualiser}>
                    Open Visualiser &rarr;
                </button>
            </div>

            <div className="tut-layout">
                {/* Sticky quick index */}
                <aside className="tut-toc">
                    <span className="card-label">JUMP TO</span>
                    <a href="#tut-pipeline">1. How JAMES thinks</a>
                    <a href="#tut-shapes">2. Shapes &amp; colors</a>
                    <a href="#tut-lines">3. Dotted &amp; solid lines</a>
                    <a href="#tut-actions">4. Add, move &amp; flush</a>
                    <a href="#tut-sandbox">5. Practice sandbox</a>
                </aside>

                <div className="tut-content">
                    {/* 1. PIPELINE */}
                    <div id="tut-pipeline" className="tut-card">
                        <span className="card-label">01 · BIG PICTURE</span>
                        <h3>From Conversation to Long-Term Memory</h3>
                        <p className="tut-lead">Click any stage below to see how one sentence turns into organized memory.</p>

                        <div className="tut-pipeline-row">
                            {PIPELINE_STEPS.map((st, idx) => (
                                <div key={st.id} className="tut-pipe-cell">
                                    <button
                                        type="button"
                                        className={`tut-pipe-btn ${activeStep === st.id ? "active" : ""}`}
                                        onClick={() => setActiveStep(st.id)}
                                    >
                                        <span className="tut-pipe-badge">{st.badge}</span>
                                        <strong>{st.title}</strong>
                                    </button>
                                    {idx < PIPELINE_STEPS.length - 1 && <span className="tut-pipe-arrow">&rarr;</span>}
                                </div>
                            ))}
                        </div>

                        <div className="tut-pipe-explain">
                            <div className="tut-pipe-summary">{stepObj.summary}</div>
                            <div className="tut-example-box">
                                <span className="card-label">EXAMPLE</span>
                                <div>{stepObj.example}</div>
                            </div>
                            <div className="tut-note-text">{stepObj.detail}</div>
                        </div>
                    </div>

                    {/* 2. NODE SHAPES & COLORS */}
                    <div id="tut-shapes" className="tut-card">
                        <span className="card-label">02 · SHAPES &amp; COLORS</span>
                        <h3>What Each Node Means</h3>
                        <p className="tut-lead">You only need to recognize 4 shapes and 4 health colors.</p>

                        <div className="tut-shape-grid">
                            <div className="tut-shape-item">
                                <svg viewBox="0 0 80 80" width="68" height="68">
                                    <circle cx="40" cy="40" r="24" fill="var(--surface)" stroke="var(--primary)" strokeWidth="3" />
                                    <text x="40" y="38" textAnchor="middle" fontSize="14" fontWeight="800" fill="var(--primary-deep)">5</text>
                                    <text x="40" y="50" textAnchor="middle" fontSize="8" fontWeight="700" fill="var(--text-light)">NOTES</text>
                                </svg>
                                <div>
                                    <strong>Episode (Solid Circle)</strong>
                                    <p>A confirmed topic or project. Bigger circle = more notes linked. Click it to expand or collapse its orbiting notes.</p>
                                </div>
                            </div>

                            <div className="tut-shape-item">
                                <svg viewBox="0 0 80 80" width="68" height="68">
                                    <circle cx="40" cy="40" r="22" fill="var(--surface-soft)" stroke="#64748b" strokeWidth="2.5" strokeDasharray="5 4" />
                                    <text x="40" y="44" textAnchor="middle" fontSize="12" fontWeight="700" fill="var(--text-muted)">2/3</text>
                                </svg>
                                <div>
                                    <strong>Waiting Group / CE (Dashed Circle)</strong>
                                    <p>Still warming up! Collects notes until 3 align, then promotes into an Episode. Stuck ones are safe to flush.</p>
                                </div>
                            </div>

                            <div className="tut-shape-item">
                                <svg viewBox="0 0 80 80" width="68" height="68">
                                    <path d="M40 16 L60 40 L40 64 L20 40 Z" fill="#fef3c7" stroke="#d97706" strokeWidth="2.5" />
                                    <text x="40" y="45" textAnchor="middle" fontSize="14" fontWeight="800" fill="#92400e">&#9733;</text>
                                </svg>
                                <div>
                                    <strong>Core Fact (Amber Diamond)</strong>
                                    <p>Durable preferences, goals, or decisions. <b>&#9733;</b> means you pinned it yourself; <b>&#9670;</b> means JAMES saved it from strong evidence.</p>
                                </div>
                            </div>

                            <div className="tut-shape-item">
                                <svg viewBox="0 0 80 80" width="68" height="68">
                                    <circle cx="40" cy="40" r="12" fill="var(--primary-soft)" stroke="var(--primary)" strokeWidth="2.5" />
                                </svg>
                                <div>
                                    <strong>Note / Observation (Small Dot)</strong>
                                    <p>One single fact or remark from chat. Dots orbit inside their parent group, or sit in <b>Unlinked Notes</b> if detached.</p>
                                </div>
                            </div>
                        </div>

                        <div className="tut-color-strip">
                            <div className="tut-color-pill">
                                <i style={{ background: "#059669" }} />
                                <span><b>Emerald:</b> Healthy &amp; linked</span>
                            </div>
                            <div className="tut-color-pill">
                                <i style={{ background: "#dc2626" }} />
                                <span><b>Red (pulsing):</b> Conflict — two active facts disagree</span>
                            </div>
                            <div className="tut-color-pill">
                                <i style={{ background: "#d97706" }} />
                                <span><b>Amber:</b> Weak link or question saved by mistake</span>
                            </div>
                            <div className="tut-color-pill">
                                <i style={{ background: "#64748b" }} />
                                <span><b>Slate:</b> Orphan / unlinked or stuck candidate</span>
                            </div>
                            <div className="tut-color-pill">
                                <i style={{ background: "#94a3b8" }} />
                                <span><b>Faded grey:</b> Outdated (kept for history only)</span>
                            </div>
                        </div>
                    </div>

                    {/* 3. EDGE / LINE STYLES */}
                    <div id="tut-lines" className="tut-card">
                        <span className="card-label">03 · LINES &amp; DOTTED LINKS</span>
                        <h3>Reading Every Connector Like a Map</h3>
                        <p className="tut-lead">Lines tell you <i>why</i> two memories connect — and whether you should trust or clean them up.</p>

                        <div className="tut-lines-grid">
                            <div className="tut-line-card">
                                <svg viewBox="0 0 220 56" className="tut-mini-svg">
                                    <circle cx="34" cy="28" r="10" fill="var(--primary-soft)" stroke="var(--primary)" strokeWidth="2" />
                                    <line x1="44" y1="28" x2="164" y2="28" stroke="var(--primary)" strokeWidth="3.2" strokeLinecap="round" />
                                    <circle cx="182" cy="28" r="18" fill="var(--surface)" stroke="var(--primary)" strokeWidth="2.4" />
                                    <text x="182" y="32" textAnchor="middle" fontSize="10" fontWeight="700" fill="var(--primary-deep)">EP</text>
                                </svg>
                                <strong>Solid Thick Emerald Line</strong>
                                <p>Strong match. Line thickness reflects confidence — thicker means both items share the same people, topic, and meaning.</p>
                            </div>

                            <div className="tut-line-card">
                                <svg viewBox="0 0 220 56" className="tut-mini-svg">
                                    <circle cx="34" cy="28" r="10" fill="#fffbeb" stroke="#d97706" strokeWidth="2" />
                                    <line x1="44" y1="28" x2="164" y2="28" stroke="#d97706" strokeWidth="2.4" strokeDasharray="6 4" strokeLinecap="round" />
                                    <circle cx="182" cy="28" r="18" fill="var(--surface)" stroke="#d97706" strokeWidth="2.4" />
                                    <text x="182" y="32" textAnchor="middle" fontSize="10" fontWeight="700" fill="#92400e">EP</text>
                                </svg>
                                <strong>Dashed Amber Line</strong>
                                <p>Weak or uncertain connection. <b>Check it:</b> drag the note dot to a better episode, or flush it if it is noise.</p>
                            </div>

                            <div className="tut-line-card">
                                <svg viewBox="0 0 220 56" className="tut-mini-svg">
                                    <circle cx="40" cy="30" r="11" fill="#fef2f2" stroke="#dc2626" strokeWidth="2" />
                                    <path d="M 51 28 Q 110 8 169 28" stroke="#dc2626" strokeWidth="2.6" strokeDasharray="6 4" fill="none" />
                                    <circle cx="110" cy="18" r="8" fill="#dc2626" stroke="#fff" strokeWidth="1.5" />
                                    <text x="110" y="21.5" textAnchor="middle" fontSize="10" fontWeight="800" fill="#fff">!</text>
                                    <circle cx="180" cy="30" r="11" fill="#fef2f2" stroke="#dc2626" strokeWidth="2" />
                                </svg>
                                <strong>Red Dashed Line with &ldquo;!&rdquo;</strong>
                                <p><b>Conflict!</b> Two active notes (or two Core Facts) disagree on the same detail like a deadline or team. Keep the true one and flush the other.</p>
                            </div>

                            <div className="tut-line-card">
                                <svg viewBox="0 0 220 56" className="tut-mini-svg">
                                    <defs>
                                        <marker id="tutArr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto">
                                            <path d="M 0 1 L 10 5 L 0 9 z" fill="#94a3b8" />
                                        </marker>
                                    </defs>
                                    <circle cx="40" cy="28" r="10" fill="var(--surface-soft)" stroke="#94a3b8" strokeWidth="2" strokeDasharray="3 2" />
                                    <line x1="52" y1="28" x2="162" y2="28" stroke="#94a3b8" strokeWidth="1.8" strokeDasharray="3 4" markerEnd="url(#tutArr)" />
                                    <circle cx="180" cy="28" r="11" fill="var(--primary-soft)" stroke="var(--primary)" strokeWidth="2" />
                                </svg>
                                <strong>Faded Dotted Arrow (&rarr;)</strong>
                                <p><b>Replaced / Outdated.</b> The arrow points from the old version to the newer note that replaced it. Hidden whenever you toggle off <i>Show outdated</i>.</p>
                            </div>

                            <div className="tut-line-card">
                                <svg viewBox="0 0 220 56" className="tut-mini-svg">
                                    <circle cx="34" cy="28" r="10" fill="var(--surface-soft)" stroke="#64748b" strokeWidth="2" />
                                    <line x1="45" y1="28" x2="160" y2="28" stroke="#94a3b8" strokeWidth="1.8" strokeDasharray="4 4" />
                                    <circle cx="180" cy="28" r="17" fill="var(--surface-soft)" stroke="#64748b" strokeWidth="2" strokeDasharray="5 4" />
                                    <text x="180" y="32" textAnchor="middle" fontSize="9" fontWeight="700" fill="var(--text-muted)">1/3</text>
                                </svg>
                                <strong>Dashed Slate Line</strong>
                                <p>Waiting link inside a Candidate Group (CE). Not permanent yet until 3 related notes reinforce it.</p>
                            </div>

                            <div className="tut-line-card">
                                <svg viewBox="0 0 220 56" className="tut-mini-svg">
                                    <circle cx="42" cy="28" r="18" fill="var(--surface)" stroke="var(--primary)" strokeWidth="2.2" />
                                    <text x="42" y="32" textAnchor="middle" fontSize="9" fontWeight="700" fill="var(--primary-deep)">EP 1</text>
                                    <path d="M 60 28 Q 110 46 160 28" stroke="#34d399" strokeWidth="2" strokeDasharray="6 5" fill="none" />
                                    <circle cx="178" cy="28" r="18" fill="var(--surface)" stroke="var(--primary)" strokeWidth="2.2" />
                                    <text x="178" y="32" textAnchor="middle" fontSize="9" fontWeight="700" fill="var(--primary-deep)">EP 2</text>
                                </svg>
                                <strong>Mint Dashed Bridge (EP &harr; EP)</strong>
                                <p>Two separate Episodes share the same people or project. Click one and use <b>More info &rarr; Merge</b> if they belong together.</p>
                            </div>
                        </div>
                    </div>

                    {/* 4. ADD, MOVE & REMOVE */}
                    <div id="tut-actions" className="tut-card">
                        <span className="card-label">04 · EVERYDAY ACTIONS</span>
                        <h3>How to Add, Move, and Remove Nodes</h3>

                        <div className="tut-action-grid">
                            <div className="tut-action-box">
                                <span className="tut-step-chip add">+ ADD</span>
                                <h4>Adding new memories</h4>
                                <ul>
                                    <li><b>Add a Core Fact (instant):</b> Click <b>+ Add</b> in the Visualiser, pick <i>Core Fact</i>, and save. It appears immediately as a pinned <b>&#9733;</b> amber diamond.</li>
                                    <li><b>Add a Note:</b> Click <b>+ Add</b> &rarr; <i>Memory Note</i> (or just chat in <b>Conversation</b>). JAMES classifies it and puts it into the right Waiting Group or Episode automatically.</li>
                                </ul>
                            </div>

                            <div className="tut-action-box">
                                <span className="tut-step-chip move">DRAG / MOVE</span>
                                <h4>Fixing a misplaced note</h4>
                                <ul>
                                    <li><b>Drag &amp; drop:</b> Click an Episode to expand its notes, then drag a misplaced dot straight onto the right Episode bubble until it glows green.</li>
                                    <li><b>Or use the Inspector:</b> Click the dot and pick <b>Move to episode&hellip;</b> (handy on trackpads).</li>
                                </ul>
                            </div>

                            <div className="tut-action-box">
                                <span className="tut-step-chip flush">FLUSH</span>
                                <h4>Removing corrupted data safely</h4>
                                <ul>
                                    <li><b>Notes:</b> Click <b>Flush Note&hellip;</b> to see a <b>Ripple Preview</b> first (e.g., <i>&ldquo;Also removes 1 auto-saved fact&rdquo;</i>). Nothing is deleted until you confirm.</li>
                                    <li><b>Episodes / Waiting Groups:</b> Choose <i>Keep notes</i> (unlinks them safely) or <i>Flush notes too</i> (wipes the bad group cleanly).</li>
                                </ul>
                            </div>
                        </div>

                        <div className="tut-tip-banner">
                            <b>Pro tip for non-nerdy browsing:</b> Secondary buttons (<i>Merge</i>, <i>Unlink</i>, raw IDs, cosine scores, decision logs) stay tucked inside <b>More info &amp; advanced actions</b> and <b>Options &#9662;</b> so the main screen stays calm and focused.
                        </div>
                    </div>

                    {/* 5. INTERACTIVE SANDBOX */}
                    <div id="tut-sandbox" className="tut-card">
                        <div className="tut-sandbox-head">
                            <div>
                                <span className="card-label">05 · TRY IT SAFELY</span>
                                <h3>Spot &amp; Flush the Bad Data</h3>
                                <p className="tut-lead">This mini-graph is fake — practice clicking red and amber items and flushing them. Your real memory is untouched.</p>
                            </div>
                            <button type="button" className="vis-btn-secondary" onClick={resetDemo}>
                                Reset Demo
                            </button>
                        </div>

                        <div className="tut-sandbox-grid">
                            <svg viewBox="0 0 470 250" className="tut-sandbox-svg">
                                <defs>
                                    <pattern id="tutDot" width="20" height="20" patternUnits="userSpaceOnUse">
                                        <circle cx="2" cy="2" r="1" fill="var(--border-strong)" opacity="0.55" />
                                    </pattern>
                                </defs>
                                <rect width="470" height="250" fill="url(#tutDot)" rx="12" />

                                {/* Edges */}
                                {!demoRemoved.has("d_n1") && (
                                    <line x1="92" y1="52" x2="170" y2="120" stroke={hasConflict ? "#dc2626" : "#059669"} strokeWidth="2.4" />
                                )}
                                {!demoRemoved.has("d_n2") && (
                                    <line x1="245" y1="52" x2="170" y2="120" stroke={hasConflict ? "#dc2626" : "#059669"} strokeWidth="2.4" />
                                )}
                                {!demoRemoved.has("d_n3") && (
                                    <line x1="170" y1="205" x2="170" y2="120" stroke="#d97706" strokeWidth="2.2" strokeDasharray="5 4" />
                                )}
                                {hasConflict && (
                                    <g>
                                        <path d="M 103 50 Q 168 20 234 50" stroke="#dc2626" strokeWidth="2.5" strokeDasharray="6 4" fill="none" />
                                        <circle cx="168" cy="35" r="8" fill="#dc2626" stroke="#fff" strokeWidth="1.5" />
                                        <text x="168" y="38.5" textAnchor="middle" fontSize="10" fontWeight="800" fill="#fff">!</text>
                                    </g>
                                )}

                                {/* Nodes */}
                                {liveDemoNodes.map((n) => {
                                    const active = selectedDemo?.id === n.id;
                                    const col = healthColor(n.health);
                                    if (n.type === "episode") {
                                        return (
                                            <g key={n.id} transform={`translate(${n.x},${n.y})`} style={{ cursor: "pointer" }} onClick={() => setDemoSelected(n.id)}>
                                                <circle r="30" fill="var(--surface)" stroke={active ? "var(--text-dark)" : col} strokeWidth={active ? 3.5 : 2.6} />
                                                <text y="4" textAnchor="middle" fontSize="10.5" fontWeight="700" fill="var(--text-dark)">{n.label}</text>
                                            </g>
                                        );
                                    }
                                    if (n.type === "candidate") {
                                        return (
                                            <g key={n.id} transform={`translate(${n.x},${n.y})`} style={{ cursor: "pointer" }} onClick={() => setDemoSelected(n.id)}>
                                                <circle r="28" fill="var(--surface-soft)" stroke={active ? "var(--text-dark)" : col} strokeWidth={active ? 3.2 : 2.3} strokeDasharray="5 4" />
                                                <text y="4" textAnchor="middle" fontSize="9.5" fontWeight="700" fill="var(--text-muted)">{n.label}</text>
                                            </g>
                                        );
                                    }
                                    return (
                                        <g key={n.id} transform={`translate(${n.x},${n.y})`} style={{ cursor: "pointer" }} onClick={() => setDemoSelected(n.id)}>
                                            <circle r="13" fill="var(--surface)" stroke={active ? "var(--text-dark)" : col} strokeWidth={active ? 3 : 2.2} />
                                            <text y="26" textAnchor="middle" fontSize="10" fontWeight="600" fill="var(--text)">{n.label}</text>
                                        </g>
                                    );
                                })}
                            </svg>

                            <div className="tut-sandbox-panel">
                                {selectedDemo && (
                                    <>
                                        <span className="vis-type-pill" style={{ alignSelf: "flex-start" }}>
                                            {selectedDemo.health.toUpperCase()}
                                        </span>
                                        <h4>{selectedDemo.label}</h4>
                                        <p>{selectedDemo.desc}</p>
                                        {selectedDemo.fixHint && (
                                            <div className="tut-note-text">{selectedDemo.fixHint}</div>
                                        )}
                                        {selectedDemo.id !== "d_ep" && (
                                            <button type="button" className="vis-btn-danger" onClick={() => flushDemoNode(selectedDemo.id)}>
                                                Try Flush &ldquo;{selectedDemo.label}&rdquo;
                                            </button>
                                        )}
                                        {demoRemoved.size === 3 && (
                                            <div className="vis-notice">Spotless! Every conflict and stray item is gone.</div>
                                        )}
                                    </>
                                )}
                            </div>
                        </div>
                    </div>
                </div>
            </div>
        </section>
    );
}

export default Tutorial;
