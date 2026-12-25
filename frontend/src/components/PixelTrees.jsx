import { useEffect, useRef } from "react";

// 3 large, detailed-yet-clean pixel-art tree blueprints.
// 'B' = trunk/branch, '1' = deep leaf shadow, '2' = primary leaf tone, '3' = sunlit leaf highlight, '.' = empty
const TREE_SPECIES = [
    {
        name: "maple",
        grid: [
            ".........23332..........",
            ".......223332221........",
            ".....2332222221112......",
            "....232221222111123.....",
            "..23322211B211112232....",
            ".232222111B1111122221...",
            ".22211111BB1111111221...",
            "..111122B1BB12211111....",
            "....1123BB.BB22111......",
            "......11.B.B.B11........",
            "....2322.BB.BB.221......",
            "...22211..BBB..1111.....",
            "....111...BBB...11......",
            "..........BBB...........",
            "..........BBB...........",
            ".........BBBBB..........",
            "........BB.B.BB.........",
            ".......B...B...B........",
        ],
        light: { B: "#4c2f24", 1: "#a62922", 2: "#d94f30", 3: "#f09342" },
        dark: { B: "#5a3a2e", 1: "#b9332a", 2: "#eb653d", 3: "#f7b357" },
    },
    {
        name: "oak",
        grid: [
            "........233332..........",
            "......2333222211........",
            "....23322222221111......",
            "...2322221112211111.....",
            "..232221111111111122....",
            "..22221111B1111112221...",
            ".22211111BB1111111111...",
            ".11111111BB1BB1111111...",
            "..111111..BBB..11111....",
            "...111....BBB...111.....",
            "..........BBB...........",
            "..........BBB...........",
            "..........BBB...........",
            ".........BBBB...........",
            ".........BBBB...........",
            "........BBBBBB..........",
            ".......BB.BB.BB.........",
        ],
        light: { B: "#3a2e25", 1: "#1b4b36", 2: "#347d58", 3: "#8fb995" },
        dark: { B: "#4a3b30", 1: "#1e5940", 2: "#36946b", 3: "#8ad9af" },
    },
    {
        name: "golden",
        grid: [
            "..........332...........",
            "........2333221.........",
            ".......232222111........",
            "......23221221112.......",
            "....2332211B211223......",
            "...23222111B1112221.....",
            "...2221111BB1111111.....",
            "....11122B.BB21111......",
            ".....1232..B.2211.......",
            "....23221..BB.111.......",
            "....2211...BB..11.......",
            ".....11....BB...........",
            "..........BBB...........",
            "..........BBB...........",
            "..........BBB...........",
            ".........BBBBB..........",
            "........BB.B.BB.........",
        ],
        light: { B: "#473326", 1: "#9e4b20", 2: "#d8852b", 3: "#f0c368" },
        dark: { B: "#574031", 1: "#b55926", 2: "#e89838", 3: "#f7d47c" },
    },
];

function rand(min, max) {
    return min + Math.random() * (max - min);
}

function measureBounds(vw, vh) {
    const navEl = document.querySelector(".app-nav");
    const footerEl = document.querySelector(".app-footer");
    const topSafe = (navEl ? navEl.getBoundingClientRect().bottom : 112) + 20;
    const bottomSafe = (footerEl ? footerEl.getBoundingClientRect().top : vh - 40) - 18;

    // Measure actual central workspace width so trees NEVER touch content cards
    const candidate =
        document.querySelector(".chat-workspace-grid") ||
        document.querySelector(".vis-workspace") ||
        document.querySelector(".tut-layout") ||
        document.querySelector(".page-header") ||
        document.querySelector(".main-content > *");

    let cardLeft = vw * 0.14;
    let cardRight = vw * 0.86;
    if (candidate) {
        const r = candidate.getBoundingClientRect();
        if (r.width > 200 && r.width < vw - 120) {
            cardLeft = Math.max(0, r.left);
            cardRight = Math.min(vw, r.right);
        }
    }
    const leftGutter = cardLeft;
    const rightGutter = vw - cardRight;
    return {
        topSafe,
        bottomSafe,
        cardLeft,
        cardRight,
        leftGutter,
        rightGutter,
    };
}

function buildTreeSlot(index, existing, vw, vh) {
    const bounds = measureBounds(vw, vh);
    const side = index % 2 === 0 ? "left" : "right";
    const gutterW = side === "left" ? bounds.leftGutter : bounds.rightGutter;

    const speciesIdx = (index + Math.floor(Math.random() * TREE_SPECIES.length)) % TREE_SPECIES.length;
    const species = TREE_SPECIES[speciesIdx];
    const rows = species.grid.length;
    const cols = species.grid[0].length;

    // Big, legible pixel scale fitted comfortably inside the open border gutter
    const maxPxByWidth = Math.floor((gutterW - 22) / cols);
    const availH = Math.max(180, bounds.bottomSafe - bounds.topSafe);
    const maxPxByHeight = Math.floor((availH * 0.42) / rows);
    const px = Math.max(3, Math.min(6, maxPxByWidth, maxPxByHeight));

    const treeW = cols * px;
    const treeH = rows * px;

    const x =
        side === "left"
            ? Math.max(treeW / 2 + 8, bounds.leftGutter / 2)
            : Math.min(vw - treeW / 2 - 8, bounds.cardRight + bounds.rightGutter / 2);

    // Strictly guarantee crown top >= topSafe and soil bottom <= bottomSafe (zero cutoff!)
    const minY = bounds.topSafe + treeH + 14;
    const maxY = bounds.bottomSafe - 8;
    const halfBand = index < 2 ? [0.58, 0.96] : [0.05, 0.46];
    let y = rand(
        Math.min(maxY, minY + (maxY - minY) * halfBand[0]),
        Math.max(minY, minY + (maxY - minY) * halfBand[1])
    );
    y = Math.max(minY, Math.min(maxY, y));

    // Prevent vertical overlap on same side
    const sibling = existing.find((t, i) => i !== index && t.side === side);
    if (sibling && Math.abs(sibling.y - y) < treeH + 34) {
        y = sibling.y > (minY + maxY) / 2 ? Math.max(minY, minY + 8) : Math.min(maxY, maxY - 8);
    }

    // Pre-assign random bloom/fall order to every leaf cell
    const leafMeta = {};
    const trunkRows = [];
    for (let r = 0; r < rows; r++) {
        let hasTrunk = false;
        for (let c = 0; c < cols; c++) {
            const ch = species.grid[r][c];
            if (ch === "B") hasTrunk = true;
            if (ch === "1" || ch === "2" || ch === "3") {
                const distFromCenter = Math.hypot(c - cols / 2, r - rows * 0.42);
                const bloomOrder = Math.min(1, Math.max(0, (distFromCenter / 12) * 0.65 + Math.random() * 0.35));
                const fallOrder = Math.random();
                leafMeta[`${r},${c}`] = { bloomOrder, fallOrder, dropped: false };
            }
        }
        if (hasTrunk) trunkRows.push(r);
    }

    return {
        side,
        x,
        y,
        px,
        speciesIdx,
        treeW,
        treeH,
        leafMeta,
        trunkRows,
        phase: index === 0 ? "alive" : index === 1 ? "bloom" : "sprout",
        timer: index === 0 ? 3.5 : 0,
        sproutDur: rand(1.8, 2.6),
        bloomDur: rand(2.8, 4.0),
        aliveDur: rand(9.0, 14.5),
        fallDur: rand(4.5, 6.2),
        dieDur: rand(2.2, 3.0),
        restDur: rand(1.5, 2.6),
        ambientLeafTimer: rand(1.8, 4.0),
        swaySeed: Math.random() * Math.PI * 2,
        fallingLeaves: [],
        fallenPile: [],
        hidden: gutterW < cols * 3 + 18 || maxY < minY - 4,
    };
}

function PixelTrees({ theme = "light" }) {
    const canvasRef = useRef(null);
    const themeRef = useRef(theme);

    useEffect(() => {
        themeRef.current = theme;
    }, [theme]);

    useEffect(() => {
        const canvas = canvasRef.current;
        if (!canvas) return;
        const ctx = canvas.getContext("2d");
        if (!ctx) return;

        const prefersReduced =
            typeof window.matchMedia === "function" &&
            window.matchMedia("(prefers-reduced-motion: reduce)").matches;

        let vw = window.innerWidth;
        let vh = window.innerHeight;
        let dpr = Math.min(window.devicePixelRatio || 1, 2);

        const resize = () => {
            vw = window.innerWidth;
            vh = window.innerHeight;
            dpr = Math.min(window.devicePixelRatio || 1, 2);
            canvas.width = Math.floor(vw * dpr);
            canvas.height = Math.floor(vh * dpr);
            ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
            ctx.imageSmoothingEnabled = false;
        };
        resize();

        // Only 3–4 bigger, intentional trees total (2 left, 2 right on tall/wide screens)
        const desiredCount = vh >= 680 ? 4 : 2;
        const trees = [];
        for (let i = 0; i < desiredCount; i++) {
            const slot = buildTreeSlot(i, trees, vw, vh);
            if (prefersReduced) {
                slot.phase = "alive";
            }
            trees.push(slot);
        }

        const spawnFallingLeaf = (t, r, c, ch) => {
            const species = TREE_SPECIES[t.speciesIdx];
            const rows = species.grid.length;
            const cols = species.grid[0].length;
            const left = t.x - (cols * t.px) / 2;
            const sx = left + c * t.px;
            const sy = t.y - (rows - r) * t.px;
            t.fallingLeaves.push({
                x: sx,
                y: sy,
                vx: rand(-10, 10),
                vy: rand(16, 32),
                swayAmp: rand(10, 22),
                swayFreq: rand(1.8, 3.2),
                phase: Math.random() * Math.PI * 2,
                ch,
                groundY: t.y + rand(-2, 4),
                alpha: 0.95,
            });
        };

        const drawTree = (t, nowSec) => {
            if (t.hidden || t.phase === "resting") return;
            const species = TREE_SPECIES[t.speciesIdx];
            const palette = themeRef.current === "dark" ? species.dark : species.light;
            const rows = species.grid.length;
            const cols = species.grid[0].length;
            const px = t.px;
            const left = Math.round(t.x - (cols * px) / 2);
            const bottom = Math.round(t.y);

            let trunkVisibleRatio = 1;
            let leafBloomProgress = 1;
            let fallProgress = 0;
            let fadeAlpha = themeRef.current === "dark" ? 0.92 : 0.88;

            if (t.phase === "sprout") {
                trunkVisibleRatio = Math.min(1, t.timer / t.sproutDur);
                leafBloomProgress = 0;
            } else if (t.phase === "bloom") {
                leafBloomProgress = Math.min(1, t.timer / t.bloomDur);
            } else if (t.phase === "fall") {
                fallProgress = Math.min(1, t.timer / t.fallDur);
            } else if (t.phase === "die") {
                const dp = Math.min(1, t.timer / t.dieDur);
                trunkVisibleRatio = Math.max(0, 1 - dp * 0.85);
                fadeAlpha *= Math.max(0, 1 - dp);
            }

            ctx.save();
            ctx.globalAlpha = fadeAlpha;

            // Elegant pixel soil mound beneath each tree
            const moundW = Math.round(cols * 0.62);
            ctx.fillStyle = palette.B;
            ctx.fillRect(
                Math.round(t.x - (moundW * px) / 2),
                bottom,
                moundW * px,
                px
            );
            const moundW2 = Math.round(cols * 0.38);
            ctx.fillRect(
                Math.round(t.x - (moundW2 * px) / 2),
                bottom + px,
                moundW2 * px,
                Math.max(2, Math.round(px * 0.65))
            );

            // Draw trunk & branches
            const maxVisibleRowFromBottom = Math.ceil(rows * trunkVisibleRatio);
            const sway =
                !prefersReduced && (t.phase === "alive" || t.phase === "bloom" || t.phase === "fall")
                    ? Math.round(Math.sin(nowSec * 1.1 + t.swaySeed) * 0.7) * (px >= 4 ? 1 : 0)
                    : 0;

            for (let r = 0; r < rows; r++) {
                const fromBottom = rows - 1 - r;
                const rowStr = species.grid[r];
                const rowSway = r < rows * 0.55 ? sway : 0;
                for (let c = 0; c < cols; c++) {
                    const ch = rowStr[c];
                    if (ch === "B") {
                        if (fromBottom >= maxVisibleRowFromBottom) continue;
                        ctx.fillStyle = palette.B;
                        ctx.fillRect(left + c * px + rowSway, bottom - (rows - r) * px, px, px);
                    } else if ((ch === "1" || ch === "2" || ch === "3") && t.phase !== "sprout" && t.phase !== "die") {
                        const lm = t.leafMeta[`${r},${c}`];
                        if (!lm) continue;
                        if (t.phase === "bloom" && lm.bloomOrder > leafBloomProgress) continue;
                        if (t.phase === "fall") {
                            if (lm.dropped) continue;
                            if (lm.fallOrder < fallProgress) {
                                lm.dropped = true;
                                if (Math.random() < 0.45 && t.fallingLeaves.length < 36) {
                                    spawnFallingLeaf(t, r, c, ch);
                                }
                                continue;
                            }
                        }
                        ctx.fillStyle = palette[ch];
                        ctx.fillRect(left + c * px + rowSway, bottom - (rows - r) * px, px, px);
                    }
                }
            }

            // Draw settled fallen pixel leaves on the ground mound
            for (const f of t.fallenPile) {
                ctx.globalAlpha = fadeAlpha * f.alpha;
                ctx.fillStyle = palette[f.ch];
                ctx.fillRect(Math.round(f.x), Math.round(f.y), px, Math.max(2, Math.round(px * 0.8)));
            }

            // Draw drifting falling pixel leaves
            for (const lf of t.fallingLeaves) {
                ctx.globalAlpha = fadeAlpha * lf.alpha;
                ctx.fillStyle = palette[lf.ch];
                ctx.fillRect(Math.round(lf.x), Math.round(lf.y), px, Math.max(2, Math.round(px * 0.85)));
            }

            ctx.restore();
        };

        let rafId = 0;
        let lastTs = performance.now();
        let remeasureTimer = 0;

        const tick = (now) => {
            const dt = Math.min(0.06, (now - lastTs) / 1000);
            lastTs = now;
            const nowSec = now / 1000;

            remeasureTimer += dt;
            if (remeasureTimer > 0.45) {
                remeasureTimer = 0;
                const bounds = measureBounds(vw, vh);
                for (let i = 0; i < trees.length; i++) {
                    const t = trees[i];
                    const gutterW = t.side === "left" ? bounds.leftGutter : bounds.rightGutter;
                    t.hidden = gutterW < TREE_SPECIES[t.speciesIdx].grid[0].length * 3 + 18;
                    if (!t.hidden) {
                        t.x =
                            t.side === "left"
                                ? Math.max(t.treeW / 2 + 8, bounds.leftGutter / 2)
                                : Math.min(vw - t.treeW / 2 - 8, bounds.cardRight + bounds.rightGutter / 2);
                        const minY = bounds.topSafe + t.treeH + 14;
                        const maxY = bounds.bottomSafe - 8;
                        t.y = Math.max(minY, Math.min(maxY, t.y));
                    }
                }
            }

            ctx.clearRect(0, 0, vw, vh);

            for (let i = 0; i < trees.length; i++) {
                const t = trees[i];
                if (!prefersReduced) {
                    t.timer += dt;

                    // Occasional solitary leaf fluttering even while alive
                    if (t.phase === "alive" && !t.hidden) {
                        t.ambientLeafTimer -= dt;
                        if (t.ambientLeafTimer <= 0 && t.fallingLeaves.length < 6) {
                            t.ambientLeafTimer = rand(2.0, 4.2);
                            const sp = TREE_SPECIES[t.speciesIdx];
                            const r = Math.floor(rand(2, 8));
                            const c = Math.floor(rand(4, sp.grid[0].length - 4));
                            const ch = sp.grid[r]?.[c];
                            if (ch === "1" || ch === "2" || ch === "3") {
                                spawnFallingLeaf(t, r, c, ch);
                            }
                        }
                    }

                    // Update falling leaves physics
                    for (let j = t.fallingLeaves.length - 1; j >= 0; j--) {
                        const lf = t.fallingLeaves[j];
                        lf.y += lf.vy * dt;
                        lf.x += (lf.vx + Math.sin(nowSec * lf.swayFreq + lf.phase) * lf.swayAmp) * dt;
                        if (lf.y >= lf.groundY) {
                            t.fallenPile.push({ x: lf.x, y: lf.groundY, ch: lf.ch, alpha: 0.85 });
                            if (t.fallenPile.length > 26) t.fallenPile.shift();
                            t.fallingLeaves.splice(j, 1);
                        }
                    }
                    // Fade fallen pile gently during die/resting
                    if (t.phase === "die" || t.phase === "resting") {
                        for (const p of t.fallenPile) p.alpha = Math.max(0, p.alpha - dt * 0.45);
                    }

                    if (t.phase === "sprout" && t.timer >= t.sproutDur) {
                        t.phase = "bloom";
                        t.timer = 0;
                    } else if (t.phase === "bloom" && t.timer >= t.bloomDur) {
                        t.phase = "alive";
                        t.timer = 0;
                    } else if (t.phase === "alive" && t.timer >= t.aliveDur) {
                        t.phase = "fall";
                        t.timer = 0;
                    } else if (t.phase === "fall" && t.timer >= t.fallDur) {
                        t.phase = "die";
                        t.timer = 0;
                    } else if (t.phase === "die" && t.timer >= t.dieDur) {
                        t.phase = "resting";
                        t.timer = 0;
                        t.fallenPile = [];
                    } else if (t.phase === "resting" && t.timer >= t.restDur) {
                        trees[i] = buildTreeSlot(i, trees, vw, vh);
                    }
                }
                drawTree(trees[i], nowSec);
            }

            if (!prefersReduced) {
                rafId = requestAnimationFrame(tick);
            }
        };

        const onResize = () => {
            resize();
            for (let i = 0; i < trees.length; i++) {
                trees[i] = buildTreeSlot(i, trees, vw, vh);
            }
        };

        window.addEventListener("resize", onResize);
        rafId = requestAnimationFrame(tick);

        return () => {
            cancelAnimationFrame(rafId);
            window.removeEventListener("resize", onResize);
        };
    }, []);

    return <canvas ref={canvasRef} className="pixel-trees-canvas" aria-hidden="true" />;
}

export default PixelTrees;
