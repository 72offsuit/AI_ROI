/**
 * Rules of the customer contrast screen (`/sprint/customers`, DR-147-customer-contrast).
 *
 * The screen puts two customers of ONE run side by side: one the run classified as
 * "Persuadables" and one it classified as "Sleeping Dogs". Everything shown is looked up in
 * the run's own files — `segments_6plus.csv` (named by `segments.json`), `cate.jsonl` (named by
 * `uplift_eval.json`) and `churn_eval.shap_local`.
 *
 * ★ Nothing here computes a value (DG-3). These functions only
 *     - decide WHICH customer a slot shows, by file order — never by score (`pickCustomer`),
 *     - turn a CSV cell into a number or into "absent", never into 0 (`csvNum`),
 *     - attach a Korean gloss to a code the file wrote (`*Gloss`), and
 *     - refuse a file name or a customer id that is not in the expected shape.
 *   They are pure and are exercised by `npm run check:state-map`.
 *
 * ★ Why the pick is by file order: a screen that searched the scores for "the most dramatic
 *   two" would be a calculation AND a selection made after the results were seen. The run
 *   already left an ordered list of customers it explained (`shap_local.rows`) and an ordered
 *   customer file; the first matching row of those is what is shown, and the rule is printed.
 */

export const QUADRANT_PERSUADABLE = "Persuadables";
export const QUADRANT_SLEEPING_DOG = "Sleeping Dogs";

/**
 * Korean wording of the four predicted classes — the sentences of `docs/uplift_analysis.md` §4.
 * Each says "예측" on purpose: the class is a model prediction, and no customer's own treatment
 * effect was ever observed.
 */
const QUADRANT_GLOSS: Record<string, string> = {
  Persuadables: "쿠폰을 받아야 살 것으로 예측된 고객",
  "Sure Things": "안 받아도 살 것으로 예측된 고객",
  "Lost Causes": "받아도 안 살 것으로 예측된 고객",
  "Sleeping Dogs": "역효과가 예측된 고객",
};

/** Korean names of the nine customer groups — the table of `docs/retention_strategy.md` §3. */
const SEGMENT_GLOSS: Record<string, string> = {
  HV_PERSUADABLE: "가치 높음 · 쿠폰 효과 큼",
  HV_SURE_THING: "가치 높음 · 안 받아도 삼",
  HV_LOST_CAUSE: "가치 높음 · 효과 작음",
  LV_PERSUADABLE: "가치 낮음 · 쿠폰 효과 큼",
  LV_LOST_CAUSE: "가치 낮음 · 효과 작음",
  NEW: "신규 고객",
  SLEEPING_DOG: "역효과 예측 고객",
  CLV_UNKNOWN_PERSUADABLE: "가치 모름 · 쿠폰 효과 큼",
  CLV_UNKNOWN_NEAR_ZERO: "가치 모름 · 효과 거의 없음",
};

/**
 * What each treatment arm is — `config/economic_config.yaml` `treatment_cost` (the same wording as
 * `docs/ab_test_report.md` §2). The result files carry only the codes; the code is always printed
 * next to the gloss, so a gloss that drifted from the config would be visible, not silent.
 */
const ARM_GLOSS: Record<string, string> = {
  T1: "배송비 면제",
  T2: "3,000원 쿠폰",
  T3: "7,000원 쿠폰",
  T4: "재구매 알림",
};

function gloss(table: Record<string, string>, code: unknown): string | null {
  if (typeof code !== "string") return null;
  return Object.hasOwn(table, code) ? table[code] : null;
}

/** Korean gloss of a code, or null — an unlisted code is shown as written, never guessed. */
export const quadrantGloss = (code: unknown) => gloss(QUADRANT_GLOSS, code);
export const segmentGloss = (code: unknown) => gloss(SEGMENT_GLOSS, code);
export const armGloss = (code: unknown) => gloss(ARM_GLOSS, code);

/** The arms a CATE row may carry, in file-column order. */
export const CATE_ARMS = ["T1", "T2", "T3", "T4"] as const;

/** `raises_risk` · `lowers_risk` of `shap_local.rows[].top[]`, as words. Unknown → null (shown as written). */
export function directionLabel(direction: unknown): string | null {
  if (direction === "raises_risk") return "이탈 위험을 높임";
  if (direction === "lowers_risk") return "이탈 위험을 낮춤";
  return null;
}

/**
 * A bare data file name the run wrote next to its JSON files (`segments_6plus.csv`, `cate.jsonl`),
 * or null. The name comes from a result file, so it is checked before it is joined to a path —
 * no separators, no leading dot, the expected extension only (DG-1; the `results/` whitelist in
 * `paths.ts` still applies afterwards).
 */
export function dataFileName(file: unknown, extension: "csv" | "jsonl"): string | null {
  if (typeof file !== "string") return null;
  if (!/^[A-Za-z0-9][A-Za-z0-9_-]*\.[a-z]+$/.test(file)) return null;
  return file.endsWith(`.${extension}`) ? file : null;
}

export type IdParam =
  | { kind: "absent" }
  | { kind: "ok"; id: string }
  /** Present but not shaped like a customer id — it is not looked up. `raw` is cut for display. */
  | { kind: "invalid"; raw: string };

/**
 * `?a=` · `?b=` of the page address. Only an id-shaped value is ever compared against the file;
 * anything else is reported as invalid instead of being searched for.
 */
export function customerIdParam(value: unknown): IdParam {
  if (value === undefined || value === null) return { kind: "absent" };
  if (typeof value !== "string") return { kind: "invalid", raw: "(값이 여러 개입니다)" };
  if (value === "") return { kind: "absent" };
  if (/^[A-Za-z0-9_-]{1,32}$/.test(value)) return { kind: "ok", id: value };
  return { kind: "invalid", raw: value.length > 40 ? `${value.slice(0, 40)}…` : value };
}

/**
 * One CSV record → its fields, or null when the line is malformed (an unclosed quote, or text
 * after a closing quote). RFC 4180 quoting; a field may hold commas and doubled quotes, not line
 * breaks — the run writes one customer per line.
 */
export function parseCsvLine(line: string): string[] | null {
  const fields: string[] = [];
  let i = 0;
  for (;;) {
    let field = "";
    if (line[i] === '"') {
      i += 1;
      for (;;) {
        if (i >= line.length) return null;
        if (line[i] === '"') {
          if (line[i + 1] === '"') {
            field += '"';
            i += 2;
            continue;
          }
          i += 1;
          break;
        }
        field += line[i];
        i += 1;
      }
      if (i < line.length && line[i] !== ",") return null;
    } else {
      const end = line.indexOf(",", i);
      field = end === -1 ? line.slice(i) : line.slice(i, end);
      if (field.includes('"')) return null;
      i = end === -1 ? line.length : end;
    }
    fields.push(field);
    if (i >= line.length) return fields;
    i += 1; // the comma
    if (i === line.length) {
      fields.push("");
      return fields;
    }
  }
}

const JSON_NUMBER = /^-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?$/;

/**
 * A CSV cell → a finite number, or null.
 *
 * ★ A blank cell is an ABSENCE ("빈 칸 = 계산 불가 — 0 으로 채우지 않았다", the file's own note), so
 *   it must not become 0. The usual conversions do exactly that to a blank, which is why they are
 *   banned in this app (DG-9). The cell is therefore accepted only when it is a plain decimal
 *   literal, and read with the JSON parser; "nan", "inf", "", " " and "1,234" all come back null.
 */
export function csvNum(text: unknown): number | null {
  if (typeof text !== "string" || !JSON_NUMBER.test(text)) return null;
  const value: unknown = JSON.parse(text);
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

export type CustomerPick =
  | {
      kind: "chosen";
      id: string;
      /**
       * url             the address named the customer (`?a=` · `?b=`)
       * explained-first the first customer, in the order of `shap_local.rows`, of the wanted class
       * file-first      the first customer, in the order of the customer file, of the wanted class
       */
      rule: "url" | "explained-first" | "file-first";
    }
  | { kind: "invalid-param"; raw: string }
  /** The run has no customer of the wanted class. */
  | { kind: "none" };

/**
 * Which customer a slot shows.
 *
 *   1. the address named one                              -> that customer, whatever its class
 *   2. the run explained some customers (`shap_local`)    -> the first of them, in file order,
 *                                                            whose class is the wanted one
 *   3. otherwise                                          -> the first customer of the wanted
 *                                                            class in the customer file's order
 *
 * No score is compared anywhere: the order is the files' own.
 */
export function pickCustomer(options: {
  param: IdParam;
  quadrant: string;
  /** Customer ids of `shap_local.rows`, in file order. Empty when the run explained nobody. */
  explainedOrder: readonly string[];
  /** The class the customer file gives a customer, or undefined when the file has no such row. */
  quadrantOf: (id: string) => string | undefined;
  /** First customer of the wanted class in the customer file's order, if any. */
  firstInFile: string | undefined;
}): CustomerPick {
  const { param, quadrant, explainedOrder, quadrantOf, firstInFile } = options;
  if (param.kind === "invalid") return { kind: "invalid-param", raw: param.raw };
  if (param.kind === "ok") return { kind: "chosen", id: param.id, rule: "url" };
  for (const id of explainedOrder) {
    if (quadrantOf(id) === quadrant) return { kind: "chosen", id, rule: "explained-first" };
  }
  if (firstInFile !== undefined) return { kind: "chosen", id: firstInFile, rule: "file-first" };
  return { kind: "none" };
}

/**
 * The printed sentence of a pick rule — the reader must be able to see how a customer got here.
 *
 * `listSearched` is false when the screen had no explained-customer list it was allowed to use:
 * the run kept none, or `churn_eval.json` could not be shown to be of the same run (`runSupplement`).
 * "The list has no customer of this class" would then be a claim about a list nobody looked at.
 */
export function pickRuleSentence(
  rule: "url" | "explained-first" | "file-first",
  quadrant: string,
  listSearched: boolean,
): string {
  if (rule === "url") return "주소의 고객 ID 로 지정한 고객입니다.";
  if (rule === "explained-first") {
    return `실행이 개별 설명을 남긴 고객 목록(churn_eval.shap_local)에서, 파일 순서로 처음 나오는 ${quadrant} 고객입니다.`;
  }
  return listSearched
    ? `고객 파일의 순서로 처음 나오는 ${quadrant} 고객입니다 — 개별 설명 목록에는 이 분류의 고객이 없습니다.`
    : `고객 파일의 순서로 처음 나오는 ${quadrant} 고객입니다 — 이 화면이 쓸 수 있는 개별 설명 목록이 없습니다.`;
}
