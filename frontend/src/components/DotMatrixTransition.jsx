import { useEffect, useRef, useState } from "react";

/**
 * Full-screen canvas reveal transition:
 * 1) Hanging micro-chains drop from the top edge carrying emerald dot-matrix beads
 * 2) Beads lock to form the page title in dot-matrix
 * 3) Chains retract and dots morph into crisp bold typography, then fade away cleanly
 */
function DotMatrixTransition({ title, triggerKey, enabled, theme = "light" }) {
    const overlayRef = useRef(null);
    const canvasRef = useRef(null);
    const [active, setActive] = useState(() => Boolean(enabled && title));

    const themeRef = useRef(theme);
    useEffect(() => {
        themeRef.current = theme;
    }, [theme]);

    useEffect(() => {
        if (!enabled || !title) {
            setActive(false);
            return;
        }
        setActive(true);
    }, [title, triggerKey, enabled]);

    useEffect(() => {
        if (!active || !enabled || !title) return;

        const canvas = canvasRef.current;
        const overlay = overlayRef.current;
        if (!canvas || !overlay) return;

        let cancelled = false;
        let rafId = null;
        overlay.style.opacity = "1";

        const ctx = canvas.getContext("2d");
        const dpr = Math.min(window.devicePixelRatio || 1, 2);
        const width = window.innerWidth || 1280;
        const height = window.innerHeight || 720;

        canvas.width = Math.floor(width * dpr);
        canvas.height = Math.floor(height * dpr);
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

        const displayText = title.toUpperCase();
        const fontSize = Math.max(
            38,
            Math.min(96, Math.floor((width * 0.78) / Math.max(displayText.length * 0.65, 6)))
        );
        const fontSpec = `800 ${fontSize}px Inter, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif`;

        // Offscreen rasterization to sample crisp dot-matrix positions
        const off = document.createElement("canvas");
        off.width = width;
        off.height = height;
        const octx = off.getContext("2d", { willReadFrequently: true });
        octx.fillStyle = "#000000";
        octx.textAlign = "center";
        octx.textBaseline = "middle";
        octx.font = fontSpec;
        octx.fillText(displayText, width / 2, height / 2);

        const step = width < 700 ? 6 : 7;
        const imgData = octx.getImageData(0, 0, width, height).data;
        const dots = [];
        const colMaxY = new Map();
        const palette =
            themeRef.current === "dark"
                ? ["#059669", "#10b981", "#34d399", "#a7f3d0"]
                : ["#064e3b", "#047857", "#059669", "#10b981"];

        const yStart = Math.max(0, Math.floor(height * 0.25));
        const yEnd = Math.min(height, Math.floor(height * 0.75));
        const xStart = Math.max(0, Math.floor(width * 0.05));
        const xEnd = Math.min(width, Math.floor(width * 0.95));

        for (let y = yStart; y < yEnd; y += step) {
            for (let x = xStart; x < xEnd; x += step) {
                const alpha = imgData[(y * width + x) * 4 + 3];
                if (alpha > 85) {
                    const colIdx = Math.floor(x / step);
                    const prev = colMaxY.get(colIdx) || 0;
                    if (y > prev) colMaxY.set(colIdx, y);

                    const normX = x / width;
                    const delay = (normX * 0.24) + ((Math.sin(x * 0.06 + y * 0.04) + 1) * 0.05);
                    dots.push({
                        x,
                        y,
                        colIdx,
                        r: (step * 0.35) * (0.78 + (alpha / 255) * 0.35),
                        color: palette[(colIdx + Math.floor(y / step)) % palette.length],
                        delay,
                    });
                }
            }
        }

        // One hanging chain per populated column (or every 2nd column on dense screens)
        const chains = [];
        colMaxY.forEach((maxY, colIdx) => {
            if (colIdx % 2 === 0) {
                const x = colIdx * step;
                const delay = (x / width) * 0.22;
                chains.push({ x, maxY, delay });
            }
        });

        const TOTAL_MS = 1450;
        const startTime = performance.now();
        const easeOutBack = (t) => {
            const c1 = 1.15;
            const c3 = c1 + 1;
            return 1 + c3 * Math.pow(t - 1, 3) + c1 * Math.pow(t - 1, 2);
        };
        const easeInOutCubic = (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);

        const render = (now) => {
            if (cancelled) return;
            const elapsed = now - startTime;
            const p = Math.min(elapsed / TOTAL_MS, 1);

            ctx.clearRect(0, 0, width, height);

            // Phases:
            // 0.00..0.45 : chains drop from top edge & dots snap into the word
            // 0.45..0.72 : chains retract upward while dots morph into solid bold word
            // 0.72..1.00 : clean bold word lingers briefly then entire overlay fades out
            const chainAlpha = p < 0.44 ? 1 : Math.max(0, 1 - (p - 0.44) / 0.20);
            const dotAlpha = p < 0.50 ? 1 : Math.max(0, 1 - (p - 0.50) / 0.24);
            const boldAlpha =
                p < 0.44
                    ? 0
                    : p < 0.66
                        ? easeInOutCubic((p - 0.44) / 0.22)
                        : 1;

            if (p >= 0.76) {
                overlay.style.opacity = String(Math.max(0, 1 - (p - 0.76) / 0.24));
            }

            // Draw hanging vertical chains from y=0
            if (chainAlpha > 0.01) {
                ctx.save();
                for (let i = 0; i < chains.length; i++) {
                    const c = chains[i];
                    const dropP = Math.max(0, Math.min(1, (p - c.delay * 0.7) / 0.32));
                    if (dropP <= 0.01) continue;

                    const curBottom = c.maxY * Math.min(1.04, easeOutBack(dropP));
                    const curTop = p > 0.44 ? curBottom * Math.min(1, (p - 0.44) / 0.20) : 0;

                    ctx.globalAlpha = 0.28 * chainAlpha;
                    ctx.strokeStyle = "#059669";
                    ctx.lineWidth = 1.1;
                    ctx.beginPath();
                    ctx.moveTo(c.x, curTop);
                    ctx.lineTo(c.x, curBottom);
                    ctx.stroke();

                    // Small chain links along the strand
                    ctx.fillStyle = "#047857";
                    ctx.globalAlpha = 0.42 * chainAlpha;
                    for (let ly = curTop + 6; ly < curBottom - 4; ly += 12) {
                        ctx.beginPath();
                        ctx.arc(c.x, ly, 1.35, 0, Math.PI * 2);
                        ctx.fill();
                    }
                }
                ctx.restore();
            }

            // Draw falling / coalescing dot-matrix word
            if (dotAlpha > 0.01) {
                ctx.save();
                for (let i = 0; i < dots.length; i++) {
                    const d = dots[i];
                    const localP = Math.max(0, Math.min(1, (p - d.delay * 0.7) / 0.34));
                    if (localP <= 0.01) continue;

                    const curY = d.y * easeOutBack(localP);
                    ctx.globalAlpha = Math.min(1, localP * 1.35) * dotAlpha;
                    ctx.fillStyle = d.color;
                    ctx.beginPath();
                    ctx.arc(d.x, curY, d.r, 0, Math.PI * 2);
                    ctx.fill();
                }
                ctx.restore();
            }

            // Draw crisp solid bold typography during morph + reveal
            if (boldAlpha > 0.01) {
                ctx.save();
                ctx.globalAlpha = boldAlpha;
                ctx.fillStyle = "#064e3b";
                ctx.textAlign = "center";
                ctx.textBaseline = "middle";
                ctx.font = fontSpec;
                ctx.fillText(displayText, width / 2, height / 2);
                ctx.restore();
            }

            if (p < 1) {
                rafId = requestAnimationFrame(render);
            } else {
                setActive(false);
            }
        };

        rafId = requestAnimationFrame(render);
        const safetyTimer = setTimeout(() => {
            if (!cancelled) setActive(false);
        }, TOTAL_MS + 250);

        return () => {
            cancelled = true;
            if (rafId) cancelAnimationFrame(rafId);
            clearTimeout(safetyTimer);
        };
    }, [active, title, triggerKey, enabled]);

    if (!active || !enabled) return null;

    return (
        <div
            ref={overlayRef}
            className="dot-matrix-overlay"
            onClick={() => setActive(false)}
            title="Click to skip transition"
        >
            <canvas ref={canvasRef} className="dot-matrix-canvas" />
        </div>
    );
}

export default DotMatrixTransition;
