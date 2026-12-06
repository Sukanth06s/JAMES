import { useState } from "react";
import { loginUser, sendLoginOtp, verifyLoginOtp } from "../services/api";

export default function AuthPanel({ onAuthenticated, health }) {
  const [mode, setMode] = useState("password"); // "password" | "otp"
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [otpCode, setOtpCode] = useState("");
  const [otpSent, setOtpSent] = useState(false);
  const [info, setInfo] = useState("");
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  async function handlePasswordLogin(e) {
    e.preventDefault();
    if (submitting) return;
    setError("");
    setInfo("");
    setSubmitting(true);
    try {
      const result = await loginUser(email, password);
      onAuthenticated(result.user);
    } catch (err) {
      setError(err.message || "Sign in failed");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleOtpSubmit(e) {
    e.preventDefault();
    if (submitting) return;
    setError("");
    setInfo("");
    setSubmitting(true);
    try {
      if (!otpSent) {
        const res = await sendLoginOtp(email);
        setOtpSent(true);
        setInfo(res.message || "Check your email for the sign-in link or 6-digit code.");
      } else {
        const result = await verifyLoginOtp(email, otpCode);
        onAuthenticated(result.user);
      }
    } catch (err) {
      setError(err.message || "Verification failed");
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
            <h2>Sign in to JAMES</h2>
            <p>Invite-only access. Only approved email IDs can sign in.</p>
          </div>
        </div>

        {health && health.db_ok === false && (
          <div className="health-alert error">
            <strong>Database connection failed:</strong> {health.db_error || "Check DATABASE_URL secret."}
          </div>
        )}

        {health && health.storage === "supabase_pgvector" && health.supabase_auth_configured === false && (
          <div className="health-alert warn">
            <strong>Supabase Auth not configured:</strong> Add <code>SUPABASE_ANON_KEY</code> (and <code>SUPABASE_URL</code>) to Space Secrets.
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
            className={`auth-tab ${mode === "password" ? "active" : ""}`}
            onClick={() => {
              setMode("password");
              setError("");
              setInfo("");
            }}
          >
            Email &amp; Password
          </button>
          <button
            type="button"
            className={`auth-tab ${mode === "otp" ? "active" : ""}`}
            onClick={() => {
              setMode("otp");
              setError("");
              setInfo("");
            }}
          >
            Email Code / Link
          </button>
        </div>

        {mode === "password" ? (
          <form className="auth-form" onSubmit={handlePasswordLogin}>
            <label className="auth-field">
              <span>Approved Email</span>
              <input
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@example.com"
                autoComplete="email"
                required
              />
            </label>

            <label className="auth-field">
              <span>Password</span>
              <input
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="Enter your password"
                autoComplete="current-password"
                required
              />
            </label>

            {error && <div className="auth-error">{error}</div>}

            <button type="submit" className="auth-submit-btn" disabled={submitting}>
              {submitting ? "Signing in..." : "Sign In"}
            </button>
          </form>
        ) : (
          <form className="auth-form" onSubmit={handleOtpSubmit}>
            <label className="auth-field">
              <span>Approved Email</span>
              <input
                type="email"
                value={email}
                onChange={(e) => {
                  setEmail(e.target.value);
                  setOtpSent(false);
                  setOtpCode("");
                }}
                placeholder="you@example.com"
                autoComplete="email"
                required
              />
            </label>

            {otpSent && (
              <label className="auth-field">
                <span>6-Digit Email Code (or click the magic link)</span>
                <input
                  type="text"
                  value={otpCode}
                  onChange={(e) => setOtpCode(e.target.value)}
                  placeholder="123456"
                  autoComplete="one-time-code"
                  required
                />
              </label>
            )}

            {info && <div className="health-alert warn">{info}</div>}
            {error && <div className="auth-error">{error}</div>}

            <button type="submit" className="auth-submit-btn" disabled={submitting}>
              {submitting
                ? otpSent
                  ? "Verifying..."
                  : "Sending..."
                : otpSent
                ? "Verify Code"
                : "Send Sign-In Link / Code"}
            </button>
          </form>
        )}
      </div>
    </div>
  );
}
