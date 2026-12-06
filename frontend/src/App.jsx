import { useEffect, useState } from "react";

import Chat from "./components/Chat";
import SignalPanel from "./components/SignalPanel";
import EpisodePanel from "./components/EpisodePanel";
import MemoryBrowser from "./components/MemoryBrowser";
import QueryTimingsPanel from "./components/QueryTimingsPanel";
import DotMatrixTransition from "./components/DotMatrixTransition";
import AuthPanel from "./components/AuthPanel";
import {
  clearAllMemory,
  clearAuthSession,
  fetchCurrentUser,
  fetchHealth,
  getAuthToken,
  getStoredAuthUser,
} from "./services/api";

import "./App.css";

const VIEW_TITLES = {
  chat: "Conversation",
  signals: "Signal Analysis",
  episode: "Current Episode",
  memory: "Memory & History",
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
  const [authUser, setAuthUser] = useState(() => getStoredAuthUser());
  const [authChecking, setAuthChecking] = useState(() => {
    const hasHashToken =
      typeof window !== "undefined" && window.location.hash.includes("access_token=");
    return Boolean(getAuthToken() || hasHashToken);
  });
  const [health, setHealth] = useState(null);

  useEffect(() => {
    let active = true;
    fetchHealth()
      .then((h) => {
        if (active) setHealth(h);
      })
      .catch((err) => {
        if (active) setHealth({ status: "error", db_ok: false, db_error: err.message });
      });

    let hashToken = "";
    if (typeof window !== "undefined" && window.location.hash.includes("access_token=")) {
      const params = new URLSearchParams(window.location.hash.replace(/^#/, ""));
      hashToken = params.get("access_token") || "";
      if (hashToken) {
        window.history.replaceState(null, "", window.location.pathname + window.location.search);
      }
    }

    const tokenToVerify = hashToken || getAuthToken();
    if (tokenToVerify) {
      fetchCurrentUser(hashToken || undefined)
        .then((user) => {
          if (!active) return;
          if (user) {
            setAuthUser(user);
          } else {
            clearAuthSession();
            setAuthUser(null);
          }
        })
        .finally(() => {
          if (active) setAuthChecking(false);
        });
    } else {
      setAuthChecking(false);
    }

    return () => {
      active = false;
    };
  }, []);

  function handleAuthenticated(user) {
    setAuthUser(user);
    setConversation([]);
    setLastResult(null);
    setMemoryVersion((v) => v + 1);
  }

  function handleSignOut() {
    clearAuthSession();
    setAuthUser(null);
    setConversation([]);
    setLastResult(null);
    setActiveView("chat");
    setMemoryVersion((v) => v + 1);
  }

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

                    {authUser && (
                        <>
                            <div className="user-pill" title={`Isolated store: ${authUser.user_id}`}>
                                {authUser.email || authUser.username}
                            </div>
                            <button
                                type="button"
                                className="sign-out-btn"
                                onClick={handleSignOut}
                            >
                                Sign Out
                            </button>
                            <button
                                type="button"
                                className="clear-memory-btn"
                                onClick={handleClearAllMemory}
                                disabled={clearingMemory}
                                title="Reset your observations, candidates, episodes, vectors, logbook, and ID counters to 0"
                            >
                                {clearingMemory ? "Resetting..." : "Clear All Memory"}
                            </button>
                        </>
                    )}

                    <div className="system-status">
                        <span className={`status-dot ${health?.db_ok === false ? "error" : ""}`}></span>
                        {health?.db_ok === false ? "DB Disconnected" : "System Ready"}
                    </div>
                </div>

            </div>

        </header>


        {/* =================================================
            NAVIGATION & MAIN CONTENT
           ================================================= */}

        {authChecking ? (
            <main className="main-content">
                <div className="auth-gate">
                    <div className="auth-card">Checking session...</div>
                </div>
            </main>
        ) : !authUser ? (
            <main className="main-content">
                <AuthPanel onAuthenticated={handleAuthenticated} health={health} />
            </main>
        ) : (
            <>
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

                </nav>


                <main className="main-content">
                    {health && health.db_ok === false && (
                        <div className="health-alert error">
                            <strong>Backend Database Error:</strong> {health.db_error || "Unable to connect to Supabase PostgreSQL."}
                        </div>
                    )}

                    {activeView === "chat" && (
                        <div className="chat-workspace-grid">
                            <Chat
                                key={authUser.user_id}
                                conversation={conversation}
                                setConversation={setConversation}
                                onProcessed={setLastResult}
                            />
                            <QueryTimingsPanel key={`timings-${authUser.user_id}-${memoryVersion}`} lastResult={lastResult} />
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
                        <MemoryBrowser key={`${authUser.user_id}-${memoryVersion}`} />
                    )}

                </main>
            </>
        )}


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