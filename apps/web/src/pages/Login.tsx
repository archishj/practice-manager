import { useMutation, useQueryClient } from "@tanstack/react-query";
import { QRCodeSVG } from "qrcode.react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { ensureCsrf, login, verifyMfa, type LoginResponse } from "../api/auth";
import { ApiError } from "../api/client";

type Mode = "credentials" | "enroll" | "verify";

interface Props {
  initialMode?: Mode;
}

export default function Login({ initialMode = "credentials" }: Props) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [mode, setMode] = useState<Mode>(initialMode);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [token, setToken] = useState("");
  const [enrollment, setEnrollment] = useState<
    Extract<LoginResponse, { enrollment_required: true }> | null
  >(null);
  const [error, setError] = useState<string | null>(null);

  const loginMutation = useMutation({
    mutationFn: async () => {
      await ensureCsrf();
      return login(username, password);
    },
    onSuccess: (resp: LoginResponse) => {
      setError(null);
      setToken("");
      if ("enrollment_required" in resp) {
        setEnrollment(resp);
        setMode("enroll");
      } else {
        setMode("verify");
      }
    },
    onError: (err: unknown) => {
      setError(
        err instanceof ApiError && err.status === 401
          ? "Invalid username or password."
          : "Could not reach the server — is it running?",
      );
    },
  });

  const tokenMutation = useMutation({
    mutationFn: () => verifyMfa(token),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["me"] });
      navigate("/");
    },
    onError: (err: unknown) => {
      setError(
        err instanceof ApiError && err.status === 403
          ? "That code didn't match — try the current one in your app."
          : "Verification failed.",
      );
    },
  });

  const tokenForm = (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        tokenMutation.mutate();
      }}
    >
      <label className="field">
        <span>Code from your authenticator app</span>
        <input
          className="token-input"
          value={token}
          onChange={(e) => setToken(e.target.value)}
          autoFocus
          inputMode="numeric"
          placeholder="123456"
        />
      </label>
      <button className="btn btn-block" disabled={tokenMutation.isPending || token.length < 6}>
        {tokenMutation.isPending ? "Verifying…" : "Verify"}
      </button>
    </form>
  );

  return (
    <div className="login-wrap">
      <div className="login-card">
        <div className="brand">Practice Manager</div>

        {mode === "credentials" && (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              loginMutation.mutate();
            }}
          >
            <h1>Sign in</h1>
            <label className="field">
              <span>Username</span>
              <input
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                autoFocus
                autoComplete="username"
              />
            </label>
            <label className="field">
              <span>Password</span>
              <input
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                autoComplete="current-password"
              />
            </label>
            <button className="btn btn-block" disabled={loginMutation.isPending}>
              {loginMutation.isPending ? "Signing in…" : "Sign in"}
            </button>
          </form>
        )}

        {mode === "enroll" && enrollment && (
          <div>
            <h1>Set up two-factor</h1>
            <p className="muted">
              Scan this with your authenticator app (Google Authenticator, 1Password, Authy…).
              You'll enter a 6-digit code at every sign-in.
            </p>
            <div className="qr-center">
              <QRCodeSVG value={enrollment.otpauth_url} size={160} />
            </div>
            <p className="muted small">Can't scan? Enter this secret manually:</p>
            <code className="secret-code">{enrollment.secret}</code>
            {tokenForm}
          </div>
        )}

        {mode === "verify" && (
          <div>
            <h1>Two-factor</h1>
            <p className="muted">Enter the current code from your authenticator app.</p>
            {tokenForm}
          </div>
        )}

        {error && <p className="login-error">{error}</p>}
      </div>
    </div>
  );
}
