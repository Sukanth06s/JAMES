import { useEffect, useState } from "react";
import spideyBody from "../assets/spidey_rooftop.png";
import spideyLegs from "../assets/spidey_legs.png";
import cloudLight from "../assets/spidey_cloud_light.png";
import cloudDark from "../assets/spidey_cloud_dark.png";

// Crisp 8-bit pixel eighth note (6x7 grid)
function PixelNoteSingle({ color = "#d97706", size = 14 }) {
    return (
        <svg viewBox="0 0 6 7" width={size} height={Math.round((size * 7) / 6)} shapeRendering="crispEdges" aria-hidden="true">
            <rect x="3" y="0" width="1" height="5" fill={color} />
            <rect x="4" y="1" width="1" height="1" fill={color} />
            <rect x="5" y="2" width="1" height="1" fill={color} />
            <rect x="1" y="4" width="3" height="2" fill={color} />
            <rect x="1" y="5" width="2" height="1" fill={color} />
        </svg>
    );
}

// Crisp 8-bit beamed double eighth note (8x7 grid)
function PixelNoteDouble({ color = "#d97706", size = 18 }) {
    return (
        <svg viewBox="0 0 8 7" width={size} height={Math.round((size * 7) / 8)} shapeRendering="crispEdges" aria-hidden="true">
            <rect x="2" y="0" width="6" height="1" fill={color} />
            <rect x="2" y="1" width="1" height="4" fill={color} />
            <rect x="7" y="1" width="1" height="3" fill={color} />
            <rect x="0" y="4" width="3" height="2" fill={color} />
            <rect x="5" y="3" width="3" height="2" fill={color} />
        </svg>
    );
}

// Chunky pixelated chimney smoke puff (8x6 grid)
function PixelSmokePuff({ fill, shade, size = 22 }) {
    return (
        <svg viewBox="0 0 8 6" width={size} height={Math.round((size * 6) / 8)} shapeRendering="crispEdges" aria-hidden="true">
            <rect x="2" y="0" width="4" height="1" fill={fill} />
            <rect x="1" y="1" width="6" height="2" fill={fill} />
            <rect x="0" y="2" width="8" height="2" fill={fill} />
            <rect x="1" y="4" width="6" height="1" fill={shade} />
            <rect x="2" y="5" width="4" height="1" fill={shade} />
        </svg>
    );
}

// Approved high-detail pixel Spider-Man (116x136 crisp grid, rendered at 2x = 232x272)
// with reference-accurate rounded head & slate-framed ice-white teardrop eye,
// swinging dangling legs, pixelated chimney smoke, pixelated music notes, and drifting clouds.
function PixelSpidey({ enabled = true, theme = "light" }) {
    const [strumBurst, setStrumBurst] = useState(0);
    const [navBottom, setNavBottom] = useState(120);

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

    const topPx = Math.max(2, navBottom - 106);
    const isDark = theme === "dark";
    const cloudSrc = isDark ? cloudDark : cloudLight;
    const smokeFill = isDark ? "#728c83" : "#cfc9be";
    const smokeShade = isDark ? "#4e635c" : "#b2aba0";
    const noteColor = isDark ? "#fbbf24" : "#d97706";

    return (
        <div
            className="pixel-spidey-corner"
            style={{ top: `${topPx}px` }}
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
                <span className="spidey-sun-disk" aria-hidden="true" />

                {/* Very pixelated rising chimney smoke puffs directly from chimney mouth (x~19px, y~58px) */}
                <span className="spidey-smoke s1" aria-hidden="true">
                    <PixelSmokePuff fill={smokeFill} shade={smokeShade} size={18} />
                </span>
                <span className="spidey-smoke s2" aria-hidden="true">
                    <PixelSmokePuff fill={smokeFill} shade={smokeShade} size={24} />
                </span>
                <span className="spidey-smoke s3" aria-hidden="true">
                    <PixelSmokePuff fill={smokeFill} shade={smokeShade} size={28} />
                </span>
                <span className="spidey-smoke s4" aria-hidden="true">
                    <PixelSmokePuff fill={smokeFill} shade={smokeShade} size={22} />
                </span>

                {/* Crisp pixelated musical notes drifting up from guitar */}
                <span className="spidey-px-note n1" aria-hidden="true">
                    <PixelNoteSingle color={noteColor} size={12} />
                </span>
                <span className="spidey-px-note n2" aria-hidden="true">
                    <PixelNoteDouble color={noteColor} size={16} />
                </span>
                <span className="spidey-px-note n3" aria-hidden="true">
                    <PixelNoteSingle color={noteColor} size={11} />
                </span>

                {/* Dangling calves & boots layer (pivots gently at knees!) */}
                <img
                    src={spideyLegs}
                    alt=""
                    aria-hidden="true"
                    className="pixel-spidey-legs"
                    width="232"
                    height="272"
                    draggable={false}
                />

                {/* Rooftop cornice + seated Spider-Man body, head, guitar & thighs */}
                <img
                    src={spideyBody}
                    alt="Pixel-art Spider-Man sitting on a brick rooftop cornice playing acoustic guitar"
                    className="pixel-spidey-img"
                    width="232"
                    height="272"
                    draggable={false}
                />

                {/* Theme-matched drifting pixel cloud bank cradling the brick wall */}
                <img
                    src={cloudSrc}
                    alt=""
                    aria-hidden="true"
                    className="pixel-spidey-cloud"
                    width="232"
                    height="272"
                    draggable={false}
                />
            </div>
        </div>
    );
}

export default PixelSpidey;
