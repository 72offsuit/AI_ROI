/**
 * Putting a world's timeline together from its step records — joining, never computing.
 *
 * Each automatic experiment writes the days since the previous one (`step.timeline.main`), and the next stretch as its
 * picked strategy's parallel world ran it (`step.timeline.preview`). This file lays those rows end to end in step
 * order, finds where each decision sits on that row of days (by matching the date text), and names things. It adds
 * nothing up: totals and the largest day are the engine's (`revenue_total` · `revenue_max`), a day whose amount is
 * unknown stays `null`, and a segment whose status is not "ok" contributes no rows and its reason is carried along.
 */
import type { LabDecided, LabLedger, LabStep } from "@/lib/artifacts/lab-types";

/** Plain words for the sixteen observed event types. A name that is not listed is shown as the record wrote it. */
const EVENT_WORDS: Record<string, string> = {
  session_start: "방문 시작",
  page_view: "페이지 보기",
  search: "검색",
  product_view: "상품 보기",
  return_visit: "다시 방문",
  add_to_cart: "장바구니 담기",
  remove_from_cart: "장바구니에서 빼기",
  checkout_start: "결제 시작",
  purchase: "구매",
  campaign_exposed: "캠페인 노출",
  push_sent: "알림 발송",
  coupon_exposed: "쿠폰 노출",
  coupon_clicked: "쿠폰 클릭",
  coupon_use: "쿠폰 사용",
  review: "리뷰 작성",
  cs_contact: "고객센터 문의",
};

export function eventWord(name: unknown): string {
  if (typeof name !== "string" || name.length === 0) return "이름 없는 이벤트";
  return Object.hasOwn(EVENT_WORDS, name) ? EVENT_WORDS[name] : name;
}

/**
 * Display order for event types: the order a visit unfolds in (the schema's own order), then any name that is not
 * listed, as the record wrote it. Ordering for display only — no name is dropped and nothing is ranked by its count.
 */
export function eventOrder(names: string[]): string[] {
  const known = Object.keys(EVENT_WORDS).filter((name) => names.includes(name));
  return [...known, ...names.filter((name) => !Object.hasOwn(EVENT_WORDS, name))];
}

/** "2026-01-01T00:00:00+09:00" → "2026-01-01". The date as the record wrote it — no time-zone arithmetic. */
export function dayOf(stamp: unknown): string | null {
  if (typeof stamp !== "string") return null;
  const m = /^(\d{4}-\d{2}-\d{2})(T|$)/.exec(stamp);
  return m === null ? null : m[1];
}

export interface TimelineDay {
  date: string;
  orders: number | null;
  /** null = a purchase that day had no amount. Drawn as its own mark, never as a zero-height bar. */
  revenue: number | null;
  /** "main" happened on the world's main line; "preview" is the picked strategy's parallel world, not applied yet. */
  kind: "main" | "preview";
}

export interface TimelineMarker {
  /** 1, 2, 3 … in the order the decisions were applied; null for a hand-made step. */
  number: number | null;
  /** Position on the row of days where the applied stretch begins; -1 when that date is outside the recorded days. */
  index: number;
  date: string | null;
  step: LabStep;
  entry: LabDecided | null;
  /** The experiment the decision came from (for its strategy rows), when the step names one. */
  source: LabStep | null;
}

export interface WorldTimeline {
  days: TimelineDay[];
  /** Days of the main line among `days` — the preview, when there is one, follows them. */
  mainDays: number;
  from: string | null;
  to: string | null;
  /** The largest day among the segments' own `revenue_max` — only used to scale the bars. */
  scale: number | null;
  markers: TimelineMarker[];
  /**
   * Where the "a decision was applied" color begins: the first **numbered** decision's place, or null when there is
   * none. A hand-made step (no decision record) draws its own line but never starts that color.
   */
  appliedFrom: number | null;
  /** True when a hand-made step sits on the recorded days — the legend then says what its line means. */
  manual: boolean;
  /** The pending experiment whose preview is drawn after the main line, or null. */
  preview: LabStep | null;
  /** Segments that could not be made (step index + the engine's reason) — always listed under the chart. */
  problems: { step: number; block: string; reason: string }[];
  /** Places where one segment does not start where the previous one ended. */
  gaps: { after: string; next: string }[];
  /** Dates whose amount is unknown, as written. */
  unknownDates: string[];
  /** True when the main line has moved past the last recorded day (a hand-made step after the last experiment). */
  behind: boolean;
}

const okReason = (block: { status?: string; reason?: string | null } | undefined): string | null =>
  block === undefined ? "이 단계에는 타임라인 기록이 없습니다(기록이 생기기 전에 돌린 실험)" : block.status === "ok" ? null : (block.reason ?? "사유가 적혀 있지 않습니다");

/**
 * The world's days in order, the decisions on them, and the pending preview.
 * `worldNow` is the world's current time as its record wrote it.
 */
export function worldTimeline(steps: LabStep[] | null | undefined, ledger: LabLedger | null | undefined, worldNow: unknown): WorldTimeline {
  const list = Array.isArray(steps) ? steps : [];
  const days: TimelineDay[] = [];
  const problems: WorldTimeline["problems"] = [];
  const gaps: WorldTimeline["gaps"] = [];
  const unknownDates: string[] = [];
  let from: string | null = null;
  let to: string | null = null;
  let scale: number | null = null;
  const widen = (max: unknown) => {
    if (typeof max === "number" && Number.isFinite(max) && (scale === null || max > scale)) scale = max;
  };
  const push = (rows: unknown, kind: TimelineDay["kind"]) => {
    for (const row of Array.isArray(rows) ? rows : []) {
      if (row === null || typeof row !== "object" || typeof row.date !== "string") continue;
      const revenue = typeof row.revenue === "number" && Number.isFinite(row.revenue) ? row.revenue : null;
      if (revenue === null) unknownDates.push(row.date);
      days.push({ date: row.date, orders: typeof row.orders === "number" ? row.orders : null, revenue, kind });
    }
  };

  const explores = list.filter((s) => s.kind === "explore");
  for (const step of explores) {
    const main = step.timeline?.main;
    const why = okReason(main);
    if (why !== null) {
      if (step.timeline !== undefined) problems.push({ step: step.index, block: "날짜별 구매", reason: why });
      continue;
    }
    if (typeof main?.from === "string" && to !== null && main.from !== to) gaps.push({ after: to, next: main.from });
    if (from === null && typeof main?.from === "string") from = main.from;
    if (typeof main?.to === "string") to = main.to;
    push(main?.rows, "main");
    widen(main?.revenue_max);
  }
  const mainDays = days.length;

  // 결정을 기다리는 실험(세계의 지금 시각에서 돌린 가장 최근 것)의 미리 보기만 본선 뒤에 잇는다.
  let preview: LabStep | null = null;
  const last = explores.length > 0 ? explores[explores.length - 1] : null;
  if (last !== null && typeof worldNow === "string" && last.at === worldNow && list[list.length - 1] === last) {
    const block = last.timeline?.preview;
    const why = okReason(block);
    if (why === null && block?.from === to) {
      preview = last;
      push(block?.rows, "preview");
      widen(block?.revenue_max);
    } else if (why !== null && last.timeline !== undefined && last.decision?.pick) {
      problems.push({ step: last.index, block: "미리 본 다음 구간", reason: why });
    }
  }

  const entries = Array.isArray(ledger?.entries) ? ledger.entries : [];
  const markers: TimelineMarker[] = [];
  let count = 0;
  for (const step of list) {
    if (step.kind !== "advance") continue;
    const date = dayOf(step.at);
    const decided = step.decided ?? null;
    const number = decided === null ? null : (count += 1);
    markers.push({
      number,
      index: date === null ? -1 : days.findIndex((d) => d.kind === "main" && d.date === date),
      date,
      step,
      entry: entries.find((e) => e.advance_step === step.index) ?? decided,
      source: decided === null ? null : (list.find((s) => s.kind === "explore" && s.index === decided.from_step) ?? null),
    });
  }
  let appliedFrom: number | null = null;
  for (const m of markers) if (m.number !== null && m.index >= 0 && (appliedFrom === null || m.index < appliedFrom)) appliedFrom = m.index;
  const manual = markers.some((m) => m.number === null && m.index >= 0);
  return { days, mainDays, from, to, scale, markers, appliedFrom, manual, preview, problems, gaps, unknownDates, behind: typeof worldNow === "string" && to !== null && worldNow !== to };
}

/** Month labels for the axis: the index of each month's first recorded day and its text ("2026 · 1월" at a new year, else "3월"). */
export function monthTicks(days: TimelineDay[]): { index: number; label: string }[] {
  const ticks: { index: number; label: string }[] = [];
  let seen: string | null = null;
  days.forEach((d, index) => {
    const month = d.date.slice(0, 7);
    if (month === seen) return;
    const first = seen === null || month.slice(0, 4) !== seen.slice(0, 4);
    seen = month;
    const n = month.slice(5, 7).replace(/^0/, "");
    ticks.push({ index, label: first ? `${month.slice(0, 4)} · ${n}월` : `${n}월` });
  });
  return ticks;
}

/** ①②③ … for the first twenty decisions; after that the plain number. A hand-made step is labelled 직접. A label only. */
export function circled(n: number | null): string {
  if (n === null) return "직접";
  return n >= 1 && n <= 20 ? String.fromCodePoint(0x245f + n) : String(n);
}

/** Where the run is in the loop the product repeats — a label read off the state, not a result. */
export type LoopStage = "experiment" | "decide" | "apply" | "idle";
export const LOOP: { key: LoopStage; title: string; sub: string }[] = [
  { key: "experiment", title: "예측 · 자동 실험", sub: "일곱 가지 방법을 평행 세계에서" },
  { key: "decide", title: "결정", sub: "버튼 한 번" },
  { key: "apply", title: "적용 · 시간 진행", sub: "고른 방법으로 다음 구간" },
];

export function loopStage(command: unknown, phaseKey: unknown, active: boolean, pending: boolean): LoopStage {
  if (active) return command === "cycle" && phaseKey === "apply" ? "apply" : "experiment";
  return pending ? "decide" : "idle";
}
