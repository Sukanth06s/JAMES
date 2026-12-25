import { useEffect, useState } from "react";

// Larger, crisp pixel-art Spider-Man seated directly on the bottom edge of `.app-nav`
// (top-left open corner) with both legs & red boots hanging down over the foliage ledge.
// Seat line inside viewBox="0 0 42 42" is y = 26.
function PixelSpidey({ enabled = true }) {
    const [strumBurst, setStrumBurst] = useState(0);
    const [navBottom, setNavBottom] = useState(124);

    useEffect(() => {
        if (!enabled) return;
        const measure = () => {
            const nav = document.querySelector(".app-nav");
            const shell = document.querySelector(".app-shell");
            if (nav && shell) {
                const navRect = nav.getBoundingClientRect();
                const shellRect = shell.getBoundingClientRect();
                const relBottom = Math.round(navRect.bottom - shellRect.top);
                if (relBottom > 60) setNavBottom(relBottom);
            }
        };
        measure();
        const t = window.setTimeout(measure, 120);
        window.addEventListener("resize", measure);
        return () => {
            window.clearTimeout(t);
            window.removeEventListener("resize", measure);
        };
    }, [enabled]);

    if (!enabled) return null;

    // SVG renders at 126x126 (3x scale of 42x42 grid); seat line y=26 sits at 26 * 3 = 78px
    const topPx = navBottom - 78;

    return (
        <div
            className="pixel-spidey-corner"
            style={{ top: `${Math.max(0, topPx)}px` }}
            title="Marvel Mode is on — click Spidey to strum!"
            onClick={() => setStrumBurst((b) => b + 1)}
            role="button"
            tabIndex={0}
            onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    setStrumBurst((b) => b + 1);
                }
            }}
        >
            <div className={`pixel-spidey-seat ${strumBurst > 0 ? "strummed" : ""}`} key={strumBurst}>
                <span className="spidey-note n1" aria-hidden="true">&#9834;</span>
                <span className="spidey-note n2" aria-hidden="true">&#9835;</span>
                <span className="spidey-note n3" aria-hidden="true">&#9834;</span>

                <svg
                    className="pixel-spidey-svg"
                    viewBox="0 0 42 42"
                    width="126"
                    height="126"
                    shapeRendering="crispEdges"
                    aria-label="Pixelated Spider-Man sitting on the top navigation ledge with legs hanging down playing guitar"
                >
                    {/* Warm amber streetlight halo behind Spidey */}
                    <circle cx="18" cy="16" r="13" fill="#f59e0b" opacity="0.20" />
                    <circle cx="18" cy="16" r="8.5" fill="#fbbf24" opacity="0.14" />

                    {/* Soft contact shadow right on the nav ledge line (y = 26) */}
                    <rect x="8" y="25" width="13" height="1" fill="#0f172a" opacity="0.18" />

                    {/* Cozy Santa-trimmed slouch cap */}
                    <rect x="11" y="3" width="6" height="1" fill="#b92d24" />
                    <rect x="10" y="4" width="8" height="2" fill="#d93f34" />
                    <rect x="8" y="5" width="2" height="2" fill="#c8372d" />
                    <rect x="6" y="6" width="2" height="2" fill="#c8372d" />
                    <rect x="5" y="7" width="2" height="2" fill="#fbf7ee" />
                    <rect x="10" y="6" width="9" height="2" fill="#fbf7ee" />

                    {/* Spidey Head & angled classic white eye lens */}
                    <rect x="11" y="8" width="7" height="1" fill="#b92d24" />
                    <rect x="11" y="9" width="8" height="5" fill="#d93f34" />
                    <rect x="12" y="14" width="6" height="1" fill="#b92d24" />
                    {/* Subtle web lines on mask */}
                    <rect x="11" y="11" width="1" height="2" fill="#991b1b" />
                    <rect x="13" y="9" width="1" height="2" fill="#991b1b" />
                    <rect x="12" y="12" width="2" height="1" fill="#991b1b" />
                    {/* Eye lens */}
                    <rect x="15" y="10" width="4" height="3" fill="#0f172a" />
                    <rect x="16" y="10" width="3" height="1" fill="#fbf7ee" />
                    <rect x="16" y="11" width="2" height="1" fill="#fbf7ee" />
                    <rect x="18" y="11" width="1" height="1" fill="#e2e8f0" />

                    {/* Back Hanging Leg (navy thigh + hanging calf + red boot, gently swings!) */}
                    <g className="spidey-leg-back">
                        <rect x="10" y="26" width="4" height="4" fill="#172f4e" />
                        <rect x="10" y="30" width="3" height="4" fill="#1b375c" />
                        <rect x="10" y="34" width="3" height="3" fill="#b92d24" />
                        <rect x="10" y="36" width="5" height="2" fill="#c8372d" />
                    </g>

                    {/* Front Hanging Leg (brighter navy + dangling boot with tiny kick animation) */}
                    <g className="spidey-leg-front">
                        <rect x="15" y="26" width="4" height="5" fill="#1e3a5f" />
                        <rect x="16" y="31" width="3" height="4" fill="#254875" />
                        <rect x="16" y="35" width="3" height="3" fill="#d93f34" />
                        <rect x="16" y="37" width="5" height="2" fill="#e04f43" />
                        <rect x="16" y="36" width="1" height="1" fill="#991b1b" />
                    </g>

                    {/* Seated Lap / Pelvis resting directly on y = 22..25 (flush on nav border!) */}
                    <rect x="8" y="21" width="12" height="5" fill="#1e3a5f" />
                    <rect x="10" y="23" width="10" height="3" fill="#254875" />
                    <rect x="8" y="21" width="2" height="5" fill="#162d4a" />
                    {/* Red waist belt stripe */}
                    <rect x="9" y="20" width="7" height="1" fill="#d93f34" />

                    {/* Torso leaning forward over guitar */}
                    <rect x="8" y="15" width="9" height="6" fill="#d93f34" />
                    <rect x="7" y="16" width="2" height="5" fill="#1e3a5f" />
                    <rect x="10" y="15" width="1" height="5" fill="#991b1b" />
                    <rect x="13" y="15" width="1" height="4" fill="#991b1b" />

                    {/* Acoustic Guitar resting across his lap */}
                    <rect x="11" y="19" width="9" height="5" fill="#e0b072" />
                    <rect x="10" y="20" width="1" height="3" fill="#bd894a" />
                    <rect x="20" y="20" width="1" height="3" fill="#bd894a" />
                    <rect x="11" y="24" width="9" height="1" fill="#a8773e" />
                    <rect x="12" y="19" width="7" height="1" fill="#ecc996" />
                    {/* Soundhole & bridge */}
                    <rect x="16" y="20" width="2" height="2" fill="#221b18" />
                    <rect x="12" y="21" width="2" height="1" fill="#4f3520" />
                    {/* Guitar neck, frets & headstock */}
                    <rect x="21" y="20" width="11" height="1" fill="#5c3d26" />
                    <rect x="21" y="21" width="11" height="1" fill="#8b623e" />
                    <rect x="24" y="20" width="1" height="2" fill="#c9a579" />
                    <rect x="27" y="20" width="1" height="2" fill="#c9a579" />
                    <rect x="30" y="20" width="1" height="2" fill="#c9a579" />
                    <rect x="32" y="19" width="3" height="3" fill="#473020" />
                    <rect x="35" y="19" width="1" height="1" fill="#cbd5e1" />
                    <rect x="35" y="21" width="1" height="1" fill="#cbd5e1" />

                    {/* Left Arm reaching out to hold fretboard */}
                    <rect x="17" y="16" width="5" height="2" fill="#1e3a5f" />
                    <rect x="22" y="17" width="3" height="2" fill="#1e3a5f" />
                    <rect x="24" y="19" width="3" height="2" fill="#d93f34" />

                    {/* Right Strumming Arm & Hand */}
                    <g className="spidey-strum-hand">
                        <rect x="11" y="17" width="3" height="3" fill="#d93f34" />
                        <rect x="14" y="19" width="2" height="2" fill="#e04f43" />
                        <rect x="15" y="21" width="2" height="2" fill="#d93f34" />
                    </g>
                </svg>
            </div>
        </div>
    );
}

export default PixelSpidey;
