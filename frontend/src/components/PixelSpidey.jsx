import { useState } from "react";

// Crisp pixel-art Spider-Man perched crouched on a floating wooden crate/stool,
// strumming an acoustic guitar (clean headroom so his hat & stool NEVER clip).
function PixelSpidey({ enabled = true }) {
    const [strumBurst, setStrumBurst] = useState(0);

    if (!enabled) return null;

    return (
        <div
            className="pixel-spidey-stage"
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
            <div className={`pixel-spidey-float ${strumBurst > 0 ? "strummed" : ""}`} key={strumBurst}>
                <span className="spidey-note n1" aria-hidden="true">&#9834;</span>
                <span className="spidey-note n2" aria-hidden="true">&#9835;</span>
                <span className="spidey-note n3" aria-hidden="true">&#9834;</span>

                <svg
                    className="pixel-spidey-svg"
                    viewBox="0 0 38 36"
                    width="82"
                    height="78"
                    shapeRendering="crispEdges"
                    aria-label="Pixelated Spider-Man sitting on a floating stool playing guitar"
                >
                    {/* Warm amber lamplight halo */}
                    <circle cx="18" cy="17" r="12" fill="#f59e0b" opacity="0.22" />

                    {/* Santa-trimmed slouch cap (safe headroom at y=4) */}
                    <rect x="10" y="4" width="6" height="1" fill="#c8372d" />
                    <rect x="9" y="5" width="7" height="2" fill="#d93f34" />
                    <rect x="7" y="6" width="2" height="2" fill="#c8372d" />
                    <rect x="6" y="7" width="2" height="2" fill="#fbf7ee" />
                    <rect x="9" y="7" width="8" height="2" fill="#fbf7ee" />

                    {/* Spidey Head & angled eye lens */}
                    <rect x="11" y="9" width="6" height="5" fill="#d93f34" />
                    <rect x="12" y="8" width="4" height="1" fill="#c8372d" />
                    <rect x="11" y="11" width="1" height="2" fill="#991b1b" />
                    <rect x="14" y="10" width="3" height="2" fill="#0f172a" />
                    <rect x="15" y="10" width="2" height="1" fill="#fbf7ee" />
                    <rect x="16" y="11" width="1" height="1" fill="#e2e8f0" />

                    {/* Torso & hunched suit webbing */}
                    <rect x="9" y="14" width="7" height="5" fill="#d93f34" />
                    <rect x="8" y="15" width="2" height="4" fill="#1e3a5f" />
                    <rect x="10" y="14" width="1" height="5" fill="#991b1b" />
                    <rect x="13" y="14" width="1" height="3" fill="#991b1b" />
                    <rect x="8" y="19" width="6" height="2" fill="#1e3a5f" />

                    {/* Perched legs & red boots */}
                    <rect x="7" y="20" width="4" height="4" fill="#1e3a5f" />
                    <rect x="12" y="19" width="5" height="3" fill="#254875" />
                    <rect x="15" y="21" width="2" height="5" fill="#1e3a5f" />
                    <rect x="11" y="24" width="3" height="2" fill="#c8372d" />
                    <rect x="14" y="25" width="3" height="2" fill="#d93f34" />

                    {/* Acoustic Guitar Body & Neck */}
                    <rect x="11" y="18" width="7" height="5" fill="#d9a566" />
                    <rect x="10" y="19" width="1" height="3" fill="#b68449" />
                    <rect x="18" y="19" width="1" height="3" fill="#b68449" />
                    <rect x="11" y="22" width="7" height="1" fill="#b68449" />
                    <rect x="15" y="19" width="2" height="2" fill="#231c18" />
                    <rect x="19" y="19" width="8" height="1" fill="#5c3d26" />
                    <rect x="19" y="20" width="8" height="1" fill="#8b623e" />
                    <rect x="27" y="18" width="2" height="3" fill="#473020" />
                    <rect x="29" y="18" width="1" height="1" fill="#cbd5e1" />
                    <rect x="29" y="20" width="1" height="1" fill="#cbd5e1" />

                    {/* Fretboard arm & hand */}
                    <rect x="22" y="20" width="2" height="2" fill="#d93f34" />
                    <rect x="16" y="15" width="4" height="2" fill="#1e3a5f" />
                    <rect x="20" y="17" width="2" height="2" fill="#d93f34" />

                    {/* Animated strumming arm & hand */}
                    <g className="spidey-strum-hand">
                        <rect x="12" y="17" width="3" height="2" fill="#d93f34" />
                        <rect x="14" y="19" width="2" height="2" fill="#e04f43" />
                    </g>

                    {/* Floating Wooden Crate / Stool */}
                    <rect x="5" y="26" width="12" height="1" fill="#c08e5d" />
                    <rect x="5" y="27" width="12" height="1" fill="#9a6b41" />
                    <rect x="6" y="28" width="10" height="3" fill="#7c5230" />
                    <rect x="6" y="28" width="1" height="3" fill="#59381f" />
                    <rect x="15" y="28" width="1" height="3" fill="#59381f" />
                    <rect x="8" y="29" width="6" height="1" fill="#59381f" />
                    {/* Soft floating shadow */}
                    <rect x="7" y="33" width="8" height="1" fill="#0f172a" opacity="0.16" />
                </svg>
            </div>
        </div>
    );
}

export default PixelSpidey;
