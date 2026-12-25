import { useEffect, useRef, useState } from "react";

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
import CommandPalette from "./components/CommandPalette";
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

const NAV_ITEMS = [
  { id: "chat", label: "Conversation" },
  { id: "signals", label: "Signals" },
  { id: "episode", label: "Current Episode" },
  { id: "memory", label: "Memory & History" },
  { id: "visualiser", label: "Visualiser" },
  { id: "guide", label: "Guide" },
];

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
      const raw = localStorage.getItem("james_spidey_volume");
      if (raw === null) return 0.45;
      const saved = Number(raw);
      return Number.isFinite(saved) && saved >= 0 && saved <= 1 ? saved : 0.45;
    } catch {
      return 0.45;
    }
  });
  const [envVolume, setEnvVolume] = useState(() => {
    try {
      const raw = localStorage.getItem("james_env_volume");
      if (raw === null) return 0.45;
      const saved = Number(raw);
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
  const [menuOpen, setMenuOpen] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [musicState, setMusicState] = useState("stopped");
  const [musicTrack, setMusicTrack] = useState(() => spideyGuitar.getTrackInfo());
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
  const [memoryTargetEpisodeId, setMemoryTargetEpisodeId] = useState(null);
  const [isProcessing, setIsProcessing] = useState(false);
  const [isTyping, setIsTyping] = useState(false);
  const typingTimerRef = useRef(0);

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
    spideyGuitar.setGuitarVolume(musicVolume);
  }, [musicVolume]);

  useEffect(() => {
    spideyGuitar.setEnvVolume(envVolume);
  }, [envVolume]);

  useEffect(() => {
    spideyGuitar.setEnvironmentEnabled(environmentEnabled);
  }, [environmentEnabled]);

  useEffect(() => {
    spideyGuitar.setFocusMode(focusMode);
  }, [focusMode]);

  // Global Ctrl+K / Cmd+K Command Palette shortcut
  useEffect(() => {
    const onKeyDown = (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setMenuOpen(false);
        setMusicMenuOpen(false);
        setPaletteOpen((prev) => !prev);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  function handleTypingActivity() {
    setIsTyping(true);
    window.clearTimeout(typingTimerRef.current);
    typingTimerRef.current = window.setTimeout(() => setIsTyping(false), 1600);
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

  function handleEnvVolumeChange(val) {
    const num = Math.max(0, Math.min(1, Number(val)));
    setEnvVolume(num);
    try {
      localStorage.setItem("james_env_volume", String(num));
    } catch {}
    if (num > 0 && !environmentEnabled) {
      setEnvironmentEnabled(true);
      try {
        localStorage.setItem("james_env_noise", "true");
      } catch {}
    } else if (num === 0 && environmentEnabled) {
      setEnvironmentEnabled(false);
      try {
        localStorage.setItem("james_env_noise", "false");
      } catch {}
    }
  }

  function toggleEnvironment() {
    setEnvironmentEnabled((prev) => {
      const next = !prev;
      if (next && envVolume <= 0.01) {
        setEnvVolume(0.45);
        try {
          localStorage.setItem("james_env_volume", "0.45");
        } catch {}
      }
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

  function handleViewChange(view) {
    setMenuOpen(false);
    setMusicMenuOpen(false);
    if (view === activeView) return;
    setActiveView(view);
    setTransitionKey((k) => k + 1);
  }

  function handleOpenEpisode(episodeId) {
    setMemoryTargetEpisodeId(episodeId || null);
    setActiveView("memory");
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
      setMemoryTargetEpisodeId(null);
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
      className={`app-shell ${marvelMode ? "marvel-active" : ""} ${focusMode ? "focus-mode-active" : ""} ${isScreenLocked ? "screen-locked" : ""}`}
      data-theme={theme}
    >
      <PixelTrees theme={theme} paused={isTyping} />
      {focusMode && <div className="focus-bg-scrim" aria-hidden="true" />}

      {/* Full original Spidey rooftop scene perched cleanly below the header bar (zero header shift!) */}
      <PixelSpidey
        enabled={showSpidey}
        theme={theme}
        musicEnabled={musicEnabled}
        focusMode={focusMode}
        environmentEnabled={environmentEnabled}
        isProcessing={isProcessing}
      />

      <DotMatrixTransition
        title={VIEW_TITLES[activeView] || "JAMES"}
        triggerKey={transitionKey}
        enabled={transitionsEnabled}
        theme={theme}
      />

      <CommandPalette
        open={paletteOpen}
        onClose={() => setPaletteOpen(false)}
        onNavigate={handleViewChange}
        onOpenEpisode={handleOpenEpisode}
        theme={theme}
        onToggleTheme={toggleTheme}
        marvelMode={marvelMode}
        onToggleMarvel={toggleMarvelMode}
        focusMode={focusMode}
        onToggleFocus={toggleFocusMode}
        musicEnabled={musicEnabled}
        onToggleMusic={toggleMusic}
        environmentEnabled={environmentEnabled}
        onToggleEnvironment={toggleEnvironment}
      />

      {/* =================================================
          SINGLE UNIFIED STICKY HEADER BAR
          (Logo + anchored Spidey | Center Tabs | Uniform Controls)
         ================================================= */}
      <header className="app-header app-header-single">
        <div className="header-inner">
          <div className="brand-anchor">
            <div className="brand-mark">
              <span className="brand-badge">J</span>
              <div>
                <h1>JAMES</h1>
                <p>Persistent Memory</p>
              </div>
            </div>
          </div>

          <nav className="header-nav-inline" aria-label="Primary navigation">
            {NAV_ITEMS.map((item) => (
              <button
                key={item.id}
                type="button"
                className={`nav-item ${activeView === item.id ? "active" : ""}`}
                onClick={() => handleViewChange(item.id)}
              >
                {item.label}
              </button>
            ))}
          </nav>

          <div className="header-actions">
            <button
              type="button"
              className="hdr-btn hdr-icon-cmd"
              onClick={() => {
                setMenuOpen(false);
                setMusicMenuOpen(false);
                setPaletteOpen(true);
              }}
              title="Command Palette (Ctrl+K)"
              aria-label="Open Command Palette"
            >
              <span>&#8981;</span>
              <kbd>Ctrl K</kbd>
            </button>

            <button
              type="button"
              className={`hdr-btn ${theme === "dark" ? "on-neutral" : ""}`}
              onClick={toggleTheme}
              title="Switch between Cream Light and Pure Black Night"
            >
              <span aria-hidden="true">{theme === "dark" ? "\u263E" : "\u2600"}</span>
              <span>{theme === "dark" ? "Dark" : "Cream"}</span>
            </button>

            <button
              type="button"
              className={`hdr-btn ${marvelMode ? "on-marvel" : ""}`}
              onClick={toggleMarvelMode}
              title="Toggle Spider-Man companion beside the logo"
            >
              <span className="marvel-dot"></span>
              <span>Marvel</span>
            </button>

            <div className="header-menu-wrap">
              <button
                type="button"
                className={`hdr-btn hdr-icon-only ${musicEnabled && showSpidey ? "on-amber" : ""} ${focusMode ? "on-focus" : ""}`}
                onClick={() => {
                  setMenuOpen(false);
                  setMusicMenuOpen((o) => !o);
                }}
                title={
                  focusMode
                    ? `Focus Mode · ${musicTrack.title}`
                    : musicEnabled && showSpidey
                    ? `Audio · ${musicTrack.title} (${musicTrack.style})`
                    : "Audio & Focus controls"
                }
                aria-expanded={musicMenuOpen}
                aria-label="Audio and Focus controls"
              >
                <span aria-hidden="true">{musicEnabled && showSpidey ? (musicState === "blocked" ? "\u25B6" : "\u266B") : "\u266A"}</span>
              </button>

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

                  <button type="button" className="header-popover-item" onClick={toggleMusic}>
                    <span>Guitar Music</span>
                    <span className={`mini-state ${musicEnabled ? "on" : ""}`}>
                      {musicEnabled ? "On" : "Off"}
                    </span>
                  </button>

                  <div className="music-pop-vol-row">
                    <span className="music-pop-vol-label">Guitar vol</span>
                    <input
                      type="range"
                      className="music-vol-slider"
                      min="0"
                      max="1"
                      step="0.05"
                      value={musicEnabled ? musicVolume : 0}
                      onChange={(e) => handleVolumeChange(e.target.value)}
                      aria-label="Guitar music volume"
                    />
                    <span className="music-vol-pct">{Math.round((musicEnabled ? musicVolume : 0) * 100)}%</span>
                  </div>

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

                  <div className="music-pop-vol-row">
                    <span className="music-pop-vol-label">Env vol</span>
                    <input
                      type="range"
                      className="music-vol-slider"
                      min="0"
                      max="1"
                      step="0.05"
                      disabled={focusMode}
                      value={environmentEnabled && !focusMode ? envVolume : 0}
                      onChange={(e) => handleEnvVolumeChange(e.target.value)}
                      aria-label="Environment noise volume"
                    />
                    <span className="music-vol-pct">{Math.round((environmentEnabled && !focusMode ? envVolume : 0) * 100)}%</span>
                  </div>

                  <button
                    type="button"
                    className="header-popover-item"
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
                className="hdr-btn hdr-icon-only"
                onClick={() => {
                  setMusicMenuOpen(false);
                  setMenuOpen((o) => !o);
                }}
                title="More workspace controls"
                aria-expanded={menuOpen}
                aria-label="More workspace controls"
              >
                &#8943;
              </button>
              {menuOpen && (
                <div className="header-popover">
                  <div className="header-popover-status">
                    <span className="status-dot"></span>
                    System Ready
                  </div>
                  <button type="button" className="header-popover-item" onClick={toggleTransitions}>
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
          MAIN CONTENT
         ================================================= */}
      <main className="main-content">
        {activeView === "chat" && (
          <div className="chat-workspace-grid">
            <Chat
              conversation={conversation}
              setConversation={setConversation}
              onProcessed={setLastResult}
              onOpenEpisode={handleOpenEpisode}
              onProcessingChange={setIsProcessing}
              onTypingActivity={handleTypingActivity}
            />
            <QueryTimingsPanel lastResult={lastResult} />
          </div>
        )}

        {activeView === "signals" && <SignalPanel result={lastResult} />}

        {activeView === "episode" && <EpisodePanel result={lastResult} />}

        {activeView === "memory" && (
          <MemoryBrowser
            key={memoryVersion}
            initialEpisodeId={memoryTargetEpisodeId}
            onClearTargetEpisode={() => setMemoryTargetEpisodeId(null)}
          />
        )}

        {activeView === "visualiser" && (
          <Visualiser
            key={memoryVersion}
            theme={theme}
            marvelMode={marvelMode}
            onOpenGuide={() => handleViewChange("guide")}
          />
        )}

        {activeView === "guide" && <Tutorial onOpenVisualiser={() => handleViewChange("visualiser")} />}
      </main>

      <footer className="app-footer">
        <div className="footer-inner">
          <span>JAMES Phase 2 &middot; Developer Interface</span>
          <span>Press Ctrl+K to jump anywhere</span>
        </div>
      </footer>
    </div>
  );
}

export default App;
