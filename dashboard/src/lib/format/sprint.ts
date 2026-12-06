/**
 * Number display for the sprint-v0 result screens (issue 147).
 *
 * ★ Documented exception to DG-3 ("the screen does not format numbers"). The measurement
 *   contract hands the dashboard pre-formatted strings; the sprint files do not — they
 *   carry raw numbers and have no schema yet. Formatting is therefore done here, in one
 *   file, with a pinned locale (`ko-KR`) and fixed fraction digits so that the output
 *   does not vary by machine. Nothing here derives a new metric: no sums, ratios or
 *   classifications. Remove this file once the sprint files gain `*_formatted` fields.
 *
 * ★ Every function returns `null` for anything that is not a finite number, and the
 *   caller renders `null` as "계산 불가" (see components/sprint/Value.tsx). A `0` stays
 *   `0` — it is an honest value. There is deliberately no default argument that turns
 *   an absence into a number.
 */

const cache = new Map<string, Intl.NumberFormat>();

/**
 * Korean names of the outcomes an A/B · Uplift file may say it compared (`primary_outcome`, #299).
 *
 * ★ The screen must not assume which rate it is drawing. From #154 the run loop compares the
 *   repurchase rate (retention = 1 − churn) while the A/B screen still said "이탈률", so a coupon
 *   that raised repurchase read as "churn went up". Only names listed here get a Korean label;
 *   anything else is shown exactly as the file wrote it and flagged, and a missing name is said
 *   to be missing — never guessed. A label is not a derived metric (DG-3).
 */
const OUTCOME_LABEL: Record<string, string> = {
  retention: "재구매율",
  churn: "이탈률",
};

export interface OutcomeName {
  /** Header / caption text, e.g. "재구매율(42일)". `null` when the file names no outcome. */
  label: string | null;
  /** known — listed above · unknown — shown as written · missing — the file names no outcome. */
  kind: "known" | "unknown" | "missing";
}

export function outcomeName(name: unknown, windowDays?: unknown): OutcomeName {
  if (typeof name !== "string" || name.trim() === "") return { label: null, kind: "missing" };
  const days = isNum(windowDays) && windowDays > 0 && Number.isInteger(windowDays) ? `(${windowDays}일)` : "";
  const known = Object.hasOwn(OUTCOME_LABEL, name) ? OUTCOME_LABEL[name] : undefined;
  return known === undefined ? { label: `${name}${days}`, kind: "unknown" } : { label: `${known}${days}`, kind: "known" };
}

function formatter(key: string, options: Intl.NumberFormatOptions): Intl.NumberFormat {
  let f = cache.get(key);
  if (f === undefined) {
    f = new Intl.NumberFormat("ko-KR", options);
    cache.set(key, f);
  }
  return f;
}

export function isNum(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

/** Fixed-digit decimal, e.g. AUC `0.803`. */
export function fmtDec(value: unknown, digits = 3): string | null {
  if (!isNum(value)) return null;
  return formatter(`d${digits}`, {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(value);
}

/** Signed fixed-digit decimal, e.g. ATE `+0.021`. */
export function fmtSigned(value: unknown, digits = 3): string | null {
  if (!isNum(value)) return null;
  return formatter(`s${digits}`, {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
    signDisplay: "exceptZero",
  }).format(value);
}

/** Up to `digits` fraction digits, trailing zeros dropped, e.g. `4.8`, `38,500`. */
export function fmtAuto(value: unknown, digits = 3): string | null {
  if (!isNum(value)) return null;
  return formatter(`a${digits}`, { maximumFractionDigits: digits }).format(value);
}

/** Grouped integer, e.g. `20,000`. */
export function fmtInt(value: unknown): string | null {
  if (!isNum(value)) return null;
  return formatter("i", { maximumFractionDigits: 0 }).format(value);
}

/**
 * An identifier that happens to be a number (a run's `seed`) — digits only, no thousands separator.
 * `fmtInt` would print seed 20260910 as "20,260,910", which reads as a quantity. Non-integers → null.
 */
export function fmtId(value: unknown): string | null {
  if (!isNum(value) || !Number.isInteger(value)) return null;
  return String(value);
}

/**
 * A timestamp the file wrote, made readable: `2026-12-03T16:08:53.079+09:00` → `2026-12-03 16:08 KST`,
 * and a midnight boundary such as `2025-12-21T00:00:00+09:00` → `2025-12-21`.
 *
 * ★ Display only — the digits are the file's own. No timezone is converted and nothing is
 *   computed from the instant: the date and the hour:minute are cut out of the string as written,
 *   and the offset is kept (`KST` for `+09:00`, otherwise `UTC±hh:mm`; `Z` reads `UTC`).
 *   Seconds are dropped on screen; the raw value stays in the file. Anything that is not an
 *   ISO timestamp is returned exactly as written, and a non-string or empty value is `null`.
 */
const STAMP = /^(\d{4}-\d{2}-\d{2})[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?(Z|[+-]\d{2}:\d{2})?$/;

export function fmtStamp(value: unknown): string | null {
  if (typeof value !== "string" || value.trim() === "") return null;
  const m = STAMP.exec(value.trim());
  if (m === null) return value;
  const [, day, hh, mm, ss, offset] = m;
  const zone = offset === undefined ? "" : offset === "+09:00" ? " KST" : offset === "Z" ? " UTC" : ` UTC${offset}`;
  const midnight = hh === "00" && mm === "00" && (ss === undefined || ss === "00");
  if (midnight) return offset === undefined || offset === "+09:00" ? day : `${day}${zone}`;
  return `${day} ${hh}:${mm}${zone}`;
}

/** A fraction shown as a percentage, e.g. `0.284` → `28.4%`. */
export function fmtPct(value: unknown, digits = 1): string | null {
  if (!isNum(value)) return null;
  return formatter(`p${digits}`, {
    style: "percent",
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(value);
}

/** Signed percentage point difference of two fractions already given by the file. */
export function fmtPctSigned(value: unknown, digits = 1): string | null {
  if (!isNum(value)) return null;
  return formatter(`ps${digits}`, {
    style: "percent",
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
    signDisplay: "exceptZero",
  }).format(value);
}

/** Difference of two rates in percentage points, e.g. `-0.021` → `-2.1%p`. */
export function fmtPp(value: unknown, digits = 1): string | null {
  const s = fmtPctSigned(value, digits);
  return s === null ? null : s.replace("%", "%p");
}

/** Korean won, grouped, e.g. `₩1,824,000,000`. */
export function fmtKrw(value: unknown, signed = false): string | null {
  if (!isNum(value)) return null;
  return formatter(signed ? "ks" : "k", {
    style: "currency",
    currency: "KRW",
    maximumFractionDigits: 0,
    signDisplay: signed ? "exceptZero" : "auto",
  }).format(value);
}

/** p-value. Below 0.001 the digits stop carrying meaning, so the bound is shown. */
export function fmtP(value: unknown): string | null {
  if (!isNum(value)) return null;
  if (value < 0.001) return "< 0.001";
  return fmtDec(value, 3);
}

/** `[lo, hi]` → `[a, b]`. Either end missing makes the interval unknown as a whole. */
export function fmtInterval(
  ci: unknown,
  each: (v: unknown) => string | null,
): string | null {
  if (!Array.isArray(ci) || ci.length !== 2) return null;
  const lo = each(ci[0]);
  const hi = each(ci[1]);
  if (lo === null || hi === null) return null;
  return `[${lo}, ${hi}]`;
}

/** `{mean, std}` or a bare number, as found in churn_eval. */
export function meanStd(value: unknown): { mean: number | null; std: number | null } {
  if (isNum(value)) return { mean: value, std: null };
  if (typeof value === "object" && value !== null && !Array.isArray(value)) {
    const record = value as Record<string, unknown>;
    return {
      mean: isNum(record.mean) ? record.mean : null,
      std: isNum(record.std) ? record.std : null,
    };
  }
  return { mean: null, std: null };
}

/** `mean ± std`, or just `mean` when the file gave no spread. */
export function fmtMeanStd(value: unknown, digits = 3): string | null {
  const { mean, std } = meanStd(value);
  const m = fmtDec(mean, digits);
  if (m === null) return null;
  const s = fmtDec(std, digits);
  return s === null ? m : `${m} ± ${s}`;
}

/** Plain seconds with one decimal, e.g. `41.2초`. */
export function fmtSeconds(value: unknown): string | null {
  const s = fmtDec(value, 1);
  return s === null ? null : `${s}초`;
}
