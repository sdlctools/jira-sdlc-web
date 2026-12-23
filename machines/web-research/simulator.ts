// What the fake agents answer when you press "done" and type nothing. Only for the simulator.
import type { RoleName } from "./roles";
import type { Check, Found, Plan, Question, Written } from "./types";

export function fakeAnswer(role: RoleName, task: unknown): Plan | Found | Check | Written {
  switch (role) {
    case "planner":
      return { questions: ["What exists today?", "What does it cost?", "What do its users say?"].map((text, i) => ({ id: `q${i + 1}`, text })) };
    case "researcher": {
      const question = task as Question;
      return {
        findings: [
          { questionId: question.id, claim: `An answer to: ${question.text}`, url: `https://example.com/${question.id}`, quote: "a short quote from the page", readOn: "2026-12-23" },
        ],
      };
    }
    case "checker":
      return { gaps: [] };
    case "writer":
      return { report: "# The report\n\n(the writer's text)" };
  }
}
