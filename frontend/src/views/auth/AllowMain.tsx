import { useEffect, useState } from "react";
import { Link as RouterLink, Navigate, useParams } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Link from "@mui/material/Link";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import type { AgentScope } from "../../api/agents";
import { ApiError, refusalText } from "../../api/client";
import { allowLoginRequest, denyLoginRequest, getLoginRequest, type LoginRequest } from "../../api/loginRequests";
import { InlineAlert } from "../../design-system/components/feedback";
import { CheckboxField, TextInputField } from "../../design-system/components/forms";
import { KeyValueList, type KeyValueRow } from "../../design-system/components/lists";
import { LoadingLine, MissState } from "../../design-system/components/states";
import { LOGIN_REQUEST_POLL_MS } from "../shared/pollPeriods";
import ScreenHeader from "../shared/ScreenHeader";
import SignInHint from "../shared/SignInHint";
import { ofFamilies, useEventRefresh } from "../shared/useEventRefresh";
import { useLoad } from "../shared/useLoad";
import { useAuth } from "./AuthProvider";
import { allowPath } from "./useLoginRequests";

/** Seconds left of `seconds`, counted down from the moment `key` was read; 0 at its end. */
function useCountdown(seconds: number, key: unknown): number {
  const [left, setLeft] = useState(seconds);
  useEffect(() => {
    const end = Date.now() + seconds * 1000;
    const tick = () => setLeft(Math.max(0, Math.ceil((end - Date.now()) / 1000)));
    tick();
    const timer = setInterval(tick, 1000);
    return () => clearInterval(timer);
  }, [seconds, key]);
  return left;
}

/** Who asks and for what, the check code to compare, and the user's answer: the rights and hours made less, never more. */
function Pending({ request, onAnswered, onEnd }: { request: LoginRequest; onAnswered: () => void; onEnd: () => void }) {
  const { t, i18n } = useTranslation();
  const [off, setOff] = useState<AgentScope[]>([]);
  const [hours, setHours] = useState(String(request.hours));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const left = useCountdown(request.ends_in_s, request);
  const ended = left === 0;
  useEffect(() => {
    if (!ended) return;
    // A second later: the seconds left were rounded down, and a request read before its end would still wait, at 0:00.
    const timer = setTimeout(onEnd, 1000);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ended]);
  const when = (v: string) => new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(v));
  const scopes = request.scopes.filter((s) => !off.includes(s));
  const hoursOk = /^\d+$/.test(hours) && Number(hours) >= 1 && Number(hours) <= request.hours;

  const answer = async (work: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await work();
    } catch (cause) {
      setError(refusalText(cause));
    } finally {
      setBusy(false);
      onAnswered(); // refused too: it may have been answered in another tab, or ended
    }
  };

  const rows: KeyValueRow[] = [
    { id: "label", label: t("loginRequest.fields.label"), value: request.label || t("loginRequest.unnamed"), dir: request.label ? "ltr" : undefined },
    {
      id: "conversation", label: t("loginRequest.fields.conversation"), dir: request.conversation_id ? "ltr" : undefined,
      value: request.conversation_id === "" ? t("loginRequest.noConversation") : (
        <Box component="span" sx={{ fontFamily: "monospace", overflowWrap: "anywhere" }}>
          {request.conversation === null ? request.conversation_id : (
            <Link component={RouterLink} to={`/projects/${request.conversation.project}/conversations/${request.conversation.id}`}>{request.conversation_id}</Link>
          )}
        </Box>
      ),
    },
    { id: "from", label: t("loginRequest.fields.from"), value: t("loginRequest.fromHere", { address: request.address }) },
    { id: "lane", label: t("loginRequest.fields.lane"), value: request.lane.join(", ") || t("loginRequest.anyIssue"), dir: request.lane.length > 0 ? "ltr" : undefined },
    {
      id: "left", label: t("loginRequest.fields.left"), dir: "ltr",
      value: `${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`,
    },
  ];

  return (
    <Stack sx={{ gap: 2.5 }} data-testid="allow-pending">
      <Paper variant="outlined" sx={{ p: 2, bgcolor: "background.sunken", textAlign: "center" }}>
        <Typography variant="body2" id="allow-check-label">{t("loginRequest.checkCode")}</Typography>
        <Typography component="p" dir="ltr" aria-labelledby="allow-check-label" data-testid="allow-check" sx={{ fontFamily: "monospace", fontSize: "h3.fontSize", fontWeight: 700, letterSpacing: "0.08em" }}>
          {request.check}
        </Typography>
        <Typography variant="body2">{t("loginRequest.compare")}</Typography>
      </Paper>
      <InlineAlert severity="warning" title={t("loginRequest.sentTitle")} testId="allow-sent">{t("loginRequest.sent")}</InlineAlert>
      <KeyValueList rows={rows} ariaLabel={t("loginRequest.who")} testId="allow-who" />
      {request.replaces !== null && (
        <InlineAlert severity="info" variant="outlined" dense testId="allow-replaces">
          {t("loginRequest.replaces", { label: request.replaces.label, when: when(request.replaces.expires_at) })}
        </InlineAlert>
      )}
      <Stack sx={{ gap: 0.5 }} role="group" aria-labelledby="allow-rights">
        <Typography variant="h6" component="h2" id="allow-rights">{t("loginRequest.rights")}</Typography>
        <Typography variant="body2" sx={{ color: "text.secondary" }}>{t("loginRequest.rightsHelp")}</Typography>
        {request.scopes.map((scope) => (
          <CheckboxField
            key={scope}
            label={t(`loginRequest.scopes.${scope}`)}
            checked={!off.includes(scope)}
            onChange={(on) => setOff((was) => (on ? was.filter((s) => s !== scope) : [...was, scope]))}
            size="small"
            testId={`allow-scope-${scope}`}
          />
        ))}
        <Typography variant="body2" sx={{ color: "text.secondary" }}>{t("loginRequest.never")}</Typography>
      </Stack>
      <Box sx={{ maxWidth: 280 }}>
        <TextInputField
          label={t("loginRequest.hours")}
          value={hours}
          onChange={setHours}
          type="number"
          dir="ltr"
          error={!hoursOk}
          helperText={t("loginRequest.hoursHelp", { count: request.hours })}
          testId="allow-hours"
        />
      </Box>
      {error !== null && (
        <InlineAlert severity="error" title={t("loginRequest.refused")} testId="allow-refused"><span dir="auto">{error}</span></InlineAlert>
      )}
      <Stack direction="row" sx={{ gap: 1.5, flexWrap: "wrap" }}>
        <Button
          variant="contained"
          disabled={busy || ended || scopes.length === 0 || !hoursOk}
          onClick={() => void answer(() => allowLoginRequest(request.id, { scopes, hours: Number(hours) }))}
          data-testid="allow-allow"
        >
          {t("loginRequest.allow")}
        </Button>
        <Button variant="outlined" color="error" disabled={busy || ended} onClick={() => void answer(() => denyLoginRequest(request.id))} data-testid="allow-deny">
          {t("loginRequest.deny")}
        </Button>
      </Stack>
    </Stack>
  );
}

/** What became of an answered or ended request. */
function Outcome({ request }: { request: LoginRequest }) {
  const { t, i18n } = useTranslation();
  const when = (v: string) => new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(v));
  if (request.state === "allowed") {
    return <InlineAlert severity="success" title={t("loginRequest.allowedTitle")} testId="allow-outcome">{t("loginRequest.allowed")}</InlineAlert>;
  }
  if (request.state === "collected") {
    return (
      <InlineAlert
        severity="success"
        title={t("loginRequest.collectedTitle")}
        action={<Button color="inherit" size="small" component={RouterLink} to="/settings/agents" data-testid="allow-agents">{t("loginRequest.agents")}</Button>}
        testId="allow-outcome"
      >
        {request.session !== null && t("loginRequest.collected", { label: request.session.label, when: when(request.session.expires_at) })}
      </InlineAlert>
    );
  }
  const denied = request.state === "denied";
  return (
    <InlineAlert severity="info" title={t(denied ? "loginRequest.deniedTitle" : "loginRequest.endedTitle")} testId="allow-outcome">
      {t(denied ? "loginRequest.denied" : "loginRequest.ended")}
    </InlineAlert>
  );
}

/**
 * **Allow a sign-in** (`/allow/:id`, backlog item 49): the page a session's link opens (`jsw login --request`). It says
 * who asks, from where, for which rights and how long, with the check code to compare with the session's; the user
 * allows it, as asked or with less, or denies it. Opening the page does nothing by itself. Signed out: the app's
 * sign-in, then back here. It follows the request: answered in another tab, ended, or its token collected.
 */
export default function AllowMain() {
  const { t } = useTranslation();
  const { id = "" } = useParams();
  const { session, loading, refresh } = useAuth();
  const staff = Boolean(session?.authenticated && session.is_staff);
  const [version, setVersion] = useState(0);
  const loaded = useLoad(() => (staff ? getLoginRequest(id) : Promise.resolve(null)), `login-request:${id}:${staff}:${version}`);
  const [kept, setKept] = useState<LoginRequest | null>(null);
  if (loaded.data && kept !== loaded.data) setKept(loaded.data);
  const request = kept?.id === id ? kept : null;
  const reload = () => setVersion((v) => v + 1);
  const live = request?.state === "pending" || request?.state === "allowed";
  useEventRefresh(ofFamilies(["agent.login_"]), reload, { active: live, fallbackMs: LOGIN_REQUEST_POLL_MS });
  const status = loaded.error instanceof ApiError ? loaded.error.status : null;
  // The sign-in ran out since the page was opened: read it again, which leads to the sign-in below.
  useEffect(() => {
    if (status === 403) void refresh();
  }, [status, refresh]);

  if (!loading && session !== null && !session.authenticated) {
    return <Navigate to={`/login?next=${encodeURIComponent(allowPath(id))}`} replace />;
  }
  return (
    <Stack sx={{ gap: 2, maxWidth: 640 }}>
      <ScreenHeader title={t("pages.allow")} subtitle={request?.state === "pending" ? t("loginRequest.intro") : undefined} />
      <SignInHint text={t("auth.signIn")} testId="allow-sign-in-hint" />
      {staff && (status === 404 ? (
        <MissState title={t("loginRequest.missingTitle")} backLabel={t("loginRequest.back")} backLink={{ component: RouterLink, to: "/" }} testId="allow-missing">
          {t("loginRequest.missing")}
        </MissState>
      ) : request === null ? (
        loaded.error === undefined
          ? <LoadingLine testId="allow-loading">{t("loginRequest.loading")}</LoadingLine>
          : <InlineAlert severity="error" testId="allow-error">{t("loginRequest.error")}</InlineAlert>
      ) : request.state === "pending"
        ? <Pending key={request.id} request={request} onAnswered={reload} onEnd={reload} />
        : <Outcome request={request} />)}
    </Stack>
  );
}
