import type { TFunction } from "i18next";
import { useTranslation } from "react-i18next";

import type { Subagent, UnlinkedSubagent } from "../../api/types";

/** Dollars, in the page's language; with parts that aren't known, "at least" what is. */
export function useCost() {
  const { t, i18n } = useTranslation();
  const usd = (v: number) => new Intl.NumberFormat(i18n.language, { style: "currency", currency: "USD" }).format(v);
  return {
    usd,
    known: (cost: number, unknown: number) => (unknown > 0 ? t("playgrounds.agents.atLeast", { cost: usd(cost) }) : usd(cost)),
  };
}

export const isUnlinked = (agent: Subagent | UnlinkedSubagent): agent is UnlinkedSubagent => "lead" in agent;

/** A subagent in words: what it was given to do, else its id's start. */
export const useAgentName = () => {
  const { t } = useTranslation();
  return (agent: Pick<Subagent, "id" | "description">) => agent.description || t("playgrounds.agents.unnamed", { id: agent.id.slice(0, 8) });
};

/** What it is doing now ("Edit · JobPage.tsx"), that the usage limit stopped it (no failure), why it failed, or nothing. */
export function agentNow(agent: Subagent, t: TFunction): { text: string; bad: boolean } | null {
  if (agent.state === "limit") return { text: t("playgrounds.agents.limitStopped"), bad: false };
  if (agent.doing !== null) return { text: agent.doing.what === "" ? agent.doing.tool : `${agent.doing.tool} · ${agent.doing.what}`, bad: false };
  return agent.error === "" ? null : { text: agent.error, bad: true };
}
