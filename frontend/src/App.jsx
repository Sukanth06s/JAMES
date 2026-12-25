import { useEffect, useState } from "react";

import Chat from "./components/Chat";
import SignalPanel from "./components/SignalPanel";
import EpisodePanel from "./components/EpisodePanel";
import PixelTrees from "./components/PixelTrees";
import PixelSpidey from "./components/PixelSpidey";
import MemoryBrowser from "./components/MemoryBrowser";
import Visualiser from "./components/Visualiser";
import Tutorial from "./components/Tutorial";
import QueryTimingsPanel from "./components/QueryTimingsPanel";
import DotMatrixTransition from "./components/DotMatrixTransition";
import { spideyGuitar } from "./utils/spideyGuitar";
import { clearAllMemory } from "./services/api";

import "./App.css";

const VIEW_TITLES = {
  chat: "Conversation",
  signals: "Signal Analysis",
  episode: "Current Episode",
  memory: "Memory & History",
  visualiser: "Visualiser",
  guide: "Memory Guide",
};

function App() {
  const [activeView, setActiveView] = useState("chat");
  const [transitionKey, setTransitionKey] = useState(1);
  const [theme, setTheme] = useState(() => {
    try {
      return localStorage.getItem("james_theme") === "dark" ? "dark" : "light";
    } catch {
      return "light";
    }
  });
  const [marvelMode, setMarvelMode] = useState(() => {
    try {
      return localStorage.getItem("james_marvel_mode") !== "false";
    } catch {
      return true;
    }
  });
  const [musicEnabled, setMusicEnabled] = useState(() => {
    try {
      return localStorage.getItem("james_spidey_music") !== "false";
    } catch {
      return true;
    }
  });
  const [musicVolume, setMusicVolume] = useState(() => {
    try {
      const saved = Number(localStorage.getItem("james_spidey_volume"));
      return Number.isFinite(saved) && saved >= 0 && saved <= 1 ? saved : 0.45;
    } catch {
      return 0.45;
    }
  });
  const [environmentEnabled, setEnvironmentEnabled] = useState(() => {
    try {
      return localStorage.getItem("james_env_noise") !== "false";
    } catch {
      return true;
    }
  });
  const [focusMode, setFocusMode] = useState(() => {
    try {
      return localStorage.getItem("james_focus_mode") === "true";
    } catch {
      return false;
    }
  });
  const [musicMenuOpen, setMusicMenuOpen] = useState(false);
  const [musicState, setMusicState] = useState("stopped");
  const [musicTrack, setMusicTrack] = useState(() => spideyGuitar.getTrackInfo());
  const [menuOpen, setMenuOpen] = useState(false);
  const [transitionsEnabled, setTransitionsEnabled] = useState(() => {
    try {
      return localStorage.getItem("james_transitions_enabled") !== "false";
    } catch {
      return true;
    }
  });
  const [lastResult, setLastResult] = useState(null);
  const [conversation, setConversation] = useState([]);
  const [clearingMemory, setClearingMemory] = useState(false);
  const [memoryVersion, setMemoryVersion] = useState(0);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);

  useEffect(() => {
    return spideyGuitar.onStateChange(setMusicState);
  }, []);

  useEffect(() => {
    return spideyGuitar.onTrackChange(setMusicTrack);
  }, []);

  useEffect(() => {
    spideyGuitar.setVolume(musicVolume);
  }, [musicVolume]);

  useEffect(() => {
    spideyGuitar.setEnvironmentEnabled(environmentEnabled);
  }, [environmentEnabled]);

  useEffect(() => {
    spideyGuitar.setFocusMode(focusMode);
  }, [focusMode]);

  function toggleEnvironment() {
    setEnvironmentEnabled((prev) => {
      const next = !prev;
      try {
        localStorage.setItem("james_env_noise", String(next));
      } catch {}
      return next;
    });
  }

  function toggleFocusMode() {
    setFocusMode((prev) => {
      const next = !prev;
      if (next && !musicEnabled) {
        setMusicEnabled(true);
        try {
          localStorage.setItem("james_spidey_music", "true");
        } catch {}
      }
      try {
        localStorage.setItem("james_focus_mode", String(next));
      } catch {}
      return next;
    });
  }

  function toggleTheme() {
    setTheme((prev) => {
      const next = prev === "dark" ? "light" : "dark";
      try {
        localStorage.setItem("james_theme", next);
      } catch {}
      return next;
    });
  }

  function toggleMarvelMode() {
    setMarvelMode((prev) => {
      const next = !prev;
      try {
        localStorage.setItem("james_marvel_mode", String(next));
      } catch {}
      return next;
    });
  }

  function toggleMusic() {
    setMusicEnabled((prev) => {
      const next = !prev;
      if (next && musicVolume <= 0.01) {
        setMusicVolume(0.45);
        try {
          localStorage.setItem("james_spidey_volume", "0.45");
        } catch {}
      }
      try {
        localStorage.setItem("james_spidey_music", String(next));
      } catch {}
      return next;
    });
  }

  function handleVolumeChange(val) {
    const num = Math.max(0, Math.min(1, Number(val)));
    setMusicVolume(num);
    try {
      localStorage.setItem("james_spidey_volume", String(num));
    } catch {}
    if (num > 0 && !musicEnabled) {
      setMusicEnabled(true);
      try {
        localStorage.setItem("james_spidey_music", "true");
      } catch {}
    } else if (num === 0 && musicEnabled) {
      setMusicEnabled(false);
      try {
        localStorage.setItem("james_spidey_music", "false");
      } catch {}
    }
  }

  function handleViewChange(view) {
    setMenuOpen(false);
    setMusicMenuOpen(false);
    if (view === activeView) return;
    setActiveView(view);
    setTransitionKey((k) => k + 1);
  }

  function toggleTransitions() {
    setTransitionsEnabled((prev) => {
      const next = !prev;
      try {
        localStorage.setItem("james_transitions_enabled", String(next));
      } catch {}
      return next;
    });
  }

  async function handleClearAllMemory() {
    if (clearingMemory) return;
    const confirmed = window.confirm(
      "Clear ALL memory layers (observations, candidates, episodes, vectors, decision logbook) and reset all IDs to 000?"
    );
    if (!confirmed) return;

    setClearingMemory(true);
    try {
      await clearAllMemory();
      setLastResult(null);
      setConversation([]);
      setMemoryVersion((v) => v + 1);
    } catch (err) {
      console.error(err);
      alert(`Failed to clear memory: ${err.message}`);
    } finally {
      setClearingMemory(false);
    }
  }

  const isScreenLocked = activeView === "chat" || activeView === "visualiser" || activeView === "guide";
  const showSpidey = marvelMode || focusMode;

  return (
    <div
      className={`app-shell ${marvelMode ? "marvel-active" : ""} ${showSpidey ? "spidey-visible" : ""} ${focusMode ? "focus-mode-active" : ""} ${isScreenLocked ? "screen-locked" : ""}`}
      data-theme={theme}
    >
        <PixelTrees theme={theme} />
        {focusMode && <div className="focus-bg-scrim" aria-hidden="true" />}

        <DotMatrixTransition
            title={VIEW_TITLES[activeView] || "JAMES"}
            triggerKey={transitionKey}
            enabled={transitionsEnabled}
            theme={theme}
        />

        {/* =================================================
            STICKY TOP PANEL (HEADER + NAV + SPIDEY)
           ================================================= */}
        <div className="app-top-chrome">
            {/* Seated pixel Spider-Man rides cleanly with the sticky header/nav */}
            <PixelSpidey
                enabled={showSpidey}
                theme={theme}
                musicEnabled={musicEnabled}
                focusMode={focusMode}
                environmentEnabled={environmentEnabled}
            />

            <header className="app-header">

            <div className="brand-row">

                <div className="brand-mark">
                    <span className="brand-badge">J</span>
                    <div>
                        <h1>JAMES</h1>

                        <p>
                            Persistent Adaptive Assistant
                        </p>
                    </div>

                </div>

                <div className="header-actions">
                    <button
                        type="button"
                        className={`pill-toggle-btn theme-btn ${theme === "dark" ? "on" : ""}`}
                        onClick={toggleTheme}
                        title="Switch between Cream Light and Pure Black Night themes"
                    >
                        <span aria-hidden="true">{theme === "dark" ? "\u263E" : "\u2600"}</span>
                        {theme === "dark" ? "Dark" : "Cream"}
                    </button>

                    <button
                        type="button"
                        className={`pill-toggle-btn marvel-btn ${marvelMode ? "on" : ""}`}
                        onClick={toggleMarvelMode}
                        title="Toggle Marvel-themed floating pixel Spider-Man and warm amber accents"
                    >
                        <span className="marvel-dot"></span>
                        Marvel: {marvelMode ? "On" : "Off"}
                    </button>

                    <div className="header-menu-wrap">
                        <div className={`music-control-pill ${musicEnabled && showSpidey ? "on" : ""} ${focusMode ? "focus" : ""}`}>
                            <button
                                type="button"
                                className="music-pill-toggle"
                                onClick={() => {
                                    setMenuOpen(false);
                                    setMusicMenuOpen((o) => !o);
                                }}
                                title={
                                    focusMode
                                        ? `Focus Mode · ${musicTrack.title} (${musicTrack.style})`
                                        : musicEnabled
                                        ? `Music · ${musicTrack.title} (${musicTrack.style})`
                                        : "Open music & focus controls"
                                }
                                aria-expanded={musicMenuOpen}
                            >
                                <span aria-hidden="true">{musicEnabled && showSpidey ? "\u266B" : "\u2715"}</span>
                                {focusMode ? "Focus" : musicEnabled && showSpidey ? (musicState === "blocked" ? "Play" : "Music") : "Audio"}
                                <span className="music-caret" aria-hidden="true">&#9662;</span>
                            </button>
                            {showSpidey && (
                                <>
                                    <input
                                        type="range"
                                        className="music-vol-slider"
                                        min="0"
                                        max="1"
                                        step="0.05"
                                        value={musicEnabled ? musicVolume : 0}
                                        onChange={(e) => handleVolumeChange(e.target.value)}
                                        aria-label="Audio volume"
                                        title={`Volume: ${Math.round((musicEnabled ? musicVolume : 0) * 100)}%`}
                                    />
                                    <span className="music-vol-pct">
                                        {Math.round((musicEnabled ? musicVolume : 0) * 100)}%
                                    </span>
                                </>
                            )}
                        </div>

                        {musicMenuOpen && (
                            <div className="header-popover music-popover">
                                <div className="music-popover-track">
                                    <div>
                                        <span className="card-label">{focusMode ? "FOCUS TRACK" : "NOW PLAYING"}</span>
                                        <div className="music-track-title">{musicTrack.title}</div>
                                        <div className="music-track-style">{musicTrack.style}</div>
                                    </div>
                                    <div className="music-track-nav">
                                        <button
                                            type="button"
                                            className="music-skip-btn"
                                            onClick={() => spideyGuitar.prevTrack()}
                                            title="Previous guitar track"
                                        >
                                            &#9664;
                                        </button>
                                        <button
                                            type="button"
                                            className="music-skip-btn"
                                            onClick={() => spideyGuitar.nextTrack()}
                                            title="Next guitar track"
                                        >
                                            &#9654;
                                        </button>
                                    </div>
                                </div>

                                <button
                                    type="button"
                                    className="header-popover-item"
                                    onClick={toggleMusic}
                                >
                                    <span>Guitar Music</span>
                                    <span className={`mini-state ${musicEnabled ? "on" : ""}`}>
                                        {musicEnabled ? "On" : "Off"}
                                    </span>
                                </button>

                                <button
                                    type="button"
                                    className="header-popover-item"
                                    onClick={toggleEnvironment}
                                    disabled={focusMode}
                                    title={focusMode ? "Automatically muted during Focus Mode" : "Toggle wind gust whooshes and chimney crackle"}
                                >
                                    <span>Environment Noise</span>
                                    <span className={`mini-state ${environmentEnabled && !focusMode ? "on" : ""}`}>
                                        {focusMode ? "Off (Focus)" : environmentEnabled ? "On" : "Off"}
                                    </span>
                                </button>

                                <button
                                    type="button"
                                    className="header-popover-item focus-toggle-row"
                                    onClick={toggleFocusMode}
                                    title="Blur background, silence wind/fire, play focus guitar, and have Spidey cheer you on"
                                >
                                    <span>Focus Mode</span>
                                    <span className={`mini-state ${focusMode ? "on focus" : ""}`}>
                                        {focusMode ? "Active" : "Off"}
                                    </span>
                                </button>
                            </div>
                        )}
                    </div>

                    <div className="header-menu-wrap">
                        <button
                            type="button"
                            className="pill-toggle-btn"
                            onClick={() => {
                                setMusicMenuOpen(false);
                                setMenuOpen((o) => !o);
                            }}
                            title="More workspace controls"
                            aria-expanded={menuOpen}
                        >
                            &#8943;
                        </button>
                        {menuOpen && (
                            <div className="header-popover">
                                <div className="header-popover-status">
                                    <span className="status-dot"></span>
                                    System Ready
                                </div>
                                <button
                                    type="button"
                                    className="header-popover-item"
                                    onClick={() => {
                                        toggleTransitions();
                                    }}
                                >
                                    <span>Page transitions</span>
                                    <span className={`mini-state ${transitionsEnabled ? "on" : ""}`}>
                                        {transitionsEnabled ? "On" : "Off"}
                                    </span>
                                </button>
                                <button
                                    type="button"
                                    className="header-popover-item danger"
                                    disabled={clearingMemory}
                                    onClick={() => {
                                        setMenuOpen(false);
                                        handleClearAllMemory();
                                    }}
                                >
                                    {clearingMemory ? "Resetting…" : "Clear All Memory"}
                                </button>
                            </div>
                        )}
                    </div>
                </div>

            </div>

        </header>


        {/* =================================================
            NAVIGATION
           ================================================= */}

        <nav className="app-nav">

            <button
                className={`nav-item ${
                    activeView === "chat"
                        ? "active"
                        : ""
                }`}
                onClick={() => handleViewChange("chat")}
            >
                Conversation
            </button>


            <button
                className={`nav-item ${
                    activeView === "signals"
                        ? "active"
                        : ""
                }`}
                onClick={() => handleViewChange("signals")}
            >
                Signals
            </button>


            <button
                className={`nav-item ${
                    activeView === "episode"
                        ? "active"
                        : ""
                }`}
                onClick={() => handleViewChange("episode")}
            >
                Current Episode
            </button>


            <button
                className={`nav-item ${
                    activeView === "memory"
                        ? "active"
                        : ""
                }`}
                onClick={() => handleViewChange("memory")}
            >
                Memory & History
            </button>


            <button
                className={`nav-item ${
                    activeView === "visualiser"
                        ? "active"
                        : ""
                }`}
                onClick={() => handleViewChange("visualiser")}
            >
                Visualiser
            </button>


            <button
                className={`nav-item ${
                    activeView === "guide"
                        ? "active"
                        : ""
                }`}
                onClick={() => handleViewChange("guide")}
            >
                Guide
            </button>

        </nav>
        </div>


        {/* =================================================
            MAIN CONTENT
           ================================================= */}

        <main className="main-content">

            {activeView === "chat" && (
                <div className="chat-workspace-grid">
                    <Chat
                        conversation={conversation}
                        setConversation={setConversation}
                        onProcessed={setLastResult}
                    />
                    <QueryTimingsPanel lastResult={lastResult} />
                </div>
            )}

            {activeView === "signals" && (
                <SignalPanel
                    result={lastResult}
                />
            )}

            {activeView === "episode" && (
                <EpisodePanel
                    result={lastResult}
                />
            )}

            {activeView === "memory" && (
                <MemoryBrowser key={memoryVersion} />
            )}

            {activeView === "visualiser" && (
                <Visualiser
                    key={memoryVersion}
                    theme={theme}
                    marvelMode={marvelMode}
                    onOpenGuide={() => handleViewChange("guide")}
                />
            )}

            {activeView === "guide" && (
                <Tutorial onOpenVisualiser={() => handleViewChange("visualiser")} />
            )}

        </main>


        {/* =================================================
            FOOTER
           ================================================= */}

        <footer className="app-footer">

            <span>
                JAMES Phase 2&nbsp;&nbsp;|&nbsp;&nbsp;
                Developer Interface
            </span>

            <span>
                Building Persistent AI for Real-world Use
            </span>

        </footer>

    </div>
);
}

export default App;