/**
 * What the cohort · journey screen says about `cohort_journey.json` (#221 · SRS ANA-001~006).
 *
 * ★ A month the producer did not observe is `null` and stays "관측 안 됨" — never 0 %, never bridged in the curve.
 *   0 % is an observed month in which nobody ordered; the two must not look alike (DG-19).
 * ★ The group whose signup date is the first observed day mixes customers who were already there; the file gives
 *   it no retention (`retention: null`) and says why. The screen repeats that reason instead of a row of blanks.
 * ★ A section the producer could not compute carries `status: "not_run"` and a reason; a section that is absent
 *   from the file is reported as absent — neither turns into an empty table.
 *
 * Pure; exercised by `npm run check:state-map`.
 */
import type { CohortRetention, CohortSectionBase } from "@/lib/artifacts/sprint-types";

/** Same rule as `sprint.ts` `isNum` — kept local so this module has no runtime import (check:state-map runs it in plain Node). */
function isNum(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

export const OBSERVED_START_COHORT = "observed_start";
export const NOT_OBSERVED_TEXT = "관측 안 됨";

/** "2025-02" → "2025년 2월 가입". The mixed first-day group gets its own name. Anything else is shown as written. */
export function cohortName(cohort: unknown): string {
  if (cohort === OBSERVED_START_COHORT) return "관측 시작일 가입(기존 고객 포함)";
  if (typeof cohort !== "string" || cohort.length === 0) return "코호트 미표기";
  const m = /^(\d{4})-(\d{2})$/.exec(cohort);
  return m === null ? cohort : `${m[1]}년 ${Number(m[2])}월 가입`;
}

export type SectionState = { kind: "ok" } | { kind: "not_run"; reason: string } | { kind: "absent" };

/** ok only for an explicit `status: "ok"`; a missing section and any other status are not shown as data. */
export function sectionState(section: CohortSectionBase | null | undefined): SectionState {
  if (section === null || section === undefined || typeof section !== "object") return { kind: "absent" };
  if (section.status === "ok") return { kind: "ok" };
  const reason = typeof section.reason === "string" && section.reason.length > 0 ? section.reason : "사유 미표기";
  return { kind: "not_run", reason };
}

export interface RetentionRow {
  cohort: string;
  label: string;
  size: number | null;
  /** One slot per month 1..maxOffset. `null` = not observed (or the file gave no number). */
  cells: (number | null)[];
  /** Set when the whole row has no retention — the file's reason, shown instead of blanks. */
  reason: string | null;
}

/** The months the table shows: 1..max_offset from the file, 12 when the file does not say. */
export function retentionOffsets(retention: CohortRetention | null | undefined): number[] {
  const max = retention !== null && retention !== undefined && isNum(retention.max_offset) && retention.max_offset > 0
    ? Math.min(Math.floor(retention.max_offset), 24)
    : 12;
  return Array.from({ length: max }, (_, i) => i + 1);
}

export function retentionRows(retention: CohortRetention | null | undefined): RetentionRow[] {
  const offsets = retentionOffsets(retention);
  return (retention?.cohorts ?? []).map((c) => {
    const values = c.retention;
    if (values === null || values === undefined || typeof values !== "object") {
      return {
        cohort: c.cohort,
        label: cohortName(c.cohort),
        size: isNum(c.size) ? c.size : null,
        cells: offsets.map(() => null),
        reason: typeof c.reason === "string" && c.reason.length > 0 ? c.reason : "잔존율 없음 — 사유 미표기",
      };
    }
    return {
      cohort: c.cohort,
      label: cohortName(c.cohort),
      size: isNum(c.size) ? c.size : null,
      cells: offsets.map((m) => {
        const v = values[String(m)];
        return isNum(v) && v >= 0 && v <= 1 ? v : null;
      }),
      reason: null,
    };
  });
}

/**
 * The size-weighted mean per month, as the file computed it — one slot per month like a cohort row. `null` = no cohort
 * was observed that month (or the file gave no rate). Per-cohort curves are in the saved picture (ANA-003).
 */
export function averageCells(retention: CohortRetention | null | undefined): (number | null)[] {
  const src = retention?.average_by_month ?? {};
  return retentionOffsets(retention).map((m) => {
    const cell = src[String(m)];
    return cell !== null && cell !== undefined && isNum(cell.value) && cell.value >= 0 && cell.value <= 1 ? cell.value : null;
  });
}

/** The ANA-001 summary — M1 · M3 · M6 · M12 in that order, each with where it came from. */
export function ana001Cells(retention: CohortRetention | null | undefined) {
  const src = retention?.ana001 ?? {};
  return ["M1", "M3", "M6", "M12"].map((key) => {
    const cell = src[key];
    return {
      key,
      value: cell !== null && cell !== undefined && isNum(cell.value) ? cell.value : null,
      nCohorts: cell !== null && cell !== undefined && isNum(cell.n_cohorts) ? cell.n_cohorts : null,
      nCustomers: cell !== null && cell !== undefined && isNum(cell.n_customers) ? cell.n_customers : null,
    };
  });
}

/** "M1" → "1개월 뒤". */
export function offsetName(key: string): string {
  const m = /^M(\d+)$/.exec(key);
  return m === null ? key : `${m[1]}개월 뒤`;
}
