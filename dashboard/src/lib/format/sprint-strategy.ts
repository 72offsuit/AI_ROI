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
 * ★ A sentence must not promise more than the code does (#379 review). S5 is a greedy approximation
 *   (`optimize.py` — no optimality guarantee), so it says so instead of "the largest sum". Its two
 *   cost vectors are named apart: what is subtracted when choosing (planned unit cost, or the
 *   expected cost in a 2nd-edition run — DR-274) and what the budget is charged (always the planned
 *   unit cost). S3 and S6 name who is left out and what an unscored customer receives.
 */
const STRATEGY_GLOSS: Record<string, string> = {
  S0: "아무에게도 보내지 않습니다.",
  S1: "규칙으로 고릅니다 — 최근 28~90일 동안 사지 않았고 2회 이상 산 고객에게 같은 쿠폰(T3)을 보냅니다.",
  S2: "이탈 확률이 높은 고객부터 고릅니다. 처치는 S1 과 같은 쿠폰(T3) 하나입니다.",
  S3: "고객마다 예상 효과가 가장 큰 처치를 고르고, 이탈 확률 × 예상 효과가 큰 고객부터 보냅니다. 예상 효과가 0 이하인 고객은 뺍니다. 비용은 순서에 넣지 않습니다.",
  S4: "고객마다 예상 효과 × 고객 가치 − 계획 단가가 가장 큰 처치를 고르고, 그 값이 큰 고객부터 보냅니다. 값이 0 이하인 고객은 뺍니다.",
  S5: "예상 효과 × 고객 가치에서 비용을 뺀 값이 0 보다 큰 선택지만 놓고, 예산 안에서 그 합이 커지도록 고객과 처치를 함께 고릅니다. 비용 대비 효율이 높은 순으로 채우는 근사이고 최적 배정을 보장하지 않습니다. 고를 때 빼는 비용은 기본(1판)이 계획 단가, 2판 실행에서는 탐색 실험에서 본 예상 비용입니다. 예산에서 차감하는 비용은 어느 판이든 계획 단가입니다.",
  S6: "보낼 고객은 S1 규칙이 정하고(같은 고객 · 같은 순서), 무엇을 보낼지만 AI 가 고객마다 고릅니다 — 예상 효과 × 고객 가치 − 계획 단가가 가장 큰 처치이고, 모두 손해로 예측돼도 보냅니다. 점수가 없는 고객은 규칙의 쿠폰(T3)을 받습니다.",
};

/** The sentence for a strategy id, or null — an unlisted id is shown by its file name only. */
export function strategyGloss(id: unknown): string | null {
  if (typeof id !== "string") return null;
  return Object.hasOwn(STRATEGY_GLOSS, id) ? STRATEGY_GLOSS[id] : null;
}
