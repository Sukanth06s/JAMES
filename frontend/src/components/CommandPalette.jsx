import { useEffect, useMemo, useRef, useState } from "react";
import { getEpisode } from "../services/api";

const STATIC_COMMANDS = [
    { id: "nav-chat", group: "Go to", label: "Conversation", hint: "Chat & voice", action: { type: "view", view: "chat" } },
    { id: "nav-signals", group: "Go to", label: "Signals", hint: "Topics & entities", action: { type: "view", view: "signals" } },
    { id: "nav-episode", group: "Go to", label: "Current Episode", hint: "Last routing step", action: { type: "view", view: "episode" } },
    { id: "nav-memory", group: "Go to", label: "Memory & History", hint: "Timeline & facts", action: { type: "view", view: "memory" } },
    { id: "nav-visualiser", group: "Go to", label: "Visualiser", hint: "Memory graph", action: { type: "view", view: "visualiser" } },
    { id: "nav-guide", group: "Go to", label: "Guide", hint: "Step-by-step tour", action: { type: "view", view: "guide" } },
];

function CommandPalette({
    open,
    onClose,
    onNavigate,
    onOpenEpisode,
    theme,
    onToggleTheme,
    marvelMode,
    onToggleMarvel,
    focusMode,
    onToggleFocus,
    musicEnabled,
    onToggleMusic,
    environmentEnabled,
    onToggleEnvironment,
}) {
    const [query, setQuery] = useState("");
    const [episodes, setEpisodes] = useState([]);
    const [selectedIdx, setSelectedIdx] = useState(0);
    const inputRef = useRef(null);

    useEffect(() => {
        if (!open) return;
        const t = window.setTimeout(() => {
            setQuery("");
            setSelectedIdx(0);
            inputRef.current?.focus();
        }, 10);
        getEpisode()
            .then((data) => {
                setEpisodes(Array.isArray(data) ? data : []);
            })
            .catch(() => {});
        return () => window.clearTimeout(t);
    }, [open]);

    const items = useMemo(() => {
        const toggles = [
            { id: "act-theme", group: "Quick actions", label: `Switch to ${theme === "dark" ? "Cream Light" : "Pure Black Night"}`, hint: "Theme", action: { type: "theme" } },
            { id: "act-focus", group: "Quick actions", label: focusMode ? "Exit Focus Mode" : "Enter Focus Mode", hint: "Blur + focus guitar", action: { type: "focus" } },
            { id: "act-marvel", group: "Quick actions", label: marvelMode ? "Hide Spider-Man (Marvel Off)" : "Show Spider-Man (Marvel On)", hint: "Companion", action: { type: "marvel" } },
            { id: "act-music", group: "Quick actions", label: musicEnabled ? "Mute Guitar Music" : "Play Guitar Music", hint: "Audio", action: { type: "music" } },
            { id: "act-env", group: "Quick actions", label: environmentEnabled ? "Mute Wind & Fireplace" : "Enable Wind & Fireplace", hint: "Environment", action: { type: "env" } },
        ];
        const memItems = episodes.map((ep) => ({
            id: `ep-${ep.episode_id}`,
            group: "Memories",
            label: ep.title || "Untitled Episode",
            hint: `${ep.related_observations?.length || 0} notes`,
            search: `${ep.title || ""} ${ep.episode_id} ${(ep.topics || []).join(" ")} ${(ep.participants || []).join(" ")}`,
            action: { type: "episode", episodeId: ep.episode_id },
        }));

        const all = [...STATIC_COMMANDS, ...toggles, ...memItems];
        const q = query.trim().toLowerCase();
        if (!q) return all;
        return all.filter((it) => `${it.label} ${it.hint || ""} ${it.group} ${it.search || ""}`.toLowerCase().includes(q));
    }, [query, episodes, theme, marvelMode, focusMode, musicEnabled, environmentEnabled]);

    const safeSelectedIdx = items.length > 0 ? Math.min(selectedIdx, items.length - 1) : 0;

    const runItem = (item) => {
        if (!item) return;
        const a = item.action;
        if (a.type === "view") onNavigate(a.view);
        else if (a.type === "episode") onOpenEpisode(a.episodeId);
        else if (a.type === "theme") onToggleTheme();
        else if (a.type === "focus") onToggleFocus();
        else if (a.type === "marvel") onToggleMarvel();
        else if (a.type === "music") onToggleMusic();
        else if (a.type === "env") onToggleEnvironment();
        onClose();
    };

    if (!open) return null;

    return (
        <div className="cmd-backdrop" onClick={onClose} role="dialog" aria-modal="true" aria-label="Command Palette">
            <div className="cmd-modal" onClick={(e) => e.stopPropagation()}>
                <div className="cmd-input-row">
                    <span className="cmd-search-icon" aria-hidden="true">&#8981;</span>
                    <input
                        ref={inputRef}
                        type="text"
                        value={query}
                        onChange={(e) => {
                            setQuery(e.target.value);
                            setSelectedIdx(0);
                        }}
                        onKeyDown={(e) => {
                            if (e.key === "Escape") onClose();
                            else if (e.key === "ArrowDown") {
                                e.preventDefault();
                                setSelectedIdx((i) => Math.min(items.length - 1, i + 1));
                            } else if (e.key === "ArrowUp") {
                                e.preventDefault();
                                setSelectedIdx((i) => Math.max(0, i - 1));
                            } else if (e.key === "Enter" && items[safeSelectedIdx]) {
                                e.preventDefault();
                                runItem(items[safeSelectedIdx]);
                            }
                        }}
                        placeholder="Jump to a tab, search memories, or toggle Focus Mode..."
                    />
                    <kbd className="cmd-esc">ESC</kbd>
                </div>

                <div className="cmd-list">
                    {items.length === 0 ? (
                        <div className="cmd-empty">No matches for &ldquo;{query}&rdquo;</div>
                    ) : (
                        items.map((item, idx) => (
                            <button
                                key={item.id}
                                type="button"
                                className={`cmd-item ${idx === safeSelectedIdx ? "active" : ""}`}
                                onMouseEnter={() => setSelectedIdx(idx)}
                                onClick={() => runItem(item)}
                            >
                                <div className="cmd-item-left">
                                    <span className="cmd-item-group">{item.group}</span>
                                    <span className="cmd-item-label">{item.label}</span>
                                </div>
                                {item.hint && <span className="cmd-item-hint">{item.hint}</span>}
                            </button>
                        ))
                    )}
                </div>
            </div>
        </div>
    );
}

export default CommandPalette;
