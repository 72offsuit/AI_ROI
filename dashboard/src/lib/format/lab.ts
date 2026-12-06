/**
 * Words for the experiment-lab screens.
 *
 * Strategy names follow the presentation deck, so the screen, the video and the slides say the same
 * thing: the file's id (S0 … S6 · RULE) is always printed next to the plain name. A name is a gloss,
 * not a result (DG-3) — an id that is not listed is shown as written.
 */
import type { LabRule, LabStep } from "@/lib/artifacts/lab-types";
// Relative with the extension on purpose: scripts/check-state-map.mjs loads this file with plain Node,
// which resolves neither the "@/…" alias nor an extensionless path.
import { armGloss } from "./sprint-customers.ts";

const STRATEGY_PLAIN: Record<string, string> = {
  S0: "아무것도 하지 않음",
  S1: "기존 규칙",
  S2: "AI ① 떠날 고객 예측",
  S3: "AI ② + 쿠폰 효과 예측",
  S4: "AI ③ + 고객 가치",
  S5: "AI ④ + 예산 최적화",
  S6: "규칙이 고른 고객 + AI 가 고른 쿠폰",
  RULE: "사용자 규칙",
};

/** Order the forms list strategies in. */
export const LAB_STRATEGIES = ["S0", "S1", "S2", "S3", "S4", "S5", "S6", "RULE"] as const;
export const LAB_ARMS = ["T1", "T2", "T3", "T4"] as const;

export function strategyPlain(id: unknown): string | null {
  if (typeof id !== "string") return null;
  return Object.hasOwn(STRATEGY_PLAIN, id) ? STRATEGY_PLAIN[id] : null;
}

/** "S5 · AI ④ + 예산 최적화" — the id first, then the plain name when there is one. */
export function strategyTitle(id: unknown): string {
  if (typeof id !== "string" || id.length === 0) return "전략 미표기";
  const plain = strategyPlain(id);
  return plain === null ? id : `${id} · ${plain}`;
}

/** The custom rule as one sentence, from the values the step recorded. */
export function ruleSentence(rule: LabRule | null | undefined): string | null {
  if (rule === null || rule === undefined) return null;
  const { min_days_since_last_purchase: lo, max_days_since_last_purchase: hi, min_lifetime_order_count: orders, action } = rule;
  if (typeof lo !== "number" || typeof hi !== "number" || typeof orders !== "number" || typeof action !== "string") return null;
  const gloss = armGloss(action);
  return `마지막 구매 후 ${lo}~${hi}일 · 누적 ${orders}회 이상 구매한 고객에게 ${action}${gloss === null ? "" : `(${gloss})`}`;
}

export function armTitle(arm: string): string {
  const gloss = armGloss(arm);
  return gloss === null ? arm : `${arm} ${gloss}`;
}

export function stepTitle(step: LabStep): string {
  if (step.kind === "create") return "세계 만들기 · 과거 기록 생성";
  if (step.kind === "compare") return "전략 비교 — 같은 시점에서 갈라 보기";
  if (step.kind === "advance") {
    const id = step.applied?.id;
    return typeof id === "string" && id.length > 0 ? `적용해 진행 — ${strategyTitle(id)}` : "처치 없이 진행";
  }
  return `알 수 없는 단계 · ${step.kind}`;
}

/** Which churn model made the prediction — the engine's id with a plain name; unknown ids are shown as written. */
export function churnModelTitle(id: unknown): string | null {
  if (id === "hist_gb") return "기본 모델(HistGB) — 저장해 둔 모델";
  if (id === "lstm") return "딥러닝(LSTM) — 이 세계의 과거로 학습";
  return typeof id === "string" && id.length > 0 ? id : null;
}
