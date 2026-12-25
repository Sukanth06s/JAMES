import { useEffect, useState } from "react";
import spideyBody from "../assets/spidey_rooftop.png";
import spideyLegs from "../assets/spidey_legs.png";
import cloudLight from "../assets/spidey_cloud_light.png";
import cloudDark from "../assets/spidey_cloud_dark.png";
import { spideyGuitar } from "../utils/spideyGuitar";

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

// Chunky pixelated chimney smoke puff with a crisp black surrounding outline (10x7 grid)
function PixelSmokePuff({ fill, shade, outline = "#09090b", size = 24 }) {
    return (
        <svg viewBox="0 0 10 7" width={size} height={Math.round((size * 7) / 10)} shapeRendering="crispEdges" aria-hidden="true">
            <rect x="2" y="0" width="6" height="1" fill={outline} />
            <rect x="1" y="1" width="1" height="1" fill={outline} />
            <rect x="8" y="1" width="1" height="1" fill={outline} />
            <rect x="0" y="2" width="1" height="3" fill={outline} />
            <rect x="9" y="2" width="1" height="3" fill={outline} />
            <rect x="1" y="5" width="2" height="1" fill={outline} />
            <rect x="7" y="5" width="2" height="1" fill={outline} />
            <rect x="3" y="6" width="4" height="1" fill={outline} />
            <rect x="2" y="1" width="6" height="1" fill={fill} />
            <rect x="1" y="2" width="8" height="2" fill={fill} />
            <rect x="1" y="4" width="8" height="1" fill={shade} />
            <rect x="3" y="5" width="4" height="1" fill={shade} />
        </svg>
    );
}

// Exact 14x18 window glass overlay matching spidey_rooftop.png (x: 10..23, y: 97..114, mid sash y: 105)
function BuildingWindowOverlay({ mode = "right" }) {
    const glassDark = "#141a29";
    const glassDeep = "#0d121e";
    const sash = "#2a222e";
    const glowBright = "#fce49c";
    const glowWarm = "#f0b956";

    return (
        <svg
            className={`spidey-window-overlay ${mode !== "off" ? "lit" : "dark"}`}
            viewBox="0 0 14 18"
            width="28"
            height="36"
            shapeRendering="crispEdges"
            aria-hidden="true"
        >
            <rect x="0" y="0" width="14" height="18" fill={glassDark} />
            <rect x="0" y="0" width="4" height="18" fill={glassDeep} />

            {mode === "right" && (
                <>
                    <rect x="8" y="2" width="5" height="6" fill={glowBright} />
                    <rect x="8" y="9" width="5" height="7" fill={glowWarm} />
                    <rect x="9" y="9" width="4" height="6" fill={glowBright} />
                </>
            )}

            {mode === "left" && (
                <>
                    <rect x="1" y="2" width="5" height="6" fill={glowWarm} />
                    <rect x="2" y="2" width="3" height="5" fill={glowBright} />
                    <rect x="1" y="9" width="5" height="7" fill={glowBright} />
                </>
            )}

            {mode === "full" && (
                <>
                    <rect x="1" y="1" width="12" height="7" fill={glowWarm} />
                    <rect x="2" y="2" width="10" height="5" fill={glowBright} />
                    <rect x="1" y="9" width="12" height="7" fill={glowWarm} />
                    <rect x="2" y="10" width="10" height="5" fill={glowBright} />
                </>
            )}

            <rect x="0" y="8" width="14" height="1" fill={sash} />
            <rect x="6" y="0" width="1" height="18" fill={sash} opacity="0.65" />
        </svg>
    );
}

const WINDOW_MODES = ["off", "right", "full", "left", "off"];

const FOCUS_CHEER_LINES = [
    "You've got this!",
    "Deep focus — one step at a time.",
    "Friendly reminder: hydrate!",
    "Lock in. I'll handle the guitar.",
    "Making real progress right now.",
    "Small wins stack up fast.",
    "Eyes on the task — we're cooking.",
    "Take a breath. You're doing great.",
];

// Full original Spider-Man rooftop scene: chimney, black-outlined rising smoke, random glowing window,
// drifting clouds, warm sun glow, 3 pixel music notes, swinging legs, guitar track switcher & Focus cheers.
function PixelSpidey({
    enabled = true,
    theme = "light",
    musicEnabled = true,
    focusMode = false,
    environmentEnabled = true,
    isProcessing = false,
}) {
    const [strumBurst, setStrumBurst] = useState(0);
    const [windowMode, setWindowMode] = useState("right");
    const [trackToast, setTrackToast] = useState(null);
    const [cheerIdx, setCheerIdx] = useState(0);

    // Randomly toggle the brick building's window lights on & off (with occasional tungsten flicker)
    useEffect(() => {
        if (!enabled) return;
        let timerId = 0;
        let flickId = 0;
        let cancelled = false;

        const scheduleNext = () => {
            if (cancelled) return;
            const delayMs = 2400 + Math.floor(Math.random() * 6800);
            timerId = window.setTimeout(() => {
                if (cancelled) return;
                setWindowMode((prev) => {
                    const choices = WINDOW_MODES.filter((m) => m !== prev);
                    const next = choices[Math.floor(Math.random() * choices.length)];
                    if (next !== "off" && prev === "off" && Math.random() < 0.35) {
                        flickId = window.setTimeout(() => {
                            if (!cancelled) setWindowMode("off");
                            flickId = window.setTimeout(() => {
                                if (!cancelled) setWindowMode(next);
                            }, 95);
                        }, 110);
                    }
                    return next;
                });
                scheduleNext();
            }, delayMs);
        };

        scheduleNext();
        return () => {
            cancelled = true;
            window.clearTimeout(timerId);
            window.clearTimeout(flickId);
        };
    }, [enabled]);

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
    const cloudSrc = isDark ? cloudDark : cloudLight;
    const smokeFill = isDark ? "#a9acb4" : "#ece8df";
    const smokeShade = isDark ? "#666972" : "#c6bfb2";
    const smokeOutline = "#070709";
    const noteColor = isDark ? "#fbbf24" : "#d97706";

    const handleStrum = () => {
        setStrumBurst((b) => b + 1);
        if (focusMode) setCheerIdx((prev) => (prev + 1) % FOCUS_CHEER_LINES.length);
        if (musicEnabled) {
            const info = spideyGuitar.nextTrack();
            setTrackToast(`${info.title} · ${info.style}`);
        }
    };

    const showSmoke = !focusMode;

    return (
        <div
            className={`pixel-spidey-corner restored-corner ${focusMode ? "focus-active" : ""} ${isProcessing ? "thinking" : ""}`}
            title={
                isProcessing
                    ? "JAMES is thinking…"
                    : focusMode
                    ? "Focus Mode — click Spidey for the next focus track & encouragement!"
                    : "Click Spidey to switch to the next guitar style!"
            }
            onClick={handleStrum}
            role="button"
            tabIndex={0}
            onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    handleStrum();
                }
            }}
        >
            {isProcessing && <span className="spidey-corner-thinking-dot" aria-label="Processing" />}

            {trackToast ? (
                <div className="spidey-track-toast" role="status" aria-live="polite">
                    &#9835; {trackToast}
                </div>
            ) : focusMode ? (
                <div className="spidey-cheer-bubble" key={cheerIdx} role="status" aria-live="polite">
                    {FOCUS_CHEER_LINES[cheerIdx]}
                </div>
            ) : null}

            <div className={`pixel-spidey-seat ${strumBurst > 0 ? "strummed" : ""}`} key={strumBurst}>
                <span className="spidey-sun-disk" aria-hidden="true" />

                {showSmoke && (
                    <>
                        <span className="spidey-smoke s1" aria-hidden="true">
                            <PixelSmokePuff fill={smokeFill} shade={smokeShade} outline={smokeOutline} size={22} />
                        </span>
                        <span className="spidey-smoke s2" aria-hidden="true">
                            <PixelSmokePuff fill={smokeFill} shade={smokeShade} outline={smokeOutline} size={26} />
                        </span>
                        <span className="spidey-smoke s3" aria-hidden="true">
                            <PixelSmokePuff fill={smokeFill} shade={smokeShade} outline={smokeOutline} size={30} />
                        </span>
                        <span className="spidey-smoke s4" aria-hidden="true">
                            <PixelSmokePuff fill={smokeFill} shade={smokeShade} outline={smokeOutline} size={24} />
                        </span>
                    </>
                )}

                {musicEnabled && (
                    <>
                        <span className="spidey-px-note n1" aria-hidden="true">
                            <PixelNoteSingle color={noteColor} size={12} />
                        </span>
                        <span className="spidey-px-note n2" aria-hidden="true">
                            <PixelNoteDouble color={noteColor} size={16} />
                        </span>
                        <span className="spidey-px-note n3" aria-hidden="true">
                            <PixelNoteSingle color={noteColor} size={11} />
                        </span>
                    </>
                )}

                <img
                    src={spideyLegs}
                    alt=""
                    aria-hidden="true"
                    className="pixel-spidey-legs"
                    width="232"
                    height="272"
                    draggable={false}
                />

                <img
                    src={spideyBody}
                    alt="Pixel-art Spider-Man sitting on a brick rooftop cornice playing acoustic guitar"
                    className="pixel-spidey-img"
                    width="232"
                    height="272"
                    draggable={false}
                />

                <BuildingWindowOverlay mode={windowMode} />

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
