import { useEffect, useState } from "react";
import spideyBody from "../assets/spidey_rooftop.png";
import spideyLegs from "../assets/spidey_legs.png";
import { spideyGuitar } from "../utils/spideyGuitar";

// Crisp 8-bit pixel eighth note (6x7 grid)
function PixelNoteSingle({ color = "#d97706", size = 12 }) {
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

const FOCUS_CHEER_LINES = [
    "You've got this!",
    "Deep focus — one step at a time.",
    "Friendly reminder: hydrate!",
    "Lock in. I'll handle the guitar.",
    "Making real progress right now.",
    "Small wins stack up fast.",
    "Take a breath. You're doing great.",
];

// Anchored companion Spider-Man sitting directly on the header's bottom line just left of the "J" logo.
// Trimmed tightly so the brick rooftop never spills into page content; legs dangle slightly below the bar.
// Shifts into an alert "thinking" bob + status dot whenever JAMES is actively processing a message!
function PixelSpidey({
    enabled = true,
    theme = "light",
    musicEnabled = true,
    focusMode = false,
    environmentEnabled = true,
    isProcessing = false,
}) {
    const [strumBurst, setStrumBurst] = useState(0);
    const [trackToast, setTrackToast] = useState(null);
    const [cheerIdx, setCheerIdx] = useState(0);

    useEffect(() => {
        if (!enabled || !focusMode) return;
        const id = window.setInterval(() => {
            setCheerIdx((prev) => (prev + 1) % FOCUS_CHEER_LINES.length);
        }, 18000);
        return () => window.clearInterval(id);
    }, [enabled, focusMode]);

    useEffect(() => {
        spideyGuitar.setEnvironmentEnabled(environmentEnabled);
    }, [environmentEnabled]);

    useEffect(() => {
        spideyGuitar.setFocusMode(focusMode);
    }, [focusMode]);

    useEffect(() => {
        if (enabled && musicEnabled) spideyGuitar.start();
        else spideyGuitar.stop();
        return () => spideyGuitar.stop();
    }, [enabled, musicEnabled]);

    useEffect(() => {
        if (!trackToast) return;
        const t = window.setTimeout(() => setTrackToast(null), 2400);
        return () => window.clearTimeout(t);
    }, [trackToast]);

    if (!enabled) return null;

    const isDark = theme === "dark";
    const noteColor = isDark ? "#fbbf24" : "#d97706";

    const handleStrum = () => {
        setStrumBurst((b) => b + 1);
        if (focusMode) setCheerIdx((prev) => (prev + 1) % FOCUS_CHEER_LINES.length);
        if (musicEnabled) {
            const info = spideyGuitar.nextTrack();
            setTrackToast(`${info.title} · ${info.style}`);
        }
    };

    return (
        <div
            className={`spidey-logo-companion ${isProcessing ? "thinking" : ""} ${focusMode ? "focus-active" : ""}`}
            onClick={handleStrum}
            role="button"
            tabIndex={0}
            title={
                isProcessing
                    ? "JAMES is thinking…"
                    : focusMode
                    ? "Focus Mode — click Spidey for next track & cheer!"
                    : "Click Spidey to switch guitar style"
            }
            onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    handleStrum();
                }
            }}
        >
            {/* Subtle status dot when JAMES is processing */}
            {isProcessing && <span className="spidey-thinking-dot" aria-label="Processing" />}

            {/* Ephemeral song switch or Focus cheer bubble tucked neatly below/beside him */}
            {trackToast ? (
                <div className="spidey-companion-toast" role="status" aria-live="polite">
                    &#9835; {trackToast}
                </div>
            ) : focusMode ? (
                <div className="spidey-companion-cheer" key={cheerIdx} role="status" aria-live="polite">
                    {FOCUS_CHEER_LINES[cheerIdx]}
                </div>
            ) : null}

            {/* Cropped viewport keeps only Spider-Man + ledge edge + dangling boots (zero spilling wall!) */}
            <div className={`spidey-crop-stage ${strumBurst > 0 ? "strummed" : ""}`} key={strumBurst}>
                {musicEnabled && (
                    <span className="spidey-mini-note" aria-hidden="true">
                        <PixelNoteSingle color={noteColor} size={8} />
                    </span>
                )}
                <img
                    src={spideyLegs}
                    alt=""
                    aria-hidden="true"
                    className="spidey-crop-legs"
                    width="116"
                    height="136"
                    draggable={false}
                />
                <img
                    src={spideyBody}
                    alt="Pixel-art Spider-Man perched on the header bar"
                    className="spidey-crop-body"
                    width="116"
                    height="136"
                    draggable={false}
                />
            </div>
        </div>
    );
}

export default PixelSpidey;
