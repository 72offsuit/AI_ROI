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
 * ★ The retention picture is a second file. It is drawn only when it can be tied to the JSON it sits next to: the
 *   file's own digest of the picture (`retention_curve.sha256`) matches, or — for a file written before the digest
 *   existed — the request read both from one pinned run folder. Otherwise the reason is shown, not the picture.
 * ★ "관측 기록" is a claim about a real run. The mock sets are hand-written, so the sentence is not said in mock mode.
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

/**
 * Whether the saved retention picture may be shown next to this file's table (#376 review P3).
 *
 * `latest` is re-pointed when a run finishes; a request that reads the JSON before that moment and the picture after
 * it would put run B's curve under run A's header. Two independent ties, either is enough:
 *   - `expected` (the digest the report wrote for its own picture) equals `actual` (the digest of the bytes read);
 *   - no digest in the file (written before it existed) but both were read from one pinned run folder.
 * A digest that is present and different always refuses, pinned or not.
 */
export type CurveVerdict = { show: true; basis: string } | { show: false; reason: string };

export function curveVerdict(input: { pinned: boolean; expected: unknown; actual: string }): CurveVerdict {
  const expected = typeof input.expected === "string" && input.expected.length > 0 ? input.expected : null;
  if (expected !== null) {
    return expected === input.actual
      ? { show: true, basis: "이 파일이 적은 그림 지문과 같습니다" }
      : { show: false, reason: "저장된 그림이 이 파일이 적은 지문과 다릅니다 — 다른 실행의 그림일 수 있어 싣지 않습니다." };
  }
  return input.pinned
    ? { show: true, basis: "이 파일과 같은 실행 폴더에서 읽었습니다(파일에 그림 지문이 없는 판)" }
    : {
        show: false,
        reason: "이 그림이 같은 실행의 것인지 확인할 수 없어 싣지 않습니다 — 파일에 그림 지문이 없고 실행 폴더를 고정하지 못했습니다.",
      };
}

/** The header sentence. "관측 기록" is said only of a real run — a mock set is hand-written (#376 review P3). */
export function cohortDescription(source: unknown): string {
  const what = "가입한 달로 고객을 묶어 몇 달 뒤에도 사는지, 떠난 고객이 떠나기 전 30일에 무엇을 했는지, 가입부터 이탈까지 어느 단계에서 빠지는지 봅니다.";
  return source === "results"
    ? `${what} 모든 수치는 가상 고객 시뮬레이션의 관측 기록입니다.`
    : `${what} 지금 보이는 수치는 손으로 만든 목업이고 어느 실행의 기록도 아닙니다.`;
}
