/**
 * Putting a world's timeline together from its step records — joining, never computing.
 *
 * Each automatic experiment writes the days since the previous one (`step.timeline.main`), and the next stretch as its
 * picked strategy's parallel world ran it (`step.timeline.preview`). This file lays those rows out by date, finds where
 * each decision sits on that row of days (by matching the date text), and names things. It adds nothing up: totals are
 * the engine's (`revenue_total`), a day whose amount is unknown stays `null`, and a segment whose status is not "ok"
 * contributes no rows and its reason is carried along. The bar scale is the largest value among the days actually
 * drawn — a drawing scale, read off the same rows the bars are drawn from. A segment's own `revenue_max` is not used
 * for it: once a later segment has taken over some of its dates, that maximum may belong to a day that is no longer
 * on the chart (PR #383 third review P3).
 *
 * One piece of evidence per date (PR #383 re-review P2). A segment counts only when the engine marked it as recorded
 * after its observation evidence was checked (`evidence.status === "ok"`). When two marked segments cover the same
 * date — a later experiment went back and recorded an earlier stretch again — the later one is used and the date is
 * drawn once. A segment that reads "ok" without the mark was saved before that rule: its days keep their place on the
 * row but none of its values are drawn, and the reason is listed. A previewed stretch without the mark is not drawn.
 *
 * "Not continuous" is judged on everything laid out together, not segment by segment in step order: the stretches of
 * all segments are merged first, and only a hole that is still there afterwards is reported. A hole that a later
 * segment filled is not a break (third review P2).
 */
import type { LabDecided, LabEvidence, LabLedger, LabStep } from "@/lib/artifacts/lab-types";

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
  /** null = a purchase that day had no amount, or the day is unverified. Drawn as its own mark, never as a zero-height bar. */
  revenue: number | null;
  /** "main" happened on the world's main line; "preview" is the picked strategy's parallel world, not applied yet. */
  kind: "main" | "preview";
  /** True when the only record of this day is a segment saved before evidence was checked — no value is drawn. */
  unverified: boolean;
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
  /** The largest amount among the days drawn (main and preview) — the scale the bars are drawn against. null when no day has a value. */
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
  /** Holes left after every segment's stretch is merged — where the recorded days stop and where they pick up again. */
  gaps: { after: string; next: string }[];
  /** Dates whose amount is unknown, as written. */
  unknownDates: string[];
  /** Segments saved before evidence was checked that still own at least one day on the row — their values are not drawn. */
  unverified: { step: number; from: string | null; to: string | null }[];
  /** Marked segments that recorded again a stretch an earlier segment already held — each date is drawn once, from the later one. */
  replaced: { step: number; from: string | null; to: string | null }[];
  /** True when the main line has moved past the last recorded day (a hand-made step after the last experiment). */
  behind: boolean;
}

export const UNVERIFIED_REASON =
  "관측 근거를 확인하기 전 형식으로 저장된 기록입니다 — 그 기간이 빠짐없이 읽힌 것인지 알 수 없어 값을 그리지 않습니다. 다음 자동 실험이 근거를 확인하고 다시 집계합니다";

/**
 * Why a timeline block is not drawn, or null when it is — the one reading every part of the screen uses. Not recorded,
 * not "ok", or "ok" without the engine's evidence mark (saved before the rule) are all reasons; none of them is a zero.
 */
export function blockReason(block: { status?: string; reason?: string | null; evidence?: LabEvidence | null } | undefined | null): string | null {
  if (block === undefined || block === null) return "이 단계에는 타임라인 기록이 없습니다(기록이 생기기 전에 돌린 실험)";
  if (block.status !== "ok") return block.reason ?? "사유가 적혀 있지 않습니다";
  return block.evidence?.status === "ok" ? null : UNVERIFIED_REASON;
}

/**
 * The world's days in order, the decisions on them, and the pending preview.
 * `worldNow` is the world's current time as its record wrote it.
 */
export function worldTimeline(steps: LabStep[] | null | undefined, ledger: LabLedger | null | undefined, worldNow: unknown): WorldTimeline {
  const list = Array.isArray(steps) ? steps : [];
  const problems: WorldTimeline["problems"] = [];
  const gaps: WorldTimeline["gaps"] = [];
  const replaced: WorldTimeline["replaced"] = [];
  // 조각들이 덮는 처음 · 끝 — 같은 형식의 시각 글자를 견줄 뿐, 시간대를 바꾸거나 계산하지 않는다
  const seen: { from: string | null; to: string | null } = { from: null, to: null };
  // 조각마다의 구간. 전부 놓은 뒤에 합쳐서 남은 빈 곳만 「이어지지 않음」으로 적는다(단계 순서대로 보면 나중에 메워진 빈 곳도 끊김으로 남는다)
  const spans: { from: string; to: string }[] = [];
  const span = (block: { from?: string; to?: string }) => {
    if (typeof block.from === "string" && (seen.from === null || block.from < seen.from)) seen.from = block.from;
    if (typeof block.to === "string" && (seen.to === null || block.to > seen.to)) seen.to = block.to;
    if (typeof block.from === "string" && typeof block.to === "string") spans.push({ from: block.from, to: block.to });
  };
  // 날짜마다 근거 하나 — 표식이 있는 조각의 줄이 그 날짜를 갖고, 같은 날짜에 둘이면 나중에 실은 것이 갖는다.
  // 표식 없는 옛 조각은 아무도 갖지 않은 날짜의 자리만 지킨다(값은 그리지 않는다).
  const owner = new Map<string, { day: TimelineDay; step: number }>();
  const legacy: { step: number; from: string | null; to: string | null; dates: string[] }[] = [];
  const datesOf = (rows: unknown): { date: string; orders: number | null; revenue: number | null }[] => {
    const out: { date: string; orders: number | null; revenue: number | null }[] = [];
    for (const row of Array.isArray(rows) ? rows : []) {
      if (row === null || typeof row !== "object" || typeof row.date !== "string") continue;
      out.push({ date: row.date, orders: typeof row.orders === "number" ? row.orders : null, revenue: typeof row.revenue === "number" && Number.isFinite(row.revenue) ? row.revenue : null });
    }
    return out;
  };

  const explores = list.filter((s) => s.kind === "explore");
  for (const step of explores) {
    const main = step.timeline?.main;
    if (main === undefined || main.status !== "ok") {
      if (step.timeline !== undefined) problems.push({ step: step.index, block: "날짜별 구매", reason: blockReason(main) ?? "" });
      continue;
    }
    const rows = datesOf(main.rows);
    if (main.evidence?.status !== "ok") {
      // 표식 없는 옛 조각 — 날짜의 자리만 잡는다. 표식 있는 조각이 같은 날짜를 가지면(앞이든 뒤든) 그쪽이 쓰인다
      legacy.push({ step: step.index, from: typeof main.from === "string" ? main.from : null, to: typeof main.to === "string" ? main.to : null, dates: rows.map((r) => r.date) });
      for (const row of rows) {
        if (!owner.has(row.date)) owner.set(row.date, { day: { date: row.date, orders: null, revenue: null, kind: "main", unverified: true }, step: step.index });
      }
      span(main);
      continue;
    }
    let again = false;
    for (const row of rows) {
      const held = owner.get(row.date);
      if (held !== undefined && !held.day.unverified) again = true;
      owner.set(row.date, { day: { date: row.date, orders: row.orders, revenue: row.revenue, kind: "main", unverified: false }, step: step.index });
    }
    if (again) replaced.push({ step: step.index, from: typeof main.from === "string" ? main.from : null, to: typeof main.to === "string" ? main.to : null });
    span(main);
  }
  // 구간을 시작 순으로 놓고 이어 붙인다 — 앞 구간들의 끝보다 뒤에서 시작하는 구간이 있으면 그 사이가 남은 빈 곳이다.
  // 앞에서 시작하는(겹치는) 구간은 같은 날짜를 다시 실은 것이라 빈 곳이 아니다
  let reach: string | null = null;
  for (const one of [...spans].sort((a, b) => (a.from < b.from ? -1 : a.from > b.from ? 1 : 0))) {
    if (reach !== null && one.from > reach) gaps.push({ after: reach, next: one.from });
    if (reach === null || one.to > reach) reach = one.to;
  }
  const days: TimelineDay[] = [...owner.values()].map((entry) => entry.day).sort((a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : 0));
  const mainDays = days.length;
  const unverified = legacy.filter((seg) => seg.dates.some((date) => owner.get(date)?.day.unverified === true)).map(({ step, from: f, to: e }) => ({ step, from: f, to: e }));

  // 결정을 기다리는 실험(세계의 지금 시각에서 돌린 가장 최근 것)의 미리 보기만 본선 뒤에 잇는다.
  let preview: LabStep | null = null;
  const last = explores.length > 0 ? explores[explores.length - 1] : null;
  if (last !== null && typeof worldNow === "string" && last.at === worldNow && list[list.length - 1] === last) {
    const block = last.timeline?.preview;
    const why = blockReason(block);
    if (why === null && block?.from === seen.to) {
      preview = last;
      for (const row of datesOf(block?.rows)) {
        // 본선이 이미 가진 날짜는 미리 본 값으로 다시 그리지 않는다 — 날짜마다 근거 하나
        if (!owner.has(row.date)) days.push({ date: row.date, orders: row.orders, revenue: row.revenue, kind: "preview", unverified: false });
      }
    } else if (why !== null && last.timeline !== undefined && last.decision?.pick) {
      problems.push({ step: last.index, block: "미리 본 다음 구간", reason: why });
    }
  }
  const unknownDates = days.filter((d) => !d.unverified && d.revenue === null).map((d) => d.date);
  // 막대 높이의 기준 — 실제로 그려지는 날(본선 + 미리 본 구간) 가운데 가장 큰 값. 다른 조각에 날짜를 내준 조각의 최대값이나
  // 그리지 않는 미리보기 줄의 값은 여기에 들지 않는다
  let scale: number | null = null;
  for (const d of days) if (d.revenue !== null && (scale === null || d.revenue > scale)) scale = d.revenue;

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
  return {
    days, mainDays, from: seen.from, to: seen.to, scale, markers, appliedFrom, manual, preview, problems, gaps, unknownDates, unverified, replaced,
    behind: typeof worldNow === "string" && seen.to !== null && worldNow !== seen.to,
  };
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
