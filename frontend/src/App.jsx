import { useState } from "react";

import Chat from "./components/Chat";
import SignalPanel from "./components/SignalPanel";
import EpisodePanel from "./components/EpisodePanel";
import MemoryBrowser from "./components/MemoryBrowser";
import Visualiser from "./components/Visualiser";
import QueryTimingsPanel from "./components/QueryTimingsPanel";
import DotMatrixTransition from "./components/DotMatrixTransition";
import { clearAllMemory } from "./services/api";

import "./App.css";

const VIEW_TITLES = {
  chat: "Conversation",
  signals: "Signal Analysis",
  episode: "Current Episode",
  memory: "Memory & History",
  visualiser: "Visualiser",
};

function App() {
  const [activeView, setActiveView] = useState("chat");
  const [transitionKey, setTransitionKey] = useState(1);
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

  function handleViewChange(view) {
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

  return (
    <div className="app-shell">
        <DotMatrixTransition
            title={VIEW_TITLES[activeView] || "JAMES"}
            triggerKey={transitionKey}
            enabled={transitionsEnabled}
        />

        {/* =================================================
            HEADER
           ================================================= */}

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
                        className={`transition-toggle-btn ${transitionsEnabled ? "on" : "off"}`}
                        onClick={toggleTransitions}
                        title="Toggle dot-matrix page reveal animations"
                    >
                        <span className="transition-dot"></span>
                        Transitions: {transitionsEnabled ? "On" : "Off"}
                    </button>

                    <button
                        type="button"
                        className="clear-memory-btn"
                        onClick={handleClearAllMemory}
                        disabled={clearingMemory}
                        title="Reset observations, candidates, episodes, vectors, logbook, and ID counters to 0"
                    >
                        {clearingMemory ? "Resetting..." : "Clear All Memory"}
                    </button>

                    <div className="system-status">
                        <span className="status-dot"></span>
                        System Ready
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

        </nav>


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
                <Visualiser key={memoryVersion} />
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