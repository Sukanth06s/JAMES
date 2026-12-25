import { useEffect, useState } from "react";
import spideySprite from "../assets/spidey_rooftop.png";

// Approved high-detail pixel-art Spider-Man (116x136 crisp grid, rendered at 2x = 232x272)
// seated on the weathered brick rooftop cornice at the top-left corner,
// sitting cleanly in front of the faded top-left hanging bush (`z-index: 25`).
function PixelSpidey({ enabled = true }) {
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

    // Head top sits cleanly in the upper-left margin; headstock rests inside open .app-nav space
    const topPx = Math.max(2, navBottom - 106);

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
                {/* Warm glowing sunset disk perched beside his dangling boots */}
                <span className="spidey-sun-disk" aria-hidden="true" />

                {/* Subtle drifting pixel musical notes */}
                <span className="spidey-note n1" aria-hidden="true">&#9834;</span>
                <span className="spidey-note n2" aria-hidden="true">&#9835;</span>
                <span className="spidey-note n3" aria-hidden="true">&#9834;</span>

                <img
                    src={spideySprite}
                    alt="Pixel-art Spider-Man sitting on a brick rooftop cornice playing acoustic guitar"
                    className="pixel-spidey-img"
                    width="232"
                    height="272"
                    draggable={false}
                />
            </div>
        </div>
    );
}

export default PixelSpidey;
