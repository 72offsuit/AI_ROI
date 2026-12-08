/**
 * Words for the experiment-lab screens.
 *
 * Strategy names follow the presentation deck, so the screen, the video and the slides say the same
 * thing: the file's id (S0 … S6 · RULE) is always printed next to the plain name. A name is a gloss,
 * not a result (DG-3) — an id that is not listed is shown as written.
 */
import type { LabDecision, LabHold, LabJob, LabRule, LabStep, LabWorld } from "@/lib/artifacts/lab-types";
// Relative with the extension on purpose: scripts/check-state-map.mjs loads this file with plain Node,
// which resolves neither the "@/…" alias nor an extensionless path.
import { armGloss } from "./sprint-customers.ts";
import { fmtKrw, fmtStamp } from "./sprint.ts";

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

/**
 * One short line per strategy for boards where seven of them sit in a column — who gets something, and what.
 * A gloss of `src/decision/strategies.py`, shorter than `strategyGloss`; it promises nothing the longer one does not.
 */
const STRATEGY_SHORT: Record<string, string> = {
  S0: "아무에게도 보내지 않습니다",
  S1: "28~90일 동안 안 산 고객(2회 이상 구매)에게 같은 쿠폰",
  S2: "떠날 확률이 높은 고객부터, 같은 쿠폰",
  S3: "쿠폰 효과가 있을 고객에게, 고객마다 효과가 가장 큰 것",
  S4: "효과 × 고객 가치 − 비용이 남는 고객에게, 고객마다 가장 남는 것",
  S5: "S4 의 기준으로, 예산 안에서 고객과 쿠폰을 함께 고름(근사)",
  S6: "기존 규칙이 고른 고객에게, AI 가 고객마다 고른 것",
  RULE: "사용자가 정한 규칙의 고객에게, 정한 것",
};

/**
 * Who a strategy sends to, as a noun phrase — for the decision headline, which answers the screen's own question
 * (「누구에게 보내야 남을까요?」) with people, not with a method's name. A gloss of `src/decision/strategies.py`.
 */
const STRATEGY_WHO: Record<string, string> = {
  S1: "마지막 구매 뒤 28~90일이 지난 고객",
  S2: "떠날 확률이 높은 고객",
  S3: "쿠폰 효과가 있을 것으로 예측된 고객",
  S4: "쿠폰 효과와 고객 가치를 따져 고른 고객",
  S5: "예산 안에서 효과와 가치를 따져 고른 고객",
  S6: "기존 규칙이 고른 고객",
};

export function strategyWho(id: unknown): string | null {
  if (typeof id !== "string") return null;
  return Object.hasOwn(STRATEGY_WHO, id) ? STRATEGY_WHO[id] : null;
}

export function strategyShort(id: unknown): string | null {
  if (typeof id !== "string") return null;
  return Object.hasOwn(STRATEGY_SHORT, id) ? STRATEGY_SHORT[id] : null;
}

/**
 * Sizes offered for a one-click start. The last one is the assignment's own scale (20,000 customers, 12 months).
 * The minutes are single measurements on one laptop with a 12-month history — a reference, not a typical time and not
 * a promise: 20,000 was measured once with the current code (27m04s, 2026-12-07); 2,000 (2m03s) and 5,000 (5m31s) were
 * measured on 2026-12-06 with the code before the timeline was added and have not been measured again.
 */
export const AUTO_SIZES = [
  { customers: 2000, label: "빠르게", people: "2,000명", time: "약 2분" },
  { customers: 5000, label: "보통", people: "5,000명", time: "약 6분" },
  { customers: 20000, label: "과제 규모", people: "20,000명", time: "약 27분" },
] as const;

/** "이 규모는 한 번 잰 값으로 약 27분 걸렸습니다" — only for a size in the table; any other size has no measured time to quote. */
export function autoEstimate(customers: unknown): string | null {
  const size = AUTO_SIZES.find((item) => item.customers === customers);
  return size === undefined ? null : `이 규모는 한 번 잰 값으로 ${size.time} 걸렸습니다(참고 실측)`;
}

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
  if (step.kind === "explore") return "자동 실험 — 일곱 가지 방법을 한 번에";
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

/** Statuses of `job.json` in which a command has not ended yet — the page keeps re-reading while one of them shows. */
export function jobActive(job: LabJob | null | undefined): boolean {
  return job !== null && job !== undefined && (job.status === "starting" || job.status === "running");
}

/**
 * True when a command's own record says it started changing the main line and nothing in it says how that ended —
 * the same reading the engine's front desk does before it lets a new command replace the record
 * (`lab_launch.unsettled`): `main_line` still "changing", the command did not finish, and the closing record does not
 * say "applied" or "not_applied". A reading of recorded fields, not a judgement of the main line.
 */
export function jobUnsettled(job: LabJob | null | undefined): boolean {
  if (job === null || job === undefined || job.status === "done") return false;
  const progress = job.progress;
  if (progress === null || progress === undefined || progress.main_line !== "changing") return false;
  const state = typeof progress.apply_state === "object" && progress.apply_state !== null ? progress.apply_state.state : undefined;
  return !(state === "applied" || state === "not_applied");
}

/**
 * The hold the page acts on: what locks the decision buttons and what the notice prints (#381 fourth review P2).
 *
 *  - A hold file marked "changing" by the command that is still running is that command's own write-ahead mark, not
 *    a hold yet — the buttons are locked by the running command anyway. It becomes a hold the moment the command is
 *    no longer running.
 *  - Any other hold file is a hold.
 *  - No hold file, but the last command's record says its application is unknown (`jobUnsettled`): still a hold. The
 *    engine could not leave a hold file; the record itself is the evidence, and the same decision must not be one
 *    click away. The engine moves it into a hold file when the next command is accepted.
 */
export function standingHold(hold: LabHold | null | undefined, job: LabJob | null | undefined): LabHold | null {
  if (hold !== null && hold !== undefined) {
    const own = hold.status === "changing" && jobActive(job) && typeof job?.job_id === "string" && job.job_id === hold.by?.job_id;
    return own ? null : hold;
  }
  if (job === null || job === undefined || jobActive(job) || !jobUnsettled(job)) return null;
  const closed = typeof job.progress?.apply_state === "object" && job.progress.apply_state !== null ? job.progress.apply_state : null;
  return {
    status: "unsettled",
    created_at: job.updated_at,
    by: { job_id: job.job_id, command: job.command, args: job.args },
    reason: typeof closed?.reason === "string" && closed.reason.length > 0 ? closed.reason : null,
    main_line: job.progress?.main_line_check,
  };
}

export interface JobNotice {
  tone: "starting" | "running" | "failed" | "refused";
  title: string;
  lines: string[];
}

const count = (value: unknown): number | null => (typeof value === "number" && Number.isInteger(value) && value >= 0 ? value : null);

/**
 * Whether this command's application is in the record, and as which step (#381 re-review). Two proofs, in this order:
 * the engine's own note that the step was saved (`progress.applied` — written the moment the save returned), or a step
 * in the world record that carries this command's id (looked up, not computed — it survives a failure that happened
 * before the note could be written). Anything else is not proof, and returns null.
 */
function appliedBy(job: LabJob, world?: LabWorld | null): { step: number; strategy: string | null; at?: string; end?: string } | null {
  const noted = typeof job.progress?.applied === "object" && job.progress.applied !== null ? job.progress.applied : null;
  if (noted !== null && count(noted.step) !== null) {
    return { step: noted.step as number, strategy: typeof noted.strategy === "string" ? noted.strategy : null, at: noted.at, end: noted.end };
  }
  // 실패로 닫을 때 엔진이 세계 기록에서 이 명령의 단계를 찾아 적은 것 — 위의 메모를 쓰기 전에 멈춘 경우의 근거다.
  const closed = typeof job.progress?.apply_state === "object" && job.progress.apply_state !== null ? job.progress.apply_state : null;
  if (closed !== null && closed.state === "applied" && count(closed.step) !== null) {
    const asked = job.args?.strategy;
    return { step: closed.step as number, strategy: typeof asked === "string" ? asked : "S0", at: closed.at, end: closed.end };
  }
  if (typeof job.job_id !== "string" || job.job_id.length === 0) return null;
  const step = (world?.steps ?? []).find((s) => s.kind === "advance" && s.job_id === job.job_id);
  if (step === undefined || count(step.index) === null) return null;
  return { step: step.index, strategy: typeof step.applied?.id === "string" ? step.applied.id : "S0", at: step.at, end: step.end };
}

/** The phases that belong to the next automatic experiment of a `cycle` — everything after "apply". */
const EXPERIMENT_PHASES = new Set(["predict", "branches", "budget", "decide"]);

/**
 * Whether a `cycle` got as far as its next automatic experiment (#381 re-review P3). The engine marks it
 * (`next_experiment: "started"`) only after the note that the application was saved has been written; a record from
 * before that mark is read by its phase board — an experiment phase that left "pending" means it had started.
 */
function nextExperimentStarted(job: LabJob): boolean {
  if (job.progress?.next_experiment === "started") return true;
  return (job.progress?.phases ?? []).some((phase) => typeof phase.key === "string" && EXPERIMENT_PHASES.has(phase.key) && phase.status !== "pending");
}

export interface HoldWords {
  /** True when the engine found the main line ahead of (or inconsistent with) the record — this world cannot be continued. */
  unusable: boolean;
  title: string;
  lines: string[];
}

/**
 * What the screen says while a world is on hold (#381 re-review P2) — a pure mapping of the engine's hold record.
 * The screen decides nothing here: the engine wrote the hold, the engine's check lifts it. Reasons are always shown.
 */
export function holdNotice(hold: LabHold | null | undefined): HoldWords | null {
  if (hold === null || hold === undefined) return null;
  const lines: string[] = [];
  const by = hold.by ?? null;
  if (typeof by?.command === "string") {
    const asked = by.args ?? {};
    const decision =
      by.command === "cycle" && typeof asked.from_step === "number"
        ? ` — 단계 ${asked.from_step} 의 자동 실험에서 ${typeof asked.strategy === "string" && asked.strategy !== "S0" ? strategyTitle(asked.strategy) : "보내지 않고 진행"}을(를) 적용하던 결정`
        : "";
    lines.push(`${hold.status === "unsettled" ? "끝을 확인하지 못한 명령" : "보류를 남긴 명령"}: ${by.command}${decision} · ${fmtStamp(hold.created_at) ?? "시각 미표기"}`);
  }
  if (typeof hold.unreadable === "string") {
    lines.push(`보류 기록을 읽지 못했습니다 — ${hold.unreadable}`);
    lines.push("보류가 풀렸다고 볼 근거가 없어 결정 · 진행 버튼을 잠갔습니다. 본선 상태를 확인해 본선이 세계 기록과 같으면 풀립니다.");
    return { unusable: false, title: "진행을 보류했습니다 — 보류 기록을 읽지 못했습니다", lines };
  }
  const state = hold.main_line?.state;
  const checked = fmtStamp(hold.main_line?.checked_at);
  if (hold.status === "changing") {
    // 본선을 바꾸기 전에 엔진이 남긴 기록이 그대로 있다 — 그 명령은 세계 기록을 저장했다는 기록도, 멈춘 뒤의 확인도 남기지 못했다.
    lines.push("이 명령은 본선을 바꾸기 시작한다는 기록을 남긴 뒤, 세계 기록을 저장했다는 기록 없이 멈췄습니다 — 적용이 저장됐는지 확인하지 못했습니다.");
    lines.push("확인될 때까지 결정 · 진행 버튼을 잠갔습니다 — 같은 결정이 두 번 적용되지 않게 하기 위해서입니다.");
    lines.push("본선 상태를 확인해 본선이 세계 기록과 같으면(적용 전에 멈춘 것이면) 보류가 풀리고 다시 진행할 수 있습니다.");
    return { unusable: false, title: "진행을 보류했습니다 — 본선을 바꾸던 명령이 끝을 남기지 않고 멈췄습니다", lines };
  }
  if (hold.status === "unsettled" && state !== "ahead" && state !== "damaged") {
    // 보류 기록은 없다 — 지난 명령의 진행 기록이 「적용 불명」이라고 말한다. 그 기록이 근거다.
    if (typeof hold.reason === "string" && hold.reason.length > 0) lines.push(hold.reason);
    lines.push("이 명령은 본선을 바꾸기 시작한 뒤, 적용이 세계 기록에 저장됐는지 확인하지 못한 채 끝났습니다. 보류 기록은 남지 않았고, 이 명령의 진행 기록이 근거입니다.");
    if (state === "unknown") lines.push(`본선 확인(${checked ?? "시각 미표기"}): 대조하지 못했습니다 — ${hold.main_line?.reason ?? "사유 미표기"}`);
    lines.push("확인될 때까지 결정 · 진행 버튼을 잠갔습니다 — 같은 결정이 두 번 적용되지 않게 하기 위해서입니다.");
    lines.push("본선 상태를 확인하면 엔진이 이 기록을 보류 기록으로 옮기고 본선을 대조합니다 — 본선이 세계 기록과 같으면 풀리고 다시 진행할 수 있습니다.");
    return { unusable: false, title: "진행을 보류했습니다 — 지난 적용이 저장됐는지 확인하지 못했습니다", lines };
  }
  lines.push(typeof hold.reason === "string" && hold.reason.length > 0 ? hold.reason : "사유가 기록되지 않았습니다");
  if (state === "ahead" || state === "damaged") {
    lines.push(`본선 확인(${checked ?? "시각 미표기"}): ${hold.main_line?.reason ?? "사유 미표기"}`);
    lines.push("본선(가상 고객의 행동 기록)과 세계 기록이 어긋나 있어, 이 세계에는 결정을 더 적용하지 않습니다 — 결정 · 진행 버튼을 잠갔습니다.");
    lines.push("지금까지의 기록은 그대로 볼 수 있습니다. 이어서 실험하려면 실험실 처음에서 새 가상 고객을 만듭니다.");
    return { unusable: true, title: "이 세계는 이어서 쓸 수 없습니다 — 본선과 세계 기록이 어긋났습니다", lines };
  }
  lines.push(`본선 확인(${checked ?? "시각 미표기"}): 대조하지 못했습니다 — ${hold.main_line?.reason ?? "사유 미표기"}`);
  lines.push("확인될 때까지 결정 · 진행 버튼을 잠갔습니다 — 같은 결정이 두 번 적용되지 않게 하기 위해서입니다.");
  lines.push("본선 상태를 확인해 본선이 세계 기록과 같으면(적용 전에 멈춘 것이면) 보류가 풀리고 다시 진행할 수 있습니다.");
  return { unusable: false, title: "진행을 보류했습니다 — 지난 적용이 저장됐는지 확인하지 못했습니다", lines };
}

/**
 * What the screen says about the last command (#380 review P2). A failure says what was recorded and where it
 * stopped, from the engine's own progress record — it does not claim "nothing changed" when earlier segments of a
 * schedule are already in the record. A refusal is not a failure: nothing ran.
 */
export function jobNotice(job: LabJob | null | undefined, world?: LabWorld | null, held = false): JobNotice | null {
  const notice = commandNotice(job, world);
  if (notice === null || !held || (notice.tone !== "failed" && notice.tone !== "refused")) return notice;
  // 보류가 서 있으면(`standingHold` — 보류 기록이 남았거나 지난 명령의 적용이 불명) 버튼은 잠겨 있다. 그때 「다시 실행할 수
  // 있습니다」라고 안내하면 안내와 동작이 어긋난다(#381 승인 리뷰 P3: 보류 기록은 썼는데 확인용 읽기만 실패한 경우).
  const lines = notice.lines
    .map((line) => line.replace(/\s*(값을 고쳐 |같은 조건으로 |조건을 바꿔 )?다시 실행할 수 있습니다\.?$/, "").trim())
    // 「지금 이어서 할 수 있다」는 안내는 「보류가 풀린 뒤에」로 바꿔 말한다 — 적용을 되풀이할 필요가 없다는 말은 그대로 남는다(#383 승인 리뷰 P3)
    .map((line) => Object.values(NEXT_STEP).reduce((text, [open, onHold]) => text.replace(open, onHold), line))
    .filter((line) => line.length > 0);
  // 이미 「버튼이 잠긴다」고 말한 문장이 있으면 덧붙이지 않는다 — 오류 문장에 「보류」라는 말이 들어 있는 것만으로는 그 안내가 아니다
  if (!lines.some((line) => /잠(겨|급니다|깁니다)/.test(line))) lines.push(HELD_LINE);
  return { ...notice, lines };
}

const HELD_LINE = "이 세계의 진행이 보류돼 있어 결정 · 진행 버튼이 잠겨 있습니다 — 본선 상태가 확인되면 풀립니다.";

/**
 * 실패 안내 끝의 「이어서 할 수 있는 일」 — [보류가 없을 때, 보류가 서 있을 때]. 보류가 서 있으면 버튼이 잠겨 있으므로 「지금 할 수
 * 있다」가 아니라 「보류가 풀린 뒤에 할 수 있다」고 말해야 안내와 동작이 맞는다. 두 문장을 한자리에 두어 한쪽만 고치는 일이 없게 한다.
 */
const NEXT_STEP = {
  schedule: ["멈춘 구간부터 다시 일정을 넣을 수 있습니다.", "일정은 보류가 풀린 뒤에 멈춘 구간부터 다시 넣을 수 있습니다."],
  experiment: ["지금 시점에서 자동 실험을 돌리면 됩니다.", "자동 실험은 보류가 풀린 뒤에 이 시점에서 돌리면 됩니다."],
  experimentAgain: ["지금 시점에서 자동 실험만 다시 돌릴 수 있습니다.", "자동 실험은 보류가 풀린 뒤에 이 시점에서 다시 돌릴 수 있습니다."],
} as const;

/** The words for the last command from its own record alone — `jobNotice` adjusts them when a hold stands on the world. */
function commandNotice(job: LabJob | null | undefined, world?: LabWorld | null): JobNotice | null {
  if (job === null || job === undefined) return null;
  const error = typeof job.error === "string" && job.error.length > 0 ? job.error : "사유가 기록되지 않았습니다";
  if (job.status === "starting") {
    return {
      tone: "starting",
      title: "시작 대기 — 엔진을 불러오는 중입니다",
      lines: [
        "요청은 접수됐고 첫 단계는 아직 시작되지 않았습니다. 보통 몇 초 안에 「실행 중」으로 바뀝니다.",
        "1분이 넘도록 이 상태면 엔진이 뜨지 못한 것입니다 — 대시보드를 띄운 터미널의 출력과 AIROI_PYTHON 을 확인합니다.",
      ],
    };
  }
  if (job.status === "running") {
    return { tone: "running", title: `실행 중 — ${typeof job.stage === "string" && job.stage.length > 0 ? job.stage : "단계 미표기"}`, lines: [] };
  }
  if (job.status === "refused") {
    return { tone: "refused", title: "실행하지 않았습니다", lines: [error, "아무것도 실행되지 않았습니다. 값을 고쳐 다시 실행할 수 있습니다."] };
  }
  if (job.status !== "failed") return null;
  const progress = job.progress ?? null;
  const lines = [error];
  if (progress?.kind === "schedule") {
    const [total, completed] = [count(progress.total), count(progress.completed)];
    if (total !== null && completed !== null) {
      lines.push(
        completed === 0
          ? `일정 ${total}구간 중 끝난 구간이 없습니다 — 단계는 늘지 않았습니다.`
          : `일정 ${total}구간 중 ${completed}구간까지는 끝나 단계로 남았습니다 — 세계의 시각은 ${fmtStamp(progress.completed_until) ?? "미표기"} 입니다.`,
      );
    }
    const current = typeof progress.current === "object" && progress.current !== null ? progress.current : null;
    if (current !== null && count(current.number) !== null) {
      const what = typeof current.strategy === "string" && current.strategy.length > 0 ? strategyTitle(current.strategy) : "처치 없이";
      lines.push(`${current.number}번째 구간(${count(current.days) ?? "기간 미표기"}일 · ${what})에서 멈췄습니다. 그 뒤 구간은 실행되지 않았습니다.`);
    }
    lines.push(NEXT_STEP.schedule[0]);
    return { tone: "failed", title: "일정이 도중에 실패했습니다", lines };
  }
  if (progress?.kind === "compare") {
    lines.push("비교는 고른 전략이 전부 끝나야 단계로 남습니다 — 이번 비교는 기록에 남지 않았습니다.");
    const done = Array.isArray(progress.done) ? progress.done.filter((x) => typeof x === "string") : [];
    const current = typeof progress.current === "string" && progress.current.length > 0 ? progress.current : null;
    lines.push(`끝난 전략: ${done.length === 0 ? "없음" : done.join(" · ")} · 멈춘 자리: ${current ?? "전략을 가르기 전(예측 준비)"}`);
    const removed = count(progress.cleanup?.removed);
    const kept = Array.isArray(progress.cleanup?.not_removed) ? progress.cleanup.not_removed.length : 0;
    if (removed !== null) lines.push(removed === 0 ? "분기를 만들기 전에 멈췄습니다 — 지울 것이 없습니다." : `이번 시도가 만든 분기 ${removed}개는 지웠습니다.`);
    if (kept > 0) lines.push(`지우지 못한 분기 폴더가 ${kept}개 있습니다 — 다음 시도는 새 폴더를 쓰므로 다시 실행하는 데는 지장이 없습니다.`);
    lines.push("같은 조건으로 다시 실행할 수 있습니다.");
    return { tone: "failed", title: "전략 비교가 실패했습니다", lines };
  }
  if (progress?.kind === "auto") {
    const removed = count(progress.cleanup?.removed);
    const applied = appliedBy(job, world);
    if (applied !== null) {
      // 결정의 적용은 끝나 단계로 남았고, 그 뒤의 자동 실험만 실패했다 — 「남지 않았다」고 말하면 거짓이다.
      const what = applied.strategy !== null && applied.strategy !== "S0" ? strategyTitle(applied.strategy) : "보내지 않고 진행";
      const kept = `고른 방법의 적용은 끝나 단계 ${applied.step} 로 남았습니다 — ${what} · ${fmtStamp(applied.at) ?? "미표기"} ~ ${fmtStamp(applied.end) ?? "미표기"}. 세계의 지금은 ${fmtStamp(applied.end) ?? "미표기"} 입니다.`;
      if (!nextExperimentStarted(job)) {
        // 적용을 저장한 뒤 · 다음 자동 실험에 들어가기 전에 멈췄다(예: 진행 기록 쓰기 실패) — 실험은 실패한 것이 아니라 시작하지 않았다.
        return {
          tone: "failed",
          title: "적용은 끝났고, 다음 자동 실험은 시작하지 못했습니다",
          lines: [kept, `다음 자동 실험에 들어가기 전에 멈췄습니다 — 실패한 것: ${error}`, `적용을 다시 할 필요는 없습니다. ${NEXT_STEP.experiment[0]}`],
        };
      }
      const out = [
        kept,
        `그 뒤의 자동 실험이 실패했습니다: ${error}`,
      ];
      if (removed !== null && removed > 0) out.push(`실패한 실험이 만든 분기 ${removed}개는 지웠습니다.`);
      out.push(`적용을 다시 할 필요는 없습니다. ${NEXT_STEP.experimentAgain[0]}`);
      return { tone: "failed", title: "적용은 끝났고, 다음 자동 실험이 실패했습니다", lines: out };
    }
    const state = typeof progress.apply_state === "object" && progress.apply_state !== null ? progress.apply_state : null;
    if ((progress.command ?? job.command) === "cycle" && state?.state !== "not_applied") {
      // 결정을 적용하던 명령인데 적용이 저장됐다는 근거도, 적용 전에 멈췄다는 기록도 없다 — 「세계가 그대로」라고 말하지 않는다.
      if (typeof state?.reason === "string" && state.reason.length > 0) lines.push(state.reason);
      lines.push("고른 방법의 적용이 세계 기록에 저장됐는지 확인하지 못했습니다 — 세계의 시간이 그대로인지도 알 수 없습니다.");
      lines.push("같은 결정을 바로 다시 누르지 않습니다. 세계 기록의 마지막 단계와 시각을 확인한 뒤 진행합니다.");
      if (progress.held === true) lines.push("이 세계의 진행을 보류했습니다 — 본선 상태가 확인될 때까지 결정 · 진행 버튼이 잠깁니다.");
      else lines.push("보류 기록은 남기지 못했습니다. 이 기록이 남아 있는 동안 결정 · 진행 버튼을 잠급니다 — 본선 상태가 확인되어야 풀립니다.");
      return { tone: "failed", title: "적용이 저장됐는지 확인하지 못했습니다", lines };
    }
    if (state?.state === "not_applied") {
      if (typeof state.reason === "string" && state.reason.length > 0) lines.push(state.reason);
      lines.push("고른 방법을 적용하기 전에 멈췄습니다 — 아무것도 적용되지 않았고, 세계의 시간도 그대로입니다.");
      // 본선은 그대로라고 확인했지만 시작 전에 남긴 보류 기록을 지우지 못했다 — 버튼은 그 기록 때문에 잠겨 있다
      lines.push(progress.held === true ? "다만 보류 기록을 지우지 못해 버튼이 잠겨 있습니다 — 본선 상태를 확인하면 풀립니다." : "다시 실행할 수 있습니다.");
      return { tone: "failed", title: "적용하지 못했습니다", lines };
    }
    lines.push("자동 실험은 일곱 방법이 전부 끝나야 단계로 남습니다 — 이번 실험은 기록에 남지 않았고, 세계의 시간도 그대로입니다.");
    if (removed !== null && removed > 0) lines.push(`이번 시도가 만든 분기 ${removed}개는 지웠습니다.`);
    lines.push("다시 실행할 수 있습니다.");
    return { tone: "failed", title: "자동 실험이 실패했습니다", lines };
  }
  lines.push("이 명령은 단계로 남지 않았습니다. 조건을 바꿔 다시 실행할 수 있습니다.");
  return { tone: "failed", title: "마지막 명령이 실패했습니다", lines };
}

export interface RestoredConditions {
  stepIndex: number;
  days: number | null;
  /** null = the rule's planned cost (C_rule), recomputed at the time the step runs. */
  budgetKrw: number | null;
  arms: string[];
  churnModel: "hist_gb" | "lstm";
  rule: { lo: number; hi: number; orders: number; action: string } | null;
  /** What was restored, one line per condition — shown above the submit button so it is confirmed before running. */
  lines: string[];
  /** Set when the world has moved on since that comparison; null when the comparison was made at the present time. */
  moved: string | null;
}

/**
 * The conditions a comparison step was run with, for "이걸로 진행" (#380 review P2).
 *
 * Applying a strategy from a comparison card must run with that comparison's conditions — the churn model, the
 * budget, the treatments the AI may pick, the custom rule — not with the form's defaults. They are read back from
 * the step record itself, and nothing is filled in for a value the record does not carry.
 * An older card applies to the world as it is NOW: when the world's time is past the comparison's, that is said.
 */
export function restoreConditions(step: LabStep | null | undefined, worldNow: unknown): RestoredConditions | null {
  if (step === null || step === undefined || (step.kind !== "compare" && step.kind !== "explore")) return null;
  const c = step.conditions;
  if (c === null || c === undefined || typeof c !== "object") return null;
  const arms = Array.isArray(c.arms) ? LAB_ARMS.filter((arm) => c.arms?.includes(arm)) : [];
  const churnModel = c.churn_model === "lstm" ? "lstm" : "hist_gb";
  const explicit = c.budget?.mode === "explicit" && typeof c.budget.krw === "number" && Number.isInteger(c.budget.krw) ? c.budget.krw : null;
  const r = c.rule ?? null;
  const rule =
    r !== null &&
    typeof r.min_days_since_last_purchase === "number" &&
    typeof r.max_days_since_last_purchase === "number" &&
    typeof r.min_lifetime_order_count === "number" &&
    typeof r.action === "string"
      ? { lo: r.min_days_since_last_purchase, hi: r.max_days_since_last_purchase, orders: r.min_lifetime_order_count, action: r.action }
      : null;
  const lines = [
    `이탈 예측 — ${churnModelTitle(c.churn_model) ?? "기록 없음(기본 모델로 둡니다)"}`,
    `예산 상한 — ${explicit === null ? "기존 규칙의 계획 비용(진행하는 시점에 다시 계산합니다)" : `직접 입력 ${fmtKrw(explicit) ?? "값 미표기"}`}`,
    `AI 가 고를 수 있는 처치 — ${arms.length === 0 ? "기록 없음(전체로 둡니다)" : arms.join(" · ")}`,
    `사용자 규칙 — ${ruleSentence(r) ?? "쓰지 않음"}`,
  ];
  const moved =
    typeof step.at === "string" && typeof worldNow === "string" && step.at !== worldNow
      ? `이 비교는 ${fmtStamp(step.at) ?? step.at} 시점의 것이고, 세계는 그 뒤 ${fmtStamp(worldNow) ?? worldNow} 까지 진행됐습니다. 대상은 지금 시점의 예측으로 다시 정하므로 비교 때의 대상 · 결과와 다를 수 있습니다.`
      : null;
  return {
    stepIndex: step.index,
    days: typeof step.days === "number" && Number.isInteger(step.days) ? step.days : null,
    budgetKrw: explicit,
    arms: arms.length === 0 ? [...LAB_ARMS] : arms,
    churnModel,
    rule,
    lines,
    moved,
  };
}


/** Steps that hold a strategy comparison — a hand-made one or the automatic portfolio. */
export function isComparison(step: LabStep | null | undefined): boolean {
  return step !== null && step !== undefined && (step.kind === "compare" || step.kind === "explore");
}

export interface VerdictWords {
  /** Chip state — never "ok": one exploratory run cannot be a recommendation to ship. */
  state: "provisional" | "gap" | "not_run" | "planned";
  title: string;
  /** What the primary button does, in the user's words. */
  action: string;
}

/**
 * The engine's verdict in the screen's words. `candidate` is the strongest thing it says: the pre-agreed checks all
 * passed in ONE run of ONE world — a candidate to apply, shown with the provisional chip, not a green "recommended".
 */
export function verdictWords(decision: LabDecision | null | undefined): VerdictWords {
  const verdict = decision?.verdict;
  if (verdict === "candidate") return { state: "provisional", title: "적용 후보 — 확인 네 가지 통과", action: "이 방법으로 진행" };
  if (verdict === "keep_rule") return { state: "planned", title: "기존 규칙 유지 — 더 남긴 방법이 없음", action: "기존 규칙으로 진행" };
  if (verdict === "review") return { state: "gap", title: "검토 필요 — 확인을 다 통과하지 못함", action: "그래도 이 방법으로 진행" };
  return { state: "not_run", title: "판정하지 못함", action: "진행" };
}

/** The short tag put on the picked row of a chart — the verdict's own first words, never 권장. */
export function verdictMark(decision: LabDecision | null | undefined): string {
  const verdict = decision?.verdict;
  return verdict === "candidate" ? "적용 후보" : verdict === "keep_rule" ? "기존 규칙 유지" : verdict === "review" ? "검토 필요" : "판정하지 못함";
}

/** The latest automatic experiment made at the world's present time — the one a decision is pending on. */
export function pendingDecision(steps: LabStep[] | null | undefined, worldNow: unknown): LabStep | null {
  if (!Array.isArray(steps) || typeof worldNow !== "string") return null;
  for (let i = steps.length - 1; i >= 0; i -= 1) {
    const step = steps[i];
    if (step.kind === "explore") return step.at === worldNow ? step : null;
    if (step.kind === "advance") return null;
  }
  return null;
}

const PHASE_WORDS: Record<string, string> = { pending: "대기", running: "진행 중", done: "끝남", skipped: "건너뜀" };
export function phaseWord(status: unknown): string {
  return typeof status === "string" && Object.hasOwn(PHASE_WORDS, status) ? PHASE_WORDS[status] : "상태 미표기";
}
