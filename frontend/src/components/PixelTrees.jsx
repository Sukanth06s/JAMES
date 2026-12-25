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

// 4 seasonal palettes — smooth RGB morphing across maple -> emerald -> golden -> sakura-blossom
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

const BLOSSOM_PETALS_LIGHT = ["#e885a1", "#f4b4c6", "#ffe0ea"];
const BLOSSOM_PETALS_DARK = ["#f49cb6", "#f9c6d2", "#ffe6ef"];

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

function randRange(min, max) {
    return min + Math.random() * (max - min);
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
            if (dist > 0.88 && rng() < 0.12) continue;

            const shade = nx * 0.35 + ny * 0.65 + (rng() - 0.5) * 0.2;
            const existing = grid[y][x];
            if (existing === "B" && shade > 0.28 && rng() < 0.38) continue;

            const tone = shade < -0.22 ? "3" : shade < 0.24 ? "2" : "1";
            if (existing === "." || existing === "B" || tone > existing) {
                grid[y][x] = tone;
            }
        }
    }
}

/**
 * Generates an asymmetric, grounded pixel-art tree leaning gracefully toward the center.
 * Supports 4 distinct silhouettes: hero (big left), tallRight (big right), companion (mid), sapling (small).
 */
function generateTreeBlueprint(kind, seed) {
    const rng = mulberry32(seed);
    const isHero = kind === "hero";
    const isTallRight = kind === "tallRight";
    const isSapling = kind === "sapling";
    const W = isHero ? 56 : isTallRight ? 52 : isSapling ? 28 : 38;
    const H = isHero ? 56 : isTallRight ? 52 : isSapling ? 30 : 40;
    const grid = Array.from({ length: H }, () => Array(W).fill("."));

    const baseX = isHero ? 15 : isTallRight ? 36 : isSapling ? 14 : 22;
    const leanDir = isHero || isSapling ? 1 : -1;

    // 1. Flared organic roots reaching exact bottom row (H - 1)
    const rootSpread = isHero ? 9 : isTallRight ? 8 : isSapling ? 4 : 6;
    drawPixelLine(grid, W, H, baseX - rootSpread, H - 1, baseX - 1, H - (isHero || isTallRight ? 9 : isSapling ? 5 : 6), 1.0, isHero || isTallRight ? 2.8 : isSapling ? 1.4 : 1.9, "B");
    drawPixelLine(grid, W, H, baseX + rootSpread + leanDir, H - 1, baseX + 1, H - (isHero || isTallRight ? 8 : isSapling ? 4 : 5), 1.0, isHero || isTallRight ? 2.6 : isSapling ? 1.3 : 1.8, "B");
    if (!isSapling) {
        drawPixelLine(grid, W, H, baseX - Math.round(rootSpread * 0.45), H - 1, baseX, H - 5, 1.3, 2.2, "B");
        drawPixelLine(grid, W, H, baseX + Math.round(rootSpread * 0.5), H - 1, baseX, H - 5, 1.3, 2.2, "B");
    }

    // 2. Sculptural curved trunk leaning gently inward
    const trunkTopX = baseX + leanDir * (isHero || isTallRight ? 4 : isSapling ? 2 : 3);
    const trunkTopY = isHero ? 22 : isTallRight ? 20 : isSapling ? 13 : 16;
    const midX = baseX + leanDir * 1;
    const midY = Math.round((H - 1 + trunkTopY) * 0.52);

    drawPixelLine(grid, W, H, baseX, H - 2, midX, midY, isHero || isTallRight ? 3.2 : isSapling ? 1.6 : 2.1, isHero || isTallRight ? 2.4 : isSapling ? 1.2 : 1.6, "B");
    drawPixelLine(grid, W, H, midX, midY, trunkTopX, trunkTopY, isHero || isTallRight ? 2.4 : isSapling ? 1.2 : 1.6, isHero || isTallRight ? 1.8 : isSapling ? 0.9 : 1.2, "B");

    // 3. Sweeping main limbs & layered dense canopy puffs
    const puffs = [];
    if (isHero) {
        drawPixelLine(grid, W, H, trunkTopX, trunkTopY, 34, 15, 1.7, 0.9, "B");
        drawPixelLine(grid, W, H, 26, 18, 43, 19, 1.2, 0.65, "B");
        drawPixelLine(grid, W, H, trunkTopX - 1, trunkTopY + 1, 18, 10, 1.5, 0.75, "B");
        drawPixelLine(grid, W, H, midX, midY - 6, 8, 18, 1.3, 0.65, "B");
        drawPixelLine(grid, W, H, 13, 22, 6, 25, 0.9, 0.55, "B");
        drawPixelLine(grid, W, H, midX + 2, midY - 5, 32, 27, 1.1, 0.6, "B");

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
    } else if (isTallRight) {
        // Grand sweeping right-side companion tree mirroring the hero silhouette gracefully
        drawPixelLine(grid, W, H, trunkTopX, trunkTopY, 17, 14, 1.7, 0.9, "B");
        drawPixelLine(grid, W, H, 23, 17, 9, 19, 1.2, 0.65, "B");
        drawPixelLine(grid, W, H, trunkTopX + 1, trunkTopY + 1, 32, 9, 1.5, 0.75, "B");
        drawPixelLine(grid, W, H, midX, midY - 6, 43, 16, 1.2, 0.65, "B");
        drawPixelLine(grid, W, H, midX - 2, midY - 5, 19, 25, 1.0, 0.6, "B");

        puffs.push(
            { x: 32, y: 7, rx: 11.6, ry: 7.4 },
            { x: 21, y: 10, rx: 12.0, ry: 8.0 },
            { x: 10, y: 15, rx: 10.6, ry: 7.0 },
            { x: 40, y: 13, rx: 9.8, ry: 6.8 },
            { x: 28, y: 16, rx: 10.6, ry: 6.8 },
            { x: 18, y: 21, rx: 9.2, ry: 5.8 },
            { x: 42, y: 20, rx: 8.0, ry: 5.2 },
            { x: 13, y: 19, rx: 8.0, ry: 5.2 },
            { x: 25, y: 14, rx: 9.2, ry: 6.0 }
        );
    } else if (isSapling) {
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
        drawPixelLine(grid, W, H, trunkTopX, trunkTopY, 10, 12, 1.3, 0.7, "B");
        drawPixelLine(grid, W, H, trunkTopX, trunkTopY, 22, 9, 1.3, 0.7, "B");
        drawPixelLine(grid, W, H, midX, midY - 4, 29, 15, 1.0, 0.6, "B");
        drawPixelLine(grid, W, H, trunkTopX - 1, trunkTopY + 1, 7, 17, 0.9, 0.55, "B");

        puffs.push(
            { x: 20, y: 7, rx: 9.8, ry: 6.6 },
            { x: 10, y: 10, rx: 9.2, ry: 6.4 },
            { x: 28, y: 13, rx: 8.8, ry: 6.0 },
            { x: 18, y: 14, rx: 8.8, ry: 5.6 },
            { x: 8, y: 17, rx: 7.0, ry: 5.0 },
            { x: 23, y: 11, rx: 7.4, ry: 5.4 }
        );
    }

    for (const p of puffs) {
        drawLeafPuff(grid, W, H, p.x, p.y, p.rx, p.ry, rng);
    }

    const leafMeta = {};
    const branchMeta = {};
    const leafCells = [];
    const maxBranchDist = Math.hypot(W * 0.65, H);
    for (let y = 0; y < H; y++) {
        for (let x = 0; x < W; x++) {
            const ch = grid[y][x];
            if (ch === "B") {
                const rootDist = Math.hypot((x - baseX) * 0.85, (H - 1 - y) * 1.15);
                branchMeta[`${y},${x}`] = { growOrder: Math.min(1, Math.max(0, rootDist / maxBranchDist)) };
            } else if (ch === "1" || ch === "2" || ch === "3") {
                const dist = Math.hypot(x - trunkTopX, y - trunkTopY);
                const bloomOrder = Math.min(1, Math.max(0, (dist / (isHero || isTallRight ? 26 : 16)) * 0.7 + rng() * 0.3));
                const fallOrder = Math.min(1, Math.max(0, (1 - y / H) * 0.25 + rng() * 0.75));
                leafMeta[`${y},${x}`] = { bloomOrder, fallOrder, dropped: false };
                leafCells.push({ x, y, ch });
            }
        }
    }

    return { W, H, grid, leafMeta, branchMeta, leafCells, baseX };
}

function randomizeTreeDurations(t) {
    t.bloomDur = randRange(3.2, 6.8);
    t.aliveDur = randRange(8.5, 16.5);
    t.fallDur = randRange(3.8, 7.2);
    t.bareDur = randRange(1.0, 2.6);
    t.witherDur = randRange(3.6, 5.2);
    t.growDur = randRange(4.8, 7.0);
    t.ambientLeafTimer = randRange(1.0, 3.2);
}

function pickNewTreeX(kind, drawW, vw, prevLeftX) {
    let minX = 8;
    let maxX = Math.max(minX + 10, vw - drawW - 10);
    if (kind === "hero") {
        minX = -Math.round(drawW * 0.05);
        maxX = Math.max(minX + 36, Math.round(vw * 0.14));
    } else if (kind === "tallRight") {
        minX = Math.max(8, vw - drawW - Math.round(vw * 0.09));
        maxX = Math.max(minX + 36, vw - drawW + Math.round(drawW * 0.05));
    } else if (kind === "midLeft") {
        minX = Math.round(vw * 0.14);
        maxX = Math.max(minX + 36, Math.round(vw * 0.36 - drawW));
    } else if (kind === "midRight") {
        minX = Math.round(vw * 0.60);
        maxX = Math.max(minX + 36, Math.round(vw * 0.84 - drawW));
    } else if (kind === "saplingA") {
        minX = Math.round(vw * 0.28);
        maxX = Math.max(minX + 36, Math.round(vw * 0.50 - drawW));
    } else {
        minX = Math.round(vw * 0.48);
        maxX = Math.max(minX + 36, Math.round(vw * 0.72 - drawW));
    }
    const minJump = Math.max(36, Math.round(vw * 0.05));
    for (let attempt = 0; attempt < 12; attempt++) {
        const candidate = Math.round(randRange(minX, maxX));
        if (prevLeftX == null || Math.abs(candidate - prevLeftX) >= minJump) {
            return candidate;
        }
    }
    return Math.round(randRange(minX, maxX));
}

function generateHangingBush(slot, seed) {
    const rng = mulberry32(seed);
    let W = 56;
    let H = 28;
    let clusters = [];
    let vines = [];

    // Thicker, fuller overhanging foliage canopy clusters tucked flush under .app-nav
    if (slot === "left") {
        W = 60;
        H = 29;
        clusters = [
            { x: 6, y: 4, rx: 10.5, ry: 9.2 },
            { x: 18, y: 2, rx: 10.8, ry: 8.2 },
            { x: 31, y: 1, rx: 10.2, ry: 6.8 },
            { x: 43, y: 1, rx: 9.6, ry: 5.6 },
            { x: 54, y: 0, rx: 7.4, ry: 4.0 },
            { x: 4, y: 11, rx: 7.2, ry: 6.4 },
            { x: 15, y: 9, rx: 7.8, ry: 5.8 },
            { x: 26, y: 6, rx: 7.2, ry: 4.8 },
        ];
        vines = [3, 8, 13, 19, 25, 31, 38, 45, 52];
    } else if (slot === "midLeft") {
        W = 46;
        H = 20;
        clusters = [
            { x: 8, y: 1, rx: 9.0, ry: 6.0 },
            { x: 21, y: 2, rx: 10.4, ry: 7.2 },
            { x: 35, y: 1, rx: 9.2, ry: 5.8 },
            { x: 16, y: 6, rx: 6.8, ry: 4.4 },
            { x: 28, y: 5, rx: 6.6, ry: 4.0 },
        ];
        vines = [6, 12, 18, 25, 31, 38];
    } else if (slot === "center") {
        W = 44;
        H = 18;
        clusters = [
            { x: 9, y: 1, rx: 8.8, ry: 5.4 },
            { x: 22, y: 1, rx: 9.8, ry: 6.4 },
            { x: 35, y: 1, rx: 8.6, ry: 5.2 },
            { x: 22, y: 5, rx: 6.8, ry: 3.8 },
        ];
        vines = [7, 15, 22, 29, 36];
    } else if (slot === "midRight") {
        W = 48;
        H = 21;
        clusters = [
            { x: 9, y: 1, rx: 9.4, ry: 6.2 },
            { x: 24, y: 2, rx: 10.6, ry: 7.4 },
            { x: 38, y: 1, rx: 9.2, ry: 6.0 },
            { x: 18, y: 6, rx: 6.6, ry: 4.2 },
            { x: 30, y: 6, rx: 6.8, ry: 4.2 },
        ];
        vines = [6, 13, 20, 27, 34, 41];
    } else {
        W = 58;
        H = 28;
        clusters = [
            { x: 52, y: 4, rx: 10.4, ry: 9.0 },
            { x: 40, y: 2, rx: 10.6, ry: 8.0 },
            { x: 27, y: 1, rx: 9.8, ry: 6.6 },
            { x: 15, y: 1, rx: 9.2, ry: 5.4 },
            { x: 5, y: 0, rx: 6.8, ry: 3.8 },
            { x: 53, y: 11, rx: 7.0, ry: 6.2 },
            { x: 42, y: 9, rx: 7.6, ry: 5.6 },
            { x: 30, y: 6, rx: 6.8, ry: 4.6 },
        ];
        vines = [54, 48, 42, 35, 28, 21, 14, 7];
    }

    const grid = Array.from({ length: H }, () => Array(W).fill("."));
    for (const c of clusters) {
        drawLeafPuff(grid, W, H, c.x, c.y, c.rx, c.ry, rng);
    }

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
            grid[vy][vx] = k === len ? "3" : k % 2 === 0 ? "1" : "2";
        }
    }

    return { slot, W, H, grid, swaySeed: rng() * Math.PI * 2 };
}

function getGroundY(vh) {
    const footer = document.querySelector(".app-footer");
    if (footer) {
        const rect = footer.getBoundingClientRect();
        if (rect.top > 120) return Math.min(Math.round(rect.top), vh);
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
    const bpKind = kind === "saplingA" || kind === "saplingB" ? "sapling" : kind === "midLeft" || kind === "midRight" ? "companion" : kind;
    const bp = generateTreeBlueprint(bpKind, seedOffset);
    const groundY = getGroundY(vh);
    const navBottom = getNavBottom();
    const availH = Math.max(220, groundY - navBottom - 16);

    // Strictly MAX 2 big trees ("hero" & "tallRight"); remaining 4 are medium & small
    const isHero = kind === "hero";
    const isTallRight = kind === "tallRight";
    const isMid = kind === "midLeft" || kind === "midRight";
    const targetH = isHero
        ? availH * 0.90
        : isTallRight
        ? availH * 0.84
        : isMid
        ? availH * (kind === "midLeft" ? 0.54 : 0.50)
        : availH * (kind === "saplingA" ? 0.36 : 0.31);
    const maxPx = isHero ? 11 : isTallRight ? 10 : isMid ? 8 : 7;
    const px = Math.max(4, Math.min(maxPx, Math.floor(targetH / bp.H)));

    const drawW = bp.W * px;
    const leftX = isHero
        ? Math.max(-Math.round(drawW * 0.04), 8)
        : isTallRight
        ? Math.min(vw - drawW + Math.round(drawW * 0.04), vw - drawW - 8)
        : kind === "midLeft"
        ? Math.round(vw * 0.25 - drawW / 2)
        : kind === "midRight"
        ? Math.round(vw * 0.74 - drawW / 2)
        : kind === "saplingA"
        ? Math.round(vw * 0.40 - drawW / 2)
        : Math.round(vw * 0.58 - drawW / 2);

    const startOptions = isHero || isTallRight ? ["alive", "alive", "bloom"] : ["alive", "bloom", "fall"];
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
        shakeAmp: 0,
        shakePhase: 0,
        lastHoverDrop: 0,
        lastWindGustId: -1,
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
        lm.bloomOrder = Math.min(1, Math.max(0, lm.bloomOrder * 0.65 + Math.random() * 0.35));
        lm.fallOrder = Math.min(1, Math.max(0, Math.random() * 0.85 + lm.fallOrder * 0.15));
    }
    t.fallenPile = [];
}

// Draw a classic curling pixelated wind ribbon (100% crisp squares, zero smooth curves!)
function drawPixelWindGust(ctx, gust, isDark) {
    const unit = 4;
    const dir = gust.dir;
    const col = isDark ? "rgba(220, 224, 232," : "rgba(116, 130, 124,";
    const alphaBase = gust.alpha * (isDark ? 0.34 : 0.28);

    ctx.save();
    for (const r of gust.ribbons) {
        const headX = gust.x + r.xOffset;
        const baseY = r.y;
        const lenSteps = r.steps;
        for (let i = 0; i < lenSteps; i++) {
            const t = i / lenSteps;
            const px = Math.round(headX - dir * i * unit * 2);
            // Gentle undulating wave strictly snapped to pixel rows
            const waveY = Math.round(Math.sin(t * Math.PI * 2 + gust.wavePhase + r.phase) * 1.4) * unit;
            const fade = Math.sin(t * Math.PI);
            if (fade <= 0.08) continue;
            ctx.fillStyle = `${col} ${(alphaBase * fade).toFixed(3)})`;
            ctx.fillRect(px, baseY + waveY, unit * 2, unit);
        }
        // Small retro curling spiral loop at the trailing tail
        if (r.curl) {
            const tailX = Math.round(headX - dir * (lenSteps - 2) * unit * 2);
            const curlY = baseY - r.curlDir * unit;
            ctx.fillStyle = `${col} ${(alphaBase * 0.85).toFixed(3)})`;
            ctx.fillRect(tailX, curlY, unit * 2, unit);
            ctx.fillRect(tailX - dir * unit * 2, curlY - r.curlDir * unit, unit, unit);
            ctx.fillRect(tailX - dir * unit * 2, curlY - r.curlDir * unit * 2, unit * 2, unit);
            ctx.fillRect(tailX + dir * unit, curlY - r.curlDir * unit * 2, unit, unit);
        }
    }
    ctx.restore();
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

        // 6 grounded trees (STRICTLY 2 BIG max: hero + tallRight; 2 medium + 2 small).
        // Because at most 1 tree may wither/relocate at once, >= 5 trees are ALWAYS on screen!
        const trees = [
            createGroundedTree("hero", 0, 4201, vw, vh),
            createGroundedTree("tallRight", 3, 5507, vw, vh),
            createGroundedTree("midLeft", 1, 6829, vw, vh),
            createGroundedTree("midRight", 2, 7733, vw, vh),
            createGroundedTree("saplingA", 3, 9157, vw, vh),
            createGroundedTree("saplingB", 0, 9871, vw, vh),
        ];

        // 5 thick, lush trailing top bushes tucked seamlessly under .app-nav across the width
        const topBushes = [
            generateHangingBush("left", 1903),
            generateHangingBush("midLeft", 3181),
            generateHangingBush("center", 4019),
            generateHangingBush("midRight", 4423),
            generateHangingBush("right", 6029),
        ];

        let navBottomY = getNavBottom();
        const navEl = document.querySelector(".app-nav");
        const footerEl = document.querySelector(".app-footer");

        // Random ambient rolling wind gusts + drifting cherry blossom petal showers
        let windGusts = [];
        let nextWindTimer = randRange(5.5, 11.5);
        let gustSeq = 1;

        let blossomPetals = [];
        let nextBlossomTimer = randRange(4.0, 9.0);
        let blossomShowerLeft = 0;

        // Track mouse passively so canvas stays pointer-events: none (zero UI blocking!)
        let lastMouseX = -999;
        const onMouseMove = (e) => {
            if (prefersReduced || vw < 960) return;
            const mx = e.clientX;
            const my = e.clientY;
            const dx = lastMouseX === -999 ? 0 : mx - lastMouseX;
            lastMouseX = mx;
            const speed = Math.min(28, Math.abs(dx) + 2);
            const nowMs = performance.now();

            for (const t of trees) {
                if (t.phase === "bare" || t.phase === "wither" || t.phase === "grow_trunk") continue;
                const treeW = t.bp.W * t.px;
                const treeH = t.bp.H * t.px;
                const topY = t.groundY - treeH;
                const canopyBottomY = t.groundY - treeH * 0.28;
                if (mx >= t.leftX && mx <= t.leftX + treeW && my >= topY && my <= canopyBottomY) {
                    t.shakeAmp = Math.min(12, Math.max(t.shakeAmp, 3.2 + speed * 0.25));
                    if (nowMs - t.lastHoverDrop > 110 && t.fallingLeaves.length < 56) {
                        t.lastHoverDrop = nowMs;
                        const dropCount = Math.random() < 0.4 ? 2 : 1;
                        const gx = Math.max(0, Math.min(t.bp.W - 1, Math.round((mx - t.leftX) / t.px)));
                        const gy = Math.max(0, Math.min(t.bp.H - 1, Math.round((my - topY) / t.px)));
                        const isBlossom = SEASON_PALETTES[t.seasonIdx % SEASON_PALETTES.length].name === "blossom";
                        for (let k = 0; k < dropCount; k++) {
                            const ch = isBlossom ? "3" : String(Math.floor(randRange(1, 4)));
                            t.fallingLeaves.push({
                                x: t.leftX + gx * t.px + randRange(-t.px, t.px),
                                y: topY + gy * t.px + randRange(-t.px, t.px),
                                vx: (dx >= 0 ? 1 : -1) * randRange(12, 34),
                                vy: randRange(20, 42),
                                swayAmp: randRange(14, 26),
                                swayFreq: randRange(1.8, 3.0),
                                phase: Math.random() * Math.PI * 2,
                                ch,
                                groundY: t.groundY - t.px + Math.random() * 2,
                                alpha: 0.94,
                                blown: false,
                            });
                        }
                    }
                }
            }
        };
        window.addEventListener("mousemove", onMouseMove, { passive: true });

        const spawnWindGust = () => {
            const dir = Math.random() < 0.78 ? 1 : -1;
            const startX = dir === 1 ? -220 : vw + 220;
            const bandY = randRange(navBottomY + 60, Math.max(navBottomY + 140, vh - 120));
            const ribbons = [
                { xOffset: 0, y: Math.round(bandY), steps: Math.floor(randRange(18, 28)), phase: 0, curl: true, curlDir: 1 },
                { xOffset: -dir * Math.round(randRange(40, 110)), y: Math.round(bandY + randRange(36, 78)), steps: Math.floor(randRange(14, 24)), phase: 1.8, curl: Math.random() < 0.7, curlDir: -1 },
                { xOffset: -dir * Math.round(randRange(10, 80)), y: Math.round(bandY - randRange(30, 68)), steps: Math.floor(randRange(12, 20)), phase: 3.4, curl: true, curlDir: 1 },
            ];
            windGusts.push({
                id: gustSeq++,
                x: startX,
                dir,
                speed: randRange(340, 520),
                alpha: 0,
                life: 0,
                maxLife: (vw + 680) / 380,
                wavePhase: Math.random() * Math.PI * 2,
                ribbons,
            });
        };

        const spawnBlossomPetal = () => {
            const isDark = themeRef.current === "dark";
            const palette = isDark ? BLOSSOM_PETALS_DARK : BLOSSOM_PETALS_LIGHT;
            blossomPetals.push({
                x: randRange(-60, vw * 0.85),
                y: randRange(navBottomY - 12, navBottomY + 120),
                vx: randRange(22, 54),
                vy: randRange(22, 46),
                swayAmp: randRange(16, 34),
                swayFreq: randRange(1.4, 2.6),
                phase: Math.random() * Math.PI * 2,
                size: Math.random() < 0.45 ? 5 : 4,
                color: palette[Math.floor(Math.random() * palette.length)],
                alpha: randRange(0.55, 0.85),
                tilt: Math.random() < 0.5,
            });
        };

        const drawHangingBush = (bush, seasonIdx, colorBlend, nowSec) => {
            const px = Math.max(5, Math.min(7, Math.floor(vw / 205)));
            const palette = getBlendedPalette(seasonIdx, colorBlend, themeRef.current === "dark");
            const drawW = bush.W * px;
            let startX = -px;
            if (bush.slot === "left") startX = -px;
            else if (bush.slot === "midLeft") startX = Math.round(vw * 0.28 - drawW / 2);
            else if (bush.slot === "center") startX = Math.round(vw * 0.50 - drawW / 2);
            else if (bush.slot === "midRight") startX = Math.round(vw * 0.72 - drawW / 2);
            else startX = vw - drawW + px;

            const startY = navBottomY;

            ctx.save();
            // Richer, thicker canopy presence while staying softly behind Spidey & cards
            ctx.globalAlpha = themeRef.current === "dark" ? 0.29 : 0.31;
            for (let y = 0; y < bush.H; y++) {
                const row = bush.grid[y];
                const sway =
                    !prefersReduced && y >= 4
                        ? Math.round(Math.sin(nowSec * 0.95 + bush.swaySeed + y * 0.25) * 0.75) * Math.max(1, Math.round(px * 0.22))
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

        const spawnLeaf = (t, gx, gy, ch, windBias = 1, boostVx = 0) => {
            const sx = t.leftX + gx * t.px;
            const sy = t.groundY - (t.bp.H - gy) * t.px;
            t.fallingLeaves.push({
                x: sx,
                y: sy,
                vx: windBias * (10 + Math.random() * 18) + boostVx,
                vy: 18 + Math.random() * 20,
                swayAmp: 14 + Math.random() * 20,
                swayFreq: 1.5 + Math.random() * 1.4,
                phase: Math.random() * Math.PI * 2,
                ch,
                groundY: t.groundY - t.px + Math.random() * 2,
                alpha: 0.92,
                blown: boostVx !== 0,
            });
        };

        const drawTree = (t, nowSec) => {
            const { bp, px, leftX, groundY } = t;
            const palette = getBlendedPalette(t.seasonIdx, t.colorPhase, themeRef.current === "dark");

            const baseAlpha = themeRef.current === "dark" ? 0.36 : 0.42;
            const windDir = t.kind === "tallRight" || t.kind === "companion" ? -1 : 1;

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
                branchVisible = Math.max(0, 1 - t.timer / t.witherDur);
            } else if (t.phase === "grow_trunk") {
                bloomProgress = 0;
                branchVisible = Math.min(1, Math.pow(t.timer / t.growDur, 0.85));
            }

            const trunkAnchorX = leftX + (bp.baseX ?? 15) * px;
            ctx.save();
            ctx.globalAlpha = (themeRef.current === "dark" ? 0.22 : 0.14) * Math.max(0.25, branchVisible);
            ctx.fillStyle = palette.B;
            const stripW = (t.kind === "hero" || t.kind === "tallRight" ? 26 : t.kind === "sapling" ? 12 : 18) * px * Math.max(0.3, branchVisible);
            ctx.fillRect(Math.round(trunkAnchorX - stripW / 2), groundY - Math.round(px * 0.5), stripW, Math.round(px * 0.65));

            ctx.globalAlpha = baseAlpha;
            const ambientSway =
                !prefersReduced && (t.phase === "alive" || t.phase === "fall" || t.phase === "bloom")
                    ? Math.round(Math.sin(nowSec * 0.72 + t.swaySeed) * 0.75) * Math.max(1, Math.round(px * 0.28))
                    : 0;
            const shakeOffset = t.shakeAmp > 0.15 ? Math.round(Math.sin(t.shakePhase) * t.shakeAmp) : 0;

            for (let y = 0; y < bp.H; y++) {
                const drawY = groundY - (bp.H - y) * px;
                const heightFactor = Math.max(0, 1 - y / (bp.H * 0.68));
                const rowShift = y < bp.H * 0.45 ? ambientSway + Math.round(shakeOffset * heightFactor) : Math.round(shakeOffset * heightFactor * 0.35);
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

            // Fallen pixel leaves settled along ground line
            for (const f of t.fallenPile) {
                ctx.globalAlpha = baseAlpha * f.alpha;
                ctx.fillStyle = palette[f.ch];
                ctx.fillRect(Math.round(f.x), Math.round(f.y), px, Math.max(3, Math.round(px * 0.72)));
            }

            // Mid-air drifting & wind-blown leaves
            for (const lf of t.fallingLeaves) {
                ctx.globalAlpha = baseAlpha * lf.alpha * 1.15;
                ctx.fillStyle = palette[lf.ch];
                ctx.fillRect(Math.round(lf.x), Math.round(lf.y), px, Math.max(3, Math.round(px * 0.75)));
            }

            ctx.restore();
        };

        let rafId = 0;
        let lastTs = performance.now();

        const tick = (now) => {
            const dt = Math.min(0.06, (now - lastTs) / 1000);
            lastTs = now;
            const nowSec = now / 1000;

            if (navEl) {
                navBottomY = Math.max(0, Math.round(navEl.getBoundingClientRect().bottom));
            }
            const curGroundY = footerEl ? Math.min(Math.round(footerEl.getBoundingClientRect().top), vh) : vh;
            for (const t of trees) {
                t.groundY = Math.max(navBottomY + 180, curGroundY);
            }

            ctx.clearRect(0, 0, vw, vh);

            if (vw >= 960) {
                // 5 thick hanging pixel bushes tucked cleanly under .app-nav
                drawHangingBush(topBushes[0], trees[0].seasonIdx, trees[0].colorPhase, nowSec);
                drawHangingBush(topBushes[1], trees[2].seasonIdx, trees[2].colorPhase, nowSec);
                drawHangingBush(topBushes[2], trees[4].seasonIdx, trees[4].colorPhase, nowSec);
                drawHangingBush(topBushes[3], trees[3].seasonIdx, trees[3].colorPhase, nowSec);
                drawHangingBush(topBushes[4], trees[1].seasonIdx, trees[1].colorPhase, nowSec);

                // Spawn & advance random pixelated rolling wind gusts
                if (!prefersReduced) {
                    nextWindTimer -= dt;
                    if (nextWindTimer <= 0 && windGusts.length < 2) {
                        spawnWindGust();
                        nextWindTimer = randRange(11.0, 22.0);
                    }
                }

                for (let wi = windGusts.length - 1; wi >= 0; wi--) {
                    const g = windGusts[wi];
                    g.life += dt;
                    g.x += g.dir * g.speed * dt;
                    g.wavePhase += dt * 3.8;
                    const progress = g.life / g.maxLife;
                    g.alpha = progress < 0.14 ? progress / 0.14 : progress > 0.8 ? Math.max(0, (1 - progress) / 0.2) : 1;

                    // Gust sweeping across each tree -> shake canopy, shed leaves, sweep away fallen leaves!
                    for (const t of trees) {
                        const center = t.leftX + (t.bp.W * t.px) / 2;
                        const crossed = g.dir === 1 ? g.x >= center - 80 : g.x <= center + 80;
                        if (crossed && t.lastWindGustId !== g.id) {
                            t.lastWindGustId = g.id;
                            if (t.phase !== "bare" && t.phase !== "wither" && t.phase !== "grow_trunk") {
                                t.shakeAmp = Math.max(t.shakeAmp, 10.5);
                                const burst = Math.min(8, Math.max(3, Math.floor(t.bp.leafCells.length * 0.015)));
                                for (let b = 0; b < burst && t.fallingLeaves.length < 64; b++) {
                                    const pick = t.bp.leafCells[Math.floor(Math.random() * t.bp.leafCells.length)];
                                    spawnLeaf(t, pick.x, pick.y, pick.ch, g.dir, g.dir * randRange(120, 240));
                                }
                            }
                            // Lift EVERY settled fallen leaf off the ground and blow it away!
                            for (const f of t.fallenPile) {
                                t.fallingLeaves.push({
                                    x: f.x,
                                    y: f.y - 2,
                                    vx: g.dir * randRange(180, 340),
                                    vy: randRange(-62, -16),
                                    swayAmp: randRange(8, 22),
                                    swayFreq: randRange(2.4, 3.8),
                                    phase: Math.random() * Math.PI * 2,
                                    ch: f.ch,
                                    groundY: t.groundY - t.px,
                                    alpha: Math.min(1, f.alpha),
                                    blown: true,
                                });
                            }
                            t.fallenPile = [];
                        }
                    }

                    // Sweep floating sakura petals along with the gust too
                    for (const pt of blossomPetals) {
                        if (Math.abs(pt.x - g.x) < 220) {
                            pt.vx += g.dir * 260 * dt;
                        }
                    }

                    drawPixelWindGust(ctx, g, themeRef.current === "dark");
                    if ((g.dir === 1 && g.x > vw + 520) || (g.dir === -1 && g.x < -520) || g.life > g.maxLife + 1.5) {
                        windGusts.splice(wi, 1);
                    }
                }

                // Update & draw all 4 grounded evolving trees
                for (const t of trees) {
                    if (!prefersReduced) {
                        t.timer += dt;

                        // Damped spring wobble from mouse-over or wind gusts
                        if (t.shakeAmp > 0.05) {
                            t.shakePhase += dt * 26;
                            t.shakeAmp *= Math.pow(0.08, dt);
                        } else {
                            t.shakeAmp = 0;
                        }

                        if (t.phase === "alive") {
                            t.ambientLeafTimer -= dt;
                            if (t.ambientLeafTimer <= 0 && t.fallingLeaves.length < 10 && t.bp.leafCells.length > 0) {
                                t.ambientLeafTimer = randRange(1.4, 3.2);
                                const pick = t.bp.leafCells[Math.floor(Math.random() * t.bp.leafCells.length)];
                                spawnLeaf(t, pick.x, pick.y, pick.ch, t.kind === "tallRight" || t.kind === "companion" ? -1 : 1);
                            }
                        }

                        for (let j = t.fallingLeaves.length - 1; j >= 0; j--) {
                            const lf = t.fallingLeaves[j];
                            if (lf.blown) {
                                // Gust-swept leaves arc gracefully off-screen!
                                lf.x += lf.vx * dt;
                                lf.vy += 42 * dt;
                                lf.y += (lf.vy + Math.sin(nowSec * lf.swayFreq + lf.phase) * 18) * dt;
                                lf.alpha -= dt * 0.24;
                                if (lf.alpha <= 0 || lf.x < -80 || lf.x > vw + 80 || lf.y > vh + 40) {
                                    t.fallingLeaves.splice(j, 1);
                                }
                            } else {
                                lf.y += lf.vy * dt;
                                lf.x += (lf.vx + Math.sin(nowSec * lf.swayFreq + lf.phase) * lf.swayAmp) * dt;
                                if (lf.y >= lf.groundY) {
                                    t.fallenPile.push({ x: lf.x, y: lf.groundY, ch: lf.ch, alpha: 0.9 });
                                    if (t.fallenPile.length > 48) t.fallenPile.shift();
                                    t.fallingLeaves.splice(j, 1);
                                }
                            }
                        }

                        if (t.phase === "alive") {
                            t.colorPhase = Math.min(0.65, (t.timer / t.aliveDur) * 0.65);
                        } else if (t.phase === "fall") {
                            t.colorPhase = Math.min(1, 0.65 + (t.timer / t.fallDur) * 0.35);
                        } else if (t.phase === "grow_trunk" || t.phase === "bloom") {
                            t.colorPhase = 0;
                        }

                        if (t.phase === "bare" || t.phase === "wither") {
                            for (const p of t.fallenPile) p.alpha = Math.max(0, p.alpha - dt * 0.35);
                        }

                        if (t.phase === "alive" && t.timer >= t.aliveDur) {
                            t.phase = "fall";
                            t.timer = 0;
                        } else if (t.phase === "fall" && t.timer >= t.fallDur) {
                            t.phase = "bare";
                            t.timer = 0;
                        } else if (t.phase === "bare" && t.timer >= t.bareDur) {
                            t.cyclesCompleted += 1;
                            const someoneRelocating = trees.some(
                                (other) => other !== t && (other.phase === "wither" || other.phase === "grow_trunk")
                            );
                            if (t.cyclesCompleted >= t.cyclesBeforeMove && !someoneRelocating) {
                                t.phase = "wither";
                                t.timer = 0;
                            } else {
                                resetLeavesForNextSeason(t);
                                t.colorPhase = 0;
                                t.phase = "bloom";
                                t.timer = 0;
                            }
                        } else if (t.phase === "wither" && t.timer >= t.witherDur) {
                            const newSeed = Math.floor(Math.random() * 90000) + 1000;
                            const nextSeason = (t.seasonIdx + 1) % SEASON_PALETTES.length;
                            const bpKind =
                                t.kind === "saplingA" || t.kind === "saplingB"
                                    ? "sapling"
                                    : t.kind === "midLeft" || t.kind === "midRight"
                                    ? "companion"
                                    : t.kind;
                            const newBp = generateTreeBlueprint(bpKind, newSeed);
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

                // Random drifting cherry blossom petal showers across the screen!
                if (!prefersReduced) {
                    nextBlossomTimer -= dt;
                    if (nextBlossomTimer <= 0) {
                        blossomShowerLeft = randRange(5.0, 9.0);
                        nextBlossomTimer = randRange(16.0, 30.0);
                    }
                    if (blossomShowerLeft > 0) {
                        blossomShowerLeft -= dt;
                        if (Math.random() < dt * 7.5 && blossomPetals.length < 44) {
                            spawnBlossomPetal();
                        }
                    }
                }

                for (let pi = blossomPetals.length - 1; pi >= 0; pi--) {
                    const pt = blossomPetals[pi];
                    pt.x += (pt.vx + Math.sin(nowSec * pt.swayFreq + pt.phase) * pt.swayAmp) * dt;
                    pt.y += pt.vy * dt;
                    ctx.save();
                    ctx.globalAlpha = pt.alpha * (themeRef.current === "dark" ? 0.85 : 0.78);
                    ctx.fillStyle = pt.color;
                    const pw = pt.tilt ? pt.size + 1 : pt.size;
                    const ph = pt.tilt ? pt.size - 1 : pt.size;
                    ctx.fillRect(Math.round(pt.x), Math.round(pt.y), pw, Math.max(3, ph));
                    ctx.fillRect(Math.round(pt.x + 2), Math.round(pt.y - 2), 2, 2);
                    ctx.restore();
                    if (pt.y > vh + 24 || pt.x > vw + 60 || pt.x < -90) {
                        blossomPetals.splice(pi, 1);
                    }
                }
            }

            if (!prefersReduced) {
                rafId = requestAnimationFrame(tick);
            }
        };

        const onResize = () => {
            resize();
            trees[0] = createGroundedTree("hero", trees[0].seasonIdx, 4201, vw, vh);
            trees[1] = createGroundedTree("tallRight", trees[1].seasonIdx, 5507, vw, vh);
            trees[2] = createGroundedTree("midLeft", trees[2].seasonIdx, 6829, vw, vh);
            trees[3] = createGroundedTree("midRight", trees[3].seasonIdx, 7733, vw, vh);
            trees[4] = createGroundedTree("saplingA", trees[4].seasonIdx, 9157, vw, vh);
            trees[5] = createGroundedTree("saplingB", trees[5].seasonIdx, 9871, vw, vh);
        };

        window.addEventListener("resize", onResize);
        rafId = requestAnimationFrame(tick);

        return () => {
            cancelAnimationFrame(rafId);
            window.removeEventListener("resize", onResize);
            window.removeEventListener("mousemove", onMouseMove);
        };
    }, []);

    return <canvas ref={canvasRef} className="pixel-trees-canvas" aria-hidden="true" />;
}

export default PixelTrees;
