import { useEffect, useState } from "react";

const CHAPTERS = [
    { id: "pipeline", num: 1, short: "How JAMES thinks", title: "From Conversation to Long-Term Memory", label: "STEP 1 OF 5 · BIG PICTURE" },
    { id: "shapes", num: 2, short: "Shapes & colors", title: "What Each Node Means", label: "STEP 2 OF 5 · SHAPES & COLORS" },
    { id: "lines", num: 3, short: "Lines & links", title: "Reading Every Connector Like a Map", label: "STEP 3 OF 5 · CONNECTORS" },
    { id: "actions", num: 4, short: "Add, move & flush", title: "How to Add, Move, and Remove Nodes", label: "STEP 4 OF 5 · EVERYDAY ACTIONS" },
    { id: "sandbox", num: 5, short: "Practice sandbox", title: "Spot & Flush the Bad Data", label: "STEP 5 OF 5 · TRY IT SAFELY" },
];

const PIPELINE_STEPS = [
    {
        id: "msg",
        badge: "Stage 1",
        title: "You speak or type",
        summary: "Say something naturally in Conversation (or type it into the chat box).",
        example: "\"We switched the Atlas API deadline to May 5 and Priya joined the team.\"",
        detail: "JAMES automatically skips casual greetings like \"hey\" and blocks sensitive passwords or card numbers.",
    },
    {
        id: "obs",
        badge: "Stage 2",
        title: "Note (Observation)",
        summary: "JAMES extracts the key meaning, people, and topic into one small dot called a Note.",
        example: "Note: Atlas deadline → May 5 (People: Priya · Field: deadline)",
        detail: "If it conflicts with an older note, the older dot fades out and gets a dotted arrow pointing to the new one.",
    },
    {
        id: "ce",
        badge: "Stage 3",
        title: "Waiting Group (CE)",
        summary: "New topics sit in a dashed Waiting Group until 3 related notes agree.",
        example: "Waiting Group: \"Atlas API\" (1/3 notes collected)",
        detail: "Why wait? So one random off-hand remark or typo never pollutes your permanent memory.",
    },
    {
        id: "ep",
        badge: "Stage 4",
        title: "Episode (E)",
        summary: "Once 3 strong notes align, they graduate into a solid Episode bubble.",
        example: "Episode: \"atlas / api\" (3+ linked notes, growing over time)",
        detail: "Future related notes attach straight to this bubble. You can click any Episode to fan out its notes.",
    },
    {
        id: "stable",
        badge: "Bonus Layer",
        title: "Core Fact (Stable)",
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
    const [chapterIdx, setChapterIdx] = useState(0);
    const [visited, setVisited] = useState(() => new Set([0]));
    const [activePipe, setActivePipe] = useState("msg");
    const [demoSelected, setDemoSelected] = useState("d_n1");
    const [demoRemoved, setDemoRemoved] = useState(() => new Set());

    const goToChapter = (idx) => {
        const clamped = Math.max(0, Math.min(CHAPTERS.length - 1, idx));
        setChapterIdx(clamped);
        setVisited((prev) => new Set(prev).add(clamped));
    };

    // Keyboard arrows make stepping through feel silky and deliberate
    useEffect(() => {
        const onKeyDown = (e) => {
            if (e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA") return;
            if (e.key === "ArrowRight" && chapterIdx < CHAPTERS.length - 1) {
                goToChapter(chapterIdx + 1);
            } else if (e.key === "ArrowLeft" && chapterIdx > 0) {
                goToChapter(chapterIdx - 1);
            }
        };
        window.addEventListener("keydown", onKeyDown);
        return () => window.removeEventListener("keydown", onKeyDown);
    }, [chapterIdx]);

    const chapter = CHAPTERS[chapterIdx];
    const stepObj = PIPELINE_STEPS.find((s) => s.id === activePipe) || PIPELINE_STEPS[0];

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

    const progressPct = ((chapterIdx + 1) / CHAPTERS.length) * 100;

    return (
        <section className="tut-view">
            {/* Compact header */}
            <div className="page-header tut-page-header">
                <div>
                    <span className="section-label">INTERACTIVE GUIDE</span>
                    <h2>How to Read Your Memory Graph</h2>
                    <p>Take it one step at a time &mdash; use Next / Previous or your arrow keys.</p>
                </div>
                <button type="button" className="tut-cta-btn" onClick={onOpenVisualiser}>
                    Skip to Visualiser &rarr;
                </button>
            </div>

            {/* Clean horizontal stepper bar */}
            <div className="tut-stepper-shell" aria-label="Guide steps">
                <div className="tut-stepper-row">
                    {CHAPTERS.map((ch, idx) => {
                        const isActive = idx === chapterIdx;
                        const isDone = visited.has(idx) && idx !== chapterIdx;
                        return (
                            <button
                                key={ch.id}
                                type="button"
                                className={`tut-step-pill ${isActive ? "active" : ""} ${isDone ? "done" : ""}`}
                                onClick={() => goToChapter(idx)}
                                aria-current={isActive ? "step" : undefined}
                            >
                                <span className="tut-step-num">{isDone ? "\u2713" : ch.num}</span>
                                <span className="tut-step-label">{ch.short}</span>
                            </button>
                        );
                    })}
                </div>
                <div className="tut-progress-track">
                    <div className="tut-progress-fill" style={{ width: `${progressPct}%` }} />
                </div>
            </div>

            {/* Single focused step card — fills remaining viewport height cleanly */}
            <div className="tut-stage-card" key={chapter.id}>
                <div className="tut-stage-body">
                    <div className="tut-stage-head">
                        <div>
                            <span className="card-label">{chapter.label}</span>
                            <h3>{chapter.title}</h3>
                        </div>
                        {chapter.id === "sandbox" && (
                            <button type="button" className="vis-btn-secondary" onClick={resetDemo}>
                                Reset Demo
                            </button>
                        )}
                    </div>

                    {/* CHAPTER 1: PIPELINE */}
                    {chapter.id === "pipeline" && (
                        <div className="tut-step-content">
                            <p className="tut-lead">Click each stage left to right to follow how one sentence becomes organized memory.</p>

                            <div className="tut-pipeline-row">
                                {PIPELINE_STEPS.map((st, idx) => (
                                    <div key={st.id} className="tut-pipe-cell">
                                        <button
                                            type="button"
                                            className={`tut-pipe-btn ${activePipe === st.id ? "active" : ""}`}
                                            onClick={() => setActivePipe(st.id)}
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
                    )}

                    {/* CHAPTER 2: SHAPES & COLORS (balanced 2x2 grid!) */}
                    {chapter.id === "shapes" && (
                        <div className="tut-step-content">
                            <p className="tut-lead">You only need to recognize 4 shapes and 5 quick health colors.</p>

                            <div className="tut-shape-grid tut-grid-2x2">
                                <div className="tut-shape-item">
                                    <svg viewBox="0 0 80 80" width="76" height="76">
                                        <circle cx="40" cy="40" r="26" fill="var(--surface)" stroke="var(--primary)" strokeWidth="3" />
                                        <text x="40" y="38" textAnchor="middle" fontSize="15" fontWeight="800" fill="var(--primary-deep)">5</text>
                                        <text x="40" y="51" textAnchor="middle" fontSize="8" fontWeight="700" fill="var(--text-light)">NOTES</text>
                                    </svg>
                                    <div>
                                        <strong>Episode (Solid Circle)</strong>
                                        <p>A confirmed topic or project. Bigger circle = more notes linked. Click it to expand or collapse its orbiting notes.</p>
                                    </div>
                                </div>

                                <div className="tut-shape-item">
                                    <svg viewBox="0 0 80 80" width="76" height="76">
                                        <circle cx="40" cy="40" r="24" fill="var(--surface-soft)" stroke="#64748b" strokeWidth="2.5" strokeDasharray="5 4" />
                                        <text x="40" y="45" textAnchor="middle" fontSize="13" fontWeight="700" fill="var(--text-muted)">2/3</text>
                                    </svg>
                                    <div>
                                        <strong>Waiting Group / CE (Dashed Circle)</strong>
                                        <p>Still warming up! Collects notes until 3 align, then promotes into an Episode. Stuck ones are safe to flush.</p>
                                    </div>
                                </div>

                                <div className="tut-shape-item">
                                    <svg viewBox="0 0 80 80" width="76" height="76">
                                        <path d="M40 14 L62 40 L40 66 L18 40 Z" fill="#fef3c7" stroke="#d97706" strokeWidth="2.5" />
                                        <text x="40" y="45" textAnchor="middle" fontSize="15" fontWeight="800" fill="#92400e">&#9733;</text>
                                    </svg>
                                    <div>
                                        <strong>Core Fact (Amber Diamond)</strong>
                                        <p>Durable preferences, goals, or decisions. <b>&#9733;</b> means you pinned it yourself; <b>&#9670;</b> means JAMES saved it from strong evidence.</p>
                                    </div>
                                </div>

                                <div className="tut-shape-item">
                                    <svg viewBox="0 0 80 80" width="76" height="76">
                                        <circle cx="40" cy="40" r="14" fill="var(--primary-soft)" stroke="var(--primary)" strokeWidth="2.5" />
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
                                    <span><b>Slate:</b> Unlinked or stuck candidate</span>
                                </div>
                                <div className="tut-color-pill">
                                    <i style={{ background: "#94a3b8" }} />
                                    <span><b>Faded grey:</b> Outdated (kept for history only)</span>
                                </div>
                            </div>
                        </div>
                    )}

                    {/* CHAPTER 3: LINES & CONNECTORS (balanced 3x2 grid!) */}
                    {chapter.id === "lines" && (
                        <div className="tut-step-content">
                            <p className="tut-lead">Lines show <i>why</i> two memories connect &mdash; and whether you should trust or clean them up.</p>

                            <div className="tut-lines-grid tut-grid-3x2">
                                <div className="tut-line-card">
                                    <svg viewBox="0 0 220 56" className="tut-mini-svg">
                                        <circle cx="34" cy="28" r="10" fill="var(--primary-soft)" stroke="var(--primary)" strokeWidth="2" />
                                        <line x1="44" y1="28" x2="164" y2="28" stroke="var(--primary)" strokeWidth="3.2" strokeLinecap="round" />
                                        <circle cx="182" cy="28" r="18" fill="var(--surface)" stroke="var(--primary)" strokeWidth="2.4" />
                                        <text x="182" y="32" textAnchor="middle" fontSize="10" fontWeight="700" fill="var(--primary-deep)">EP</text>
                                    </svg>
                                    <strong>Solid Thick Emerald Line</strong>
                                    <p>Strong match. Thicker lines mean both items share the same people, topic, and meaning.</p>
                                </div>

                                <div className="tut-line-card">
                                    <svg viewBox="0 0 220 56" className="tut-mini-svg">
                                        <circle cx="34" cy="28" r="10" fill="#fffbeb" stroke="#d97706" strokeWidth="2" />
                                        <line x1="44" y1="28" x2="164" y2="28" stroke="#d97706" strokeWidth="2.4" strokeDasharray="6 4" strokeLinecap="round" />
                                        <circle cx="182" cy="28" r="18" fill="var(--surface)" stroke="#d97706" strokeWidth="2.4" />
                                        <text x="182" y="32" textAnchor="middle" fontSize="10" fontWeight="700" fill="#92400e">EP</text>
                                    </svg>
                                    <strong>Dashed Amber Line</strong>
                                    <p>Weak or uncertain match. Drag the dot to a better episode, or flush it if it is noise.</p>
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
                                    <p><b>Conflict!</b> Two active facts disagree on the same detail. Keep the true one and flush the other.</p>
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
                                    <p>Replaced / Outdated. Points from old version to the newer note. Hidden when <i>Show outdated</i> is off.</p>
                                </div>

                                <div className="tut-line-card">
                                    <svg viewBox="0 0 220 56" className="tut-mini-svg">
                                        <circle cx="34" cy="28" r="10" fill="var(--surface-soft)" stroke="#64748b" strokeWidth="2" />
                                        <line x1="45" y1="28" x2="160" y2="28" stroke="#94a3b8" strokeWidth="1.8" strokeDasharray="4 4" />
                                        <circle cx="180" cy="28" r="17" fill="var(--surface-soft)" stroke="#64748b" strokeWidth="2" strokeDasharray="5 4" />
                                        <text x="180" y="32" textAnchor="middle" fontSize="9" fontWeight="700" fill="var(--text-muted)">1/3</text>
                                    </svg>
                                    <strong>Dashed Slate Line</strong>
                                    <p>Waiting link inside a Candidate Group (CE). Not permanent until 3 related notes reinforce it.</p>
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
                                    <p>Two Episodes share people or a project. Use <b>More info &rarr; Merge</b> if they belong together.</p>
                                </div>
                            </div>
                        </div>
                    )}

                    {/* CHAPTER 4: ACTIONS */}
                    {chapter.id === "actions" && (
                        <div className="tut-step-content">
                            <p className="tut-lead">Everyday cleanup takes just one click &mdash; advanced tools stay tucked away until you ask for them.</p>

                            <div className="tut-action-grid">
                                <div className="tut-action-box">
                                    <span className="tut-step-chip add">+ ADD</span>
                                    <h4>Adding new memories</h4>
                                    <ul>
                                        <li><b>Core Fact (instant):</b> Click <b>+ Add</b> in the Visualiser, pick <i>Core Fact</i>, and save. It appears immediately as a pinned <b>&#9733;</b> amber diamond.</li>
                                        <li><b>Memory Note:</b> Click <b>+ Add</b> &rarr; <i>Memory Note</i> (or just chat in <b>Conversation</b>). JAMES classifies it into the right group automatically.</li>
                                    </ul>
                                </div>

                                <div className="tut-action-box">
                                    <span className="tut-step-chip move">DRAG / MOVE</span>
                                    <h4>Fixing a misplaced note</h4>
                                    <ul>
                                        <li><b>Drag &amp; drop:</b> Click an Episode to fan out its notes, then drag a misplaced dot straight onto the right Episode until it glows green.</li>
                                        <li><b>Or use the Inspector:</b> Click the dot and pick <b>Move to episode&hellip;</b> (great on trackpads).</li>
                                    </ul>
                                </div>

                                <div className="tut-action-box">
                                    <span className="tut-step-chip flush">FLUSH</span>
                                    <h4>Removing corrupted data safely</h4>
                                    <ul>
                                        <li><b>Notes:</b> Click <b>Flush Note&hellip;</b> to see a <b>Ripple Preview</b> first (e.g., <i>&ldquo;Also removes 1 auto-saved fact&rdquo;</i>). Nothing is deleted until you confirm.</li>
                                        <li><b>Episodes / Waiting Groups:</b> Pick <i>Keep notes</i> (unlinks safely) or <i>Flush notes too</i> (wipes the bad group cleanly).</li>
                                    </ul>
                                </div>
                            </div>

                            <div className="tut-tip-banner">
                                <b>Calm by default:</b> Secondary buttons (<i>Merge</i>, <i>Unlink</i>, raw IDs, cosine scores, decision logs) stay hidden inside <b>More info &amp; advanced actions</b> and <b>Options &#9662;</b> so the graph stays uncluttered.
                            </div>
                        </div>
                    )}

                    {/* CHAPTER 5: INTERACTIVE SANDBOX */}
                    {chapter.id === "sandbox" && (
                        <div className="tut-step-content">
                            <p className="tut-lead">This mini-graph is fake &mdash; practice clicking red and amber items and flushing them. Your real memory is untouched.</p>

                            <div className="tut-sandbox-grid">
                                <svg viewBox="0 0 470 250" className="tut-sandbox-svg">
                                    <defs>
                                        <pattern id="tutDot" width="20" height="20" patternUnits="userSpaceOnUse">
                                            <circle cx="2" cy="2" r="1" fill="var(--border-strong)" opacity="0.55" />
                                        </pattern>
                                    </defs>
                                    <rect width="470" height="250" fill="url(#tutDot)" rx="12" />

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
                    )}
                </div>

                {/* Focused bottom Previous / Next controls */}
                <div className="tut-stage-footer">
                    <button
                        type="button"
                        className="vis-btn-secondary"
                        disabled={chapterIdx === 0}
                        onClick={() => goToChapter(chapterIdx - 1)}
                    >
                        &larr; Previous
                    </button>

                    <span className="tut-step-counter">
                        Step {chapterIdx + 1} of {CHAPTERS.length}
                    </span>

                    {chapterIdx < CHAPTERS.length - 1 ? (
                        <button
                            type="button"
                            className="tut-cta-btn"
                            onClick={() => goToChapter(chapterIdx + 1)}
                        >
                            Next: {CHAPTERS[chapterIdx + 1].short} &rarr;
                        </button>
                    ) : (
                        <button
                            type="button"
                            className="tut-cta-btn"
                            onClick={onOpenVisualiser}
                        >
                            Open Live Visualiser &rarr;
                        </button>
                    )}
                </div>
            </div>
        </section>
    );
}

export default Tutorial;
