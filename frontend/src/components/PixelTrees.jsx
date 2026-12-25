import { useEffect, useRef } from "react";

function hexToRgb(hex) {
    const clean = hex.replace("#", "");
    const n = parseInt(clean, 16);
    return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

function lerpHex(hexA, hexB, t) {
    const clamped = Math.max(0, Math.min(1, t));
    const [r1, g1, b1] = hexToRgb(hexA);
    const [r2, g2, b2] = hexToRgb(hexB);
    const r = Math.round(r1 + (r2 - r1) * clamped);
    const g = Math.round(g1 + (g2 - g1) * clamped);
    const b = Math.round(b1 + (b2 - b1) * clamped);
    return `rgb(${r}, ${g}, ${b})`;
}

function getBlendedPalette(seasonIdx, blendT, isDark) {
    const mode = isDark ? "dark" : "light";
    const cur = SEASON_PALETTES[seasonIdx % SEASON_PALETTES.length][mode];
    if (blendT <= 0.001) return cur;
    const nxt = SEASON_PALETTES[(seasonIdx + 1) % SEASON_PALETTES.length][mode];
    return {
        B: lerpHex(cur.B, nxt.B, blendT),
        1: lerpHex(cur[1], nxt[1], blendT),
        2: lerpHex(cur[2], nxt[2], blendT),
        3: lerpHex(cur[3], nxt[3], blendT),
    };
}

// 4 seasonal palettes — smooth RGB morphing across maple -> emerald -> golden -> sakura-rose
const SEASON_PALETTES = [
    {
        name: "maple",
        light: { B: "#4b3026", 1: "#9f2a22", 2: "#d65132", 3: "#f09a4b" },
        dark: { B: "#5d3d31", 1: "#b8382d", 2: "#ea6840", 3: "#f6b65a" },
    },
    {
        name: "emerald",
        light: { B: "#3a2d24", 1: "#1b4d38", 2: "#34805a", 3: "#8fb994" },
        dark: { B: "#4d3c30", 1: "#1e5c42", 2: "#38966b", 3: "#87d6aa" },
    },
    {
        name: "golden",
        light: { B: "#473326", 1: "#9c4b22", 2: "#d8872d", 3: "#f2c66d" },
        dark: { B: "#5b4232", 1: "#b85c29", 2: "#e89a3b", 3: "#f8d882" },
    },
    {
        name: "blossom",
        light: { B: "#4a3335", 1: "#9c3b56", 2: "#d66b85", 3: "#f5b8c7" },
        dark: { B: "#5c4043", 1: "#b64867", 2: "#e8829a", 3: "#f9c6d2" },
    },
];

function mulberry32(seed) {
    let a = seed >>> 0;
    return () => {
        a |= 0;
        a = (a + 0x6d2b79f5) | 0;
        let t = Math.imul(a ^ (a >>> 15), 1 | a);
        t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
        return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
}

function drawPixelLine(grid, W, H, x0, y0, x1, y1, r0, r1, val) {
    const steps = Math.max(Math.abs(x1 - x0), Math.abs(y1 - y0), 1) * 2;
    for (let i = 0; i <= steps; i++) {
        const t = i / steps;
        const cx = x0 + (x1 - x0) * t;
        const cy = y0 + (y1 - y0) * t;
        const rad = r0 + (r1 - r0) * t;
        const ir = Math.ceil(rad);
        for (let dy = -ir; dy <= ir; dy++) {
            for (let dx = -ir; dx <= ir; dx++) {
                if (dx * dx + dy * dy <= rad * rad + 0.25) {
                    const gx = Math.round(cx + dx);
                    const gy = Math.round(cy + dy);
                    if (gx >= 0 && gx < W && gy >= 0 && gy < H) {
                        grid[gy][gx] = val;
                    }
                }
            }
        }
    }
}

function drawLeafPuff(grid, W, H, cx, cy, rx, ry, rng) {
    const xMin = Math.max(0, Math.floor(cx - rx - 1));
    const xMax = Math.min(W - 1, Math.ceil(cx + rx + 1));
    const yMin = Math.max(0, Math.floor(cy - ry - 1));
    const yMax = Math.min(H - 1, Math.ceil(cy + ry + 1));
    for (let y = yMin; y <= yMax; y++) {
        for (let x = xMin; x <= xMax; x++) {
            const nx = (x - cx) / rx;
            const ny = (y - cy) / ry;
            const dist = nx * nx + ny * ny;
            if (dist > 1.04 + (rng() - 0.5) * 0.22) continue;
            // Gentle edge breaks strictly on outer rim so interiors stay lush & dense
            if (dist > 0.88 && rng() < 0.12) continue;

            // Directional top-left sunlit shading into strictly 3 tones (1 shadow, 2 mid, 3 highlight)
            const shade = nx * 0.35 + ny * 0.65 + (rng() - 0.5) * 0.2;
            const existing = grid[y][x];
            // Let just a hint of inner branch bark peek beneath shaded lower foliage
            if (existing === "B" && shade > 0.28 && rng() < 0.38) continue;

            const tone = shade < -0.22 ? "3" : shade < 0.24 ? "2" : "1";
            // Brighter tones overwrite darker shadows naturally for layered depth
            if (existing === "." || existing === "B" || tone > existing) {
                grid[y][x] = tone;
            }
        }
    }
}

/**
 * Generates an asymmetric, grounded pixel-art tree leaning gracefully toward the center.
 * Roots ALWAYS reach row H - 1 so the trunk plants solidly onto the ground/footer line.
 */
function generateTreeBlueprint(kind, seed) {
    const rng = mulberry32(seed);
    const isHero = kind === "hero";
    const isSapling = kind === "sapling";
    const W = isHero ? 56 : isSapling ? 28 : 36;
    const H = isHero ? 56 : isSapling ? 30 : 38;
    const grid = Array.from({ length: H }, () => Array(W).fill("."));

    // Base anchored cleanly at bottom row (H - 1)
    const baseX = isHero ? 15 : isSapling ? 14 : 22;
    const leanDir = isHero ? 1 : isSapling ? 1 : -1;

    // 1. Flared organic roots touching exact ground row (H - 1)
    const rootSpread = isHero ? 9 : isSapling ? 4 : 6;
    drawPixelLine(grid, W, H, baseX - rootSpread, H - 1, baseX - 1, H - (isHero ? 9 : isSapling ? 5 : 6), 1.0, isHero ? 2.8 : isSapling ? 1.4 : 1.9, "B");
    drawPixelLine(grid, W, H, baseX + rootSpread + leanDir, H - 1, baseX + 1, H - (isHero ? 8 : isSapling ? 4 : 5), 1.0, isHero ? 2.6 : isSapling ? 1.3 : 1.8, "B");
    if (!isSapling) {
        drawPixelLine(grid, W, H, baseX - Math.round(rootSpread * 0.45), H - 1, baseX, H - 5, 1.3, 2.2, "B");
        drawPixelLine(grid, W, H, baseX + Math.round(rootSpread * 0.5), H - 1, baseX, H - 5, 1.3, 2.2, "B");
    }

    // 2. Sculptural curved trunk leaning gently inward (matches the sweeping sketch!)
    const trunkTopX = baseX + leanDir * (isHero ? 4 : isSapling ? 2 : 3);
    const trunkTopY = isHero ? 22 : isSapling ? 13 : 16;
    const midX = baseX + leanDir * 1;
    const midY = Math.round((H - 1 + trunkTopY) * 0.52);

    drawPixelLine(grid, W, H, baseX, H - 2, midX, midY, isHero ? 3.2 : isSapling ? 1.6 : 2.1, isHero ? 2.4 : isSapling ? 1.2 : 1.6, "B");
    drawPixelLine(grid, W, H, midX, midY, trunkTopX, trunkTopY, isHero ? 2.4 : isSapling ? 1.2 : 1.6, isHero ? 1.8 : isSapling ? 0.9 : 1.2, "B");

    // 3. Sweeping main limbs & sub-branches
    const puffs = [];
    if (isHero) {
        // Upper sweeping crown limb leaning generously right (like the user's sketch)
        drawPixelLine(grid, W, H, trunkTopX, trunkTopY, 34, 15, 1.7, 0.9, "B");
        drawPixelLine(grid, W, H, 26, 18, 43, 19, 1.2, 0.65, "B");
        // High crown limb
        drawPixelLine(grid, W, H, trunkTopX - 1, trunkTopY + 1, 18, 10, 1.5, 0.75, "B");
        // Left balancing limb
        drawPixelLine(grid, W, H, midX, midY - 6, 8, 18, 1.3, 0.65, "B");
        drawPixelLine(grid, W, H, 13, 22, 6, 25, 0.9, 0.55, "B");
        // Lower-right dramatic bough
        drawPixelLine(grid, W, H, midX + 2, midY - 5, 32, 27, 1.1, 0.6, "B");

        // Lush, dense layered canopy puffs following branch tips
        puffs.push(
            { x: 18, y: 8, rx: 12.2, ry: 8.0 },
            { x: 29, y: 11, rx: 12.6, ry: 8.4 },
            { x: 42, y: 15, rx: 11.2, ry: 7.4 },
            { x: 10, y: 15, rx: 10.2, ry: 7.2 },
            { x: 22, y: 18, rx: 11.2, ry: 7.0 },
            { x: 33, y: 23, rx: 9.8, ry: 6.2 },
            { x: 8, y: 23, rx: 8.2, ry: 5.6 },
            { x: 39, y: 20, rx: 8.6, ry: 5.6 },
            { x: 27, y: 15, rx: 9.5, ry: 6.5 },
            { x: 15, y: 13, rx: 9.2, ry: 6.2 }
        );
    } else if (isSapling) {
        // Small delicate middle tree leaning gently with a full compact crown
        drawPixelLine(grid, W, H, trunkTopX, trunkTopY, 10, 10, 0.9, 0.55, "B");
        drawPixelLine(grid, W, H, trunkTopX, trunkTopY, 20, 11, 0.9, 0.55, "B");
        drawPixelLine(grid, W, H, midX, midY - 3, 19, 16, 0.75, 0.45, "B");

        puffs.push(
            { x: 14, y: 7, rx: 7.4, ry: 5.2 },
            { x: 9, y: 10, rx: 6.2, ry: 4.4 },
            { x: 19, y: 11, rx: 6.4, ry: 4.6 },
            { x: 14, y: 12, rx: 6.8, ry: 4.0 }
        );
    } else {
        // Companion tree on the right — fuller, balanced, leaning subtly left
        drawPixelLine(grid, W, H, trunkTopX, trunkTopY, 10, 12, 1.3, 0.7, "B");
        drawPixelLine(grid, W, H, trunkTopX, trunkTopY, 21, 9, 1.3, 0.7, "B");
        drawPixelLine(grid, W, H, midX, midY - 4, 27, 15, 1.0, 0.6, "B");
        drawPixelLine(grid, W, H, trunkTopX - 1, trunkTopY + 1, 7, 17, 0.9, 0.55, "B");

        puffs.push(
            { x: 19, y: 7, rx: 9.4, ry: 6.4 },
            { x: 10, y: 10, rx: 9.0, ry: 6.2 },
            { x: 26, y: 13, rx: 8.4, ry: 5.8 },
            { x: 17, y: 14, rx: 8.6, ry: 5.4 },
            { x: 8, y: 16, rx: 6.8, ry: 4.8 },
            { x: 22, y: 11, rx: 7.2, ry: 5.2 }
        );
    }

    // 4. Paint foliage puffs onto the grid
    for (const p of puffs) {
        drawLeafPuff(grid, W, H, p.x, p.y, p.rx, p.ry, rng);
    }

    // Precompute organic bloom & fall orders for every leaf cell,
    // plus root-to-tip growth/wither order for every bark cell!
    const leafMeta = {};
    const branchMeta = {};
    const leafCells = [];
    const maxBranchDist = Math.hypot(W * 0.65, H);
    for (let y = 0; y < H; y++) {
        for (let x = 0; x < W; x++) {
            const ch = grid[y][x];
            if (ch === "B") {
                // Distance from root center at ground row (H - 1): roots=0, outer branch tips=1
                const rootDist = Math.hypot((x - baseX) * 0.85, (H - 1 - y) * 1.15);
                const growOrder = Math.min(1, Math.max(0, rootDist / maxBranchDist));
                branchMeta[`${y},${x}`] = { growOrder };
            } else if (ch === "1" || ch === "2" || ch === "3") {
                const dist = Math.hypot(x - trunkTopX, y - trunkTopY);
                const bloomOrder = Math.min(1, Math.max(0, (dist / (isHero ? 26 : 16)) * 0.7 + rng() * 0.3));
                const fallOrder = Math.min(1, Math.max(0, (1 - y / H) * 0.25 + rng() * 0.75));
                leafMeta[`${y},${x}`] = { bloomOrder, fallOrder, dropped: false };
                leafCells.push({ x, y, ch });
            }
        }
    }

    return { W, H, grid, leafMeta, branchMeta, leafCells, baseX };
}

function randRange(min, max) {
    return min + Math.random() * (max - min);
}

function randomizeTreeDurations(t) {
    t.bloomDur = randRange(3.2, 6.8);
    t.aliveDur = randRange(8.5, 16.5);
    t.fallDur = randRange(3.8, 7.2);
    t.bareDur = randRange(1.0, 2.6);
    t.witherDur = randRange(3.6, 5.2);
    t.growDur = randRange(4.8, 7.0);
    t.ambientLeafTimer = randRange(1.1, 3.6);
}

function pickNewTreeX(kind, drawW, vw, prevLeftX) {
    let minX = 8;
    let maxX = Math.max(minX + 10, vw - drawW - 10);
    if (kind === "hero") {
        minX = -Math.round(drawW * 0.05);
        maxX = Math.max(minX + 40, Math.round(vw * 0.24));
    } else if (kind === "sapling") {
        minX = Math.round(vw * 0.30);
        maxX = Math.max(minX + 40, Math.round(vw * 0.68 - drawW));
    } else {
        minX = Math.max(8, Math.round(vw * 0.72 - drawW * 0.15));
        maxX = Math.max(minX + 40, vw - drawW + Math.round(drawW * 0.05));
    }
    const minJump = Math.max(36, Math.round(vw * 0.07));
    for (let attempt = 0; attempt < 12; attempt++) {
        const candidate = Math.round(randRange(minX, maxX));
        if (prevLeftX == null || Math.abs(candidate - prevLeftX) >= minJump) {
            return candidate;
        }
    }
    return Math.round(randRange(minX, maxX));
}

function generateHangingBush(side, seed) {
    const rng = mulberry32(seed);
    const W = side === "left" ? 48 : 44;
    const H = side === "left" ? 22 : 19;
    const grid = Array.from({ length: H }, () => Array(W).fill("."));

    // Rich, cascading canopy clusters tucked flush beneath .app-nav border
    const clusters =
        side === "left"
            ? [
                  { x: 5, y: 2, rx: 8.2, ry: 7.2 },
                  { x: 14, y: 0, rx: 8.5, ry: 5.6 },
                  { x: 24, y: 0, rx: 8.2, ry: 4.4 },
                  { x: 35, y: 0, rx: 7.6, ry: 3.4 },
                  { x: 42, y: 0, rx: 5.0, ry: 2.3 },
                  { x: 3, y: 8, rx: 5.4, ry: 5.0 },
                  { x: 11, y: 5, rx: 5.8, ry: 4.2 },
                  { x: 21, y: 3, rx: 5.2, ry: 3.2 },
              ]
            : [
                  { x: 38, y: 2, rx: 7.8, ry: 6.8 },
                  { x: 29, y: 0, rx: 8.0, ry: 5.2 },
                  { x: 19, y: 0, rx: 7.4, ry: 4.0 },
                  { x: 10, y: 0, rx: 6.8, ry: 3.0 },
                  { x: 4, y: 0, rx: 4.4, ry: 2.1 },
                  { x: 40, y: 8, rx: 4.8, ry: 4.6 },
                  { x: 32, y: 5, rx: 5.2, ry: 3.8 },
              ];

    for (const c of clusters) {
        drawLeafPuff(grid, W, H, c.x, c.y, c.rx, c.ry, rng);
    }

    // Delicate trailing pixel vines dangling unevenly below the bush clusters
    const vines = side === "left" ? [3, 8, 13, 19, 25, 31, 37, 43] : [40, 35, 29, 23, 17, 11, 6];
    const vineCells = [];
    for (const vx of vines) {
        let startY = 0;
        for (let y = H - 1; y >= 0; y--) {
            if (grid[y][vx] !== ".") {
                startY = y;
                break;
            }
        }
        const len = Math.floor(randRange(3, 8));
        for (let k = 1; k <= len; k++) {
            const vy = startY + k;
            if (vy >= H) break;
            const tone = k === len ? "3" : k % 2 === 0 ? "1" : "2";
            grid[vy][vx] = tone;
            vineCells.push({ x: vx, y: vy, depth: k, tone });
        }
    }

    return { side, W, H, grid, vineCells, swaySeed: rng() * Math.PI * 2 };
}

function getGroundY(vh) {
    const footer = document.querySelector(".app-footer");
    if (footer) {
        const rect = footer.getBoundingClientRect();
        if (rect.top > 120) {
            return Math.min(Math.round(rect.top), vh);
        }
    }
    return vh;
}

function getNavBottom() {
    const nav = document.querySelector(".app-nav");
    if (nav) {
        const rect = nav.getBoundingClientRect();
        if (rect.bottom > 40) return Math.round(rect.bottom);
    }
    return 116;
}

function createGroundedTree(kind, seasonIdx, seedOffset, vw, vh) {
    const bp = generateTreeBlueprint(kind, seedOffset);
    const groundY = getGroundY(vh);
    const navBottom = getNavBottom();
    const availH = Math.max(220, groundY - navBottom - 16);

    const isHero = kind === "hero";
    const isSapling = kind === "sapling";
    // Crisp pixel scale fitted proportionally to viewport height so trunk sits on ground
    const targetH = isHero ? availH * 0.92 : isSapling ? availH * 0.36 : availH * 0.68;
    const px = Math.max(4, Math.min(isHero ? 11 : isSapling ? 7 : 9, Math.floor(targetH / bp.H)));

    // Position tightly anchored at left, subtle off-center middle, and right
    const drawW = bp.W * px;
    const leftX = isHero
        ? Math.max(-Math.round(drawW * 0.04), 8)
        : isSapling
        ? Math.round(vw * 0.54 - drawW / 2)
        : Math.min(vw - drawW + Math.round(drawW * 0.04), vw - drawW - 10);

    // Pick an independent, staggered starting phase so both trees NEVER move in lockstep
    const startOptions = isHero ? ["alive", "alive", "bloom"] : ["alive", "bloom", "fall"];
    const startPhase = startOptions[Math.floor(Math.random() * startOptions.length)];
    const tree = {
        kind,
        bp,
        px,
        leftX,
        groundY,
        seasonIdx,
        cyclesCompleted: 0,
        cyclesBeforeMove: 4,
        phase: startPhase,
        timer: 0,
        colorPhase: 0,
        bloomDur: 5.0,
        aliveDur: 12.0,
        fallDur: 5.5,
        bareDur: 1.8,
        witherDur: 4.4,
        growDur: 5.6,
        ambientLeafTimer: 2.0,
        swaySeed: Math.random() * Math.PI * 2,
        fallingLeaves: [],
        fallenPile: [],
    };
    randomizeTreeDurations(tree);
    if (startPhase === "alive") {
        tree.timer = randRange(0, tree.aliveDur * 0.65);
    } else if (startPhase === "bloom") {
        tree.timer = randRange(tree.bloomDur * 0.25, tree.bloomDur * 0.72);
    } else if (startPhase === "fall") {
        tree.timer = randRange(0, tree.fallDur * 0.35);
    }
    return tree;
}

function resetLeavesForNextSeason(t) {
    t.seasonIdx = (t.seasonIdx + 1) % SEASON_PALETTES.length;
    randomizeTreeDurations(t);
    for (const k of Object.keys(t.bp.leafMeta)) {
        const lm = t.bp.leafMeta[k];
        lm.dropped = false;
        // Re-jitter bloom & fall order slightly every season so growth never repeats identically
        lm.bloomOrder = Math.min(1, Math.max(0, lm.bloomOrder * 0.65 + Math.random() * 0.35));
        lm.fallOrder = Math.min(1, Math.max(0, Math.random() * 0.85 + lm.fallOrder * 0.15));
    }
    t.fallenPile = [];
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

        // Exactly TWO grounded architectural trees:
        // Left: big sweeping Japanese Maple (cycles Maple -> Emerald -> Golden)
        // Right: smaller balanced Emerald Oak companion (cycles staggered)
        const trees = [
            createGroundedTree("hero", 0, 4201, vw, vh),
            createGroundedTree("companion", 1, 7733, vw, vh),
            createGroundedTree("sapling", 2, 9157, vw, vh),
        ];

        const topBushes = [
            generateHangingBush("left", 1903),
            generateHangingBush("right", 6029),
        ];

        let navBottomY = getNavBottom();
        const navEl = document.querySelector(".app-nav");
        const footerEl = document.querySelector(".app-footer");

        const drawHangingBush = (bush, seasonIdx, colorBlend, nowSec) => {
            const px = Math.max(5, Math.min(8, Math.floor(vw / 195)));
            const palette = getBlendedPalette(seasonIdx, colorBlend, themeRef.current === "dark");
            const startX = bush.side === "left" ? -px : vw - bush.W * px + px;
            const startY = navBottomY;

            ctx.save();
            // Faded botanical backdrop so Spidey & foreground cards stay crisp and clear
            ctx.globalAlpha = themeRef.current === "dark" ? 0.22 : 0.26;
            for (let y = 0; y < bush.H; y++) {
                const row = bush.grid[y];
                const sway =
                    !prefersReduced && y >= 5
                        ? Math.round(Math.sin(nowSec * 0.9 + bush.swaySeed + y * 0.25) * 0.65) * Math.max(1, Math.round(px * 0.2))
                        : 0;
                for (let x = 0; x < bush.W; x++) {
                    const ch = row[x];
                    if (ch === ".") continue;
                    ctx.fillStyle = palette[ch] || palette[2];
                    ctx.fillRect(Math.round(startX + x * px + sway), Math.round(startY + y * px), px, px);
                }
            }
            ctx.restore();
        };

        const spawnLeaf = (t, gx, gy, ch, windBias = 1) => {
            const sx = t.leftX + gx * t.px;
            const sy = t.groundY - (t.bp.H - gy) * t.px;
            t.fallingLeaves.push({
                x: sx,
                y: sy,
                vx: windBias * (8 + Math.random() * 14),
                vy: 18 + Math.random() * 20,
                swayAmp: 14 + Math.random() * 18,
                swayFreq: 1.5 + Math.random() * 1.4,
                phase: Math.random() * Math.PI * 2,
                ch,
                groundY: t.groundY - t.px + Math.random() * 2,
                alpha: 0.92,
            });
        };

        const drawTree = (t, nowSec) => {
            const { bp, px, leftX, groundY } = t;
            const palette = getBlendedPalette(t.seasonIdx, t.colorPhase, themeRef.current === "dark");

            // Softer, lighter editorial opacity so the trees breathe gently behind cards
            const baseAlpha = themeRef.current === "dark" ? 0.36 : 0.42;
            const windDir = t.kind === "companion" ? -1 : 1;

            let bloomProgress = 1;
            let fallProgress = 0;
            let branchVisible = 1;
            if (t.phase === "bloom") {
                bloomProgress = Math.min(1, t.timer / t.bloomDur);
            } else if (t.phase === "fall") {
                fallProgress = Math.min(1, t.timer / t.fallDur);
            } else if (t.phase === "bare") {
                bloomProgress = 0;
            } else if (t.phase === "wither") {
                bloomProgress = 0;
                // Slowly shrink branches from outer tips down to root base (1 -> 0)
                branchVisible = Math.max(0, 1 - t.timer / t.witherDur);
            } else if (t.phase === "grow_trunk") {
                bloomProgress = 0;
                // Smoothly grow new tree upward from small sprout at groundY to full height (0 -> 1)
                branchVisible = Math.min(1, Math.pow(t.timer / t.growDur, 0.85));
            }

            // Grounded soil shadow strip hugging the footer top edge right under the trunk
            const trunkAnchorX = leftX + (bp.baseX ?? 15) * px;
            ctx.save();
            ctx.globalAlpha = (themeRef.current === "dark" ? 0.22 : 0.14) * Math.max(0.25, branchVisible);
            ctx.fillStyle = palette.B;
            const stripW = (t.kind === "hero" ? 26 : t.kind === "sapling" ? 12 : 18) * px * Math.max(0.3, branchVisible);
            ctx.fillRect(Math.round(trunkAnchorX - stripW / 2), groundY - Math.round(px * 0.5), stripW, Math.round(px * 0.65));

            // Main tree pixels (rooted firmly at groundY)
            ctx.globalAlpha = baseAlpha;
            const swayPx =
                !prefersReduced && (t.phase === "alive" || t.phase === "fall" || t.phase === "bloom")
                    ? Math.round(Math.sin(nowSec * 0.72 + t.swaySeed) * 0.75) * Math.max(1, Math.round(px * 0.28))
                    : 0;

            for (let y = 0; y < bp.H; y++) {
                const drawY = groundY - (bp.H - y) * px;
                const rowShift = y < bp.H * 0.42 ? swayPx : 0;
                const row = bp.grid[y];
                for (let x = 0; x < bp.W; x++) {
                    const ch = row[x];
                    if (ch === ".") continue;

                    if (ch === "B") {
                        const bm = bp.branchMeta[`${y},${x}`];
                        if (bm && bm.growOrder > branchVisible) continue;
                        ctx.fillStyle = palette.B;
                        ctx.fillRect(Math.round(leftX + x * px), Math.round(drawY), px, px);
                        continue;
                    }

                    // Leaf pixel
                    const lm = bp.leafMeta[`${y},${x}`];
                    if (!lm) continue;
                    if (t.phase === "bare" || t.phase === "wither" || t.phase === "grow_trunk") continue;
                    if (t.phase === "bloom" && lm.bloomOrder > bloomProgress) continue;
                    if (t.phase === "fall") {
                        if (lm.dropped) continue;
                        if (lm.fallOrder < fallProgress) {
                            lm.dropped = true;
                            if (Math.random() < 0.22 && t.fallingLeaves.length < 48) {
                                spawnLeaf(t, x, y, ch, windDir);
                            }
                            continue;
                        }
                    }
                    ctx.fillStyle = palette[ch];
                    ctx.fillRect(Math.round(leftX + x * px + rowShift), Math.round(drawY), px, px);
                }
            }

            // Fallen pixel leaves settled neatly along the ground line beside the roots
            for (const f of t.fallenPile) {
                ctx.globalAlpha = baseAlpha * f.alpha;
                ctx.fillStyle = palette[f.ch];
                ctx.fillRect(Math.round(f.x), Math.round(f.y), px, Math.max(3, Math.round(px * 0.72)));
            }

            // Gently drifting falling leaves
            for (const lf of t.fallingLeaves) {
                ctx.globalAlpha = baseAlpha * lf.alpha * 1.15;
                ctx.fillStyle = palette[lf.ch];
                ctx.fillRect(Math.round(lf.x), Math.round(lf.y), px, Math.max(3, Math.round(px * 0.75)));
            }

            ctx.restore();
        };

        let rafId = 0;
        let lastTs = performance.now();
        let layoutTimer = 0;

        const tick = (now) => {
            const dt = Math.min(0.06, (now - lastTs) / 1000);
            lastTs = now;
            const nowSec = now / 1000;

            // Keep trees strictly grounded if footer height or viewport shifts
            // Track nav & footer positions smoothly so bushes & trees stay glued during scroll
            if (navEl) {
                navBottomY = Math.max(0, Math.round(navEl.getBoundingClientRect().bottom));
            }
            const curGroundY = footerEl
                ? Math.min(Math.round(footerEl.getBoundingClientRect().top), vh)
                : vh;
            for (const t of trees) {
                t.groundY = Math.max(navBottomY + 180, curGroundY);
            }
            layoutTimer += dt;
            if (layoutTimer > 0.35) {
                layoutTimer = 0;
            }

            ctx.clearRect(0, 0, vw, vh);

            // Top corner hanging pixel bushes tucked cleanly under .app-nav border
            if (vw >= 960) {
                drawHangingBush(topBushes[0], trees[0].seasonIdx, trees[0].colorPhase, nowSec);
                drawHangingBush(topBushes[1], trees[1].seasonIdx, trees[1].colorPhase, nowSec);
            }

            // Only show grounded side trees when screen has breathing room
            if (vw >= 960) {
                for (const t of trees) {
                    if (!prefersReduced) {
                        t.timer += dt;

                        // Gentle solitary leaf drift even during full bloom
                        if (t.phase === "alive") {
                            t.ambientLeafTimer -= dt;
                            if (t.ambientLeafTimer <= 0 && t.fallingLeaves.length < 8 && t.bp.leafCells.length > 0) {
                                t.ambientLeafTimer = 1.6 + Math.random() * 2.4;
                                const pick = t.bp.leafCells[Math.floor(Math.random() * t.bp.leafCells.length)];
                                spawnLeaf(t, pick.x, pick.y, pick.ch, t.kind === "hero" ? 1 : -1);
                            }
                        }

                        // Physics for drifting falling leaves
                        for (let j = t.fallingLeaves.length - 1; j >= 0; j--) {
                            const lf = t.fallingLeaves[j];
                            lf.y += lf.vy * dt;
                            lf.x += (lf.vx + Math.sin(nowSec * lf.swayFreq + lf.phase) * lf.swayAmp) * dt;
                            if (lf.y >= lf.groundY) {
                                t.fallenPile.push({ x: lf.x, y: lf.groundY, ch: lf.ch, alpha: 0.9 });
                                if (t.fallenPile.length > 42) t.fallenPile.shift();
                                t.fallingLeaves.splice(j, 1);
                            }
                        }

                        // Smooth color morphing across seasons while tree is alive & shedding
                        if (t.phase === "alive") {
                            t.colorPhase = Math.min(0.65, (t.timer / t.aliveDur) * 0.65);
                        } else if (t.phase === "fall") {
                            t.colorPhase = Math.min(1, 0.65 + (t.timer / t.fallDur) * 0.35);
                        } else if (t.phase === "grow_trunk" || t.phase === "bloom") {
                            t.colorPhase = 0;
                        }

                        // Slowly fade settled ground leaves during bare winter rest & branch wither
                        if (t.phase === "bare" || t.phase === "wither") {
                            for (const p of t.fallenPile) p.alpha = Math.max(0, p.alpha - dt * 0.35);
                        }

                        // Unhurried seasonal cycle:
                        // After 4 full seasonal cycles -> branches slowly disappear (wither) ->
                        // relocate X position (same groundY!) with a brand new tree growing small -> tall!
                        if (t.phase === "alive" && t.timer >= t.aliveDur) {
                            t.phase = "fall";
                            t.timer = 0;
                        } else if (t.phase === "fall" && t.timer >= t.fallDur) {
                            t.phase = "bare";
                            t.timer = 0;
                        } else if (t.phase === "bare" && t.timer >= t.bareDur) {
                            t.cyclesCompleted += 1;
                            if (t.cyclesCompleted >= t.cyclesBeforeMove) {
                                t.phase = "wither";
                                t.timer = 0;
                            } else {
                                resetLeavesForNextSeason(t);
                                t.colorPhase = 0;
                                t.phase = "bloom";
                                t.timer = 0;
                            }
                        } else if (t.phase === "wither" && t.timer >= t.witherDur) {
                            // Tree completely disappeared: plant a brand-new tree at a different X on the same groundY!
                            const newSeed = Math.floor(Math.random() * 90000) + 1000;
                            const nextSeason = (t.seasonIdx + 1) % SEASON_PALETTES.length;
                            const newBp = generateTreeBlueprint(t.kind, newSeed);
                            t.bp = newBp;
                            t.seasonIdx = nextSeason;
                            t.colorPhase = 0;
                            t.cyclesCompleted = 0;
                            t.fallenPile = [];
                            t.fallingLeaves = [];
                            t.leftX = pickNewTreeX(t.kind, newBp.W * t.px, vw, t.leftX);
                            randomizeTreeDurations(t);
                            t.phase = "grow_trunk";
                            t.timer = 0;
                        } else if (t.phase === "grow_trunk" && t.timer >= t.growDur) {
                            t.phase = "bloom";
                            t.timer = 0;
                        } else if (t.phase === "bloom" && t.timer >= t.bloomDur) {
                            t.phase = "alive";
                            t.timer = 0;
                        }
                    }

                    drawTree(t, nowSec);
                }
            }

            if (!prefersReduced) {
                rafId = requestAnimationFrame(tick);
            }
        };

        const onResize = () => {
            resize();
            trees[0] = createGroundedTree("hero", trees[0].seasonIdx, 4201, vw, vh);
            trees[1] = createGroundedTree("companion", trees[1].seasonIdx, 7733, vw, vh);
            trees[2] = createGroundedTree("sapling", trees[2].seasonIdx, 9157, vw, vh);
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
