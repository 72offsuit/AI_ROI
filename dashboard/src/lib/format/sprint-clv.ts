/**
 * Words for the customer-value screen (`/sprint/clv` · SRS DB-006).
 *
 * The numbers are the file's (`clv_distribution.json`, written by `python -m src.decision.clv_distribution_report`).
 * Nothing here computes: a bin's count and share, the top-20% share and the ranking are read as written, and a
 * bin or a value the file did not give stays `null` so the screen prints "계산 불가" instead of a zero (DG-5 · DG-9).
 * The only arithmetic on the screen is the bar's length, which is the picture's scale (DG-19).
 */
import type { ClvBin, ClvDistribution, ClvSectionBase } from "@/lib/artifacts/sprint-types";

import { fmtInt, fmtKrw, fmtPct, isNum } from "./sprint.ts";

export const CLV_COMMAND =
  "python -m src.decision.clv_distribution_report --results results/sprint-v0/<실행 번호> --out results/sprint-v0/<실행 번호>/clv_distribution.json";

/** Always on the screen: what the value is and that it is a prediction. Used when the file gives no sentence. */
export const CLV_NOTICE = "고객 가치는 앞으로 12개월의 예측 매출입니다. 예측값이고, 실제 12개월 매출이 아닙니다.";

export type ClvSectionState = { kind: "ok" } | { kind: "not_run"; reason: string } | { kind: "absent" };

/** ok only for an explicit `status: "ok"`; a missing section and any other status are not drawn as data. */
export function clvSection(section: ClvSectionBase | null | undefined): ClvSectionState {
  if (section === null || section === undefined || typeof section !== "object") return { kind: "absent" };
  if (section.status === "ok") return { kind: "ok" };
  const reason = typeof section.reason === "string" && section.reason.length > 0 ? section.reason : "사유 미표기";
  return { kind: "not_run", reason };
}

/** "₩0 ~ ₩500,000" · the open last bin reads "₩5,000,000 이상". `null` when the file gave no lower edge. */
export function binLabel(bin: ClvBin | null | undefined): string | null {
  if (bin === null || bin === undefined) return null;
  const lo = fmtKrw(bin.lo_krw);
  if (lo === null) return null;
  if (bin.hi_krw === null) return `${lo} 이상`;
  const hi = fmtKrw(bin.hi_krw);
  return hi === null ? null : `${lo} ~ ${hi}`;
}

export interface ClvBinRow {
  key: string;
  title: string;
  sub: string | null;
  /** The file's count, or `null` when it gave none — never 0 in its place. */
  value: number | null;
  display: string | null;
}

/** One row per bin, in the file's order. Bins are never dropped, merged or re-sorted. */
export function binRows(histogram: ClvDistribution["histogram"]): ClvBinRow[] {
  if (clvSection(histogram).kind !== "ok") return [];
  const bins = Array.isArray(histogram?.bins) ? histogram.bins : [];
  return bins.map((bin, i) => {
    const label = binLabel(bin);
    const count = isNum(bin?.count) ? bin.count : null;
    const people = fmtInt(count);
    const share = fmtPct(bin?.share);
    return {
      key: `bin-${i}`,
      title: label === null ? "구간 미표기" : label,
      sub: share === null ? null : `값 있는 고객의 ${share}`,
      value: count,
      display: people === null ? null : `${people}명`,
    };
  });
}

/** The state of the whole file as its producer wrote it — the screen does not re-judge it. */
export function clvFileState(status: unknown): { state: "ok" | "gap" | "not_run"; label: string } {
  if (status === "ok") return { state: "ok", label: "모든 항목 계산" };
  if (status === "partial") return { state: "gap", label: "일부 항목만 계산" };
  return { state: "not_run", label: status === "not_run" ? "계산하지 못함" : "상태 미표기" };
}
