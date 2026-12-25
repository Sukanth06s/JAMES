import { useEffect, useRef } from "react";

// Strictly 3 tree types (values: 0=darkest/trunk, 1=mid emerald, 2=soft sunlit highlight)
const TREE_SPRITES = [
    // Type 0: Layered Pine / Conifer (9x13)
    [
        "....2....",
        "...211...",
        "..21110..",
        "...111...",
        "..21111..",
        ".2111110.",
        "...110...",
        "..21111..",
        ".2111110.",
        "211111110",
        ".0000000.",
        "....0....",
        "...000...",
    ],
    // Type 1: Elegant Round Oak / Bonsai (11x12)
    [
        "...22211...",
        "..2211110..",
        ".221111110.",
        "22111111100",
        "21111111100",
        ".111110100.",
        "..0110000..",
        ".....0.....",
        "....00.....",
        ".....0.....",
        "....000....",
        "...00.00...",
    ],
    // Type 2: Slender Cypress Spire (7x14)
    [
        "...2...",
        "..21...",
        "..210..",
        ".2110..",
        ".2110..",
        ".21110.",
        ".21110.",
        ".21100.",
        ".21100.",
        "..110..",
        "..000..",
        "...0...",
        "...0...",
        "..000..",
    ],
];

// Strictly 3 colors per theme
const PALETTES = {
    light: ["#1a4331", "#3a7d58", "#9cc0a1"],
    dark: ["#184432", "#2f8a63", "#83d4a8"],
};

function randomBetween(min, max) {
    return min + Math.random() * (max - min);
}

function pickTreeSlot(existing, vw, vh, index) {
    const isLeft = index % 2 === 0;
    const minMargin = Math.max(18, Math.min(92, vw * 0.055));
    const x = isLeft
        ? randomBetween(10, Math.max(18, minMargin - 16))
        : randomBetween(Math.min(vw - 26, vw - minMargin), Math.max(vw - 22, vw - 14));

    // Spread vertically along the borders with gentle spacing
    const bands = 4;
    const band = Math.floor(index / 2) % bands;
    const yStart = 120 + (band * (Math.max(500, vh) - 190)) / bands;
    const yEnd = Math.min(vh - 28, yStart + 140);
    const y = randomBetween(Math.min(yStart, yEnd - 4), Math.max(yStart + 4, yEnd));

    const type = Math.floor(Math.random() * TREE_SPRITES.length);
    const px = vw >= 1400 ? 4 : 3;
    const ttl = randomBetween(9.5, 16.5);
    const growDur = randomBetween(2.2, 3.6);
    const dieDur = randomBetween(2.4, 3.6);
    const restDur = randomBetween(1.4, 3.0);

    // Avoid direct overlap with sibling on the same side
    const clash = existing.some(
        (t, i) => i !== index && Math.abs(t.x - x) < 28 && Math.abs(t.y - y) < 62
    );
    return {
        x: clash ? x : x,
        y: clash ? Math.min(vh - 30, Math.max(130, y + 66)) : y,
        type,
        px,
        phase: Math.random() < 0.3 ? "alive" : "growing",
        timer: Math.random() * 1.4,
        growDur,
        ttl,
        dieDur,
        restDur,
        shimmerSeed: Math.random() * Math.PI * 2,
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

        const count = vw < 1100 ? 4 : 8;
        const trees = [];
        for (let i = 0; i < count; i++) {
            const slot = pickTreeSlot(trees, vw, vh, i);
            if (prefersReduced) {
                slot.phase = "alive";
            }
            trees.push(slot);
        }

        let rafId = 0;
        let lastTs = performance.now();

        const drawTree = (t, nowSec, palette) => {
            const sprite = TREE_SPRITES[t.type];
            const rows = sprite.length;
            const cols = sprite[0].length;
            const px = t.px;
            const left = Math.round(t.x - (cols * px) / 2);
            const bottom = Math.round(t.y);

            let visibleRatio = 1;
            let dieProgress = 0;
            let alpha = 0.86;

            if (t.phase === "growing") {
                visibleRatio = Math.min(1, t.timer / t.growDur);
                alpha = 0.35 + 0.52 * visibleRatio;
            } else if (t.phase === "dying") {
                dieProgress = Math.min(1, t.timer / t.dieDur);
                visibleRatio = Math.max(0, 1 - dieProgress * 0.92);
                alpha = Math.max(0, 0.86 * (1 - dieProgress));
            } else if (t.phase === "resting") {
                return;
            }

            const visibleRows = Math.max(0, Math.ceil(rows * visibleRatio));
            if (visibleRows <= 0) return;

            ctx.save();
            ctx.globalAlpha = themeRef.current === "dark" ? alpha * 0.72 : alpha * 0.62;

            // Subtle cream/sage ground pixel line
            ctx.fillStyle = palette[1];
            const moundW = Math.max(2, Math.round(cols * 0.65 * visibleRatio));
            ctx.fillRect(
                Math.round(t.x - (moundW * px) / 2),
                bottom,
                moundW * px,
                px
            );

            // Slight breeze shift on top half only
            const sway =
                !prefersReduced && t.phase === "alive"
                    ? Math.round(Math.sin(nowSec * 1.15 + t.shimmerSeed) * 0.65) * (px > 3 ? 1 : 0)
                    : 0;

            for (let r = 0; r < rows; r++) {
                const distFromBottom = rows - 1 - r;
                if (distFromBottom >= visibleRows) continue;

                const rowStr = sprite[r];
                const rowSway = r < rows * 0.45 ? sway : 0;
                for (let c = 0; c < cols; c++) {
                    const ch = rowStr[c];
                    if (ch === ".") continue;
                    // While dying, fade/drop outer foliage slightly earlier
                    if (t.phase === "dying" && dieProgress > 0.35) {
                        const hash = ((r * 31 + c * 17) % 10) / 10;
                        if (hash < dieProgress - 0.15) continue;
                    }
                    const colorIdx = ch === "0" ? 0 : ch === "1" ? 1 : 2;
                    ctx.fillStyle = palette[colorIdx];
                    ctx.fillRect(
                        left + c * px + rowSway,
                        bottom - (rows - r) * px,
                        px,
                        px
                    );
                }
            }
            ctx.restore();
        };

        const tick = (now) => {
            const dt = Math.min(0.08, (now - lastTs) / 1000);
            lastTs = now;
            const nowSec = now / 1000;
            const palette = PALETTES[themeRef.current] || PALETTES.light;

            ctx.clearRect(0, 0, vw, vh);

            if (vw >= 980) {
                for (let i = 0; i < trees.length; i++) {
                    const t = trees[i];
                    if (!prefersReduced) {
                        t.timer += dt;
                        if (t.phase === "growing" && t.timer >= t.growDur) {
                            t.phase = "alive";
                            t.timer = 0;
                        } else if (t.phase === "alive" && t.timer >= t.ttl) {
                            t.phase = "dying";
                            t.timer = 0;
                        } else if (t.phase === "dying" && t.timer >= t.dieDur) {
                            t.phase = "resting";
                            t.timer = 0;
                        } else if (t.phase === "resting" && t.timer >= t.restDur) {
                            trees[i] = pickTreeSlot(trees, vw, vh, i);
                        }
                    }
                    drawTree(trees[i], nowSec, palette);
                }
            }

            if (!prefersReduced) {
                rafId = requestAnimationFrame(tick);
            }
        };

        const onResize = () => {
            resize();
            for (let i = 0; i < trees.length; i++) {
                trees[i] = pickTreeSlot(trees, vw, vh, i);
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
