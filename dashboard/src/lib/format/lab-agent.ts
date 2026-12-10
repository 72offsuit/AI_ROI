/**
 * Words and small readings for the analysis agent's records (`results/lab/<world>/agent/NN.json`).
 *
 * Two kinds of record share one file shape: a **briefing** (no question — the agent reads the whole record
 * and explains the latest decision) and a **turn** of the conversation (the lead asked something). The
 * screen keeps them apart so a question never replaces the briefing on the decision screen.
 *
 * Nothing here computes a result. `emphasize` only marks where a figure the agent wrote sits in its
 * sentence, so the screen can print it heavier — the characters are the agent's, unchanged (DG-3).
 */
import type { LabAgentRecord, LabProposal } from "@/lib/artifacts/lab-types";

import { armTitle, strategyTitle } from "./lab.ts";
import { fmtInt, fmtKrw, isNum } from "./sprint.ts";

const asked = (record: LabAgentRecord): boolean => typeof record.question === "string" && record.question.trim().length > 0;

export interface AgentThread {
  /** The newest record written without a question — what the 「AI 브리핑」 section shows. */
  brief: LabAgentRecord | null;
  /** Every record written for a question, oldest first — the conversation. */
  turns: LabAgentRecord[];
  /** The highest record index on disk (briefings and turns alike), or null when there is none. */
  latestIndex: number | null;
}

/** Splits the agent's records (oldest first) into the briefing and the conversation. */
export function agentThread(records: LabAgentRecord[] | null | undefined): AgentThread {
  const list = Array.isArray(records) ? records : [];
  let brief: LabAgentRecord | null = null;
  let latestIndex: number | null = null;
  const turns: LabAgentRecord[] = [];
  for (const record of list) {
    if (isNum(record.index) && (latestIndex === null || record.index > latestIndex)) latestIndex = record.index;
    if (asked(record)) turns.push(record);
    else brief = record;
  }
  return { brief, turns, latestIndex };
}

/** The address query that fills the manual form with a proposal — it only fills; a person presses the button. */
export function proposalQuery(p: LabProposal | null | undefined): string | null {
  if (p === null || p === undefined) return null;
  return (
    `do=${p.command === "advance" ? "advance" : "compare"}` +
    (p.command === "advance" ? (typeof p.strategy === "string" ? `&strategy=${p.strategy}` : "") : `&strategies=${(p.strategies ?? []).join(",")}`) +
    (isNum(p.days) ? `&days=${p.days}` : "") +
    (isNum(p.budget_krw) ? `&budget=${p.budget_krw}` : "") +
    (Array.isArray(p.arms) ? `&arms=${p.arms.join(",")}` : "") +
    (p.rule ? `&rule=${[p.rule.min_days_since_last_purchase, p.rule.max_days_since_last_purchase, p.rule.min_lifetime_order_count, p.rule.action].join(",")}` : "")
  );
}

export interface ProposalFact {
  label: string;
  value: string;
}

/**
 * A proposal as labelled facts — what would be compared or applied, for how long, with what budget and which
 * treatments. Every value is the proposal's own; a part the proposal does not carry is left out, not guessed.
 */
export function proposalFacts(p: LabProposal | null | undefined): ProposalFact[] {
  if (p === null || p === undefined) return [];
  const facts: ProposalFact[] = [];
  if (p.command === "advance") {
    facts.push({ label: "할 일", value: "시간 보내기" });
    facts.push({ label: "적용", value: typeof p.strategy === "string" ? strategyTitle(p.strategy) : "처치 없이" });
  } else {
    facts.push({ label: "할 일", value: "같은 시점에서 비교" });
    for (const id of p.strategies ?? []) facts.push({ label: "방법", value: strategyTitle(id) });
  }
  const days = fmtInt(p.days);
  if (days !== null) facts.push({ label: "기간", value: `${days}일` });
  const budget = fmtKrw(p.budget_krw);
  facts.push({ label: "예산", value: budget === null ? "기존 규칙이 쓰는 비용까지" : budget });
  if (Array.isArray(p.arms) && p.arms.length > 0) facts.push({ label: "보낼 것", value: p.arms.map((arm) => armTitle(arm)).join(" · ") });
  return facts;
}

export interface TextPiece {
  text: string;
  strong: boolean;
}

/* A figure with its unit, as the agent wrote it: 501,377원 · 31만 원 · 6,207명 · 32.82% · 42일 · -164,524원.
   A bare number (a step number, a ratio, the 3 of S3) is left alone — it is not what the sentence is about.
   What follows the unit is not checked — in Korean a particle follows it directly (501,377원뿐 · 6,207명에게) —
   except 「당」: 「1원당」 is a rate's name, not a figure. */
const FIGURE = /(?<![A-Za-z0-9.,])[+\-−]?\d[\d,]*(?:\.\d+)?(?:\s?(?:만|억)\s?원|\s?(?:%p|%|원|명|일|배|건))(?!당)/g;

/** Splits a sentence into plain pieces and figures. The text is unchanged — joining the pieces gives it back. */
export function emphasize(text: string | null | undefined): TextPiece[] {
  if (typeof text !== "string" || text.length === 0) return [];
  const pieces: TextPiece[] = [];
  let at = 0;
  for (const match of text.matchAll(FIGURE)) {
    const start = match.index;
    if (start > at) pieces.push({ text: text.slice(at, start), strong: false });
    pieces.push({ text: match[0], strong: true });
    at = start + match[0].length;
  }
  if (at < text.length) pieces.push({ text: text.slice(at), strong: false });
  return pieces;
}

/** Questions offered before the agent has suggested any — fixed words, by whether a decision is waiting. */
export function starterQuestions(decisionWaiting: boolean): string[] {
  return decisionWaiting
    ? ["왜 이 방법이 후보로 나왔나요?", "예산을 절반으로 줄이면 어떻게 되나요?", "기존 규칙과 무엇이 달랐나요?"]
    : ["지금까지 무엇이 보였나요?", "다음에 무엇을 실험해 보면 좋을까요?", "AI 방법과 기존 규칙의 차이는 얼마였나요?"];
}

/**
 * The questions to offer next: the ones the newest answer suggested, else the briefing's, else the fixed starters.
 * A question already asked in this conversation is not offered again.
 */
export function nextQuestions(thread: AgentThread, decisionWaiting: boolean): string[] {
  const suggested = (record: LabAgentRecord | null | undefined): string[] =>
    record !== null && record !== undefined && record.status === "ok" && Array.isArray(record.followups)
      ? record.followups.filter((q) => typeof q === "string" && q.trim().length > 0)
      : [];
  const already = new Set(thread.turns.map((turn) => (turn.question ?? "").trim()));
  const fresh = (questions: string[]) => questions.filter((q) => !already.has(q.trim()));
  const sources = [suggested(thread.turns[thread.turns.length - 1]), suggested(thread.brief), starterQuestions(decisionWaiting)];
  for (const source of sources) {
    const offered = fresh(source);
    if (offered.length > 0) return offered.slice(0, 3);
  }
  return [];
}
