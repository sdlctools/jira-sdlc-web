import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Link from "@mui/material/Link";
import Typography from "@mui/material/Typography";

import { getReleases, type ProjectReleases as Releases } from "../../api/setup";
import { InlineAlert } from "../../design-system/components/feedback";
import { LoadingLine } from "../../design-system/components/states";

/**
 * **The project's releases, read-only** (JSW-143): each repo's latest `vX.Y.Z` (the main checkout's, then each
 * member's), what a workspace pinned at its latest release, and their GitHub pages (`core.releases`: the checkouts'
 * local tags, as last fetched). Releasing stays on GitHub: no start button here, since it would need a token that may
 * run workflows.
 */
export default function ProjectReleases({ slug, testId }: { slug: string; testId: string }) {
  const { t, i18n } = useTranslation();
  const [found, setFound] = useState<Releases | null | "error">(null);

  useEffect(() => {
    let live = true;
    getReleases(slug).then((r) => live && setFound(r), () => live && setFound("error"));
    return () => {
      live = false;
    };
  }, [slug]);

  const when = (v: string) => new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium" }).format(new Date(v));

  return (
    <Box component="section" aria-labelledby={`${testId}-title`} data-testid={testId} sx={{ mb: 1 }}>
      <Typography variant="subtitle2" component="h4" id={`${testId}-title`}>{t("setup.runs.releases.title")}</Typography>
      <Typography variant="body2" sx={{ color: "text.secondary", mb: 0.5 }}>{t("setup.runs.releases.intro")}</Typography>
      {found === null && <LoadingLine testId={`${testId}-loading`}>{t("setup.runs.releases.loading")}</LoadingLine>}
      {found === "error" && <InlineAlert severity="error" testId={`${testId}-error`}>{t("setup.runs.releases.error")}</InlineAlert>}
      {found !== null && found !== "error" && (
        <>
          <Box component="ul" sx={{ m: 0, paddingInlineStart: 2.5 }} aria-label={t("setup.runs.releases.latest")}>
            {found.repos.map((r) => (
              <li key={r.path} data-testid={`${testId}-repo-${r.name}`}>
                <Box component="span" dir="ltr" sx={{ fontWeight: 600 }}>{r.name}</Box>{": "}
                {!r.readable ? (
                  <span>{t("setup.runs.releases.unreadable")}</span>
                ) : r.latest === null ? (
                  <span>{t("setup.runs.releases.none")}</span>
                ) : (
                  <>
                    {r.latest.url !== "" ? (
                      <Link href={r.latest.url} target="_blank" rel="noreferrer" dir="ltr">{r.latest.tag}</Link>
                    ) : (
                      <span dir="ltr">{r.latest.tag}</span>
                    )}
                    {r.latest.date !== "" && ` · ${when(r.latest.date)}`}
                  </>
                )}
                {r.releases_url !== "" && (
                  <>
                    {" · "}
                    <Link href={r.releases_url} target="_blank" rel="noreferrer">{t("setup.runs.releases.all")}</Link>
                  </>
                )}
              </li>
            ))}
          </Box>
          {found.pinned !== null && (
            <Box sx={{ mt: 0.5 }} data-testid={`${testId}-pinned`}>
              <Typography variant="body2">{t("setup.runs.releases.pinned", { tag: found.pinned.tag })}</Typography>
              <Box component="ul" sx={{ m: 0, paddingInlineStart: 2.5 }}>
                {found.pinned.members.map((m) => (
                  <li key={m.path} data-testid={`${testId}-pinned-${m.path}`}>
                    <Box component="span" dir="ltr" sx={{ fontWeight: 600 }}>{m.path}</Box>{": "}
                    {m.version === null ? (
                      <span>{t("setup.runs.releases.unreadable")}</span>
                    ) : m.version === "untagged" ? (
                      <span>{t("setup.runs.releases.untagged", { sha: m.sha.slice(0, 12) })}</span>
                    ) : m.url !== "" ? (
                      <Link href={m.url} target="_blank" rel="noreferrer" dir="ltr">{m.version}</Link>
                    ) : (
                      <span dir="ltr">{m.version}</span>
                    )}
                  </li>
                ))}
              </Box>
            </Box>
          )}
        </>
      )}
    </Box>
  );
}
