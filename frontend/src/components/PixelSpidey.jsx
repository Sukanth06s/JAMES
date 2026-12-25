import { useState } from "react";

// Crisp pixel-art Spider-Man perched crouched on a floating wooden stool,
// playing an acoustic guitar (inspired by the warm amber reference illustration).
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
                {/* Subtle drifting pixel music notes */}
                <span className="spidey-note n1" aria-hidden="true">&#9834;</span>
                <span className="spidey-note n2" aria-hidden="true">&#9835;</span>
                <span className="spidey-note n3" aria-hidden="true">&#9834;</span>

                <svg
                    className="pixel-spidey-svg"
                    viewBox="0 0 36 32"
                    width="96"
                    height="85"
                    shapeRendering="crispEdges"
                    aria-label="Pixelated Spider-Man sitting on a floating stool playing guitar"
                >
                    {/* Warm amber lamplight halo behind Spidey */}
                    <circle cx="17" cy="14" r="11" fill="#f59e0b" opacity="0.22" />

                    {/* Santa-trimmed slouch cap (nod to reference art) */}
                    <rect x="9" y="1" width="6" height="1" fill="#c8372d" />
                    <rect x="8" y="2" width="7" height="2" fill="#d93f34" />
                    <rect x="6" y="3" width="2" height="2" fill="#c8372d" />
                    <rect x="5" y="4" width="2" height="2" fill="#fbf7ee" />
                    <rect x="8" y="4" width="8" height="2" fill="#fbf7ee" />

                    {/* Spidey Head & angled eye lens */}
                    <rect x="10" y="6" width="6" height="5" fill="#d93f34" />
                    <rect x="11" y="5" width="4" height="1" fill="#c8372d" />
                    <rect x="10" y="8" width="1" height="2" fill="#991b1b" />
                    <rect x="13" y="7" width="3" height="2" fill="#0f172a" />
                    <rect x="14" y="7" width="2" height="1" fill="#fbf7ee" />
                    <rect x="15" y="8" width="1" height="1" fill="#e2e8f0" />

                    {/* Torso (red & deep blue suit) */}
                    <rect x="8" y="11" width="7" height="5" fill="#d93f34" />
                    <rect x="7" y="12" width="2" height="4" fill="#1e3a5f" />
                    <rect x="9" y="11" width="1" height="5" fill="#991b1b" />
                    <rect x="12" y="11" width="1" height="3" fill="#991b1b" />
                    <rect x="7" y="16" width="6" height="2" fill="#1e3a5f" />

                    {/* Back leg & perched red boot */}
                    <rect x="6" y="17" width="4" height="4" fill="#1e3a5f" />
                    <rect x="11" y="16" width="5" height="3" fill="#254875" />
                    <rect x="14" y="18" width="2" height="5" fill="#1e3a5f" />
                    <rect x="10" y="21" width="3" height="2" fill="#c8372d" />
                    <rect x="13" y="22" width="3" height="2" fill="#d93f34" />

                    {/* Acoustic Guitar Body & Neck */}
                    <rect x="10" y="15" width="7" height="5" fill="#d9a566" />
                    <rect x="9" y="16" width="1" height="3" fill="#b68449" />
                    <rect x="17" y="16" width="1" height="3" fill="#b68449" />
                    <rect x="10" y="19" width="7" height="1" fill="#b68449" />
                    <rect x="14" y="16" width="2" height="2" fill="#231c18" />
                    {/* Neck & headstock */}
                    <rect x="18" y="16" width="8" height="1" fill="#5c3d26" />
                    <rect x="18" y="17" width="8" height="1" fill="#8b623e" />
                    <rect x="26" y="15" width="2" height="3" fill="#473020" />
                    <rect x="28" y="15" width="1" height="1" fill="#cbd5e1" />
                    <rect x="28" y="17" width="1" height="1" fill="#cbd5e1" />

                    {/* Fretboard hand (right side holding neck) */}
                    <rect x="21" y="17" width="2" height="2" fill="#d93f34" />
                    <rect x="15" y="12" width="4" height="2" fill="#1e3a5f" />
                    <rect x="19" y="14" width="2" height="2" fill="#d93f34" />

                    {/* Animated strumming arm & hand */}
                    <g className="spidey-strum-hand">
                        <rect x="11" y="14" width="3" height="2" fill="#d93f34" />
                        <rect x="13" y="16" width="2" height="2" fill="#e04f43" />
                    </g>

                    {/* Floating Wooden Crate / Stool */}
                    <rect x="4" y="23" width="12" height="1" fill="#c08e5d" />
                    <rect x="4" y="24" width="12" height="1" fill="#9a6b41" />
                    <rect x="5" y="25" width="10" height="3" fill="#7c5230" />
                    <rect x="5" y="25" width="1" height="3" fill="#59381f" />
                    <rect x="14" y="25" width="1" height="3" fill="#59381f" />
                    <rect x="7" y="26" width="6" height="1" fill="#59381f" />
                    {/* Subtle shadow drop beneath floating stool */}
                    <rect x="6" y="29" width="8" height="1" fill="#0f172a" opacity="0.18" />
                </svg>
            </div>
        </div>
    );
}

export default PixelSpidey;
