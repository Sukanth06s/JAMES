import { useState } from "react";
import { loginUser, registerUser } from "../services/api";

export default function AuthPanel({ onAuthenticated, health }) {
  const [mode, setMode] = useState("login");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(e) {
    e.preventDefault();
    if (submitting) return;
    setError("");
    setSubmitting(true);
    try {
      const fn = mode === "register" ? registerUser : loginUser;
      const result = await fn(username, password);
      onAuthenticated(result.user);
    } catch (err) {
      setError(err.message || "Authentication failed");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="auth-gate">
      <div className="auth-card">
        <div className="auth-header">
          <span className="brand-badge">J</span>
          <div>
            <h2>{mode === "register" ? "Create JAMES Account" : "Sign in to JAMES"}</h2>
            <p>Each account has its own isolated long-term memory store.</p>
          </div>
        </div>

        {health && health.db_ok === false && (
          <div className="health-alert error">
            <strong>Database connection failed:</strong> {health.db_error || "Check DATABASE_URL secret."}
          </div>
        )}

        {health && health.groq_configured === false && (
          <div className="health-alert warn">
            <strong>Warning:</strong> GROQ_API_KEY is not configured on the backend.
          </div>
        )}

        <div className="auth-tabs">
          <button
            type="button"
            className={`auth-tab ${mode === "login" ? "active" : ""}`}
            onClick={() => {
              setMode("login");
              setError("");
            }}
          >
            Sign In
          </button>
          <button
            type="button"
            className={`auth-tab ${mode === "register" ? "active" : ""}`}
            onClick={() => {
              setMode("register");
              setError("");
            }}
          >
            Create Account
          </button>
        </div>

        <form className="auth-form" onSubmit={handleSubmit}>
          <label className="auth-field">
            <span>Username</span>
            <input
              type="text"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              placeholder="e.g. sukanth"
              autoComplete="username"
              required
            />
          </label>

          <label className="auth-field">
            <span>Password</span>
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Minimum 4 characters"
              autoComplete={mode === "register" ? "new-password" : "current-password"}
              required
            />
          </label>

          {error && <div className="auth-error">{error}</div>}

          <button type="submit" className="auth-submit-btn" disabled={submitting}>
            {submitting
              ? mode === "register"
                ? "Creating account..."
                : "Signing in..."
              : mode === "register"
              ? "Create Account"
              : "Sign In"}
          </button>
        </form>
      </div>
    </div>
  );
}
