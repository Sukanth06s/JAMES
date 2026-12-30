import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
    getMemoryGraph,
    getObservationImpact,
    deleteObservation,
    detachObservation,
    moveObservationToGroup,
    mergeGroups,
    promoteCandidate,
    deleteCandidate,
    deleteEpisode,
    deleteStableMemory,
    pinStableMemory,
    sendMessage,
} from "../services/api";

const HEALTH_META_LIGHT = {
    healthy: { label: "Healthy", color: "#0b7a53", soft: "#e6f4ec", border: "#9ed9b9" },
    conflict: { label: "Conflict", color: "#dc2626", soft: "#fef2f2", border: "#fecaca" },
    weak: { label: "Weak link", color: "#b45309", soft: "#fffbeb", border: "#fde68a" },
    orphan: { label: "Unlinked / Stuck", color: "#475569", soft: "#eee9dc", border: "#cbd5e1" },
    superseded: { label: "Outdated", color: "#64748b", soft: "#f1ecdf", border: "#d8d0be" },
    ineligible: { label: "Ignored", color: "#64748b", soft: "#f1ecdf", border: "#d8d0be" },
};

const HEALTH_META_DARK = {
    healthy: { label: "Healthy", color: "#34d399", soft: "#121815", border: "#275844" },
    conflict: { label: "Conflict", color: "#f87171", soft: "#241214", border: "#7f1d1d" },
    weak: { label: "Weak link", color: "#fbbf24", soft: "#241a0d", border: "#92400e" },
    orphan: { label: "Unlinked / Stuck", color: "#a1a1aa", soft: "#19191c", border: "#323238" },
    superseded: { label: "Outdated", color: "#a1a1aa", soft: "#141416", border: "#2a2a30" },
    ineligible: { label: "Ignored", color: "#a1a1aa", soft: "#141416", border: "#2a2a30" },
};

const TYPE_LABELS = {
    episode: "Episode",
    candidate: "Waiting Group",
    observation: "Note",
    stable: "Core Fact",
};

function isOutdatedNode(node) {
    return (
        node &&
        (node.type === "observation" || node.type === "stable") &&
        (node.status === "superseded" || node.health === "superseded")
    );
}

function resolveStableClusterOwners(nodes, edges) {
    const owners = {};
    const groupIds = new Set(
        nodes.filter((n) => n.type === "episode" || n.type === "candidate").map((n) => n.id)
    );
    const obsParent = {};
    for (const n of nodes) {
        if (n.type === "observation" && n.parent_id && groupIds.has(n.parent_id)) {
            obsParent[n.id] = n.parent_id;
        }
    }
    for (const n of nodes) {
        if (n.type !== "stable") continue;
        if (n.episode_id && groupIds.has(n.episode_id)) {
            owners[n.id] = n.episode_id;
            continue;
        }
        const matchedSrc = (n.source_obs_ids || []).find((oid) => obsParent[oid]);
        if (matchedSrc) {
            owners[n.id] = obsParent[matchedSrc];
            continue;
        }
        const relEdge = (edges || []).find(
            (e) =>
                (e.type === "episode_anchor" && e.target === n.id && groupIds.has(e.source)) ||
                (e.type === "derived_from" && e.target === n.id && obsParent[e.source])
        );
        if (relEdge) {
            owners[n.id] = relEdge.type === "episode_anchor" ? relEdge.source : obsParent[relEdge.source];
        }
    }
    return owners;
}

function computeLayout(graph, expandedIds, customPos, { showOutdated = false, lens = "all" } = {}) {
    const positions = {};
    const visibleNodeIds = new Set();
    if (!graph) {
        return { positions, visibleNodeIds, orphanLabelPos: null, globalStableLabelPos: null, candLabelPos: null };
    }

    const revealOutdated = showOutdated || lens === "superseded";
    const nodes = graph.nodes || [];
    const edges = graph.edges || [];
    const episodes = nodes.filter((n) => n.type === "episode");
    const candidates = nodes.filter((n) => n.type === "candidate");
    const stables = nodes.filter((n) => n.type === "stable" && (revealOutdated || !isOutdatedNode(n)));
    const observations = nodes.filter((n) => n.type === "observation" && (revealOutdated || !isOutdatedNode(n)));

    const groupNodes = [...episodes, ...candidates];
    const stableOwners = resolveStableClusterOwners(nodes, edges);
    const stablesByCluster = {};
    const globalStables = [];
    for (const s of stables) {
        const owner = stableOwners[s.id];
        if (owner) {
            (stablesByCluster[owner] = stablesByCluster[owner] || []).push(s);
        } else {
            globalStables.push(s);
        }
    }

    const obsByParent = {};
    const orphanObs = [];
    for (const o of observations) {
        if (o.parent_id && groupNodes.some((g) => g.id === o.parent_id)) {
            (obsByParent[o.parent_id] = obsByParent[o.parent_id] || []).push(o);
        } else {
            orphanObs.push(o);
        }
    }

    // Estimate each cluster island's spatial radius so nothing collides horizontally or vertically
    const footprint = {};
    const calcRingGeometry = (grp) => {
        const sz = grp.size || 30;
        const isExp = expandedIds.has(grp.id);
        const childCount = isExp ? (obsByParent[grp.id]?.length || 0) : 0;
        const crownCount = stablesByCluster[grp.id]?.length || 0;

        // Notes live primarily in lower hemisphere when Core Facts occupy the upper crown
        const firstArcCount = Math.min(childCount, 6);
        const arcSpan = crownCount > 0 ? Math.PI * 0.88 : Math.PI * 1.78;
        const rNotes1 =
            childCount > 0
                ? Math.max(sz + 104, 148, (firstArcCount * 126) / Math.max(1.2, arcSpan))
                : sz + 24;
        const extraRings = childCount > 6 ? Math.ceil((childCount - 6) / 6) : 0;
        const maxNoteR = childCount > 0 ? rNotes1 + extraRings * 94 : sz + 24;

        const crownSpan = Math.PI * 0.54;
        const rCrown =
            crownCount > 0
                ? Math.max(
                      sz + (isExp && childCount > 0 ? 136 : 108),
                      (crownCount * 148) / Math.max(1.0, crownSpan)
                  )
                : 0;
        const radius = Math.max(150, maxNoteR + 56, rCrown + 56);
        return { rNotes1, rCrown, radius };
    };

    for (const grp of groupNodes) {
        footprint[grp.id] = calcRingGeometry(grp);
    }

    // 1. Place Episodes cleanly in spacious non-overlapping horizontal/landscape islands
    if (episodes.length === 1) {
        positions[episodes[0].id] = { x: 0, y: 20 };
    } else if (episodes.length === 2) {
        const fp0 = footprint[episodes[0].id].radius;
        const fp1 = footprint[episodes[1].id].radius;
        const sepX = Math.max(540, fp0 + fp1 + 100);
        positions[episodes[0].id] = { x: -sepX / 2, y: 20 };
        positions[episodes[1].id] = { x: sepX / 2, y: 20 };
    } else if (episodes.length > 2) {
        const cols = episodes.length <= 4 ? 2 : 3;
        const maxFp = Math.max(...episodes.map((e) => footprint[e.id].radius), 180);
        const colGap = maxFp * 2 + 110;
        const rowGap = maxFp * 2 + 120;
        const rows = Math.ceil(episodes.length / cols);
        episodes.forEach((ep, i) => {
            const r = Math.floor(i / cols);
            const c = i % cols;
            const rowCount = Math.min(cols, episodes.length - r * cols);
            const rowW = (rowCount - 1) * colGap;
            positions[ep.id] = {
                x: -rowW / 2 + c * colGap + (r % 2 === 1 ? colGap * 0.14 : 0),
                y: -((rows - 1) * rowGap) / 2 + r * rowGap,
            };
        });
    }

    // 2. Place Waiting Groups cleanly in a dedicated right-hand column (or center grid if 0 episodes)
    let candLabelPos = null;
    if (candidates.length > 0) {
        const maxCandFp = Math.max(...candidates.map((c) => footprint[c.id].radius), 150);
        if (episodes.length === 0) {
            const cols = candidates.length <= 2 ? candidates.length : 3;
            const gapX = maxCandFp * 2 + 95;
            const gapY = maxCandFp * 2 + 95;
            candidates.forEach((cand, i) => {
                const r = Math.floor(i / cols);
                const c = i % cols;
                const rowCount = Math.min(cols, candidates.length - r * cols);
                positions[cand.id] = {
                    x: -((rowCount - 1) * gapX) / 2 + c * gapX,
                    y: r * gapY,
                };
            });
        } else {
            const maxEpRight = episodes.reduce(
                (m, ep) => Math.max(m, (positions[ep.id]?.x || 0) + footprint[ep.id].radius),
                0
            );
            const candX = maxEpRight + maxCandFp + 115;
            const gapY = maxCandFp * 2 + 65;
            const startY = -((candidates.length - 1) * gapY) / 2 + 20;
            candLabelPos = { x: candX, y: startY - maxCandFp - 22 };
            candidates.forEach((cand, i) => {
                positions[cand.id] = { x: candX, y: startY + i * gapY };
            });
        }
    }

    // Apply user drag overrides for primary clusters BEFORE placing orbiting Notes & Core Facts
    for (const [id, pt] of Object.entries(customPos || {})) {
        if (positions[id]) {
            positions[id] = { x: pt.x, y: pt.y };
        }
    }

    for (const grp of groupNodes) {
        visibleNodeIds.add(grp.id);
    }

    // 3. Place each cluster's Core Facts cleanly in an UPPER CROWN arc strictly above equator (-134° to -46°)
    for (const [cid, ownedStables] of Object.entries(stablesByCluster)) {
        const center = positions[cid];
        if (!center) continue;
        const { rCrown } = footprint[cid];
        const n = ownedStables.length;
        const minA = -Math.PI * 0.74;
        const maxA = -Math.PI * 0.26;
        ownedStables.forEach((s, idx) => {
            visibleNodeIds.add(s.id);
            if (customPos && customPos[s.id]) {
                positions[s.id] = customPos[s.id];
                return;
            }
            const angle = n === 1 ? -Math.PI / 2 : minA + ((maxA - minA) * idx) / (n - 1);
            positions[s.id] = {
                x: center.x + Math.cos(angle) * rCrown,
                y: center.y + Math.sin(angle) * rCrown,
            };
        });
    }

    // 4. Place expanded Notes strictly in the LOWER hemisphere (+11° to +169°) when a crown exists above
    for (const [pid, children] of Object.entries(obsByParent)) {
        if (!expandedIds.has(pid)) continue;
        const center = positions[pid];
        if (!center) continue;
        const hasCrown = (stablesByCluster[pid]?.length || 0) > 0;
        const { rNotes1 } = footprint[pid];

        children.forEach((child, idx) => {
            visibleNodeIds.add(child.id);
            if (customPos && customPos[child.id]) {
                positions[child.id] = customPos[child.id];
                return;
            }
            const ring = Math.floor(idx / 6);
            const countInRing = Math.min(6, children.length - ring * 6);
            const posInRing = idx % 6;
            const r = rNotes1 + ring * 94;

            let angle;
            if (hasCrown) {
                const startA = Math.PI * 0.06 + ring * 0.05;
                const endA = Math.PI * 0.94 - ring * 0.05;
                angle = countInRing === 1 ? Math.PI * 0.36 : startA + ((endA - startA) * posInRing) / (countInRing - 1);
            } else {
                const startA = -Math.PI * 0.72 + ring * 0.26;
                angle = startA + (2 * Math.PI * posInRing) / Math.max(1, countInRing);
                if (Math.abs(angle - Math.PI / 2) < 0.20) {
                    angle += 0.26;
                }
            }

            positions[child.id] = {
                x: center.x + Math.cos(angle) * r,
                y: center.y + Math.sin(angle) * r,
            };
        });
    }

    // 5. Place Global (unlinked) Core Facts cleanly in a top horizontal rail above everything
    let globalStableLabelPos = null;
    if (globalStables.length > 0) {
        const minY = Array.from(visibleNodeIds).reduce(
            (m, id) => Math.min(m, positions[id]?.y ?? 0),
            0
        );
        const railY = minY - 195;
        const gap = 185;
        const startX = -((globalStables.length - 1) * gap) / 2;
        globalStableLabelPos = { x: 0, y: railY - 42 };
        globalStables.forEach((s, i) => {
            visibleNodeIds.add(s.id);
            positions[s.id] =
                customPos && customPos[s.id] ? customPos[s.id] : { x: startX + i * gap, y: railY };
        });
    }

    // 6. Place Unlinked Notes in a tidy left-side column
    let orphanLabelPos = null;
    if (orphanObs.length > 0) {
        const minX = Array.from(visibleNodeIds).reduce(
            (m, id) => Math.min(m, positions[id]?.x ?? 0),
            0
        );
        const trayX = minX - 210;
        const startY = -((orphanObs.length - 1) * 68) / 2;
        orphanLabelPos = { x: trayX, y: startY - 42 };
        orphanObs.forEach((o, i) => {
            visibleNodeIds.add(o.id);
            positions[o.id] =
                customPos && customPos[o.id] ? customPos[o.id] : { x: trayX, y: startY + i * 68 };
        });
    }

    return { positions, visibleNodeIds, orphanLabelPos, globalStableLabelPos, candLabelPos };
}

function diamondPath(cx, cy, r) {
    return `M ${cx} ${cy - r} L ${cx + r * 0.92} ${cy} L ${cx} ${cy + r} L ${cx - r * 0.92} ${cy} Z`;
}

function edgeCurvePath(p1, p2, offset = 0) {
    if (!offset) return `M ${p1.x} ${p1.y} L ${p2.x} ${p2.y}`;
    const mx = (p1.x + p2.x) / 2;
    const my = (p1.y + p2.y) / 2;
    const dx = p2.x - p1.x;
    const dy = p2.y - p1.y;
    const len = Math.hypot(dx, dy) || 1;
    const cx = mx - (dy / len) * offset;
    const cy = my + (dx / len) * offset;
    return `M ${p1.x} ${p1.y} Q ${cx} ${cy} ${p2.x} ${p2.y}`;
}

function edgeMidpoint(p1, p2, offset = 0) {
    const mx = (p1.x + p2.x) / 2;
    const my = (p1.y + p2.y) / 2;
    if (!offset) return { x: mx, y: my };
    const dx = p2.x - p1.x;
    const dy = p2.y - p1.y;
    const len = Math.hypot(dx, dy) || 1;
    return {
        x: mx - (dy / len) * offset * 0.5,
        y: my + (dx / len) * offset * 0.5,
    };
}

function Visualiser({ theme = "light", marvelMode = false, onOpenGuide }) {
    const isDark = theme === "dark";
    const HEALTH_META = isDark ? HEALTH_META_DARK : HEALTH_META_LIGHT;
    const pal = useMemo(
        () =>
            isDark
                ? {
                      gridDot: "#232328",
                      epFill: "#0e0e10",
                      epSelected: "#15261f",
                      epStroke: "#34d399",
                      candFill: "#111113",
                      candSelected: "#2b2110",
                      candStroke: "#71717a",
                      stableFill: "#1c160b",
                      stablePinnedFill: "#261d0d",
                      stableSelected: "#3d2c12",
                      stableStroke: "#f59e0b",
                      stableText: "#fcd34d",
                      obsFill: "#111814",
                      obsConflictFill: "#241214",
                      obsWeakFill: "#241a0d",
                      obsOrphanFill: "#19191c",
                      obsSupFill: "#131316",
                      selectedStroke: marvelMode ? "#fbbf24" : "#a7f3d0",
                      edgeDefault: "#3e6e59",
                      edgeCand: "#52525b",
                      edgeRel: "#34d399",
                      edgeSup: "#52525b",
                      edgeStable: "#f59e0b",
                      edgeSelected: marvelMode ? "#fbbf24" : "#a7f3d0",
                      badgeBg: "#000000",
                  }
                : {
                      gridDot: "#d2cbb9",
                      epFill: "#fdfbf6",
                      epSelected: "#d1fae5",
                      epStroke: "#0b7a53",
                      candFill: "#f2ede0",
                      candSelected: "#fef3c7",
                      candStroke: "#64748b",
                      stableFill: "#fffbeb",
                      stablePinnedFill: "#fef3c7",
                      stableSelected: "#fde68a",
                      stableStroke: marvelMode ? "#d97706" : "#b45309",
                      stableText: "#92400e",
                      obsFill: "#e6f4ec",
                      obsConflictFill: "#fef2f2",
                      obsWeakFill: "#fffbeb",
                      obsOrphanFill: "#e8e3d5",
                      obsSupFill: "#eee9dc",
                      selectedStroke: marvelMode ? "#b45309" : "#063d2a",
                      edgeDefault: "#7eae96",
                      edgeCand: "#94a398",
                      edgeRel: "#10b981",
                      edgeSup: "#94a3b8",
                      edgeStable: "#d97706",
                      edgeSelected: marvelMode ? "#b45309" : "#063d2a",
                      badgeBg: "#fdfbf6",
                  },
        [isDark, marvelMode]
    );

    const [graph, setGraph] = useState(null);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState("");
    const [notice, setNotice] = useState("");
    const [busy, setBusy] = useState(false);

    const [optionsOpen, setOptionsOpen] = useState(false);
    const [addModalOpen, setAddModalOpen] = useState(false);
    const [addMode, setAddMode] = useState("fact"); // fact | note
    const [addText, setAddText] = useState("");
    const [addCategory, setAddCategory] = useState("preference");
    const [addEntities, setAddEntities] = useState("");
    const [addSubmitting, setAddSubmitting] = useState(false);

    const [lens, setLens] = useState("all"); // all | conflict | weak | orphan | superseded
    const [entityFilter, setEntityFilter] = useState("");
    const [entityQuery, setEntityQuery] = useState("");
    const [expandAll, setExpandAll] = useState(false);
    const [showOutdated, setShowOutdated] = useState(false);
    const [expandedIds, setExpandedIds] = useState(() => new Set());
    const [customPos, setCustomPos] = useState({});

    const [selected, setSelected] = useState(null); // { kind: "node"|"edge", id: string }
    const [hoverInfo, setHoverInfo] = useState(null); // { x, y, title, body, health }
    const [dropTargetId, setDropTargetId] = useState(null);
    const [dropActionLabel, setDropActionLabel] = useState("");

    // In-graph Select & Move workflow:
    // moveMode: false | "pick" (select 1+ notes OR 1 group on canvas) | "target" (click destination group)
    const [moveMode, setMoveMode] = useState(false);
    const [moveSelection, setMoveSelection] = useState([]); // array of selected node ids
    const [moveSelectionType, setMoveSelectionType] = useState(null); // "observation" | "group" | null
    const [moveManualTarget, setMoveManualTarget] = useState("");

    const [reviewMode, setReviewMode] = useState(false);
    const [reviewIndex, setReviewIndex] = useState(0);

    // Drawer action states
    const [moveTargetId, setMoveTargetId] = useState("");
    const [mergeTargetId, setMergeTargetId] = useState("");
    const [confirmAction, setConfirmAction] = useState(null); // { kind, targetId, impact }

    // Camera state (center of viewBox & zoom scale)
    const [camera, setCamera] = useState({ x: 0, y: 0, k: 1 });
    const [svgSize, setSvgSize] = useState({ w: 860, h: 540 });
    const svgRef = useRef(null);
    const dragRef = useRef(null);
    const didAutoFitRef = useRef(false);
    const noticeTimerRef = useRef(null);

    useEffect(() => {
        const el = svgRef.current;
        if (!el || typeof ResizeObserver === "undefined") return;
        const update = () => {
            const rect = el.getBoundingClientRect();
            if (rect.width > 0 && rect.height > 0) {
                setSvgSize({ w: rect.width, h: rect.height });
            }
        };
        update();
        const ro = new ResizeObserver(update);
        ro.observe(el);
        return () => ro.disconnect();
    }, [loading]);

    const loadGraph = useCallback(async () => {
        try {
            setError("");
            const data = await getMemoryGraph({
                includeSuperseded: true,
                includeStableHistory: true,
            });
            setGraph(data);
            const eps = (data?.nodes || []).filter((n) => n.type === "episode");
            if (eps.length === 1) {
                setExpandedIds((prev) => (prev.size === 0 ? new Set([eps[0].id]) : prev));
            }
            return data;
        } catch (err) {
            setError(err.message || "Failed to load memory graph.");
            return null;
        } finally {
            setLoading(false);
        }
    }, []);

    useEffect(() => {
        let cancelled = false;
        getMemoryGraph({
            includeSuperseded: true,
            includeStableHistory: true,
        })
            .then((data) => {
                if (!cancelled) {
                    setGraph(data);
                    const eps = (data?.nodes || []).filter((n) => n.type === "episode");
                    if (eps.length === 1) {
                        setExpandedIds((prev) => (prev.size === 0 ? new Set([eps[0].id]) : prev));
                    }
                    setError("");
                }
            })
            .catch((err) => {
                if (!cancelled) setError(err.message || "Failed to load memory graph.");
            })
            .finally(() => {
                if (!cancelled) setLoading(false);
            });
        return () => {
            cancelled = true;
        };
    }, []);

    // Auto-expand parents when user switches to a health lens or clicks Expand all
    const effectiveExpanded = useMemo(() => {
        const out = new Set(expandedIds);
        if (!graph) return out;
        if (expandAll) {
            for (const n of graph.nodes || []) {
                if (n.type === "episode" || n.type === "candidate") out.add(n.id);
            }
            return out;
        }
        if (lens !== "all") {
            for (const n of graph.nodes || []) {
                if (n.type === "observation" && n.parent_id && n.health === lens) {
                    out.add(n.parent_id);
                }
            }
        }
        return out;
    }, [expandedIds, expandAll, lens, graph]);

    const nodeMap = useMemo(() => {
        const m = {};
        for (const n of graph?.nodes || []) m[n.id] = n;
        return m;
    }, [graph]);

    const edgeMap = useMemo(() => {
        const m = {};
        for (const e of graph?.edges || []) m[e.id] = e;
        return m;
    }, [graph]);

    const episodeOptions = useMemo(
        () => (graph?.nodes || []).filter((n) => n.type === "episode"),
        [graph]
    );

    const candidateOptions = useMemo(
        () => (graph?.nodes || []).filter((n) => n.type === "candidate"),
        [graph]
    );

    const groupOptions = useMemo(
        () => [...episodeOptions, ...candidateOptions],
        [episodeOptions, candidateOptions]
    );

    const layout = useMemo(
        () => computeLayout(graph, effectiveExpanded, customPos, { showOutdated, lens }),
        [graph, effectiveExpanded, customPos, showOutdated, lens]
    );

    const fitCamera = useCallback((customLayout = null) => {
        const target = customLayout || layout;
        const pts = Array.from(target.visibleNodeIds)
            .map((id) => target.positions[id])
            .filter(Boolean);
        if (!pts.length || !svgRef.current) {
            setCamera({ x: 0, y: 0, k: 1 });
            return;
        }
        const rect = svgRef.current.getBoundingClientRect();
        const w = Math.max(320, rect.width || 800);
        const h = Math.max(280, rect.height || 540);
        let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
        for (const p of pts) {
            minX = Math.min(minX, p.x - 135);
            maxX = Math.max(maxX, p.x + 135);
            minY = Math.min(minY, p.y - 95);
            maxY = Math.max(maxY, p.y + 95);
        }
        const bw = Math.max(280, maxX - minX);
        const bh = Math.max(220, maxY - minY);
        const k = Math.max(0.35, Math.min(1.18, Math.min((w * 0.88) / bw, (h * 0.85) / bh)));
        setCamera({ x: (minX + maxX) / 2, y: (minY + maxY) / 2, k });
    }, [layout]);

    useEffect(() => {
        if (graph && !didAutoFitRef.current && layout.visibleNodeIds.size > 0) {
            didAutoFitRef.current = true;
            requestAnimationFrame(() => fitCamera(layout));
        }
    }, [graph, layout, fitCamera]);

    const flashNotice = (msg) => {
        setNotice(msg);
        window.clearTimeout(noticeTimerRef.current);
        noticeTimerRef.current = window.setTimeout(() => setNotice(""), 4200);
    };

    const focusNode = useCallback((nodeId) => {
        const node = nodeMap[nodeId];
        if (!node) return;
        if (node.type === "observation" && node.parent_id) {
            setExpandedIds((prev) => {
                const next = new Set(prev);
                next.add(node.parent_id);
                return next;
            });
        }
        setSelected({ kind: "node", id: nodeId });
        setConfirmAction(null);
        setMoveTargetId("");
        setMergeTargetId("");
        const pt = layout.positions[nodeId] || (node.parent_id ? layout.positions[node.parent_id] : null);
        if (pt) {
            setCamera((cam) => ({ ...cam, x: pt.x, y: pt.y }));
        }
    }, [nodeMap, layout.positions]);

    const startReviewFlagged = () => {
        const flagged = graph?.flagged_items || [];
        if (!flagged.length) return;
        setReviewMode(true);
        setReviewIndex(0);
        setLens("all");
        focusNode(flagged[0].id);
    };

    const stepReview = (delta) => {
        const flagged = graph?.flagged_items || [];
        if (!flagged.length) {
            setReviewMode(false);
            return;
        }
        const nextIdx = (reviewIndex + delta + flagged.length) % flagged.length;
        setReviewIndex(nextIdx);
        focusNode(flagged[nextIdx].id);
    };

    // Neighbor focus set when inspecting a single node cleanly (outside filter/move-target)
    const focusedNeighborhood = useMemo(() => {
        if (!selected || selected.kind !== "node" || moveMode === "target") return null;
        const focusId = selected.id;
        const keep = new Set([focusId]);
        for (const e of graph?.edges || []) {
            if (e.source === focusId) keep.add(e.target);
            else if (e.target === focusId) keep.add(e.source);
        }
        return keep;
    }, [selected, graph, moveMode]);

    // Valid target episodes/candidates for current Move Mode selection
    const validMoveTargetIds = useMemo(() => {
        const out = new Set();
        if (!moveSelection.length) return out;
        if (moveSelectionType === "group") {
            const srcId = moveSelection[0];
            for (const g of groupOptions) {
                if (g.id !== srcId) out.add(g.id);
            }
            return out;
        }
        if (moveSelectionType === "observation") {
            const parents = new Set(moveSelection.map((id) => nodeMap[id]?.parent_id || "__none__"));
            const soleCommonParent = parents.size === 1 ? Array.from(parents)[0] : null;
            for (const g of groupOptions) {
                if (soleCommonParent && soleCommonParent !== "__none__" && g.id === soleCommonParent) continue;
                out.add(g.id);
            }
        }
        return out;
    }, [moveSelection, moveSelectionType, groupOptions, nodeMap]);

    const exitMoveMode = useCallback(() => {
        setMoveMode(false);
        setMoveSelection([]);
        setMoveSelectionType(null);
        setMoveManualTarget("");
    }, []);

    const startSelectAndMove = useCallback((initialNode = null) => {
        setConfirmAction(null);
        setMoveManualTarget("");
        if (initialNode) {
            if (initialNode.type === "observation") {
                setMoveSelection([initialNode.id]);
                setMoveSelectionType("observation");
                setMoveMode("target");
                return;
            }
            if (initialNode.type === "episode" || initialNode.type === "candidate") {
                setMoveSelection([initialNode.id]);
                setMoveSelectionType("group");
                setMoveMode("target");
                return;
            }
        }
        setMoveSelection([]);
        setMoveSelectionType(null);
        setMoveMode("pick");
    }, []);

    const toggleNodeForMove = useCallback((node) => {
        if (!node) return;
        if (node.type === "observation") {
            setMoveSelection((prev) => {
                const base = moveSelectionType === "group" ? [] : prev;
                const next = base.includes(node.id)
                    ? base.filter((id) => id !== node.id)
                    : [...base, node.id];
                setMoveSelectionType(next.length > 0 ? "observation" : null);
                return next;
            });
            return;
        }
        if (node.type === "episode" || node.type === "candidate") {
            setMoveSelection((prev) => {
                const already = moveSelectionType === "group" && prev[0] === node.id;
                if (already) {
                    setMoveSelectionType(null);
                    return [];
                }
                setMoveSelectionType("group");
                return [node.id];
            });
        }
    }, [moveSelectionType]);

    const selectGroupNotesForMove = useCallback((groupNode) => {
        if (!groupNode) return;
        const revealOutdated = showOutdated || lens === "superseded";
        const obsIds = (groupNode.related_observations || []).filter((oid) => {
            const o = nodeMap[oid];
            return o && (revealOutdated || !isOutdatedNode(o));
        });
        if (!obsIds.length) return;
        setExpandedIds((prev) => new Set(prev).add(groupNode.id));
        setMoveSelectionType("observation");
        setMoveSelection(obsIds);
        setMoveMode("pick");
    }, [nodeMap, showOutdated, lens]);

    useEffect(() => {
        const onKeyDown = (ev) => {
            if (ev.key === "Escape" && moveMode) {
                exitMoveMode();
            }
        };
        window.addEventListener("keydown", onKeyDown);
        return () => window.removeEventListener("keydown", onKeyDown);
    }, [moveMode, exitMoveMode]);

    // Filtering visibility / dimming
    const matchesFilter = useCallback((node) => {
        if (lens !== "all") {
            if (lens === "orphan") {
                if (node.health !== "orphan") return false;
            } else if (lens === "superseded") {
                if (node.health !== "superseded" && node.health !== "ineligible") return false;
            } else if (node.health !== lens) {
                return false;
            }
        }
        const entQ = (entityFilter || entityQuery).trim().toLowerCase();
        if (entQ) {
            const hay = [
                ...(node.entities || []),
                ...(node.topics || []),
                node.label || "",
                node.text || "",
            ].join(" ").toLowerCase();
            if (!hay.includes(entQ)) return false;
        }
        return true;
    }, [lens, entityFilter, entityQuery]);

    const hasActiveFilter = lens !== "all" || Boolean((entityFilter || entityQuery).trim());

    const visibleEdges = useMemo(() => {
        const out = [];
        for (const e of graph?.edges || []) {
            if (!layout.visibleNodeIds.has(e.source) || !layout.visibleNodeIds.has(e.target)) {
                continue;
            }
            // Hide redundant episode_anchor if derived_from is already visible
            if (e.type === "episode_anchor") {
                const snode = nodeMap[e.target];
                const hasVisibleObs = (snode?.source_obs_ids || []).some((oid) => layout.visibleNodeIds.has(oid));
                if (hasVisibleObs) continue;
            }
            out.push(e);
        }
        return out;
    }, [graph, layout.visibleNodeIds, nodeMap]);

    // Convert client coordinates -> SVG world coordinates
    const clientToWorld = (clientX, clientY) => {
        const svg = svgRef.current;
        if (!svg) return { x: 0, y: 0 };
        const rect = svg.getBoundingClientRect();
        const dx = clientX - (rect.left + rect.width / 2);
        const dy = clientY - (rect.top + rect.height / 2);
        return {
            x: camera.x + dx / camera.k,
            y: camera.y + dy / camera.k,
        };
    };

    const handleWheel = (e) => {
        e.preventDefault();
        const factor = e.deltaY < 0 ? 1.12 : 0.89;
        const svg = svgRef.current;
        if (!svg) return;
        const before = clientToWorld(e.clientX, e.clientY);
        const nextK = Math.max(0.35, Math.min(2.6, camera.k * factor));
        const rect = svg.getBoundingClientRect();
        const dx = e.clientX - (rect.left + rect.width / 2);
        const dy = e.clientY - (rect.top + rect.height / 2);
        setCamera({
            x: before.x - dx / nextK,
            y: before.y - dy / nextK,
            k: nextK,
        });
    };

    const handleBgPointerDown = (e) => {
        if (e.button !== 0) return;
        e.currentTarget.setPointerCapture(e.pointerId);
        dragRef.current = {
            mode: "pan",
            startClientX: e.clientX,
            startClientY: e.clientY,
            startCamX: camera.x,
            startCamY: camera.y,
            moved: false,
        };
    };

    const handleNodePointerDown = (e, node) => {
        e.stopPropagation();
        if (e.button !== 0) return;
        svgRef.current?.setPointerCapture(e.pointerId);
        const world = clientToWorld(e.clientX, e.clientY);
        const pos = layout.positions[node.id] || { x: 0, y: 0 };
        dragRef.current = {
            mode: "node",
            node,
            startClientX: e.clientX,
            startClientY: e.clientY,
            offsetX: pos.x - world.x,
            offsetY: pos.y - world.y,
            moved: false,
        };
    };

    const handlePointerMove = (e) => {
        const d = dragRef.current;
        if (!d) return;
        const dist = Math.hypot(e.clientX - d.startClientX, e.clientY - d.startClientY);
        if (dist > 7) d.moved = true;

        if (d.mode === "pan") {
            setCamera((cam) => ({
                ...cam,
                x: d.startCamX - (e.clientX - d.startClientX) / cam.k,
                y: d.startCamY - (e.clientY - d.startClientY) / cam.k,
            }));
        } else if (d.mode === "node" && d.moved) {
            const world = clientToWorld(e.clientX, e.clientY);
            const nx = world.x + d.offsetX;
            const ny = world.y + d.offsetY;
            setCustomPos((prev) => ({
                ...prev,
                [d.node.id]: { x: nx, y: ny },
            }));
            if (d.node.type === "observation" || d.node.type === "episode" || d.node.type === "candidate") {
                let hit = null;
                let bestDist = Infinity;
                for (const grp of groupOptions) {
                    if (grp.id === d.node.id) continue;
                    if (d.node.type === "observation" && grp.id === d.node.parent_id) continue;
                    const gPos = layout.positions[grp.id];
                    if (!gPos) continue;
                    const distToGrp = Math.hypot(nx - gPos.x, ny - gPos.y);
                    const hitRadius = (grp.size || 30) + 42;
                    if (distToGrp <= hitRadius && distToGrp < bestDist) {
                        bestDist = distToGrp;
                        hit = grp.id;
                    }
                }
                setDropTargetId(hit);
                setDropActionLabel(
                    hit
                        ? d.node.type === "observation"
                            ? "Drop to move"
                            : "Drop to join"
                        : ""
                );
            }
        }
    };

    const handlePointerUp = async (e) => {
        const d = dragRef.current;
        dragRef.current = null;
        if (!d) return;
        try {
            if (svgRef.current?.hasPointerCapture(e.pointerId)) {
                svgRef.current.releasePointerCapture(e.pointerId);
            }
        } catch {}

        if (d.mode === "pan") {
            if (!d.moved) {
                if (moveMode === "target") {
                    setMoveMode("pick");
                } else if (!moveMode) {
                    setSelected(null);
                    setConfirmAction(null);
                }
            }
            return;
        }

        if (d.mode === "node") {
            if (!d.moved) {
                const n = d.node;
                if (moveMode === "target") {
                    if (validMoveTargetIds.has(n.id)) {
                        await execBatchMove(n.id);
                    } else if (n.type === "episode" || n.type === "candidate") {
                        setExpandedIds((prev) => {
                            const next = new Set(prev);
                            if (next.has(n.id)) next.delete(n.id);
                            else next.add(n.id);
                            return next;
                        });
                    }
                    return;
                }
                if (moveMode === "pick") {
                    if (n.type === "observation") {
                        toggleNodeForMove(n);
                        setSelected({ kind: "node", id: n.id });
                        return;
                    }
                    if (n.type === "episode" || n.type === "candidate") {
                        setExpandedIds((prev) => {
                            const next = new Set(prev);
                            if (next.has(n.id)) next.delete(n.id);
                            else next.add(n.id);
                            return next;
                        });
                        setSelected({ kind: "node", id: n.id });
                        return;
                    }
                }
                setSelected({ kind: "node", id: n.id });
                setConfirmAction(null);
                setMoveTargetId("");
                setMergeTargetId("");
                if (n.type === "episode" || n.type === "candidate") {
                    setExpandedIds((prev) => {
                        const next = new Set(prev);
                        if (next.has(n.id)) next.delete(n.id);
                        else next.add(n.id);
                        return next;
                    });
                }
                return;
            }

            // Dropped observation onto ANY Episode or Waiting Group -> move it!
            if (d.node.type === "observation" && dropTargetId) {
                const targetGrp = nodeMap[dropTargetId];
                const obsId = d.node.id;
                const targetId = dropTargetId;
                setDropTargetId(null);
                setDropActionLabel("");
                setCustomPos((prev) => {
                    const copy = { ...prev };
                    delete copy[obsId];
                    return copy;
                });
                try {
                    setBusy(true);
                    const res = await moveObservationToGroup(obsId, targetId);
                    const finalId = res.target_id || targetId;
                    flashNotice(
                        res.promoted
                            ? `Moved note & promoted to Episode "${res.target?.title || finalId}"!`
                            : `Moved note to "${targetGrp?.short_label || finalId}".`
                    );
                    setExpandedIds((prev) => new Set(prev).add(finalId));
                    await loadGraph();
                } catch (err) {
                    setError(err.message);
                } finally {
                    setBusy(false);
                }
            } else if ((d.node.type === "episode" || d.node.type === "candidate") && dropTargetId) {
                // Dropped Episode or Waiting Group onto another -> merge them!
                const srcId = d.node.id;
                const targetId = dropTargetId;
                const targetGrp = nodeMap[targetId];
                setDropTargetId(null);
                setDropActionLabel("");
                setCustomPos((prev) => {
                    const copy = { ...prev };
                    delete copy[srcId];
                    return copy;
                });
                try {
                    setBusy(true);
                    const res = await mergeGroups(srcId, targetId);
                    const finalId = res.target_id || targetId;
                    flashNotice(
                        res.promoted
                            ? `Joined groups & promoted to Episode "${res.target?.title || finalId}"!`
                            : `Joined into "${targetGrp?.short_label || finalId}".`
                    );
                    setExpandedIds((prev) => new Set(prev).add(finalId));
                    setSelected({ kind: "node", id: finalId });
                    await loadGraph();
                } catch (err) {
                    setError(err.message);
                } finally {
                    setBusy(false);
                }
            } else {
                setDropTargetId(null);
                setDropActionLabel("");
            }
        }
    };

    // Action handlers for Inspector Drawer
    const refreshAfterAction = async (msg, keepSelected = false) => {
        flashNotice(msg);
        setConfirmAction(null);
        setCustomPos({});
        if (!keepSelected) setSelected(null);
        const updated = await loadGraph();
        if (reviewMode && updated) {
            const left = updated.flagged_items || [];
            if (!left.length) {
                setReviewMode(false);
            } else {
                const nextIdx = Math.min(reviewIndex, left.length - 1);
                setReviewIndex(nextIdx);
                focusNode(left[nextIdx].id);
            }
        }
    };

    const previewDeleteObs = async (obsId) => {
        try {
            setBusy(true);
            const impact = await getObservationImpact(obsId);
            setConfirmAction({ kind: "delete_obs", targetId: obsId, impact });
        } catch (err) {
            setError(err.message);
        } finally {
            setBusy(false);
        }
    };

    const execDeleteObs = async (obsId) => {
        try {
            setBusy(true);
            await deleteObservation(obsId);
            await refreshAfterAction("Flushed note and updated linked memories.");
        } catch (err) {
            setError(err.message);
        } finally {
            setBusy(false);
        }
    };

    const execDetachObs = async (obsId) => {
        try {
            setBusy(true);
            await detachObservation(obsId);
            await refreshAfterAction("Unlinked note from its group.", true);
        } catch (err) {
            setError(err.message);
        } finally {
            setBusy(false);
        }
    };

    const execMoveObs = async (obsId, targetId) => {
        if (!targetId) return;
        try {
            setBusy(true);
            const res = await moveObservationToGroup(obsId, targetId);
            const finalId = res.target_id || targetId;
            setExpandedIds((prev) => new Set(prev).add(finalId));
            setMoveTargetId("");
            await refreshAfterAction(
                res.promoted
                    ? `Moved note & promoted to Episode "${res.target?.title || finalId}"!`
                    : `Moved note to "${nodeMap[finalId]?.short_label || finalId}".`,
                true
            );
        } catch (err) {
            setError(err.message);
        } finally {
            setBusy(false);
        }
    };

    const execBatchMove = async (targetId) => {
        if (!targetId || !moveSelection.length) return;
        try {
            setBusy(true);
            let finalId = targetId;
            let promoted = false;
            let targetTitle = nodeMap[targetId]?.short_label || targetId;
            if (moveSelectionType === "group") {
                const res = await mergeGroups(moveSelection[0], targetId);
                finalId = res.target_id || targetId;
                promoted = Boolean(res.promoted);
                targetTitle = res.target?.title || targetTitle;
                flashNotice(
                    promoted
                        ? `Joined & promoted to Episode "${targetTitle}"!`
                        : `Joined group into "${targetTitle}".`
                );
            } else {
                const count = moveSelection.length;
                for (const obsId of moveSelection) {
                    const res = await moveObservationToGroup(obsId, finalId);
                    finalId = res.target_id || finalId;
                    if (res.promoted) promoted = true;
                    if (res.target?.title) targetTitle = res.target.title;
                }
                flashNotice(
                    promoted
                        ? `Moved ${count} note${count === 1 ? "" : "s"} & promoted to "${targetTitle}"!`
                        : `Moved ${count} note${count === 1 ? "" : "s"} to "${targetTitle}".`
                );
            }
            exitMoveMode();
            setCustomPos({});
            setExpandedIds((prev) => new Set(prev).add(finalId));
            setSelected({ kind: "node", id: finalId });
            await loadGraph();
        } catch (err) {
            setError(err.message);
        } finally {
            setBusy(false);
        }
    };

    const execBatchUnlink = async () => {
        if (moveSelectionType !== "observation" || !moveSelection.length) return;
        const linked = moveSelection.filter((id) => nodeMap[id]?.parent_id);
        if (!linked.length) return;
        try {
            setBusy(true);
            for (const obsId of linked) {
                await detachObservation(obsId);
            }
            exitMoveMode();
            setCustomPos({});
            flashNotice(`Unlinked ${linked.length} note${linked.length === 1 ? "" : "s"} from group.`);
            await loadGraph();
        } catch (err) {
            setError(err.message);
        } finally {
            setBusy(false);
        }
    };

    const execPromoteCandidate = async (candId) => {
        try {
            setBusy(true);
            const res = await promoteCandidate(candId);
            const epId = res.episode_id;
            await refreshAfterAction(`Promoted to Episode "${res.episode?.title || epId}"!`);
            if (epId) {
                setExpandedIds((prev) => new Set(prev).add(epId));
                setSelected({ kind: "node", id: epId });
            }
        } catch (err) {
            setError(err.message);
        } finally {
            setBusy(false);
        }
    };

    const execFlushCandidate = async (candId, deleteObs) => {
        try {
            setBusy(true);
            await deleteCandidate(candId, deleteObs);
            await refreshAfterAction(
                deleteObs ? "Flushed waiting group and its notes." : "Removed waiting group (notes kept unlinked)."
            );
        } catch (err) {
            setError(err.message);
        } finally {
            setBusy(false);
        }
    };

    const execFlushEpisode = async (epId, deleteObs) => {
        try {
            setBusy(true);
            await deleteEpisode(epId, deleteObs);
            await refreshAfterAction(
                deleteObs ? "Flushed episode and its exclusive notes." : "Removed episode (notes kept unlinked)."
            );
        } catch (err) {
            setError(err.message);
        } finally {
            setBusy(false);
        }
    };

    const execMergeGroups = async (sourceId, targetId) => {
        if (!targetId || sourceId === targetId) return;
        try {
            setBusy(true);
            const res = await mergeGroups(sourceId, targetId);
            const finalId = res.target_id || targetId;
            setMergeTargetId("");
            await refreshAfterAction(
                res.promoted
                    ? `Joined groups & promoted to Episode "${res.target?.title || finalId}"!`
                    : `Joined into "${res.target?.title || nodeMap[finalId]?.short_label || finalId}".`
            );
            setExpandedIds((prev) => new Set(prev).add(finalId));
            setSelected({ kind: "node", id: finalId });
        } catch (err) {
            setError(err.message);
        } finally {
            setBusy(false);
        }
    };

    const execForgetStable = async (itemId) => {
        try {
            setBusy(true);
            await deleteStableMemory(itemId);
            await refreshAfterAction("Removed core fact from Stable Memory.");
        } catch (err) {
            setError(err.message);
        } finally {
            setBusy(false);
        }
    };

    const execAddNode = async (e) => {
        e.preventDefault();
        const text = addText.trim();
        if (!text || addSubmitting) return;
        setAddSubmitting(true);
        setError("");
        try {
            if (addMode === "fact") {
                const entities = addEntities
                    .split(",")
                    .map((s) => s.trim())
                    .filter(Boolean);
                await pinStableMemory({ text, category: addCategory, entities });
                flashNotice("Pinned new Core Fact to your memory map.");
            } else {
                await sendMessage(text, [], "fast", "groq", "");
                flashNotice("Added Note — JAMES processed and placed it on your map.");
            }
            setAddText("");
            setAddEntities("");
            setAddModalOpen(false);
            setCustomPos({});
            await loadGraph();
        } catch (err) {
            setError(err.message || "Failed to add memory.");
        } finally {
            setAddSubmitting(false);
        }
    };

    const selectedNode = selected?.kind === "node" ? nodeMap[selected.id] : null;
    const selectedEdge = selected?.kind === "edge" ? edgeMap[selected.id] : null;
    const stats = graph?.stats || {};
    const health = graph?.health_summary || {};
    const flaggedItems = graph?.flagged_items || [];
    const topEntities = graph?.entities || [];

    const viewBox = useMemo(() => {
        const w = svgSize.w / camera.k;
        const h = svgSize.h / camera.k;
        return `${camera.x - w / 2} ${camera.y - h / 2} ${w} ${h}`;
    }, [camera, svgSize]);

    if (loading) {
        return (
            <section className="vis-view">
                <div className="page-empty-card">
                    <div className="empty-symbol">V</div>
                    <h3>Mapping your memory…</h3>
                    <p>Building a live constellation of episodes, waiting groups, notes, and core facts.</p>
                </div>
            </section>
        );
    }

    return (
        <section className="vis-view">
            <div className="page-header">
                <div>
                    <h2>Visualiser</h2>
                    <p>Explore how your memories connect, spot conflicts or stray notes, and flush bad data in one click.</p>
                </div>

                <div className="vis-header-pills">
                    <button
                        type="button"
                        className="vis-add-btn"
                        onClick={() => setAddModalOpen(true)}
                    >
                        + Add
                    </button>
                    {(graph?.nodes || []).some((n) => n.type === "observation" || n.type === "candidate" || n.type === "episode") && (
                        <button
                            type="button"
                            className={`vis-move-mode-btn ${moveMode ? "active" : ""}`}
                            onClick={() => (moveMode ? exitMoveMode() : startSelectAndMove(null))}
                            title="Select notes or groups right on the graph to move or join them"
                        >
                            {moveMode ? "✕ Exit Move" : "⇅ Select & Move"}
                        </button>
                    )}
                    {flaggedItems.length > 0 && (
                        <button type="button" className="vis-review-btn" onClick={startReviewFlagged}>
                            Review {flaggedItems.length} Flagged
                        </button>
                    )}
                    {onOpenGuide && (
                        <button type="button" className="vis-guide-link-btn" onClick={onOpenGuide}>
                            Guide
                        </button>
                    )}
                </div>
            </div>

            {error && (
                <div className="memory-error">
                    <strong>Visualiser error:</strong>
                    <span>{error}</span>
                </div>
            )}

            {notice && <div className="vis-notice">{notice}</div>}

            {addModalOpen && (
                <div className="vis-add-modal-backdrop" onClick={() => setAddModalOpen(false)}>
                    <form
                        className="vis-add-modal"
                        onClick={(ev) => ev.stopPropagation()}
                        onSubmit={execAddNode}
                    >
                        <div className="vis-insp-top">
                            <span className="card-label">ADD TO MEMORY MAP</span>
                            <button type="button" className="vis-btn-ghost" onClick={() => setAddModalOpen(false)}>
                                Close
                            </button>
                        </div>
                        <div className="vis-add-tabs">
                            <button
                                type="button"
                                className={addMode === "fact" ? "active" : ""}
                                onClick={() => setAddMode("fact")}
                            >
                                &#9733; Core Fact (Instant)
                            </button>
                            <button
                                type="button"
                                className={addMode === "note" ? "active" : ""}
                                onClick={() => setAddMode("note")}
                            >
                                &#9679; Memory Note
                            </button>
                        </div>
                        <p className="vis-summary">
                            {addMode === "fact"
                                ? "Pin a durable preference, goal, or fact immediately as an amber diamond."
                                : "Type a fact or update — JAMES extracts the people/topics and routes it into a Waiting Group or Episode."}
                        </p>
                        <textarea
                            rows={3}
                            placeholder={
                                addMode === "fact"
                                    ? "e.g., Always prefer PostgreSQL over MySQL for backend services."
                                    : "e.g., Atlas API release deadline moved to May 5 with Priya."
                            }
                            value={addText}
                            onChange={(e) => setAddText(e.target.value)}
                            required
                        />
                        {addMode === "fact" && (
                            <div className="vis-inline-row">
                                <select value={addCategory} onChange={(e) => setAddCategory(e.target.value)}>
                                    <option value="preference">Preference</option>
                                    <option value="goal">Goal</option>
                                    <option value="fact">Fact</option>
                                    <option value="decision">Decision</option>
                                    <option value="person">Person</option>
                                    <option value="interest">Interest</option>
                                </select>
                                <input
                                    type="text"
                                    className="vis-search"
                                    style={{ flex: 1 }}
                                    placeholder="Related people/topics (comma separated)"
                                    value={addEntities}
                                    onChange={(e) => setAddEntities(e.target.value)}
                                />
                            </div>
                        )}
                        <div className="vis-confirm-actions" style={{ justifyContent: "flex-end" }}>
                            <button type="button" className="vis-btn-ghost" onClick={() => setAddModalOpen(false)}>
                                Cancel
                            </button>
                            <button type="submit" className="vis-btn-primary" disabled={addSubmitting || !addText.trim()}>
                                {addSubmitting ? "Saving…" : addMode === "fact" ? "Pin Core Fact" : "Add Note"}
                            </button>
                        </div>
                    </form>
                </div>
            )}

            {/* INTENTIONAL, CALM TOOLBAR: Health Lenses + Options popover */}
            <div className="vis-controls">
                <div className="vis-lens-group">
                    {[
                        { key: "all", label: "All", count: null },
                        { key: "conflict", label: "Conflicts", count: health.conflicts || 0 },
                        { key: "weak", label: "Weak", count: health.weak_links || 0 },
                        { key: "orphan", label: "Stuck", count: health.orphans || 0 },
                        { key: "superseded", label: "Outdated", count: (health.superseded || 0) + (health.ineligible || 0) },
                    ].map((item) => (
                        <button
                            key={item.key}
                            type="button"
                            className={`vis-lens-btn lens-${item.key} ${lens === item.key ? "active" : ""}`}
                            onClick={() => setLens(item.key)}
                        >
                            {item.key !== "all" && (
                                <span
                                    className="vis-lens-dot"
                                    style={{ background: HEALTH_META[item.key]?.color }}
                                />
                            )}
                            {item.label}
                            {item.count !== null && <span className="vis-lens-count">{item.count}</span>}
                        </button>
                    ))}
                </div>

                <div className="vis-right-controls">
                    <span className="vis-compact-stats">
                        {stats.episodes || 0}E · {stats.candidates || 0}C · {stats.observations || 0}N · {stats.stable || 0}S
                    </span>
                    <div className="vis-options-wrap">
                        <button
                            type="button"
                            className={`vis-btn-secondary ${optionsOpen || hasActiveFilter ? "active-opt" : ""}`}
                            onClick={() => setOptionsOpen((o) => !o)}
                        >
                            Options {hasActiveFilter ? "•" : ""} &#9662;
                        </button>
                        {optionsOpen && (
                            <div className="vis-options-popover">
                                <label className="vis-opt-field">
                                    <span>Filter person or topic</span>
                                    <input
                                        type="text"
                                        className="vis-search"
                                        style={{ width: "100%" }}
                                        placeholder="e.g. Atlas, Priya…"
                                        value={entityQuery}
                                        onChange={(e) => {
                                            setEntityQuery(e.target.value);
                                            setEntityFilter("");
                                        }}
                                    />
                                </label>
                                {topEntities.length > 0 && (
                                    <div className="vis-opt-chips">
                                        {topEntities.slice(0, 8).map((ent) => (
                                            <button
                                                key={ent.key}
                                                type="button"
                                                className={`vis-entity-chip ${entityFilter === ent.key ? "active" : ""}`}
                                                onClick={() => {
                                                    setEntityQuery("");
                                                    setEntityFilter((prev) => (prev === ent.key ? "" : ent.key));
                                                }}
                                            >
                                                {ent.label}
                                            </button>
                                        ))}
                                    </div>
                                )}
                                <label className="vis-toggle-chip">
                                    <input
                                        type="checkbox"
                                        checked={expandAll}
                                        onChange={(e) => setExpandAll(e.target.checked)}
                                    />
                                    Expand all notes
                                </label>
                                <label className="vis-toggle-chip">
                                    <input
                                        type="checkbox"
                                        checked={showOutdated}
                                        onChange={(e) => setShowOutdated(e.target.checked)}
                                    />
                                    Show outdated history
                                </label>
                                <div className="vis-opt-footer">
                                    {(entityFilter || entityQuery) && (
                                        <button
                                            type="button"
                                            className="vis-clear-filter"
                                            onClick={() => {
                                                setEntityFilter("");
                                                setEntityQuery("");
                                            }}
                                        >
                                            Clear filter
                                        </button>
                                    )}
                                    <button
                                        type="button"
                                        className="refresh-button"
                                        onClick={() => {
                                            setCustomPos({});
                                            loadGraph();
                                            setOptionsOpen(false);
                                        }}
                                    >
                                        Reset &amp; Refresh
                                    </button>
                                </div>
                            </div>
                        )}
                    </div>
                </div>
            </div>

            {/* MAIN 2-COLUMN WORKSPACE */}
            <div className="vis-workspace">
                <div className="vis-canvas-card">
                    <div className="vis-zoom-bar">
                        <button
                            type="button"
                            title="Zoom out"
                            onClick={() => setCamera((c) => ({ ...c, k: Math.max(0.35, c.k * 0.82) }))}
                        >
                            &minus;
                        </button>
                        <span>{Math.round(camera.k * 100)}%</span>
                        <button
                            type="button"
                            title="Zoom in"
                            onClick={() => setCamera((c) => ({ ...c, k: Math.min(2.6, c.k * 1.22) }))}
                        >
                            +
                        </button>
                        <button type="button" title="Fit to screen" onClick={() => fitCamera()}>
                            Fit
                        </button>
                    </div>

                    {(graph?.nodes || []).length === 0 ? (
                        <div className="vis-empty-overlay">
                            <div className="empty-symbol">V</div>
                            <h3>No memories to map yet</h3>
                            <p>Have a conversation with JAMES first, then come back to see your memory constellation grow.</p>
                        </div>
                    ) : (
                        <svg
                            ref={svgRef}
                            className="vis-svg"
                            viewBox={viewBox}
                            onWheel={handleWheel}
                            onPointerDown={handleBgPointerDown}
                            onPointerMove={handlePointerMove}
                            onPointerUp={handlePointerUp}
                            onPointerCancel={handlePointerUp}
                        >
                            <defs>
                                <pattern id="visDotGrid" width="24" height="24" patternUnits="userSpaceOnUse">
                                    <circle cx="2" cy="2" r="1.05" fill={pal.gridDot} />
                                </pattern>
                                <marker id="visArrowMuted" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
                                    <path d="M 0 1 L 10 5 L 0 9 z" fill="#94a3b8" />
                                </marker>
                            </defs>
                            <rect
                                x={camera.x - 4000}
                                y={camera.y - 4000}
                                width="8000"
                                height="8000"
                                fill="url(#visDotGrid)"
                            />

                            {/* Tray headers */}
                            {layout.globalStableLabelPos && (
                                <text
                                    x={layout.globalStableLabelPos.x}
                                    y={layout.globalStableLabelPos.y}
                                    textAnchor="middle"
                                    className="vis-tray-label"
                                >
                                    CORE PROFILE
                                </text>
                            )}
                            {layout.candLabelPos && (
                                <text
                                    x={layout.candLabelPos.x}
                                    y={layout.candLabelPos.y}
                                    textAnchor="middle"
                                    className="vis-tray-label"
                                >
                                    WAITING GROUPS
                                </text>
                            )}
                            {layout.orphanLabelPos && (
                                <text
                                    x={layout.orphanLabelPos.x}
                                    y={layout.orphanLabelPos.y}
                                    textAnchor="middle"
                                    className="vis-tray-label"
                                >
                                    UNLINKED NOTES
                                </text>
                            )}

                            {/* EDGES */}
                            <g>
                                {visibleEdges.map((edge) => {
                                    const p1 = layout.positions[edge.source];
                                    const p2 = layout.positions[edge.target];
                                    if (!p1 || !p2) return null;

                                    const srcNode = nodeMap[edge.source];
                                    const tgtNode = nodeMap[edge.target];
                                    const isSelected = selected?.kind === "edge" && selected.id === edge.id;
                                    const isFilterDimmed =
                                        hasActiveFilter &&
                                        !matchesFilter(srcNode || {}) &&
                                        !matchesFilter(tgtNode || {}) &&
                                        !(lens !== "all" && edge.health === lens);
                                    const isFocusDimmed =
                                        focusedNeighborhood &&
                                        !focusedNeighborhood.has(edge.source) &&
                                        !focusedNeighborhood.has(edge.target);
                                    const isDimmed = isFilterDimmed || (moveMode === "target") || isFocusDimmed;

                                    let stroke = pal.edgeDefault;
                                    let dash = "";
                                    let width = 1.6;
                                    let curveOffset = 0;

                                    if (edge.type === "conflict") {
                                        stroke = "#dc2626";
                                        dash = "6 4";
                                        width = 2.6;
                                        curveOffset = 22;
                                    } else if (edge.health === "weak") {
                                        stroke = "#d97706";
                                        dash = "5 4";
                                        width = 2.1;
                                    } else if (edge.type === "supersedes") {
                                        stroke = pal.edgeSup;
                                        dash = "3 4";
                                        width = 1.4;
                                        curveOffset = 18;
                                    } else if (edge.type === "candidate_member") {
                                        stroke = pal.edgeCand;
                                        dash = "4 4";
                                        width = 1.5;
                                    } else if (edge.type === "relates_to") {
                                        stroke = pal.edgeRel;
                                        dash = "6 5";
                                        width = 1.8;
                                        curveOffset = -20;
                                    } else if (edge.type === "derived_from" || edge.type === "episode_anchor") {
                                        stroke = pal.edgeStable;
                                        width = 1.7;
                                        curveOffset = 12;
                                    } else if (edge.type === "belongs_to") {
                                        width = 1.3 + (edge.weight || 0.6) * 2.1;
                                    }

                                    const d = edgeCurvePath(p1, p2, curveOffset);
                                    const mid = edgeMidpoint(p1, p2, curveOffset);
                                    const opacity = isDimmed ? 0.14 : edge.health === "superseded" ? 0.45 : isSelected ? 1 : 0.78;
                                    const pillLabel =
                                        edge.type === "conflict"
                                            ? "CONFLICT"
                                            : edge.health === "weak" && isSelected
                                            ? "WEAK LINK"
                                            : edge.type === "supersedes" && isSelected
                                            ? "REPLACED"
                                            : edge.type === "relates_to" && isSelected
                                            ? "RELATED"
                                            : edge.type === "derived_from" && isSelected
                                            ? "BACKS FACT"
                                            : null;

                                    return (
                                        <g
                                            key={edge.id}
                                            style={{ cursor: "pointer", opacity }}
                                            onClick={(ev) => {
                                                ev.stopPropagation();
                                                setSelected({ kind: "edge", id: edge.id });
                                                setConfirmAction(null);
                                            }}
                                            onMouseEnter={(ev) =>
                                                setHoverInfo({
                                                    x: ev.clientX,
                                                    y: ev.clientY,
                                                    title: edge.type === "conflict" ? "Conflict Detected" : edge.type === "supersedes" ? "Replaced Update" : "Connection",
                                                    body: edge.label,
                                                    health: edge.health,
                                                })
                                            }
                                            onMouseMove={(ev) =>
                                                setHoverInfo((prev) => (prev ? { ...prev, x: ev.clientX, y: ev.clientY } : null))
                                            }
                                            onMouseLeave={() => setHoverInfo(null)}
                                        >
                                            {/* Wide invisible hit stroke */}
                                            <path d={d} stroke="transparent" strokeWidth="14" fill="none" />
                                            <path
                                                d={d}
                                                stroke={isSelected ? pal.edgeSelected : stroke}
                                                strokeWidth={isSelected ? width + 1.4 : width}
                                                strokeDasharray={dash}
                                                fill="none"
                                                strokeLinecap="round"
                                                markerEnd={edge.type === "supersedes" ? "url(#visArrowMuted)" : undefined}
                                            />
                                            {edge.type === "conflict" && (
                                                <g transform={`translate(${mid.x},${mid.y})`}>
                                                    <circle r="8.5" fill="#dc2626" stroke={pal.badgeBg} strokeWidth="1.6" />
                                                    <text y="3.5" textAnchor="middle" fill="#fff" fontSize="10" fontWeight="800">!</text>
                                                </g>
                                            )}
                                            {pillLabel && edge.type !== "conflict" && (
                                                <g transform={`translate(${mid.x},${mid.y})`}>
                                                    <rect
                                                        x="-30"
                                                        y="-8.5"
                                                        width="60"
                                                        height="17"
                                                        rx="8.5"
                                                        fill={pal.badgeBg}
                                                        stroke={isSelected ? pal.edgeSelected : stroke}
                                                        strokeWidth="1.2"
                                                    />
                                                    <text
                                                        y="3"
                                                        textAnchor="middle"
                                                        fontSize="7.5"
                                                        fontWeight="800"
                                                        letterSpacing="0.04em"
                                                        fill={isSelected ? pal.edgeSelected : stroke}
                                                    >
                                                        {pillLabel}
                                                    </text>
                                                </g>
                                            )}
                                        </g>
                                    );
                                })}
                            </g>

                            {/* NODES */}
                            <g>
                                {(graph?.nodes || []).map((node) => {
                                    if (!layout.visibleNodeIds.has(node.id)) return null;
                                    const pos = layout.positions[node.id];
                                    if (!pos) return null;

                                    const isSelected = selected?.kind === "node" && selected.id === node.id;
                                    const isDropTarget = dropTargetId === node.id;
                                    const isExpanded = effectiveExpanded.has(node.id);
                                    const isCheckedForMove = moveSelection.includes(node.id);
                                    const isValidMoveDest = moveMode === "target" && validMoveTargetIds.has(node.id);
                                    const isFilterDimmed = hasActiveFilter && !matchesFilter(node);
                                    const isTargetDimmed =
                                        moveMode === "target" && !isValidMoveDest && !isCheckedForMove;
                                    const isFocusDimmed =
                                        focusedNeighborhood && !focusedNeighborhood.has(node.id);
                                    const isDimmed = isFilterDimmed || isTargetDimmed || isFocusDimmed;
                                    const hm = HEALTH_META[node.health] || HEALTH_META.healthy;

                                    // Compute child warning dot for collapsed Episode / Candidate
                                    let childBadgeColor = null;
                                    if ((node.type === "episode" || node.type === "candidate") && !isExpanded) {
                                        if (node.health === "conflict") childBadgeColor = "#dc2626";
                                        else if (node.health === "weak") childBadgeColor = "#d97706";
                                        else if (node.health === "orphan") childBadgeColor = "#64748b";
                                    }

                                    const opacity = isDimmed ? 0.24 : node.status === "superseded" ? 0.68 : 1;
                                    const cursorStyle = isValidMoveDest
                                        ? "pointer"
                                        : moveMode === "pick" && node.type === "observation"
                                        ? "pointer"
                                        : node.type === "stable"
                                        ? "pointer"
                                        : "grab";

                                    return (
                                        <g
                                            key={node.id}
                                            transform={`translate(${pos.x},${pos.y})`}
                                            style={{ cursor: cursorStyle, opacity }}
                                            onPointerDown={(ev) => handleNodePointerDown(ev, node)}
                                            onMouseEnter={(ev) =>
                                                setHoverInfo({
                                                    x: ev.clientX,
                                                    y: ev.clientY,
                                                    title: `${TYPE_LABELS[node.type]} · ${node.short_label}`,
                                                    body:
                                                        isValidMoveDest
                                                            ? moveSelectionType === "group"
                                                                ? `Click to join "${node.short_label}"`
                                                                : `Click to move ${moveSelection.length} note${moveSelection.length === 1 ? "" : "s"} into "${node.short_label}"`
                                                            : moveMode === "pick" && node.type === "observation"
                                                            ? isCheckedForMove
                                                                ? "Selected for move — click to unselect."
                                                                : "Click to select this note for moving."
                                                            : node.flags?.length > 0
                                                            ? node.flags[0].message
                                                            : node.type === "episode"
                                                            ? `Click to ${isExpanded ? "collapse" : "expand"} ${node.obs_count} notes.`
                                                            : node.type === "candidate"
                                                            ? `Waiting group (${node.progress}). Click to ${isExpanded ? "collapse" : "expand"}.`
                                                            : node.text || node.label,
                                                    health: node.health,
                                                })
                                            }
                                            onMouseMove={(ev) =>
                                                setHoverInfo((prev) => (prev ? { ...prev, x: ev.clientX, y: ev.clientY } : null))
                                            }
                                            onMouseLeave={() => setHoverInfo(null)}
                                        >
                                            {(isDropTarget || isValidMoveDest) && (
                                                <g pointerEvents="none">
                                                    <circle
                                                        r={node.size + 14}
                                                        fill={isDropTarget ? "rgba(5,150,105,0.20)" : "rgba(16,185,129,0.11)"}
                                                        stroke="#10b981"
                                                        strokeWidth={isDropTarget ? "3" : "2.4"}
                                                        strokeDasharray="6 3"
                                                    />
                                                    <rect
                                                        x="-54"
                                                        y={-(node.size + 39)}
                                                        width="108"
                                                        height="20"
                                                        rx="10"
                                                        fill="#059669"
                                                    />
                                                    <text
                                                        y={-(node.size + 25.5)}
                                                        textAnchor="middle"
                                                        fontSize="10"
                                                        fontWeight="700"
                                                        fill="#ffffff"
                                                    >
                                                        {isDropTarget
                                                            ? dropActionLabel || "Drop here"
                                                            : moveSelectionType === "group"
                                                            ? "Join here"
                                                            : "Move here"}
                                                    </text>
                                                </g>
                                            )}

                                            {isCheckedForMove && (
                                                <circle
                                                    r={node.size + 7}
                                                    fill="none"
                                                    stroke="#10b981"
                                                    strokeWidth="2.5"
                                                    strokeDasharray="4 3"
                                                    pointerEvents="none"
                                                />
                                            )}

                                            {node.health === "conflict" && (
                                                <circle
                                                    className="vis-pulse-ring"
                                                    r={node.size + 6}
                                                    fill="none"
                                                    stroke="#dc2626"
                                                    strokeWidth="2"
                                                />
                                            )}

                                            {node.type === "episode" && (
                                                <>
                                                    <circle
                                                        r={node.size}
                                                        fill={isSelected ? pal.epSelected : pal.epFill}
                                                        stroke={isSelected ? pal.selectedStroke : node.health === "conflict" ? "#dc2626" : node.health === "weak" ? "#d97706" : pal.epStroke}
                                                        strokeWidth={isSelected ? 3.2 : 2.4}
                                                    />
                                                    <text y="-2" textAnchor="middle" className="vis-node-count">
                                                        {node.obs_count}
                                                    </text>
                                                    <text y="11" textAnchor="middle" className="vis-node-sub">
                                                        {isExpanded ? "open" : "notes"}
                                                    </text>
                                                    <text y={node.size + 16} textAnchor="middle" className="vis-node-label">
                                                        {node.short_label}
                                                    </text>
                                                </>
                                            )}

                                            {node.type === "candidate" && (
                                                <>
                                                    <circle
                                                        r={node.size}
                                                        fill={isSelected ? pal.candSelected : pal.candFill}
                                                        stroke={isSelected ? pal.selectedStroke : node.health === "weak" ? "#d97706" : pal.candStroke}
                                                        strokeWidth={isSelected ? 2.8 : 2}
                                                        strokeDasharray="5 4"
                                                    />
                                                    <text y="4" textAnchor="middle" className="vis-node-count-sm">
                                                        {node.progress}
                                                    </text>
                                                    <text y={node.size + 16} textAnchor="middle" className="vis-node-label muted">
                                                        {node.short_label}
                                                    </text>
                                                </>
                                            )}

                                            {node.type === "stable" && (
                                                <>
                                                    <path
                                                        d={diamondPath(0, 0, node.size)}
                                                        fill={isSelected ? pal.stableSelected : node.pinned ? pal.stablePinnedFill : pal.stableFill}
                                                        stroke={isSelected ? pal.selectedStroke : node.health === "conflict" ? "#dc2626" : pal.stableStroke}
                                                        strokeWidth={isSelected ? 2.8 : 2}
                                                    />
                                                    <text y="4" textAnchor="middle" fontSize="11" fontWeight="800" fill={pal.stableText}>
                                                        {node.pinned ? "★" : "◆"}
                                                    </text>
                                                    <text y={node.size + 15} textAnchor="middle" className="vis-node-label stable">
                                                        {node.short_label}
                                                    </text>
                                                </>
                                            )}

                                            {node.type === "observation" && (
                                                <>
                                                    <circle
                                                        r={node.size}
                                                        fill={
                                                            node.status === "superseded"
                                                                ? pal.obsSupFill
                                                                : node.health === "conflict"
                                                                ? pal.obsConflictFill
                                                                : node.health === "weak"
                                                                ? pal.obsWeakFill
                                                                : node.health === "orphan"
                                                                ? pal.obsOrphanFill
                                                                : pal.obsFill
                                                        }
                                                        stroke={isSelected ? pal.selectedStroke : hm.color}
                                                        strokeWidth={isSelected ? 2.8 : 1.9}
                                                        strokeDasharray={node.status === "superseded" ? "3 2" : ""}
                                                    />
                                                    <text y={node.size + 12} textAnchor="middle" className="vis-obs-label">
                                                        {node.short_label.slice(0, 20)}
                                                    </text>
                                                </>
                                            )}

                                            {/* Alert indicator badge (hidden when move checkbox occupies corner) */}
                                            {!moveMode && (childBadgeColor || (node.type !== "episode" && node.type !== "candidate" && ["conflict", "weak", "orphan"].includes(node.health))) && (
                                                <g transform={`translate(${(node.size || 14) * 0.72},${-(node.size || 14) * 0.72})`}>
                                                    <circle
                                                        r="6.5"
                                                        fill={childBadgeColor || hm.color}
                                                        stroke="#fff"
                                                        strokeWidth="1.6"
                                                    />
                                                </g>
                                            )}

                                            {/* Select & Move checkbox / group pill directly on graph nodes */}
                                            {moveMode === "pick" && node.type === "observation" && (
                                                <g
                                                    transform={`translate(${(node.size || 12) * 0.85},${-(node.size || 12) * 0.85})`}
                                                    pointerEvents="none"
                                                >
                                                    <circle
                                                        r="8.5"
                                                        fill={isCheckedForMove ? "#059669" : pal.badgeBg}
                                                        stroke={isCheckedForMove ? "#ffffff" : "#059669"}
                                                        strokeWidth="1.8"
                                                    />
                                                    {isCheckedForMove && (
                                                        <text y="3.5" textAnchor="middle" fontSize="10" fontWeight="900" fill="#ffffff">
                                                            ✓
                                                        </text>
                                                    )}
                                                </g>
                                            )}
                                            {moveMode === "pick" && (node.type === "episode" || node.type === "candidate") && (
                                                <g
                                                    transform={`translate(0,${-(node.size + 18)})`}
                                                    style={{ cursor: "pointer" }}
                                                    onPointerDown={(ev) => {
                                                        ev.stopPropagation();
                                                        toggleNodeForMove(node);
                                                    }}
                                                >
                                                    <rect
                                                        x="-44"
                                                        y="-10"
                                                        width="88"
                                                        height="20"
                                                        rx="10"
                                                        fill={isCheckedForMove ? "#059669" : pal.badgeBg}
                                                        stroke={isCheckedForMove ? "#10b981" : "#64748b"}
                                                        strokeWidth="1.4"
                                                    />
                                                    <text
                                                        y="3.5"
                                                        textAnchor="middle"
                                                        fontSize="9.5"
                                                        fontWeight="700"
                                                        fill={isCheckedForMove ? "#ffffff" : (isDark ? "#e4e4e7" : "#334155")}
                                                    >
                                                        {isCheckedForMove ? "✓ Group" : "☐ Join group"}
                                                    </text>
                                                </g>
                                            )}
                                        </g>
                                    );
                                })}
                            </g>
                        </svg>
                    )}

                    {/* Floating in-graph Select & Move dock */}
                    {moveMode && (
                        <div className="vis-move-dock" onPointerDown={(ev) => ev.stopPropagation()}>
                            <div className="vis-move-dock-status">
                                {moveMode === "pick" ? (
                                    moveSelection.length === 0 ? (
                                        <span>
                                            <b>Step 1:</b> Click notes directly on the graph to select (click groups to expand, or click <em>Join group</em> to merge)
                                        </span>
                                    ) : (
                                        <span>
                                            <b>{moveSelection.length}</b>{" "}
                                            {moveSelectionType === "group"
                                                ? `group (${nodeMap[moveSelection[0]]?.short_label}) selected`
                                                : `note${moveSelection.length === 1 ? "" : "s"} selected`}
                                        </span>
                                    )
                                ) : (
                                    <span>
                                        <b>Step 2:</b> Click a glowing{" "}
                                        {moveSelectionType === "group" ? "group to join into" : "Episode / Waiting Group to move into"}
                                    </span>
                                )}
                            </div>
                            <div className="vis-move-dock-actions">
                                {moveMode === "pick" &&
                                    selectedNode &&
                                    (selectedNode.type === "episode" || selectedNode.type === "candidate") &&
                                    (selectedNode.related_observations?.length || 0) > 0 && (
                                        <button
                                            type="button"
                                            className="vis-btn-secondary"
                                            onClick={() => selectGroupNotesForMove(selectedNode)}
                                        >
                                            Select notes in {selectedNode.short_label}
                                        </button>
                                    )}
                                {moveMode === "pick" && moveSelection.length > 0 && (
                                    <>
                                        <button
                                            type="button"
                                            className="vis-btn-primary"
                                            disabled={busy || validMoveTargetIds.size === 0}
                                            onClick={() => setMoveMode("target")}
                                        >
                                            Pick Destination on Graph &rarr;
                                        </button>
                                        {moveSelectionType === "observation" &&
                                            moveSelection.some((id) => nodeMap[id]?.parent_id) && (
                                                <button
                                                    type="button"
                                                    className="vis-btn-secondary"
                                                    disabled={busy}
                                                    onClick={execBatchUnlink}
                                                >
                                                    Unlink
                                                </button>
                                            )}
                                        <button
                                            type="button"
                                            className="vis-btn-ghost"
                                            onClick={() => {
                                                setMoveSelection([]);
                                                setMoveSelectionType(null);
                                            }}
                                        >
                                            Clear
                                        </button>
                                    </>
                                )}
                                {moveMode === "target" && validMoveTargetIds.size > 0 && (
                                    <>
                                        <select
                                            className="vis-inline-move-select vis-dock-select"
                                            value={moveManualTarget}
                                            disabled={busy}
                                            onChange={(e) => {
                                                const v = e.target.value;
                                                setMoveManualTarget(v);
                                                if (v) execBatchMove(v);
                                            }}
                                        >
                                            <option value="">Or choose target…</option>
                                            {groupOptions
                                                .filter((g) => validMoveTargetIds.has(g.id))
                                                .map((g) => (
                                                    <option key={g.id} value={g.id}>
                                                        {TYPE_LABELS[g.type]}: {g.short_label}
                                                    </option>
                                                ))}
                                        </select>
                                        <button
                                            type="button"
                                            className="vis-btn-secondary"
                                            disabled={busy}
                                            onClick={() => setMoveMode("pick")}
                                        >
                                            &larr; Back
                                        </button>
                                    </>
                                )}
                                <button type="button" className="vis-btn-ghost" disabled={busy} onClick={exitMoveMode}>
                                    Cancel
                                </button>
                            </div>
                        </div>
                    )}

                    {/* Compact bottom-left Legend */}
                    <div className="vis-legend">
                        <span><i className="leg-ep" /> Episode</span>
                        <span><i className="leg-cand" /> Waiting</span>
                        <span><i className="leg-stable" /> Core Fact</span>
                        <span><i className="leg-obs" /> Note</span>
                        <span><i className="leg-line-conf" /> Conflict</span>
                        <span><i className="leg-line-weak" /> Weak</span>
                    </div>
                </div>

                {/* RIGHT INSPECTOR DRAWER */}
                <aside className="vis-inspector">
                    {reviewMode && flaggedItems.length > 0 && (
                        <div className="vis-review-banner">
                            <div>
                                <strong>Reviewing flagged item {reviewIndex + 1} of {flaggedItems.length}</strong>
                                <div className="vis-review-sub">{flaggedItems[reviewIndex]?.reason}</div>
                            </div>
                            <div className="vis-review-nav">
                                <button type="button" onClick={() => stepReview(-1)}>&larr; Prev</button>
                                <button type="button" onClick={() => stepReview(1)}>Next &rarr;</button>
                                <button type="button" className="close" onClick={() => setReviewMode(false)}>Done</button>
                            </div>
                        </div>
                    )}

                    {!selectedNode && !selectedEdge ? (
                        <div className="vis-inspector-empty">
                            <div className="empty-symbol">i</div>
                            <h3>Click any shape or line</h3>
                            <p>Click a group to expand its notes, join two groups, or move notes. You can also drag a note onto any episode or waiting group to move it, or drag one group onto another to join them.</p>
                            {flaggedItems.length > 0 && (
                                <div className="vis-flagged-preview">
                                    <span className="card-label">NEEDS ATTENTION ({flaggedItems.length})</span>
                                    {flaggedItems.slice(0, 6).map((fi) => (
                                        <button
                                            key={fi.id}
                                            type="button"
                                            className="vis-flagged-item"
                                            onClick={() => focusNode(fi.id)}
                                        >
                                            <span
                                                className="vis-lens-dot"
                                                style={{ background: HEALTH_META[fi.health]?.color }}
                                            />
                                            <span className="vis-flagged-text">
                                                <b>{fi.label}</b>
                                                <small>{fi.reason}</small>
                                            </span>
                                        </button>
                                    ))}
                                </div>
                            )}
                        </div>
                    ) : selectedNode ? (
                        <div className="vis-inspector-body">
                            <div className="vis-insp-top">
                                <span className="vis-type-pill">{TYPE_LABELS[selectedNode.type]}</span>
                                <span
                                    className="vis-health-pill"
                                    style={{
                                        color: HEALTH_META[selectedNode.health]?.color,
                                        background: HEALTH_META[selectedNode.health]?.soft,
                                        borderColor: HEALTH_META[selectedNode.health]?.border,
                                    }}
                                >
                                    {HEALTH_META[selectedNode.health]?.label}
                                </span>
                            </div>

                            <h3>{selectedNode.label}</h3>

                            {selectedNode.flags?.length > 0 && (
                                <div className="vis-flag-list">
                                    {selectedNode.flags.map((f, idx) => (
                                        <div
                                            key={idx}
                                            className="vis-flag-card"
                                            style={{
                                                background: HEALTH_META[f.kind]?.soft,
                                                borderColor: HEALTH_META[f.kind]?.border,
                                                color: HEALTH_META[f.kind]?.color,
                                            }}
                                        >
                                            {f.message}
                                        </div>
                                    ))}
                                </div>
                            )}

                            {/* EPISODE INSPECTOR */}
                            {selectedNode.type === "episode" && (
                                <>
                                    {selectedNode.summary && <p className="vis-summary">{selectedNode.summary}</p>}
                                    <div className="vis-meta-grid">
                                        <div>
                                            <span className="card-label">ACTIVE PEOPLE &amp; ITEMS</span>
                                            <div className="vis-tag-row">
                                                {selectedNode.participants?.length
                                                    ? selectedNode.participants.map((p) => <span key={p} className="vis-tag">{p}</span>)
                                                    : <span className="vis-muted">None listed</span>}
                                            </div>
                                        </div>
                                        {selectedNode.past_participants?.length > 0 && (
                                            <div>
                                                <span className="card-label">PAST / REMOVED</span>
                                                <div className="vis-tag-row">
                                                    {selectedNode.past_participants.map((p) => (
                                                        <span key={p} className="vis-tag removed">{p}</span>
                                                    ))}
                                                </div>
                                            </div>
                                        )}
                                    </div>

                                    <div className="vis-action-block">
                                        {groupOptions.filter((g) => g.id !== selectedNode.id).length > 0 && (
                                            <button
                                                type="button"
                                                className="vis-btn-primary"
                                                disabled={busy}
                                                onClick={() => startSelectAndMove(selectedNode)}
                                            >
                                                Join on Graph &rarr;
                                            </button>
                                        )}

                                        <button
                                            type="button"
                                            className="vis-btn-secondary"
                                            onClick={() =>
                                                setExpandedIds((prev) => {
                                                    const next = new Set(prev);
                                                    if (next.has(selectedNode.id)) next.delete(selectedNode.id);
                                                    else next.add(selectedNode.id);
                                                    return next;
                                                })
                                            }
                                        >
                                            {effectiveExpanded.has(selectedNode.id) ? "Collapse Notes" : `Expand ${selectedNode.obs_count} Notes`}
                                        </button>

                                        {confirmAction?.kind === "flush_ep" && confirmAction.targetId === selectedNode.id ? (
                                            <div className="vis-confirm-box">
                                                <p>Remove <b>{selectedNode.short_label}</b>?</p>
                                                <div className="vis-confirm-actions">
                                                    <button type="button" className="vis-btn-secondary" disabled={busy} onClick={() => execFlushEpisode(selectedNode.id, false)}>
                                                        Keep notes
                                                    </button>
                                                    <button type="button" className="vis-btn-danger" disabled={busy} onClick={() => execFlushEpisode(selectedNode.id, true)}>
                                                        Flush notes too
                                                    </button>
                                                    <button type="button" className="vis-btn-ghost" onClick={() => setConfirmAction(null)}>Cancel</button>
                                                </div>
                                            </div>
                                        ) : (
                                            <button
                                                type="button"
                                                className="vis-btn-danger-outline"
                                                onClick={() => setConfirmAction({ kind: "flush_ep", targetId: selectedNode.id })}
                                            >
                                                Flush Episode…
                                            </button>
                                        )}
                                    </div>

                                    {groupOptions.filter((g) => g.id !== selectedNode.id).length > 0 && (
                                        <div className="vis-merge-section">
                                            <span className="card-label">JOIN WITH ANOTHER GROUP</span>
                                            <div className="vis-inline-row">
                                                <select
                                                    value={mergeTargetId}
                                                    onChange={(e) => setMergeTargetId(e.target.value)}
                                                >
                                                    <option value="">Choose episode or waiting group…</option>
                                                    {episodeOptions.filter((e) => e.id !== selectedNode.id).length > 0 && (
                                                        <optgroup label="Episodes">
                                                            {episodeOptions
                                                                .filter((e) => e.id !== selectedNode.id)
                                                                .map((e) => (
                                                                    <option key={e.id} value={e.id}>
                                                                        {e.short_label} ({e.obs_count} notes)
                                                                    </option>
                                                                ))}
                                                        </optgroup>
                                                    )}
                                                    {candidateOptions.length > 0 && (
                                                        <optgroup label="Waiting Groups">
                                                            {candidateOptions.map((c) => (
                                                                <option key={c.id} value={c.id}>
                                                                    {c.short_label} ({c.progress})
                                                                </option>
                                                            ))}
                                                        </optgroup>
                                                    )}
                                                </select>
                                                <button
                                                    type="button"
                                                    className="vis-btn-primary"
                                                    disabled={!mergeTargetId || busy}
                                                    onClick={() => execMergeGroups(selectedNode.id, mergeTargetId)}
                                                >
                                                    Join
                                                </button>
                                            </div>
                                        </div>
                                    )}

                                    {selectedNode.related_observations?.length > 0 && (
                                        <div className="vis-sublist">
                                            <span className="card-label">LINKED NOTES ({selectedNode.related_observations.length})</span>
                                            {selectedNode.related_observations.map((oid) => {
                                                const on = nodeMap[oid];
                                                if (!on) return null;
                                                const otherGroups = groupOptions.filter((g) => g.id !== selectedNode.id);
                                                return (
                                                    <div key={oid} className="vis-mini-row-wrap">
                                                        <button type="button" className="vis-mini-row" onClick={() => focusNode(oid)}>
                                                            <span className="vis-lens-dot" style={{ background: HEALTH_META[on.health]?.color }} />
                                                            <span className={on.status === "superseded" ? "vis-strike" : ""}>{on.label}</span>
                                                        </button>
                                                        <div className="vis-mini-actions">
                                                            {otherGroups.length > 0 && (
                                                                <select
                                                                    className="vis-inline-move-select"
                                                                    value=""
                                                                    disabled={busy}
                                                                    title="Move this note to another group"
                                                                    onChange={(e) => {
                                                                        if (e.target.value) execMoveObs(oid, e.target.value);
                                                                    }}
                                                                >
                                                                    <option value="">Move…</option>
                                                                    {otherGroups.map((g) => (
                                                                        <option key={g.id} value={g.id}>
                                                                            {g.short_label}
                                                                        </option>
                                                                    ))}
                                                                </select>
                                                            )}
                                                            <button
                                                                type="button"
                                                                className="vis-mini-action-btn"
                                                                disabled={busy}
                                                                title="Unlink note from this episode"
                                                                onClick={() => execDetachObs(oid)}
                                                            >
                                                                ×
                                                            </button>
                                                        </div>
                                                    </div>
                                                );
                                            })}
                                        </div>
                                    )}
                                </>
                            )}

                            {/* CANDIDATE INSPECTOR */}
                            {selectedNode.type === "candidate" && (
                                <>
                                    <p className="vis-summary">
                                        Waiting group ({selectedNode.progress} notes collected before becoming a permanent episode).
                                    </p>
                                    {selectedNode.summary && <p className="vis-quote">"{selectedNode.summary}"</p>}

                                    <div className="vis-action-block">
                                        {(selectedNode.related_observations?.length || 0) >= 3 && (
                                            <button
                                                type="button"
                                                className="vis-btn-primary"
                                                disabled={busy}
                                                onClick={() => execPromoteCandidate(selectedNode.id)}
                                            >
                                                Promote to Episode
                                            </button>
                                        )}

                                        {groupOptions.filter((g) => g.id !== selectedNode.id).length > 0 && (
                                            <button
                                                type="button"
                                                className="vis-btn-secondary"
                                                disabled={busy}
                                                onClick={() => startSelectAndMove(selectedNode)}
                                            >
                                                Join on Graph &rarr;
                                            </button>
                                        )}

                                        <button
                                            type="button"
                                            className="vis-btn-secondary"
                                            onClick={() =>
                                                setExpandedIds((prev) => {
                                                    const next = new Set(prev);
                                                    if (next.has(selectedNode.id)) next.delete(selectedNode.id);
                                                    else next.add(selectedNode.id);
                                                    return next;
                                                })
                                            }
                                        >
                                            {effectiveExpanded.has(selectedNode.id)
                                                ? "Collapse Notes"
                                                : `Expand ${selectedNode.related_observations?.length || 0} Notes`}
                                        </button>

                                        {confirmAction?.kind === "flush_cand" && confirmAction.targetId === selectedNode.id ? (
                                            <div className="vis-confirm-box">
                                                <p>Flush waiting group <b>{selectedNode.short_label}</b>?</p>
                                                <div className="vis-confirm-actions">
                                                    <button type="button" className="vis-btn-secondary" disabled={busy} onClick={() => execFlushCandidate(selectedNode.id, false)}>
                                                        Keep notes
                                                    </button>
                                                    <button type="button" className="vis-btn-danger" disabled={busy} onClick={() => execFlushCandidate(selectedNode.id, true)}>
                                                        Flush group &amp; notes
                                                    </button>
                                                    <button type="button" className="vis-btn-ghost" onClick={() => setConfirmAction(null)}>Cancel</button>
                                                </div>
                                            </div>
                                        ) : (
                                            <button
                                                type="button"
                                                className="vis-btn-danger-outline"
                                                onClick={() => setConfirmAction({ kind: "flush_cand", targetId: selectedNode.id })}
                                            >
                                                Flush Waiting Group…
                                            </button>
                                        )}
                                    </div>

                                    {groupOptions.filter((g) => g.id !== selectedNode.id).length > 0 && (
                                        <div className="vis-merge-section">
                                            <span className="card-label">JOIN WITH ANOTHER GROUP</span>
                                            <div className="vis-inline-row">
                                                <select
                                                    value={mergeTargetId}
                                                    onChange={(e) => setMergeTargetId(e.target.value)}
                                                >
                                                    <option value="">Choose episode or waiting group…</option>
                                                    {episodeOptions.length > 0 && (
                                                        <optgroup label="Episodes">
                                                            {episodeOptions.map((e) => (
                                                                <option key={e.id} value={e.id}>
                                                                    {e.short_label} ({e.obs_count} notes)
                                                                </option>
                                                            ))}
                                                        </optgroup>
                                                    )}
                                                    {candidateOptions.filter((c) => c.id !== selectedNode.id).length > 0 && (
                                                        <optgroup label="Waiting Groups">
                                                            {candidateOptions
                                                                .filter((c) => c.id !== selectedNode.id)
                                                                .map((c) => (
                                                                    <option key={c.id} value={c.id}>
                                                                        {c.short_label} ({c.progress})
                                                                    </option>
                                                                ))}
                                                        </optgroup>
                                                    )}
                                                </select>
                                                <button
                                                    type="button"
                                                    className="vis-btn-primary"
                                                    disabled={!mergeTargetId || busy}
                                                    onClick={() => execMergeGroups(selectedNode.id, mergeTargetId)}
                                                >
                                                    Join
                                                </button>
                                            </div>
                                        </div>
                                    )}

                                    {selectedNode.related_observations?.length > 0 && (
                                        <div className="vis-sublist">
                                            <span className="card-label">NOTES INSIDE ({selectedNode.related_observations.length})</span>
                                            {selectedNode.related_observations.map((oid) => {
                                                const on = nodeMap[oid];
                                                if (!on) return null;
                                                const otherGroups = groupOptions.filter((g) => g.id !== selectedNode.id);
                                                return (
                                                    <div key={oid} className="vis-mini-row-wrap">
                                                        <button type="button" className="vis-mini-row" onClick={() => focusNode(oid)}>
                                                            <span className="vis-lens-dot" style={{ background: HEALTH_META[on.health]?.color }} />
                                                            <span>{on.label}</span>
                                                        </button>
                                                        <div className="vis-mini-actions">
                                                            {otherGroups.length > 0 && (
                                                                <select
                                                                    className="vis-inline-move-select"
                                                                    value=""
                                                                    disabled={busy}
                                                                    title="Move this note to another group"
                                                                    onChange={(e) => {
                                                                        if (e.target.value) execMoveObs(oid, e.target.value);
                                                                    }}
                                                                >
                                                                    <option value="">Move…</option>
                                                                    {otherGroups.map((g) => (
                                                                        <option key={g.id} value={g.id}>
                                                                            {g.short_label}
                                                                        </option>
                                                                    ))}
                                                                </select>
                                                            )}
                                                            <button
                                                                type="button"
                                                                className="vis-mini-action-btn"
                                                                disabled={busy}
                                                                title="Unlink note from this waiting group"
                                                                onClick={() => execDetachObs(oid)}
                                                            >
                                                                ×
                                                            </button>
                                                        </div>
                                                    </div>
                                                );
                                            })}
                                        </div>
                                    )}
                                </>
                            )}

                            {/* OBSERVATION INSPECTOR */}
                            {selectedNode.type === "observation" && (
                                <>
                                    <p className="vis-quote">"{selectedNode.text}"</p>
                                    <div className="vis-tag-row">
                                        {selectedNode.intent && <span className="vis-tag">Type: {selectedNode.intent}</span>}
                                        {selectedNode.attribute && <span className="vis-tag">Field: {selectedNode.attribute}</span>}
                                        <span className="vis-tag">Status: {selectedNode.status}</span>
                                    </div>

                                    <div className="vis-action-block">
                                        {groupOptions.filter((g) => g.id !== selectedNode.parent_id).length > 0 && (
                                            <>
                                                <button
                                                    type="button"
                                                    className="vis-btn-primary"
                                                    disabled={busy}
                                                    onClick={() => startSelectAndMove(selectedNode)}
                                                >
                                                    Select &amp; Move on Graph &rarr;
                                                </button>
                                                <div className="vis-inline-row">
                                                    <select
                                                        value={moveTargetId}
                                                        onChange={(e) => setMoveTargetId(e.target.value)}
                                                    >
                                                        <option value="">Move to group…</option>
                                                        {episodeOptions.filter((e) => e.id !== selectedNode.parent_id).length > 0 && (
                                                            <optgroup label="Episodes">
                                                                {episodeOptions
                                                                    .filter((e) => e.id !== selectedNode.parent_id)
                                                                    .map((e) => (
                                                                        <option key={e.id} value={e.id}>
                                                                            {e.short_label} ({e.obs_count} notes)
                                                                        </option>
                                                                    ))}
                                                            </optgroup>
                                                        )}
                                                        {candidateOptions.filter((c) => c.id !== selectedNode.parent_id).length > 0 && (
                                                            <optgroup label="Waiting Groups">
                                                                {candidateOptions
                                                                    .filter((c) => c.id !== selectedNode.parent_id)
                                                                    .map((c) => (
                                                                        <option key={c.id} value={c.id}>
                                                                            {c.short_label} ({c.progress})
                                                                        </option>
                                                                    ))}
                                                            </optgroup>
                                                        )}
                                                    </select>
                                                    <button
                                                        type="button"
                                                        className="vis-btn-primary"
                                                        disabled={!moveTargetId || busy}
                                                        onClick={() => execMoveObs(selectedNode.id, moveTargetId)}
                                                    >
                                                        Move
                                                    </button>
                                                </div>
                                            </>
                                        )}

                                        {selectedNode.parent_id && (
                                            <button
                                                type="button"
                                                className="vis-btn-secondary"
                                                disabled={busy}
                                                onClick={() => execDetachObs(selectedNode.id)}
                                            >
                                                Unlink from {nodeMap[selectedNode.parent_id]?.short_label || selectedNode.parent_id}
                                            </button>
                                        )}

                                        {confirmAction?.kind === "delete_obs" && confirmAction.targetId === selectedNode.id ? (
                                            <div className="vis-confirm-box">
                                                <p><b>Before you flush this note:</b></p>
                                                <ul className="vis-impact-list">
                                                    {confirmAction.impact?.episodes_affected?.map((ep) => (
                                                        <li key={ep.episode_id}>
                                                            Removed from <b>{ep.title}</b>{ep.would_empty ? " (will become empty)" : ""}
                                                        </li>
                                                    ))}
                                                    {confirmAction.impact?.candidates_affected?.map((c) => (
                                                        <li key={c.candidate_id}>
                                                            Removed from waiting group <b>{c.title}</b>{c.would_empty ? " (will be cleared)" : ""}
                                                        </li>
                                                    ))}
                                                    {confirmAction.impact?.stable_memory_affected?.filter((s) => s.will_remove).map((s) => (
                                                        <li key={s.id}>Also removes auto-saved fact: "{s.text}"</li>
                                                    ))}
                                                    {!confirmAction.impact?.episodes_affected?.length &&
                                                        !confirmAction.impact?.candidates_affected?.length &&
                                                        !confirmAction.impact?.stable_memory_affected?.filter((s) => s.will_remove).length && (
                                                            <li>Only removes this note — nothing else is affected.</li>
                                                        )}
                                                </ul>
                                                <div className="vis-confirm-actions">
                                                    <button type="button" className="vis-btn-danger" disabled={busy} onClick={() => execDeleteObs(selectedNode.id)}>
                                                        Flush Permanently
                                                    </button>
                                                    <button type="button" className="vis-btn-ghost" onClick={() => setConfirmAction(null)}>Cancel</button>
                                                </div>
                                            </div>
                                        ) : (
                                            <button
                                                type="button"
                                                className="vis-btn-danger-outline"
                                                disabled={busy}
                                                onClick={() => previewDeleteObs(selectedNode.id)}
                                            >
                                                Flush Note…
                                            </button>
                                        )}
                                    </div>
                                </>
                            )}

                            {/* STABLE FACT INSPECTOR */}
                            {selectedNode.type === "stable" && (
                                <>
                                    <p className="vis-quote">"{selectedNode.text}"</p>
                                    <div className="vis-tag-row">
                                        <span className="vis-tag">{selectedNode.category}</span>
                                        {selectedNode.relation_type && <span className="vis-tag">{selectedNode.relation_type}</span>}
                                        <span className="vis-tag">{selectedNode.pinned ? "Pinned by you" : "Auto-learned"}</span>
                                        <span className="vis-tag">Seen {selectedNode.confirmations}x</span>
                                    </div>
                                    <div className="vis-action-block">
                                        <button
                                            type="button"
                                            className="vis-btn-danger-outline"
                                            disabled={busy}
                                            onClick={() => execForgetStable(selectedNode.id)}
                                        >
                                            Forget Core Fact
                                        </button>
                                    </div>
                                    {selectedNode.source_obs_ids?.length > 0 && (
                                        <div className="vis-sublist">
                                            <span className="card-label">BACKED BY NOTES</span>
                                            {selectedNode.source_obs_ids.map((oid) =>
                                                nodeMap[oid] ? (
                                                    <button key={oid} type="button" className="vis-mini-row" onClick={() => focusNode(oid)}>
                                                        <span>{nodeMap[oid].label}</span>
                                                    </button>
                                                ) : null
                                            )}
                                        </div>
                                    )}
                                </>
                            )}

                            {/* TECHNICAL DETAILS (abstracted cleanly under More info) */}
                            <details className="vis-dev-details">
                                <summary>More info &amp; technical details</summary>
                                <div className="vis-dev-body">
                                    <div><b>ID:</b> <code>{selectedNode.id}</code></div>
                                    {selectedNode.timestamp && <div><b>Timestamp:</b> {selectedNode.timestamp}</div>}
                                    {selectedNode.created_at && <div><b>Created:</b> {selectedNode.created_at}</div>}
                                    {selectedNode.last_updated && <div><b>Updated:</b> {selectedNode.last_updated}</div>}
                                    {selectedNode.confidence != null && <div><b>Confidence:</b> {Number(selectedNode.confidence).toFixed(2)}</div>}
                                    {selectedNode.metadata?.coherence_score != null && (
                                        <div><b>Coherence:</b> {Number(selectedNode.metadata.coherence_score).toFixed(3)}</div>
                                    )}
                                    {selectedNode.last_audn_action && (
                                        <div><b>AUDN:</b> {selectedNode.last_audn_action} — {selectedNode.last_audn_reason}</div>
                                    )}
                                    {selectedNode.topics?.length > 0 && (
                                        <div><b>Topics:</b> {selectedNode.topics.join(", ")}</div>
                                    )}
                                    {selectedNode.logs?.length > 0 && (
                                        <div style={{ marginTop: 6 }}>
                                            <b>Decision Log:</b>
                                            {selectedNode.logs.map((lg, i) => (
                                                <div key={i} className="vis-log-line">
                                                    <code>{lg.decision}</code> {lg.final_score != null ? `(${Number(lg.final_score).toFixed(3)})` : ""} — {lg.reason}
                                                </div>
                                            ))}
                                        </div>
                                    )}
                                </div>
                            </details>
                        </div>
                    ) : (
                        <div className="vis-inspector-body">
                            <div className="vis-insp-top">
                                <span className="vis-type-pill">Link</span>
                                <span
                                    className="vis-health-pill"
                                    style={{
                                        color: HEALTH_META[selectedEdge.health]?.color,
                                        background: HEALTH_META[selectedEdge.health]?.soft,
                                        borderColor: HEALTH_META[selectedEdge.health]?.border,
                                    }}
                                >
                                    {HEALTH_META[selectedEdge.health]?.label}
                                </span>
                            </div>
                            <h3>
                                {selectedEdge.type === "conflict"
                                    ? "Possible Conflict"
                                    : selectedEdge.type === "supersedes"
                                    ? "Replaced by Newer Update"
                                    : selectedEdge.type === "relates_to"
                                    ? "Related Episodes"
                                    : "Why These Are Linked"}
                            </h3>
                            <p className="vis-summary">{selectedEdge.label}</p>
                            <div className="vis-sublist">
                                <span className="card-label">CONNECTED ITEMS</span>
                                {[selectedEdge.source, selectedEdge.target].map((id) => {
                                    const n = nodeMap[id];
                                    if (!n) return null;
                                    return (
                                        <button key={id} type="button" className="vis-mini-row" onClick={() => focusNode(id)}>
                                            <span className="vis-lens-dot" style={{ background: HEALTH_META[n.health]?.color }} />
                                            <span><b>{TYPE_LABELS[n.type]}:</b> {n.label}</span>
                                        </button>
                                    );
                                })}
                            </div>

                            <details className="vis-dev-details">
                                <summary>More info &amp; technical details</summary>
                                <div className="vis-dev-body">
                                    <div><b>Edge type:</b> <code>{selectedEdge.type}</code></div>
                                    {selectedEdge.technical?.final_score != null && (
                                        <div><b>Score:</b> {Number(selectedEdge.technical.final_score).toFixed(4)}</div>
                                    )}
                                    {selectedEdge.technical?.dense_sim != null && (
                                        <div><b>Semantic sim:</b> {Number(selectedEdge.technical.dense_sim).toFixed(4)}</div>
                                    )}
                                    {selectedEdge.technical?.entity_jaccard != null && (
                                        <div><b>Entity overlap:</b> {Number(selectedEdge.technical.entity_jaccard).toFixed(3)}</div>
                                    )}
                                    {selectedEdge.technical?.topic_jaccard != null && (
                                        <div><b>Topic overlap:</b> {Number(selectedEdge.technical.topic_jaccard).toFixed(3)}</div>
                                    )}
                                    {selectedEdge.technical?.reason && (
                                        <div className="vis-log-line">{selectedEdge.technical.reason}</div>
                                    )}
                                </div>
                            </details>
                        </div>
                    )}
                </aside>
            </div>

            {hoverInfo && (
                <div
                    className="vis-tooltip"
                    style={{
                        left: Math.min(window.innerWidth - 290, hoverInfo.x + 14),
                        top: Math.max(12, hoverInfo.y + 14),
                    }}
                >
                    <div className="vis-tooltip-title">
                        <span className="vis-lens-dot" style={{ background: HEALTH_META[hoverInfo.health]?.color || "#059669" }} />
                        {hoverInfo.title}
                    </div>
                    <div className="vis-tooltip-body">{hoverInfo.body}</div>
                </div>
            )}
        </section>
    );
}

export default Visualiser;
