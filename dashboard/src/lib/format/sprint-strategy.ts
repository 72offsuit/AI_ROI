/**
 * Strategy & ROI screen — what each strategy id does, in one plain sentence.
 *
 * The result file names the strategies in shorthand ("Churn + Uplift", "Full AI + 예산 최적화").
 * A reader who has not read `src/decision/strategies.py` cannot tell from that what was actually
 * sent to whom. Each sentence below restates that file's own definition of the plan function
 * (`plan_S0` … `plan_S6` docstrings) — who is chosen, and which treatment they get.
 *
 * ★ A gloss, not a result. Nothing here is computed from a run, and the file's own `id` and `name`
 *   are always printed next to the sentence — a gloss that drifted from the code would sit beside
 *   the name it contradicts, not replace it. An id that is not listed has no sentence (null);
 *   it is never guessed.
 */
const STRATEGY_GLOSS: Record<string, string> = {
  S0: "아무에게도 보내지 않습니다.",
  S1: "규칙으로 고릅니다 — 최근 28~90일 동안 사지 않았고 2회 이상 산 고객에게 같은 쿠폰(T3)을 보냅니다.",
  S2: "이탈 확률이 높은 고객부터 고릅니다. 처치는 S1 과 같은 쿠폰(T3) 하나입니다.",
  S3: "고객마다 예상 효과가 가장 큰 처치를 고르고, 이탈 확률 × 예상 효과가 큰 고객부터 보냅니다. 비용은 순서에 넣지 않습니다.",
  S4: "고객마다 예상 효과 × 고객 가치 − 비용이 가장 큰 처치를 고르고, 그 값이 큰 고객부터 보냅니다. 값이 0 이하인 고객은 뺍니다.",
  S5: "S4 와 같은 기대 가치로, 예산 안에서 합이 가장 커지도록 고객과 처치를 함께 고릅니다.",
  S6: "보낼 고객은 S1 규칙이 정하고, 무엇을 보낼지만 AI 가 고객마다 고릅니다.",
};

/** The sentence for a strategy id, or null — an unlisted id is shown by its file name only. */
export function strategyGloss(id: unknown): string | null {
  if (typeof id !== "string") return null;
  return Object.hasOwn(STRATEGY_GLOSS, id) ? STRATEGY_GLOSS[id] : null;
}
