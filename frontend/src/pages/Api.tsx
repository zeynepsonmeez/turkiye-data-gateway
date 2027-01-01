import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import type { FormEvent } from "react";

import { Panel, Segmented } from "../components/controls";
import { PageHeader } from "../components/Layout";
import { EmptyBlock, ErrorBlock, LoadingBlock } from "../components/states";
import {
  ApiError,
  request,
  type ApiKey,
  type CreatedApiKey,
  type Session,
  type User,
} from "../lib/api";
import { formatDateTime, formatNumber } from "../lib/format";
import { usePreferences } from "../lib/preferences";
import { useSession } from "../lib/session";

const ORIGIN = typeof window === "undefined" ? "" : window.location.origin;

const ENDPOINTS: [string, string][] = [
  ["GET", "/v1/quakes?since=&until=&min_mag=&bbox="],
  ["GET", "/v1/quakes/near?lat=&lon=&radius_km="],
  ["GET", "/v1/fx/rates?date=&codes=USD,EUR"],
  ["GET", "/v1/fx/{code}/history?since=&until="],
  ["GET", "/v1/air/stations"],
  ["GET", "/v1/air/stations/near?lat=&lon="],
  ["GET", "/v1/air/stations/{id}/readings"],
  ["GET", "/v1/meta/sources"],
];

export function Api() {
  const { t } = usePreferences();
  return (
    <>
      <PageHeader title={t("dev.title")} lead={t("dev.lead")} />
      <div className="docs-grid">
        <div className="docs-grid__main">
          <Panel title={t("dev.quickstart")}>
            {/* Focusable, so a keyboard user can scroll the long lines sideways. */}
            <pre className="code" tabIndex={0} aria-label={t("dev.quickstart")}>
              <code>{`curl "${ORIGIN}/v1/quakes?min_mag=4"
curl "${ORIGIN}/v1/fx/rates?codes=USD,EUR"
curl "${ORIGIN}/v1/air/stations/near?lat=41.01&lon=28.98"

# With an API key
curl -H "X-API-Key: tdg_…" "${ORIGIN}/v1/quakes"`}</code>
            </pre>
          </Panel>

          <Panel title={t("dev.endpoints")}>
            <ul className="endpoints">
              {ENDPOINTS.map(([method, path]) => (
                <li key={path}>
                  <span className="endpoints__method">{method}</span>
                  <code>{path}</code>
                </li>
              ))}
            </ul>
            <p className="note">
              {t("dev.reference")} <a href="/docs">{t("dev.reference.link")}</a>
            </p>
          </Panel>

          <Limits />
        </div>

        <div className="docs-grid__aside">
          <Account />
        </div>
      </div>
    </>
  );
}

function Limits() {
  const { t, lang } = usePreferences();
  const n = (value: number) => formatNumber(value, lang, 0);
  return (
    <Panel title={t("dev.limits")}>
      <table className="table table--compact">
        <tbody>
          <tr>
            <th scope="row">{t("dev.limits.anonymous")}</th>
            <td>{t("dev.limits.perMinute", { count: n(60) })}</td>
          </tr>
          <tr>
            <th scope="row">{t("dev.limits.key")}</th>
            <td>
              {t("dev.limits.perMinute", { count: n(600) })}, {t("dev.limits.perDay", { count: n(10000) })}
            </td>
          </tr>
        </tbody>
      </table>
      <p className="faint note">{t("dev.limits.note")}</p>
    </Panel>
  );
}

function Account() {
  const { t } = usePreferences();
  const { token } = useSession();
  return <Panel title={t("dev.account")}>{token ? <SignedIn token={token} /> : <SignInForms />}</Panel>;
}

function errorText(error: unknown, fallback: string): string {
  return error instanceof ApiError ? error.detail : fallback;
}

function SignInForms() {
  const { t } = usePreferences();
  const { signIn } = useSession();
  const [mode, setMode] = useState<"signIn" | "register">("signIn");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [notice, setNotice] = useState<string | null>(null);

  const login = useMutation({
    mutationFn: () => request<Session>("/v1/auth/login", { method: "POST", body: { email, password } }),
    onSuccess: (session) => {
      setPassword("");
      signIn(session.access_token, session.expires_at);
    },
  });
  const register = useMutation({
    mutationFn: () => request("/v1/auth/register", { method: "POST", body: { email, password } }),
    onSuccess: () => {
      setNotice(t("auth.registered"));
      setMode("signIn");
      setPassword("");
    },
  });
  const active = mode === "signIn" ? login : register;

  const submit = (event: FormEvent) => {
    event.preventDefault();
    setNotice(null);
    active.mutate();
  };

  return (
    <form className="form" onSubmit={submit} noValidate>
      <Segmented
        label={t("dev.account")}
        value={mode}
        onChange={(m) => {
          setMode(m);
          login.reset();
          register.reset();
        }}
        options={[
          { value: "signIn", label: t("auth.signIn") },
          { value: "register", label: t("auth.register") },
        ]}
      />
      <label className="field">
        <span>{t("auth.email")}</span>
        <input
          type="email"
          autoComplete="email"
          required
          maxLength={254}
          value={email}
          onChange={(e) => setEmail(e.target.value)}
        />
      </label>
      <label className="field">
        <span>{t("auth.password")}</span>
        <input
          type="password"
          autoComplete={mode === "signIn" ? "current-password" : "new-password"}
          required
          minLength={mode === "register" ? 12 : undefined}
          maxLength={128}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          aria-describedby={mode === "register" ? "password-hint" : undefined}
        />
        {mode === "register" && (
          <small id="password-hint" className="faint">
            {t("auth.password.hint")}
          </small>
        )}
      </label>
      {active.isError && (
        <p className="form__error" role="alert">
          {errorText(active.error, t("state.error"))}
        </p>
      )}
      {notice && (
        <p className="form__notice" role="status">
          {notice}
        </p>
      )}
      <button type="submit" className="button" disabled={active.isPending || !email || !password}>
        {mode === "signIn" ? t("auth.signIn") : t("auth.register")}
      </button>
    </form>
  );
}

function SignedIn({ token }: { token: string }) {
  const { t, lang } = usePreferences();
  const { signOut } = useSession();
  const client = useQueryClient();
  const [name, setName] = useState("");
  const [created, setCreated] = useState<CreatedApiKey | null>(null);
  const [copied, setCopied] = useState(false);

  const me = useQuery({
    queryKey: ["me", token],
    queryFn: ({ signal }) => request<User>("/v1/me", { token, signal }),
    retry: false,
  });
  const keys = useQuery({
    queryKey: ["me", "keys", token],
    queryFn: ({ signal }) => request<ApiKey[]>("/v1/me/keys", { token, signal }),
    retry: false,
  });
  const refresh = () => client.invalidateQueries({ queryKey: ["me"] });

  const create = useMutation({
    mutationFn: () => request<CreatedApiKey>("/v1/me/keys", { method: "POST", token, body: { name } }),
    onSuccess: (key) => {
      setCreated(key);
      setCopied(false);
      setName("");
      refresh();
    },
  });
  const revoke = useMutation({
    mutationFn: (id: number) => request(`/v1/me/keys/${id}`, { method: "DELETE", token }),
    onSuccess: refresh,
  });
  const logout = useMutation({
    mutationFn: () => request("/v1/auth/logout", { method: "POST", token }),
    onSettled: () => {
      client.removeQueries({ queryKey: ["me"] });
      signOut();
    },
  });

  // A session that expired or was revoked elsewhere: drop it and show the sign-in form.
  const unauthorized = [me.error, keys.error].some((e) => e instanceof ApiError && e.status === 401);
  useEffect(() => {
    if (unauthorized) signOut();
  }, [unauthorized, signOut]);
  if (unauthorized) return null;
  if (me.isPending || keys.isPending) return <LoadingBlock rows={3} />;
  if (me.isError || keys.isError) return <ErrorBlock error={me.error ?? keys.error} onRetry={refresh} />;

  const copy = async () => {
    if (!created) return;
    try {
      await navigator.clipboard.writeText(created.key);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  };

  return (
    <div className="account">
      <div className="account__header">
        <p>{t("auth.signedInAs", { email: me.data.email })}</p>
        <button type="button" className="button button--secondary" onClick={() => logout.mutate()}>
          {t("auth.signOut")}
        </button>
      </div>
      <p className="faint note">{t("auth.sessionNote")}</p>

      {created && (
        <div className="new-key" role="status">
          <h3>{t("keys.new.title")}</h3>
          <p>{t("keys.new.warning")}</p>
          <div className="new-key__value">
            <code>{created.key}</code>
            <button type="button" className="button button--secondary" onClick={copy}>
              {copied ? t("keys.copied") : t("keys.copy")}
            </button>
          </div>
          <button type="button" className="button button--ghost" onClick={() => setCreated(null)}>
            {t("keys.done")}
          </button>
        </div>
      )}

      <div className="account__keys">
        <div className="account__keys-header">
          <h3>{t("keys.title")}</h3>
          <span className="faint">
            {t("keys.count", { count: me.data.active_api_keys, max: me.data.max_api_keys })}
          </span>
        </div>

        {keys.data.length === 0 ? (
          <EmptyBlock>{t("keys.empty")}</EmptyBlock>
        ) : (
          <ul className="key-list">
            {keys.data.map((key) => (
              <li key={key.id} className={key.revoked_at ? "is-revoked" : undefined}>
                <div>
                  <strong>{key.name}</strong>
                  <code className="faint">tdg_{key.prefix}_…</code>
                </div>
                <div className="faint key-list__meta">
                  {t("keys.col.created")}: {formatDateTime(key.created_at, lang)}
                  {" · "}
                  {t("keys.col.lastUsed")}:{" "}
                  {key.last_used_at ? formatDateTime(key.last_used_at, lang) : t("keys.never")}
                </div>
                {key.revoked_at ? (
                  <span className="badge badge--neutral">{t("keys.revoked")}</span>
                ) : (
                  <button
                    type="button"
                    className="button button--danger"
                    disabled={revoke.isPending}
                    onClick={() => {
                      if (window.confirm(t("keys.confirmRevoke", { name: key.name }))) {
                        revoke.mutate(key.id);
                      }
                    }}
                  >
                    {t("keys.revoke")}
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}

        <form
          className="form form--inline"
          onSubmit={(event) => {
            event.preventDefault();
            create.mutate();
          }}
        >
          <label className="field">
            <span>{t("keys.name")}</span>
            <input
              value={name}
              maxLength={64}
              placeholder={t("keys.namePlaceholder")}
              onChange={(e) => setName(e.target.value)}
            />
          </label>
          <button type="submit" className="button" disabled={!name.trim() || create.isPending}>
            {t("keys.create")}
          </button>
        </form>
        {create.isError && (
          <p className="form__error" role="alert">
            {errorText(create.error, t("state.error"))}
          </p>
        )}
      </div>
    </div>
  );
}
