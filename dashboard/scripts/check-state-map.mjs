/**
 * Executable check for the two pieces of non-obvious logic in this app:
 * the contract -> visual state mapping, and the value slot rules that keep a
 * missing measurement from turning into a zero.
 *
 * Run: npm run check:state-map
 *
 * Why this exists rather than a test framework: these are the assertions that fail
 * the moment someone "fixes" a null-pointer exception with `?? 0`, and they need to
 * be runnable with no dependencies. Node strips the TypeScript types on import; the
 * only `@/…` imports in the modules under test are type-only, so they erase cleanly.
 */
import assert from "node:assert/strict";
// Seal wording of the sprint screens — its own module, so it is imported on its own line.
import { SPRINT_GROUP_CAPTION, sealNotice } from "../src/lib/format/sprint-seal.ts";

import { deriveCheckState, deriveMetricState } from "../src/lib/format/state.ts";
import {
  EM_DASH,
  NOT_RUN_TEXT,
  PENDING_CONTRACT_TEXT,
  actionFor,
  formatMetricValue,
} from "../src/lib/format/metric.ts";
import { fmtId, fmtPp, fmtSigned, fmtStamp, outcomeName } from "../src/lib/format/sprint.ts";
import { strategyGloss } from "../src/lib/format/sprint-strategy.ts";
import { CLV_COMMAND, binLabel, binRows, clvFileState, clvSection } from "../src/lib/format/sprint-clv.ts";
import { LOOP, UNVERIFIED_REASON, blockReason, circled, dayOf, eventOrder, eventWord, loopStage, monthTicks, worldTimeline } from "../src/lib/format/lab-timeline.ts";
import { AUTO_SIZES, autoEstimate, churnModelTitle, isComparison, jobActive, jobNotice, pendingDecision, phaseWord, restoreConditions, ruleSentence, stepTitle, strategyPlain, strategyShort, strategyTitle, strategyWho, verdictMark, verdictWords } from "../src/lib/format/lab.ts";
import { resolveFolder, resolvePython } from "../src/lib/lab/paths.ts";
import { autoBriefFor, labEnabledFor } from "../src/lib/lab/enabled.ts";
import { agentThread, emphasize, nextQuestions, proposalFacts, proposalQuery, starterQuestions } from "../src/lib/format/lab-agent.ts";
import { holdNotice, jobUnsettled, standingHold } from "../src/lib/format/lab.ts";
import { readFileSync } from "node:fs";
import { NO_ACCEPTED_RECORD, exitAnswer } from "../src/lib/lab/accept.ts";

import {
  abSupplement,
  armRowList,
  armRowState,
  blockState,
  isLoadedRun,
  notOkLabel,
  roiReason,
  runMatch,
  runMetaVerdict,
  runSupplement,
  showsArmQini,
  sprintImageName,
} from "../src/lib/format/sprint-run.ts";
import {
  QUADRANT_PERSUADABLE,
  QUADRANT_SLEEPING_DOG,
  armGloss,
  csvNum,
  customerIdParam,
  dataFileName,
  directionLabel,
  parseCsvLine,
  pickCustomer,
  pickRuleSentence,
  quadrantGloss,
  segmentGloss,
} from "../src/lib/format/sprint-customers.ts";
import {
  NOT_OBSERVED_TEXT,
  OBSERVED_START_COHORT,
  ana001Cells,
  cohortDescription,
  cohortName,
  curveVerdict,
  retentionOffsets,
  averageCells,
  retentionRows,
  sectionState,
} from "../src/lib/format/sprint-cohort.ts";

let passed = 0;
function ok(name, action) {
  action();
  passed++;
  console.log(`PASS ${name}`);
}

const basis = {
  population: "coupon_use 이벤트",
  denominator_definition: "분모 없음 (건수)",
  denominator: null,
  observed_count: 0,
  window: { direction: "retrospective", days: 42 },
};

/* ── 1. metric_value (status, reason_code) -> visual state ──────────────── */

ok("ok -> available", () => assert.equal(deriveMetricState("ok", undefined), "available"));
ok("unconfirmed -> provisional", () =>
  assert.equal(deriveMetricState("unconfirmed", "PARAM_UNCONFIRMED"), "provisional"));
ok("NO_COST_BASIS -> gap", () =>
  assert.equal(deriveMetricState("unavailable", "NO_COST_BASIS"), "gap"));
ok("MISSING_FIELD -> gap", () =>
  assert.equal(deriveMetricState("unavailable", "MISSING_FIELD"), "gap"));
ok("NO_SOURCE_EVENT -> unconnected", () =>
  assert.equal(deriveMetricState("unavailable", "NO_SOURCE_EVENT"), "unconnected"));
ok("NEEDS_MODEL_OUTPUT -> planned", () =>
  assert.equal(deriveMetricState("unavailable", "NEEDS_MODEL_OUTPUT"), "planned"));
ok("NEEDS_TWO_STRATEGIES -> planned", () =>
  assert.equal(deriveMetricState("unavailable", "NEEDS_TWO_STRATEGIES"), "planned"));
ok("PRECONDITION_MISSING -> planned", () =>
  assert.equal(deriveMetricState("unavailable", "PRECONDITION_MISSING"), "planned"));
ok("blocked -> env_blocked", () =>
  assert.equal(deriveMetricState("blocked", "BLOCKED"), "env_blocked"));
ok("not_run -> not_run", () => assert.equal(deriveMetricState("not_run", "NOT_RUN"), "not_run"));
ok("unavailable without reason_code -> violation (schema requires one)", () =>
  assert.equal(deriveMetricState("unavailable", undefined), "violation"));

/* ── 2. check status is a separate axis ─────────────────────────────────── */

ok("check pass -> ok", () => assert.equal(deriveCheckState("pass"), "ok"));
ok("check fail -> violation", () => assert.equal(deriveCheckState("fail"), "violation"));
ok("★ check vacuous -> unconnected (neither green nor red)", () =>
  assert.equal(deriveCheckState("vacuous"), "unconnected"));
ok("check not_run -> not_run", () => assert.equal(deriveCheckState("not_run"), "not_run"));
ok("check blocked -> env_blocked", () => assert.equal(deriveCheckState("blocked"), "env_blocked"));

/* ── 3. ★ the zero-fill rules ───────────────────────────────────────────── */

ok("★ a measured 0 renders as the published string, not an em dash", () => {
  const d = formatMetricValue({
    status: "ok", value: 0, unit: "count", basis, value_formatted: "0건",
  });
  assert.equal(d.valueText, "0건");
  assert.equal(d.state, "available");
  assert.equal(d.isPublishedValue, true);
  assert.deepEqual(d.violations, []);
});

ok("★ uncomputable renders an em dash and never the character 0", () => {
  const d = formatMetricValue({
    status: "unavailable", value: null, unit: "krw",
    reason_code: "NO_COST_BASIS", reason_detail: "cogs 를 계산할 수 없다.",
  });
  assert.equal(d.valueText, EM_DASH);
  assert.equal(d.state, "gap");
  assert.equal(d.isPublishedValue, false);
  assert.equal(d.valueText.includes("0"), false);
  assert.equal(d.basisText, undefined, "계산 불가에는 기준이 있을 수 없다");
});

ok("★ not_run says 미실행, not an em dash — absent and unknown differ", () => {
  const d = formatMetricValue({
    status: "not_run", value: null, unit: "text",
    reason_code: "NOT_RUN", reason_detail: "실행하지 않았다.",
  });
  assert.equal(d.valueText, NOT_RUN_TEXT);
  assert.notEqual(d.valueText, EM_DASH);
});

ok("★ a value arriving on an uncomputable status is suppressed and flagged", () => {
  const d = formatMetricValue({
    status: "unavailable", value: 0, unit: "krw",
    reason_code: "NO_COST_BASIS", reason_detail: "publisher bug",
  });
  assert.equal(d.valueText, EM_DASH, "0 must never reach the value slot");
  assert.equal(d.state, "violation");
  assert.ok(d.violations.some((v) => v.includes("계산 불가 상태에 값이 왔습니다")));
});

ok("★ observed_count 0 stays in the basis line (evidence of a counted zero)", () => {
  const d = formatMetricValue({
    status: "ok", value: 0, unit: "count", basis, value_formatted: "0건",
  });
  assert.ok(d.basisText.includes("관측 0건"), `basis line dropped the zero: ${d.basisText}`);
});

ok("null denominator is omitted entirely rather than shown as 0", () => {
  const d = formatMetricValue({
    status: "ok", value: 0, unit: "count", basis, value_formatted: "0건",
  });
  assert.equal(d.basisText.includes("분모 0"), false);
});

ok("a computed value without a basis is flagged, not silently accepted", () => {
  const d = formatMetricValue({ status: "ok", value: 1, unit: "count", value_formatted: "1건" });
  assert.ok(d.violations.some((v) => v.includes("기준 미표기")));
});

ok("value_formatted absent -> placeholder, never a self-formatted number", () => {
  const d = formatMetricValue({ status: "ok", value: 41283400, unit: "krw", basis });
  assert.equal(d.valueText, PENDING_CONTRACT_TEXT);
  assert.equal(d.valueText.includes("41283400"), false);
  assert.equal(d.isPublishedValue, false);
  assert.ok(d.violations.some((v) => v.includes("value_formatted")));
});

ok("unconfirmed without params_used is flagged (R-10)", () => {
  const d = formatMetricValue({
    status: "unconfirmed", value: 0.1834, unit: "ratio", basis,
    reason_code: "PARAM_UNCONFIRMED", reason_detail: "임계값 미확정", value_formatted: "18.3%",
  });
  assert.ok(d.violations.some((v) => v.includes("params_used")));
});

/* ── A/B · Uplift outcome name (#299) ───────────────────────────────────────
 * The run loop compares the repurchase rate (retention = 1 − churn); the A/B screen once
 * called it "이탈률", which turned "coupon raised repurchase" into "churn went up". The name
 * now comes from the file — these pin that it is never guessed. */

ok("retention + window -> 재구매율(42일)", () =>
  assert.deepEqual(outcomeName("retention", 42), { label: "재구매율(42일)", kind: "known" }));
ok("churn -> 이탈률", () => assert.deepEqual(outcomeName("churn", 42), { label: "이탈률(42일)", kind: "known" }));
ok("retention without a window -> no made-up window", () => {
  for (const w of [undefined, null, 0, -42, 4.2, "42", Number.NaN]) {
    assert.deepEqual(outcomeName("retention", w), { label: "재구매율", kind: "known" });
  }
});
ok("unknown outcome -> shown as written, flagged", () => {
  assert.deepEqual(outcomeName("revenue", 42), { label: "revenue(42일)", kind: "unknown" });
  assert.deepEqual(outcomeName("toString", null), { label: "toString", kind: "unknown" });
});
ok("missing outcome -> null label, never 이탈률", () => {
  for (const n of [undefined, null, "", "  ", 0, {}]) {
    assert.deepEqual(outcomeName(n, 42), { label: null, kind: "missing" });
  }
});

/* ── Identifiers are not quantities (2026-12-06) ── seed 20260910 was shown as "20,260,910". */
ok("fmtId: a seed prints as digits only, never with a thousands separator", () => {
  assert.equal(fmtId(20260910), "20260910");
  assert.equal(fmtId(42), "42");
  assert.equal(fmtId(0), "0");
  for (const v of [null, undefined, "20260910", 1.5, NaN, Infinity]) assert.equal(fmtId(v), null, String(v));
});
ok("fmtId: the overview's seed cell uses fmtId, not fmtInt (wiring)", () => {
  const page = readFileSync(new URL("../src/app/(sprint)/sprint/page.tsx", import.meta.url), "utf8");
  assert.ok(page.includes("fmtId(meta.artifact.seed)"), "개요의 seed 칸이 fmtId 를 쓰지 않는다");
  assert.ok(!page.includes("fmtInt(meta.artifact.seed)"), "개요의 seed 칸이 천 단위 쉼표로 찍힌다");
});

/* ── Seal wording of the sprint screens (2026-12-05) ────────────────────────
 * `sealed` is a constant the run loop writes into every sprint result file (`_header` → false).
 * The screens once read it as "봉인 전 · 잠정 결과 … 파라미터·라벨 정의가 확정되기 전의 잠정 값이며,
 * 최종 성능 주장에 쓰지 않습니다" — claims the file cannot support, and false for the final
 * evaluation run. These pin what is said now: no seal verdict in this record, still in the warning
 * tone, and nothing more. */

/** Words the seal display must never use again: each is a claim about the run the file cannot back. */
const SEAL_OVERCLAIMS = ["잠정", "봉인 전", "확정되기 전", "확정 전", "최종 성능 주장", "주장에 쓰지"];
function assertNoOverclaim(text) {
  for (const word of SEAL_OVERCLAIMS) assert.ok(!text.includes(word), `봉인 표시에 「${word}」 가 남아 있다: ${text}`);
}
function sealText(n) {
  return [n.chip.label, ...(n.note === null ? [] : [n.note.label, ...n.note.lines])].join("\n");
}

ok("seal: sealed:false (results) -> no verdict recorded, read as observations, warning tone kept", () => {
  const n = sealNotice(false, "results");
  assert.deepEqual(n.chip, { state: "provisional", label: "봉인 판정 기록 없음 · sealed:false — 관찰 결과" });
  assert.equal(n.note.state, "provisional"); // 판정이 없다는 사실은 계속 경고 톤으로 보인다
  assert.equal(n.note.label, "봉인 판정 기록 없음 · sealed:false");
  assert.match(n.note.lines[0], /봉인\(GATE\) 판정이 없습니다\(sealed:false\)/);
  assert.match(n.note.lines[0], /관찰한 결과/);
  assert.match(n.note.lines[1], /적혀 있지 않아, 이 화면은 그 상태를 적지 않습니다/);
  assertNoOverclaim(sealText(n));
});
ok("seal: sealed:false (mock) -> no verdict recorded, not called an observation", () => {
  const n = sealNotice(false, "mock");
  assert.deepEqual(n.chip, { state: "provisional", label: "봉인 판정 기록 없음 · sealed:false" });
  assert.ok(!sealText(n).includes("관찰"), "목업을 관찰 결과라 부른다");
  assert.match(n.note.lines.join(" "), /목업/);
  assertNoOverclaim(sealText(n));
});
ok("seal: only a literal true is sealed — no note", () => {
  for (const source of ["results", "mock"]) {
    assert.deepEqual(sealNotice(true, source), { chip: { state: "ok", label: "봉인됨 · sealed:true" }, note: null });
  }
});
ok("seal: a value that is not a boolean -> unstated, never sealed and never 'sealed:false'", () => {
  for (const v of [undefined, null, "true", "false", 1, 0, {}, []]) {
    const n = sealNotice(v, "results");
    assert.equal(n.chip.state, "provisional");
    assert.match(n.chip.label, /sealed 표기 없음/);
    assert.ok(!sealText(n).includes("sealed:false"), `${JSON.stringify(v)} 을 sealed:false 로 적는다`);
    assert.ok(n.note !== null);
    assertNoOverclaim(sealText(n));
  }
});
ok("seal: sidebar caption names no run's status, no source and makes no overclaim", () => {
  assert.equal(SPRINT_GROUP_CAPTION, "sprint-v0 · 실행 화면 — 봉인 여부는 화면 머리에");
  assertNoOverclaim(SPRINT_GROUP_CAPTION);
  assert.ok(!SPRINT_GROUP_CAPTION.includes("sealed:"), "파일을 읽지 않는 사이드바가 sealed 값을 적는다");
  // 사이드바는 결과 · 목업 어느 쪽에서도 같은 글자를 낸다 — 출처를 말하는 낱말을 쓰지 않는다 (#367 리뷰)
  for (const word of ["관찰", "목업", "실측", "결과"]) {
    assert.ok(!SPRINT_GROUP_CAPTION.includes(word), `출처를 모르는 사이드바가 「${word}」 라고 적는다`);
  }
});
/* #367 review: in mock mode the sidebar said "관찰 결과" next to the badge "목업 — 실제 실행 결과가
 * 아닙니다". What one mock screen shows is checked together — sidebar caption + mock badge + the
 * header chip and overview note built from that set's own `run_meta` — for both hand-made sets. */
const MOCK_BADGE_TEXT = "목업 — 실제 실행 결과가 아닙니다"; // StateChip.tsx MockBadge
ok("seal: both mock sets — sidebar, badge, chip and note never call hand-made values observations", () => {
  const badge = readFileSync(new URL("../src/components/StateChip.tsx", import.meta.url), "utf8");
  assert.ok(badge.includes(MOCK_BADGE_TEXT), "MockBadge 문구가 바뀌었다 — 이 검사의 기준을 같이 고칠 것");
  for (const set of ["sprint-v0", "sprint-v0-loaded"]) {
    const meta = JSON.parse(readFileSync(new URL(`../fixtures/${set}/run_meta.json`, import.meta.url), "utf8"));
    const screen = [SPRINT_GROUP_CAPTION, MOCK_BADGE_TEXT, sealText(sealNotice(meta.sealed, "mock"))].join("\n");
    assert.ok(!screen.includes("관찰"), `${set} 목업 화면이 손으로 만든 값을 관찰 결과라 부른다: ${screen}`);
    assertNoOverclaim(screen);
  }
});
ok("seal: header chip, overview note and sidebar take their words from sprint-seal.ts (wiring)", () => {
  const read = (rel) =>
    readFileSync(new URL(rel, import.meta.url), "utf8").replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");
  const frame = read("../src/components/sprint/SprintFrame.tsx");
  const overview = read("../src/app/(sprint)/sprint/page.tsx");
  const sidebar = read("../src/components/Sidebar.tsx");
  assert.ok(frame.includes("sealNotice("), "SprintHeader 가 sealNotice 를 부르지 않는다");
  assert.ok(overview.includes("sealNotice("), "개요 화면이 sealNotice 를 부르지 않는다");
  assert.ok(sidebar.includes("{SPRINT_GROUP_CAPTION}"), "사이드바가 SPRINT_GROUP_CAPTION 을 쓰지 않는다");
  for (const [name, code] of [["SprintFrame.tsx", frame], ["sprint/page.tsx", overview], ["Sidebar.tsx", sidebar]]) {
    assert.ok(!/\.sealed\s*\?/.test(code) && !/!\s*header\.sealed/.test(code), `${name} 가 sealed 를 화면에서 직접 판정한다`);
    assertNoOverclaim(code);
  }
});

/* ── Loaded-model runs (DR-147-loaded-model-run-display) ────────────────────
 * A `--load-models` run scores handed models: no `models` · `selection` · `ate`, but
 * `fitted_evaluation` and the name of the training run. The screens once read only the
 * training-run keys and drew such a run as rows of "계산 불가". These pin which block is
 * drawn and that a block whose own status is not "ok" never reaches a number slot (DG-5). */

ok("loaded run -> model_source or loaded_from says so", () => {
  assert.equal(isLoadedRun({ model_source: "loaded (재학습 없음)" }), true);
  assert.equal(isLoadedRun({ loaded_from: "models/SP-x" }), true);
});
ok("trained run / blank markers -> not a loaded run", () => {
  for (const file of [{}, { model_source: null }, { model_source: "" }, { loaded_from: "  " }, { model_source: 0 }]) {
    assert.equal(isLoadedRun(file), false);
  }
});
ok("block with status ok -> drawn", () => {
  assert.deepEqual(blockState({ status: "ok", roc_auc: 0.8 }), { kind: "ok" });
});
ok("block without a status key -> drawn (older blocks never had one)", () => {
  assert.deepEqual(blockState({ name: "hist_gb", roc_auc: 0.8 }), { kind: "ok" });
});
ok("block with a non-ok status -> not drawn, reason kept", () => {
  assert.deepEqual(blockState({ status: "not_run", reason: "불러온 모델", qini: 0.5 }), {
    kind: "not_ok", status: "not_run", reason: "불러온 모델",
  });
  assert.deepEqual(blockState({ status: "failed" }), { kind: "not_ok", status: "failed", reason: null });
  assert.deepEqual(blockState({ status: null, reason: "" }), { kind: "not_ok", status: "상태 미표기", reason: null });
});
ok("missing / non-object block -> absent, never an empty ok", () => {
  for (const block of [undefined, null, 0, "ok", [], [{ status: "ok" }]]) {
    assert.deepEqual(blockState(block), { kind: "absent" });
  }
});
ok("undefined ROI -> the producer's status and case note, joined", () => {
  assert.equal(
    roiReason({ roi_status: "계산 불가 — 추가 마케팅비 ≤ 0", roi_case_note: "S1 보다 비용 절감 · 더 큰 이익 — ROI 는 정의상 계산 불가" }),
    "계산 불가 — 추가 마케팅비 ≤ 0 · S1 보다 비용 절감 · 더 큰 이익 — ROI 는 정의상 계산 불가",
  );
  assert.equal(roiReason({ roi_status: "계산 불가 — 목업" }), "계산 불가 — 목업");
});
ok("ROI reason is never made up", () => {
  for (const row of [{}, { roi_status: "ok" }, { roi_status: null, roi_case_note: "" }, { roi_status: 0 }]) {
    assert.equal(roiReason(row), null);
  }
});
ok("picture name -> bare *.png only", () => {
  assert.equal(sprintImageName("shap_summary.png"), "shap_summary.png");
  for (const name of [
    undefined, null, "", "shap_summary.jpg", "../shap_summary.png", "a/b.png", "/etc/x.png",
    ".hidden.png", "shap summary.png", "shap_summary.png/", "x.png.json", "C:\\x.png",
  ]) {
    assert.equal(sprintImageName(name), null);
  }
});

/* ── Customer contrast screen (DR-147-customer-contrast) ────────────────────
 * Two customers of one run, side by side. WHO is shown follows file order — never a score —
 * and a blank CSV cell is an absence, never 0. These pin both. */

ok("pick: the address names the customer -> that customer, whatever its class", () => {
  assert.deepEqual(
    pickCustomer({
      param: { kind: "ok", id: "C9" }, quadrant: QUADRANT_PERSUADABLE,
      explainedOrder: ["C1"], quadrantOf: () => QUADRANT_PERSUADABLE, firstInFile: "C0",
    }),
    { kind: "chosen", id: "C9", rule: "url" },
  );
});
ok("pick: first explained customer of the class, in the list's order — not the 'best' one", () => {
  const classes = { C5: "Lost Causes", C2: QUADRANT_PERSUADABLE, C8: QUADRANT_PERSUADABLE };
  assert.deepEqual(
    pickCustomer({
      param: { kind: "absent" }, quadrant: QUADRANT_PERSUADABLE,
      explainedOrder: ["C5", "C2", "C8"], quadrantOf: (id) => classes[id], firstInFile: "C0",
    }),
    { kind: "chosen", id: "C2", rule: "explained-first" },
  );
});
ok("pick: class absent from the explained list -> first of the class in the customer file", () => {
  assert.deepEqual(
    pickCustomer({
      param: { kind: "absent" }, quadrant: QUADRANT_SLEEPING_DOG,
      explainedOrder: ["C5", "C2"], quadrantOf: () => QUADRANT_PERSUADABLE, firstInFile: "C7",
    }),
    { kind: "chosen", id: "C7", rule: "file-first" },
  );
});
ok("pick: an explained customer missing from the customer file is not picked", () => {
  assert.deepEqual(
    pickCustomer({
      param: { kind: "absent" }, quadrant: QUADRANT_PERSUADABLE,
      explainedOrder: ["C5"], quadrantOf: () => undefined, firstInFile: undefined,
    }),
    { kind: "none" },
  );
});
ok("pick: a malformed address is reported, not replaced by the default customer", () => {
  assert.deepEqual(
    pickCustomer({
      param: { kind: "invalid", raw: "../x" }, quadrant: QUADRANT_PERSUADABLE,
      explainedOrder: ["C2"], quadrantOf: () => QUADRANT_PERSUADABLE, firstInFile: "C0",
    }),
    { kind: "invalid-param", raw: "../x" },
  );
});
ok("customer id in the address -> id-shaped values only", () => {
  assert.deepEqual(customerIdParam("C00000015"), { kind: "ok", id: "C00000015" });
  for (const v of [undefined, null, ""]) assert.deepEqual(customerIdParam(v), { kind: "absent" });
  for (const v of ["../etc", "C 1", "a,b", "x".repeat(33), "고객"]) assert.equal(customerIdParam(v).kind, "invalid");
  assert.equal(customerIdParam(["C1", "C2"]).kind, "invalid");
  assert.equal(customerIdParam("y".repeat(200)).raw.length, 41);
});
ok("blank CSV cell -> absent, never 0", () => {
  for (const cell of ["", " ", "nan", "NaN", "inf", "-inf", "1,234", "0x10", "+1", ".5", "1.", "1e", "T2", "None", "null"]) {
    assert.equal(csvNum(cell), null);
  }
  for (const cell of [undefined, null, 0, 1.5, [], {}]) assert.equal(csvNum(cell), null);
});
ok("CSV number cell -> the number as written; 0 stays 0", () => {
  assert.equal(csvNum("0"), 0);
  assert.equal(csvNum("0.8458740216499424"), 0.8458740216499424);
  assert.equal(csvNum("-11073.452898612464"), -11073.452898612464);
  assert.equal(csvNum("-1e-05"), -0.00001);
  assert.equal(csvNum("5E+3"), 5000);
});
ok("CSV line -> fields; quotes and empty cells kept", () => {
  assert.deepEqual(parseCsvLine("C1,NEW,,0.5,"), ["C1", "NEW", "", "0.5", ""]);
  assert.deepEqual(parseCsvLine('C1,"a,b","say ""hi""",x'), ["C1", "a,b", 'say "hi"', "x"]);
  assert.deepEqual(parseCsvLine(""), [""]);
  assert.deepEqual(parseCsvLine('""'), [""]);
});
ok("malformed CSV line -> null, not a guessed split", () => {
  for (const line of ['C1,"unclosed', 'C1,"a"b,c', 'C1,a"b,c']) assert.equal(parseCsvLine(line), null);
});
ok("data file name -> bare name with the expected extension only", () => {
  assert.equal(dataFileName("segments_6plus.csv", "csv"), "segments_6plus.csv");
  assert.equal(dataFileName("cate.jsonl", "jsonl"), "cate.jsonl");
  for (const name of [
    undefined, null, "", "cate.jsonl/", "../cate.jsonl", "a/b.csv", "/etc/passwd", ".hidden.csv",
    "segments 6plus.csv", "x.csv.json", "C:\\x.csv",
  ]) {
    assert.equal(dataFileName(name, "csv"), null);
  }
  assert.equal(dataFileName("cate.jsonl", "csv"), null);
  assert.equal(dataFileName("segments_6plus.csv", "jsonl"), null);
});
ok("glosses -> listed codes only; an unlisted code is never guessed", () => {
  assert.equal(quadrantGloss("Persuadables"), "쿠폰을 받아야 살 것으로 예측된 고객");
  assert.equal(quadrantGloss("Sleeping Dogs"), "역효과가 예측된 고객");
  assert.equal(segmentGloss("SLEEPING_DOG"), "역효과 예측 고객");
  assert.equal(armGloss("T3"), "7,000원 쿠폰");
  for (const code of [undefined, null, "", "toString", "constructor", "T9", "persuadables", 0]) {
    assert.equal(quadrantGloss(code), null);
    assert.equal(segmentGloss(code), null);
    assert.equal(armGloss(code), null);
  }
});
ok("SHAP direction -> words for the two known values only", () => {
  assert.equal(directionLabel("raises_risk"), "이탈 위험을 높임");
  assert.equal(directionLabel("lowers_risk"), "이탈 위험을 낮춤");
  for (const d of [undefined, null, "", "up", 1]) assert.equal(directionLabel(d), null);
});

/* ── #359 review: values of another run, and a row whose status is null ────
 * Two synthetic counterexamples the review rendered on the Uplift screen:
 *   1. run_meta absent (so the loader shows each file on its own), uplift_eval and ab_test with
 *      different run_ids — the other run's A/B value was drawn as "the same run's". The same
 *      run_id and outcome name but a 42-day and a 28-day window mixed two different outcomes.
 *   2. a per-arm row with `status: null` — the inline test `typeof status !== "string"` took it
 *      for ok and drew its Qini, while `status: "not_run"` was hidden.
 * The decisions now live in sprint-run.ts; the last block checks the page really calls them. */

const upliftFile = { run_id: "SP-A", primary_outcome: "retention", outcome_window_days: 42 };

ok("A/B supplement: same run, outcome and window -> copied", () => {
  assert.deepEqual(abSupplement(upliftFile, { ...upliftFile }), { kind: "ok" });
});
ok("A/B supplement: different run_id -> refused (review case 1a)", () => {
  const r = abSupplement(upliftFile, { ...upliftFile, run_id: "SP-B" });
  assert.equal(r.kind, "refused");
  assert.match(r.why, /run_id/);
});
ok("A/B supplement: same run and name, 42 vs 28 days -> refused (review case 1b)", () => {
  const r = abSupplement(upliftFile, { ...upliftFile, outcome_window_days: 28 });
  assert.equal(r.kind, "refused");
  assert.match(r.why, /outcome_window_days/);
});
ok("A/B supplement: different or missing outcome name -> refused", () => {
  assert.equal(abSupplement(upliftFile, { ...upliftFile, primary_outcome: "churn" }).kind, "refused");
  for (const name of ["", "  ", null, undefined, 0]) {
    assert.equal(abSupplement(upliftFile, { ...upliftFile, primary_outcome: name }).kind, "refused");
    // 양쪽이 똑같이 비어 있어도 "같다"가 아니다 — 적혀 있지 않은 것은 근거가 아니다.
    assert.equal(abSupplement({ ...upliftFile, primary_outcome: name }, { ...upliftFile, primary_outcome: name }).kind, "refused");
  }
});
ok("A/B supplement: blank or missing run_id on either side -> refused, never a match", () => {
  for (const id of ["", "  ", null, undefined, 0]) {
    assert.equal(abSupplement({ ...upliftFile, run_id: id }, { ...upliftFile, run_id: id }).kind, "refused");
    assert.equal(abSupplement(upliftFile, { ...upliftFile, run_id: id }).kind, "refused");
  }
});
ok("A/B supplement: missing or non-positive window on either side -> refused, never a match", () => {
  for (const w of [undefined, null, 0, -42, "42", Number.NaN]) {
    assert.equal(abSupplement({ ...upliftFile, outcome_window_days: w }, { ...upliftFile, outcome_window_days: w }).kind, "refused");
    assert.equal(abSupplement(upliftFile, { ...upliftFile, outcome_window_days: w }).kind, "refused");
  }
});
ok("A/B supplement: A/B file not readable -> refused", () => {
  for (const file of [null, undefined]) assert.equal(abSupplement(upliftFile, file).kind, "refused");
});

ok("per-arm row: status null -> not drawn (review case 2)", () => {
  assert.deepEqual(armRowState({ arm: "T1", status: null, qini: 0.731 }), {
    kind: "not_ok", status: "상태 미표기", reason: null,
  });
  assert.equal(showsArmQini([{ arm: "T1", status: null, qini: 0.731 }]), false);
});
ok("per-arm row: not_run -> not drawn, reason kept", () => {
  assert.deepEqual(armRowState({ arm: "T3", status: "not_run", reason: "표본 부족", qini: 0.731 }), {
    kind: "not_ok", status: "not_run", reason: "표본 부족",
  });
});
ok("per-arm row: no status key (older row) -> drawn", () => {
  assert.deepEqual(armRowState({ arm: "T1", qini: 0.02 }), { kind: "ok" });
});
ok("per-arm row: status ok with a measured 0 -> drawn, and counts as a shown Qini", () => {
  assert.deepEqual(armRowState({ arm: "T1", status: "ok", qini: 0 }), { kind: "ok" });
  assert.equal(showsArmQini([{ arm: "T1", status: "ok", qini: 0 }]), true);
});
ok("per-arm row: not an object -> absent, never an empty ok", () => {
  for (const row of [null, undefined, "T1", 3, []]) assert.deepEqual(armRowState(row), { kind: "absent" });
});
ok("Qini hint: only when a drawable row has a finite Qini", () => {
  assert.equal(showsArmQini([]), false);
  assert.equal(showsArmQini([{ status: "ok", qini: null }, { status: "ok" }, { status: "ok", qini: Number.NaN }]), false);
  assert.equal(showsArmQini([{ status: "not_run", qini: 0.5 }, { status: null, qini: 0.5 }, null]), false);
  assert.equal(showsArmQini([{ status: "not_run", qini: 0.5 }, { status: "ok", qini: 0.03 }]), true);
});
ok("by_arm that is not a list -> no rows (the keyed form other blocks use is not iterated)", () => {
  for (const v of [undefined, null, {}, { T1: { qini: 0.1 } }, "T1"]) assert.deepEqual(armRowList(v), []);
  assert.deepEqual(armRowList([{ arm: "T1" }]), [{ arm: "T1" }]);
});
ok("not-ok label: 미실행 for not_run, the file's status otherwise, no doubled word", () => {
  assert.equal(notOkLabel("not_run"), "미실행");
  assert.equal(notOkLabel("failed"), "상태 failed");
  assert.equal(notOkLabel("상태 미표기"), "상태 미표기");
});
ok("Uplift page decides through sprint-run.ts, not inline (wiring)", () => {
  const page = readFileSync(new URL("../src/app/(sprint)/sprint/uplift/page.tsx", import.meta.url), "utf8");
  for (const call of ["abSupplement(", "armRowState(", "armRowList", "showsArmQini("]) {
    assert.ok(page.includes(call), `uplift/page.tsx 가 ${call} 를 부르지 않는다`);
  }
  assert.ok(!/typeof\s+\w+(\?)?\.status\s*!==\s*"string"/.test(page), "status 를 화면에서 직접 판정한다");
  assert.ok(!/\.primary_outcome\s*===/.test(page), "A/B 보충 조건을 화면에서 직접 비교한다");
});

/* ── #363 review: SHAP · CATE of another run on a customer card ─────────────
 * The customer contrast screen draws customers of segments.json and attaches the explanation of
 * churn_eval.json and the per-arm effects named by uplift_eval.json. The review rendered two
 * synthetic counterexamples — run_meta.json MISSING, and run_meta.json MALFORMED — and in both
 * another run's SHAP · CATE appeared on "this run's" card: the loader compares a file with
 * run_meta only when run_meta is readable, and otherwise lets every file through as "ok".
 * `viaLoader` below is that loader rule (the real `runMetaVerdict`, as `loadSprint` applies it);
 * the cases then run what it lets through into the screen's gate, `runSupplement`. */

const segFile = { run_id: "SP-A", index_time: "2026-11-20T00:00:00+09:00" };
const foreignChurn = {
  run_id: "SP-B",
  shap_local: {
    status: "ok",
    rows: [{ customer_id: "FOREIGN-1", churn_proba: 0.987, top: [{ feature: "foreign_feature", shap: 0.654, value: 3 }] }],
  },
};
const foreignUplift = {
  run_id: "SP-B", primary_outcome: "retention", outcome_window_days: 42,
  cate_file: { status: "ok", file: "foreign_cate.jsonl", note: "FOREIGN-NOTE" },
};
const CHURN_NAMES = { anchor: "segments.json", other: "churn_eval.json" };
const UPLIFT_NAMES = { anchor: "segments.json", other: "uplift_eval.json" };
const META_OK = { kind: "ok", artifact: { run_id: "SP-A" } };
const META_MISSING = { kind: "missing" };
const META_MALFORMED = { kind: "violation", message: "공통 머리 키 누락: run_id" };

/** What `loadSprint` hands a screen for one file, given how run_meta.json loaded. */
function viaLoader(meta, file) {
  const verdict = runMetaVerdict(meta, file.run_id);
  return verdict.kind === "mismatch"
    ? { kind: "run-id-mismatch", expected: verdict.expected, found: verdict.found }
    : { kind: "ok", artifact: file };
}

/** A refused join hands on nothing of the file: no artifact, none of its ids, names or numbers. */
function assertNothingHandedOn(result) {
  assert.equal(result.kind, "refused");
  assert.deepEqual(Object.keys(result).sort(), ["kind", "why"]);
  for (const leak of ["FOREIGN", "foreign", "0.987", "0.654", "SP-B"]) {
    assert.ok(!JSON.stringify(result).includes(leak), `거부된 결과에 다른 실행의 값이 남아 있다: ${leak}`);
  }
}

ok("run identity: same only when both state the same non-empty id", () => {
  assert.equal(runMatch("SP-A", "SP-A"), "same");
  assert.equal(runMatch("SP-A", "SP-B"), "different");
  for (const blank of ["", "  ", null, undefined, 0, {}]) {
    assert.equal(runMatch(blank, blank), "unstated"); // 둘 다 비어 있어도 "같다"가 아니다
    assert.equal(runMatch("SP-A", blank), "unstated");
    assert.equal(runMatch(blank, "SP-A"), "unstated");
  }
});
ok("loader rule: run_meta missing or malformed -> unchecked (the file is let through, nothing established)", () => {
  for (const meta of [META_MISSING, META_MALFORMED, { kind: "ok", artifact: null }, { kind: "ok" }]) {
    assert.deepEqual(runMetaVerdict(meta, "SP-B"), { kind: "unchecked" });
  }
  assert.deepEqual(runMetaVerdict(META_OK, "SP-A"), { kind: "same" });
  assert.deepEqual(runMetaVerdict(META_OK, "SP-B"), { kind: "mismatch", expected: "SP-A", found: "SP-B" });
});
ok("customer card · run_meta 미생성: another run's SHAP · CATE are not attached (review case 1)", () => {
  for (const [file, names] of [[foreignChurn, CHURN_NAMES], [foreignUplift, UPLIFT_NAMES]]) {
    const load = viaLoader(META_MISSING, file);
    assert.equal(load.kind, "ok"); // 로더는 통과시킨다 — 리뷰가 짚은 구멍이 여기다
    const joined = runSupplement(segFile, load, names);
    assertNothingHandedOn(joined);
    assert.match(joined.why, /run_id/);
    assert.match(joined.why, /다른 실행/);
  }
});
ok("customer card · run_meta 계약 위반: another run's SHAP · CATE are not attached (review case 2)", () => {
  for (const [file, names] of [[foreignChurn, CHURN_NAMES], [foreignUplift, UPLIFT_NAMES]]) {
    const load = viaLoader(META_MALFORMED, file);
    assert.equal(load.kind, "ok");
    const joined = runSupplement(segFile, load, names);
    assertNothingHandedOn(joined);
    assert.match(joined.why, /run_id/);
  }
});
ok("customer card · run_meta readable: another run's file is stopped by the loader, and stays refused", () => {
  const load = viaLoader(META_OK, foreignChurn);
  assert.equal(load.kind, "run-id-mismatch");
  const joined = runSupplement(segFile, load, CHURN_NAMES);
  assertNothingHandedOn(joined);
  assert.match(joined.why, /run_meta\.json/);
});
ok("customer card · same run: SHAP · CATE attached, with or without run_meta — an observed 0 included", () => {
  const churn = {
    run_id: "SP-A",
    shap_local: { status: "ok", rows: [{ customer_id: "C1", churn_proba: 0, top: [{ feature: "f", shap: 0, value: 0 }] }] },
  };
  const uplift = { run_id: "SP-A", cate_file: { status: "ok", file: "cate.jsonl" } };
  for (const meta of [META_OK, META_MISSING, META_MALFORMED]) {
    const shap = runSupplement(segFile, viaLoader(meta, churn), CHURN_NAMES);
    assert.equal(shap.kind, "ok");
    assert.equal(shap.file, churn); // 파일 그대로 — 값을 바꾸지 않는다
    assert.equal(shap.file.shap_local.rows[0].top[0].shap, 0);
    const cate = runSupplement(segFile, viaLoader(meta, uplift), UPLIFT_NAMES);
    assert.deepEqual(cate, { kind: "ok", file: uplift });
  }
  // 0 은 정직한 값이다 — 카드의 숫자 칸에서 「계산 불가」로 바뀌지 않는다.
  assert.equal(fmtSigned(0, 3), "0.000");
  assert.equal(fmtPp(0), "0.0%p");
  assert.equal(csvNum("0"), 0);
});
ok("customer card: run id blank or missing on either side -> refused, two blanks are not a match", () => {
  for (const id of ["", "  ", null, undefined, 0]) {
    assertNothingHandedOn(runSupplement({ run_id: id }, { kind: "ok", artifact: { ...foreignChurn, run_id: id } }, CHURN_NAMES));
    assertNothingHandedOn(runSupplement(segFile, { kind: "ok", artifact: { ...foreignChurn, run_id: id } }, CHURN_NAMES));
    assertNothingHandedOn(runSupplement({ run_id: id }, { kind: "ok", artifact: { ...foreignChurn, run_id: "SP-A" } }, CHURN_NAMES));
  }
});
ok("customer card: the other file absent or unreadable -> refused with the reason, never an empty ok", () => {
  assert.deepEqual(runSupplement(segFile, { kind: "missing" }, CHURN_NAMES), {
    kind: "refused", why: "churn_eval.json 이 없습니다",
  });
  assert.deepEqual(runSupplement(segFile, { kind: "violation", message: "최상위가 객체가 아닙니다." }, UPLIFT_NAMES), {
    kind: "refused", why: "uplift_eval.json 을 읽지 못했습니다 — 최상위가 객체가 아닙니다.",
  });
  for (const artifact of [null, undefined, "SP-A", 0]) {
    assert.equal(runSupplement(segFile, { kind: "ok", artifact }, CHURN_NAMES).kind, "refused");
  }
});
ok("pick sentence: no usable explained list -> it does not claim the list was searched", () => {
  const searched = pickRuleSentence("file-first", QUADRANT_PERSUADABLE, true);
  const unsearched = pickRuleSentence("file-first", QUADRANT_PERSUADABLE, false);
  assert.match(searched, /목록에는 이 분류의 고객이 없습니다/);
  assert.ok(!unsearched.includes("목록에는 이 분류의 고객이 없습니다"));
  assert.match(unsearched, /쓸 수 있는 개별 설명 목록이 없습니다/);
  // 개별 설명 목록이 거부되면 다른 실행의 목록이 「누구를 보일지」도 정하지 못한다 — 고객 파일 순서로 간다.
  assert.deepEqual(
    pickCustomer({
      param: { kind: "absent" }, quadrant: QUADRANT_PERSUADABLE,
      explainedOrder: [], quadrantOf: () => undefined, firstInFile: "C7",
    }),
    { kind: "chosen", id: "C7", rule: "file-first" },
  );
});
ok("customers page joins through runSupplement, on one pinned folder (wiring)", () => {
  const page = readFileSync(new URL("../src/app/(sprint)/sprint/customers/page.tsx", import.meta.url), "utf8");
  const code = page.replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");
  assert.equal(code.split("runSupplement(").length - 1, 2, "churn_eval · uplift_eval 둘 다 runSupplement 를 거쳐야 한다");
  assert.equal(code.split("pinSprintDir(").length - 1, 1, "실행 폴더는 요청마다 한 번만 정한다");
  // 로더 결과의 artifact 를 직접 꺼내 쓰는 길이 없다 — 보충 파일은 runSupplement 의 ok 가지로만 닿는다.
  assert.ok(!/(churnLoad|upliftLoad)\s*\.\s*artifact/.test(code), "보충 파일을 대조 없이 직접 읽는다");
  assert.ok(!/\.run_id\s*[!=]==/.test(code), "실행 ID 를 화면에서 직접 비교한다");
  // 이 요청의 모든 읽기가 같은 폴더를 받는다.
  assert.ok(!/loadSprint\(\s*"[a-z_]+"\s*\)/.test(code), "loadSprint 를 폴더 고정 없이 부른다");
  for (const call of code.match(/load(?:SegmentRows|CateRows)\([^;]*;/g) ?? []) {
    assert.match(call, /,\s*dir\s*\)\s*;$/, `고객별 파일을 폴더 고정 없이 읽는다: ${call}`);
  }
  assert.equal((code.match(/load(?:SegmentRows|CateRows)\(/g) ?? []).length, 2);
  const loader = readFileSync(new URL("../src/lib/artifacts/sprint.ts", import.meta.url), "utf8");
  assert.ok(loader.includes("runMetaVerdict("), "loadSprint 가 runMetaVerdict 를 쓰지 않는다 — 위 시험의 viaLoader 와 어긋난다");
});

/* ── Cohort · journey (#221 · ANA-001~006) ──────────────────────────────────
 * An unobserved month is null in the file and must stay "관측 안 됨" — never 0 %, never bridged. The first-day
 * group has no retention and its reason replaces the row. A not_run or missing section is never an empty table. */
ok("cohort: names — first observed day is its own group, months read as words", () => {
  assert.equal(cohortName(OBSERVED_START_COHORT), "관측 시작일 가입(기존 고객 포함)");
  assert.equal(cohortName("2025-02"), "2025년 2월 가입");
  assert.equal(cohortName("weird"), "weird");
  assert.equal(cohortName(null), "코호트 미표기");
  assert.equal(NOT_OBSERVED_TEXT, "관측 안 됨");
});
ok("cohort: section state — only an explicit ok is data; not_run keeps its reason; absent is absent", () => {
  assert.deepEqual(sectionState({ status: "ok" }), { kind: "ok" });
  assert.deepEqual(sectionState({ status: "not_run", reason: "라벨 근거 없음" }), { kind: "not_run", reason: "라벨 근거 없음" });
  assert.deepEqual(sectionState({ status: "not_run" }), { kind: "not_run", reason: "사유 미표기" });
  assert.deepEqual(sectionState({}), { kind: "not_run", reason: "사유 미표기" });
  assert.deepEqual(sectionState(undefined), { kind: "absent" });
  assert.deepEqual(sectionState(null), { kind: "absent" });
});
ok("cohort: retention rows — null stays null (not 0), observed 0 stays 0, out-of-range is not shown, reason row has no cells", () => {
  const retention = {
    status: "ok",
    max_offset: 3,
    cohorts: [
      { cohort: OBSERVED_START_COHORT, size: 900, retention: null, reason: "경과 개월을 셀 수 없다" },
      { cohort: "2025-02", size: 20, retention: { 1: 0.5, 2: 0, 3: null } },
      { cohort: "2025-03", size: 10, retention: { 1: 1.4, 2: "0.3" } },
      { cohort: "2025-04", size: 5, retention: undefined },
    ],
  };
  assert.deepEqual(retentionOffsets(retention), [1, 2, 3]);
  assert.deepEqual(retentionOffsets({}), Array.from({ length: 12 }, (_, i) => i + 1));
  const rows = retentionRows(retention);
  assert.equal(rows[0].reason, "경과 개월을 셀 수 없다");
  assert.deepEqual(rows[0].cells, [null, null, null]);
  assert.deepEqual(rows[1].cells, [0.5, 0, null]);
  assert.equal(rows[1].reason, null);
  assert.deepEqual(rows[2].cells, [null, null, null]); // 1.4 와 문자열은 비율이 아니다
  assert.equal(rows[3].reason, "잔존율 없음 — 사유 미표기");
  // 가중 평균 줄 — 관측된 0 은 0, null 은 「관측 안 됨」, 비율이 아니면 보이지 않는다
  assert.deepEqual(averageCells({ ...retention, average_by_month: { 1: { value: 0.4 }, 2: { value: 0 }, 3: { value: null } } }), [0.4, 0, null]);
  assert.deepEqual(averageCells({ max_offset: 2, average_by_month: { 1: { value: 7 } } }), [null, null]);
});
ok("cohort: ANA-001 summary — M1 · M3 · M6 · M12 in order, a missing value stays null", () => {
  const cells = ana001Cells({ ana001: { M3: { value: 0.3, n_cohorts: 2, n_customers: 40 }, M12: { value: null, n_cohorts: 0, n_customers: 0 } } });
  assert.deepEqual(cells.map((c) => c.key), ["M1", "M3", "M6", "M12"]);
  assert.equal(cells[0].value, null);
  assert.equal(cells[1].value, 0.3);
  assert.equal(cells[3].value, null);
  assert.equal(cells[3].nCohorts, 0);
});
ok("cohort: both mock sets carry the file for their own run, and the screen is wired to the file and its picture", () => {
  for (const set of ["sprint-v0", "sprint-v0-loaded"]) {
    const meta = JSON.parse(readFileSync(new URL(`../fixtures/${set}/run_meta.json`, import.meta.url), "utf8"));
    const file = JSON.parse(readFileSync(new URL(`../fixtures/${set}/cohort_journey.json`, import.meta.url), "utf8"));
    assert.equal(file.run_id, meta.run_id, `${set} 목업의 run_id 가 run_meta 와 다르다`);
    for (const key of ["sprint", "sealed", "run_id", "generated_at"]) assert.ok(key in file, `${set} 목업에 ${key} 가 없다`);
    assert.equal(file.report, "cohort_journey");
  }
  const page = readFileSync(new URL("../src/app/(sprint)/sprint/cohort/page.tsx", import.meta.url), "utf8");
  assert.ok(page.includes('loadSprint("cohort_journey", dir)'), "코호트 화면이 cohort_journey 를 로더로 읽지 않는다");
  assert.ok(page.includes("averageCells("), "가중 평균 줄을 파일 값으로 그리지 않는다");
  assert.ok(page.includes("loadSprintImage("), "저장된 잔존 그림을 로더로 읽지 않는다");
  assert.ok(!/\?\?\s*0\b/.test(page), "코호트 화면이 결손을 0 으로 채운다");
  const routes = readFileSync(new URL("../src/components/sprint/routes.ts", import.meta.url), "utf8");
  assert.ok(routes.includes('"/sprint/cohort"'), "사이드바 경로 목록에 코호트 화면이 없다");
  const loader = readFileSync(new URL("../src/lib/artifacts/sprint.ts", import.meta.url), "utf8");
  assert.match(loader, /"cohort_journey",\n\]\);/, "cohort_journey 가 run_id 대조 대상(RUN_FILES)이 아니다");
});

ok("cohort: the picture is drawn only when it is tied to this file — its digest, or one pinned run folder", () => {
  const a = "a".repeat(64);
  const b = "b".repeat(64);
  // 파일이 적은 지문과 같으면 싣는다 — 폴더를 고정했든 못 했든
  assert.equal(curveVerdict({ pinned: false, expected: a, actual: a }).show, true);
  assert.equal(curveVerdict({ pinned: true, expected: a, actual: a }).show, true);
  // 지문이 다르면 폴더를 고정했어도 싣지 않는다(다른 실행의 그림)
  for (const pinned of [true, false]) {
    const verdict = curveVerdict({ pinned, expected: a, actual: b });
    assert.equal(verdict.show, false);
    assert.match(verdict.reason, /지문과 다릅니다/);
  }
  // 지문이 없는 판 — 같은 실행 폴더에서 읽었을 때만 싣고, 아니면 사유를 보인다
  for (const missing of [undefined, null, "", 0]) {
    assert.equal(curveVerdict({ pinned: true, expected: missing, actual: b }).show, true);
    const verdict = curveVerdict({ pinned: false, expected: missing, actual: b });
    assert.equal(verdict.show, false);
    assert.match(verdict.reason, /확인할 수 없어/);
  }
  const page = readFileSync(new URL("../src/app/(sprint)/sprint/cohort/page.tsx", import.meta.url), "utf8");
  assert.ok(page.includes("const dir = pinSprintDir();"), "코호트 화면이 요청마다 실행 폴더를 한 번 정하지 않는다");
  assert.ok(page.includes('loadSprint("cohort_journey", dir)') && page.includes("loadSprintImage(curveName, dir)"),
    "표와 그림을 같은 폴더에서 읽지 않는다");
  assert.ok(page.includes("curveVerdict("), "그림을 싣기 전에 같은 실행의 것인지 판정하지 않는다");
  const loader = readFileSync(new URL("../src/lib/artifacts/sprint.ts", import.meta.url), "utf8");
  assert.ok(loader.includes("loadSprintImage(name: string, dir: string = SPRINT_DIR)"), "그림 로더가 읽을 폴더를 받지 않는다");
});
ok("cohort: 「관측 기록」 is said of a real run only — a mock set is hand-written", () => {
  assert.match(cohortDescription("results"), /관측 기록입니다\.$/);
  for (const source of ["mock", undefined, null, "other"]) {
    const text = cohortDescription(source);
    assert.ok(!text.includes("관측 기록"), `${String(source)} 에서 관측 기록이라고 말한다`);
    assert.match(text, /목업/);
  }
  const page = readFileSync(new URL("../src/app/(sprint)/sprint/cohort/page.tsx", import.meta.url), "utf8");
  assert.ok(page.includes("description={cohortDescription(source)}"), "화면 설명이 출처에 따라 갈리지 않는다");
  assert.ok(!page.includes("관측 기록입니다"), "화면에 고정 문장이 남아 있다");
});

/* ── No "later cycle" on screen (2026-12-06) ────────────────────────────────
 * The project ends with the 12/10 presentation. The sidebar once listed a disabled
 * 「결과 화면군 · 이후 사이클」 group and the observability screens said the models were
 * for a later cycle while the sprint screens showed them. These pin that no user-facing
 * text says so again. Comments are stripped first — history in comments is fine. */
const LATER_WORDS = ["이후 사이클", "다음 사이클", "시뮬레이터 미구현"];
function codeOnly(rel) {
  return readFileSync(new URL(rel, import.meta.url), "utf8")
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/\{\/\*[\s\S]*?\*\/\}/g, "")
    .replace(/^\s*\/\/.*$/gm, "");
}
ok("later cycle: sidebar has no disabled group and no 「이후 사이클」", () => {
  const sidebar = codeOnly("../src/components/Sidebar.tsx");
  for (const word of [...LATER_WORDS, "결과 화면군", "aria-disabled"]) {
    assert.ok(!sidebar.includes(word), `사이드바에 「${word}」 가 남아 있다`);
  }
  assert.ok(sidebar.includes("SPRINT_ROUTES.map("), "사이드바가 스프린트 결과 화면 목록을 그리지 않는다");
});
ok("verdict banner: a code with two possible causes names neither and links to both screens (#352)", () => {
  const banner = codeOnly("../src/components/VerdictBanner.tsx");
  const entry = banner.slice(banner.indexOf("CHECKS_NOT_RUN: {"), banner.indexOf("SINK_EMPTY: {"));
  assert.ok(!/text: "[^"]*(데이터 품질|봉인)[^"]*"/.test(entry), "CHECKS_NOT_RUN 의 문구가 원인 하나를 단정한다 — 원인은 headline_detail 이 말한다");
  assert.ok(entry.includes('href: "/quality"') && entry.includes('href: "/freeze"'), "CHECKS_NOT_RUN 이 두 화면(품질 · 봉인)으로 모두 이어지지 않는다");
  assert.ok(entry.includes("통과로 볼 수 없습니다"), "미실행을 통과와 구분하는 문장이 빠졌다");
  assert.ok(banner.includes("{verdict.headline_detail}"), "판정의 근거 문장을 그리지 않는다");
});
ok("later cycle: overview notice, verdict banner, triggers and action lines say what is there now", () => {
  for (const rel of [
    "../src/components/ProvenanceBar.tsx",
    "../src/components/VerdictBanner.tsx",
    "../src/app/(observability)/triggers/page.tsx",
    "../src/lib/format/metric.ts",
  ]) {
    const code = codeOnly(rel);
    for (const word of LATER_WORDS) assert.ok(!code.includes(word), `${rel} 의 화면 문구에 「${word}」 가 남아 있다`);
  }
  for (const code of ["NEEDS_MODEL_OUTPUT", "NEEDS_TWO_STRATEGIES"]) {
    const line = actionFor(code);
    assert.match(line, /^조치: /); // V-8 — 빈칸이 아니다
    assert.match(line, /스프린트 결과/, `${code} 조치 줄이 결과가 있는 화면을 가리키지 않는다: ${line}`);
  }
});

/* ── Readability pass (2026-12-06) ──────────────────────────────────────────
 * The shell, the timestamps and the strategy sentences changed how the screens read, not what they
 * say. These pin the parts that could quietly start saying something: a formatted time must still be
 * the file's own digits, a gloss must never stand in for a file value, and the fixed sidebar must not
 * trap the page's scroll. */
ok("fmtStamp: the digits are the file's own — no timezone conversion; a midnight boundary shows the day", () => {
  assert.equal(fmtStamp("2026-12-03T16:08:53.079+09:00"), "2026-12-03 16:08 KST");
  assert.equal(fmtStamp("2025-12-21T00:00:00+09:00"), "2025-12-21");
  assert.equal(fmtStamp("2026-02-01T00:00:00"), "2026-02-01");
  assert.equal(fmtStamp("2026-02-01T00:00:00Z"), "2026-02-01 UTC"); // 다른 시간대의 자정은 시간대를 남긴다
  assert.equal(fmtStamp("2026-12-03T07:08:53Z"), "2026-12-03 07:08 UTC");
  assert.equal(fmtStamp("2026-12-03T16:08:53-05:00"), "2026-12-03 16:08 UTC-05:00");
  assert.equal(fmtStamp("2026-12-03T16:08"), "2026-12-03 16:08");
  assert.equal(fmtStamp("2026-12-03T00:00:01+09:00"), "2026-12-03 00:00 KST"); // 자정 1초 뒤는 자정이 아니다
});
ok("fmtStamp: anything that is not a timestamp is shown as written; an absence stays an absence", () => {
  assert.equal(fmtStamp("2026-12-03"), "2026-12-03");
  assert.equal(fmtStamp("어제"), "어제");
  assert.equal(fmtStamp("2026-13-45T99:99:99+09:00"), "2026-13-45 99:99 KST"); // 값을 고치거나 판정하지 않는다 — 적힌 숫자 그대로
  for (const v of [null, undefined, "", "   ", 20261203, {}, []]) assert.equal(fmtStamp(v), null, String(v));
});
ok("fmtStamp: the header, the overview and the comparison period use it (wiring)", () => {
  const frame = readFileSync(new URL("../src/components/sprint/SprintFrame.tsx", import.meta.url), "utf8");
  assert.ok(frame.includes("fmtStamp(header.generated_at)"), "화면 머리의 생성 시각이 fmtStamp 를 쓰지 않는다");
  const overview = readFileSync(new URL("../src/app/(sprint)/sprint/page.tsx", import.meta.url), "utf8");
  assert.ok(overview.includes("fmtStamp(meta.artifact.generated_at)"), "개요의 생성 시각이 fmtStamp 를 쓰지 않는다");
  const strategy = readFileSync(new URL("../src/app/(sprint)/sprint/strategy/page.tsx", import.meta.url), "utf8");
  assert.ok(strategy.includes("fmtStamp(st.artifact.window?.start)") && strategy.includes("fmtStamp(st.artifact.window?.end)"));
});
ok("strategy gloss: the seven listed ids have a sentence; nothing else does, inherited keys included", () => {
  for (const id of ["S0", "S1", "S2", "S3", "S4", "S5", "S6"]) {
    const line = strategyGloss(id);
    assert.equal(typeof line, "string", id);
    assert.ok(line.length > 0 && !/\d{2,}\s*원|%/.test(line.replace("28~90일", "")), `${id} 설명에 결과처럼 읽히는 수치가 있다: ${line}`);
  }
  for (const v of ["S7", "s1", "", " S1", null, undefined, 1, "constructor", "__proto__", "toString"]) {
    assert.equal(strategyGloss(v), null, String(v));
  }
});
ok("strategy gloss: a sentence promises no more than the code does — approximation, the two costs, who is left out", () => {
  const s5 = strategyGloss("S5");
  // 탐욕 근사다(optimize.py) — 「합이 가장 커지도록」처럼 최적을 약속하지 않는다
  assert.ok(s5.includes("근사") && s5.includes("보장하지 않습니다"), "S5 설명에 근사라는 단서가 없다");
  assert.ok(!s5.includes("가장 커지도록"), "S5 설명이 최적 배정을 약속한다");
  // 고를 때 빼는 비용(1판 계획 단가 · 2판 예상 비용)과 예산에서 차감하는 비용(늘 계획 단가)을 갈라 적는다(DR-274)
  assert.ok(s5.includes("고를 때 빼는 비용") && s5.includes("예상 비용") && s5.includes("예산에서 차감하는 비용"), "S5 설명이 두 비용을 가르지 않는다");
  assert.ok(!s5.includes("S4 와 같은"), "S5 설명이 S4 의 비용 기준에 기대어 있다");
  assert.ok(strategyGloss("S3").includes("0 이하인 고객은 뺍니다"), "S3 설명에 제외 조건이 없다");
  const s6 = strategyGloss("S6");
  assert.ok(s6.includes("점수가 없는 고객") && s6.includes("T3"), "S6 설명에 점수 결손 고객의 처치가 없다");
  assert.ok(s6.includes("모두 손해로 예측돼도 보냅니다"), "S6 설명에 「보낼지는 규칙이 정한다」가 없다");
});
ok("strategy screen: the sentence sits next to the file's id and name, and says it is not a file value", () => {
  const page = readFileSync(new URL("../src/app/(sprint)/sprint/strategy/page.tsx", import.meta.url), "utf8");
  assert.ok(page.includes("title: label(s), sub: strategyGloss(s.id)"), "막대 줄이 파일의 이름 없이 설명만 싣는다");
  assert.ok(page.includes('<code className="font-mono">{s.id}</code> <Txt text={s.name} />'), "비교표가 파일의 id · 이름을 그리지 않는다");
  assert.ok(page.includes("결과 파일의 값이 아닙니다"), "설명 문장의 출처 고지가 없다");
  const chart = page.indexOf('title="증분이익 (vs S1)"');
  const table = page.indexOf('title="전략 비교표"');
  const roi = page.indexOf('title="ROI"');
  assert.ok(chart > 0 && chart < table && table < roi, "읽는 순서가 비교 조건 → 증분이익 → 비교표 → ROI 가 아니다");
});
ok("LabeledBars: a missing value is never a zero-length bar, and every row is drawn", () => {
  const src = readFileSync(new URL("../src/components/sprint/charts.tsx", import.meta.url), "utf8");
  const body = src.slice(src.indexOf("export function LabeledBars("), src.indexOf("export interface IntervalRow"));
  assert.ok(body.includes("if (!isNum(r.value)) continue;"), "눈금 범위에 결손이 섞인다");
  assert.ok(/\{has \? \(\s*<span[\s\S]*?bg-primary[\s\S]*?\) : null\}/.test(body), "값이 없는 줄에도 막대를 그린다");
  assert.ok(body.includes("<Val text={r.display} />"), "값 칸이 Val 을 거치지 않는다 — null 이 「계산 불가」로 보이지 않는다");
  assert.ok(body.includes("rows.map((r) =>") && !/rows\s*\.filter\(/.test(body), "줄을 걸러서 그린다");
});
ok("shell: the sidebar stays put from 1024px, the document still scrolls, and the width token exists", () => {
  const sidebar = codeOnly("../src/components/Sidebar.tsx");
  for (const cls of ["lg:sticky", "lg:top-0", "lg:h-dvh", "lg:overflow-y-auto", "lg:w-(--spacing-dashboard-sidebar)"]) {
    assert.ok(sidebar.includes(cls), `사이드바에 ${cls} 가 없다`);
  }
  const tokens = readFileSync(new URL("../src/styles/tokens.generated.css", import.meta.url), "utf8");
  assert.ok(tokens.includes("--spacing-dashboard-sidebar:"), "사이드바 폭 토큰이 생성물에 없다 — 없는 변수는 폭을 조용히 auto 로 만든다");
  const layout = codeOnly("../src/app/layout.tsx");
  assert.ok(!/overflow-(?:y-)?(?:auto|scroll|hidden)/.test(layout), "본문 열이 따로 스크롤한다 — 문서 스크롤 · 건너뛰기 링크 · 앵커가 달라진다");
  assert.ok(layout.includes('href="#main"') && layout.includes('id="main"'), "본문으로 건너뛰기 링크가 끊겼다");
});
ok("shell: the current screen is marked by aria-current, weight and tint together — never colour alone", () => {
  const nav = codeOnly("../src/components/NavLink.tsx");
  assert.ok(nav.includes('aria-current={current ? "page" : undefined}'), "현재 화면에 aria-current 가 없다");
  // 정확한 일치가 기본이다. 하위 화면을 가진 메뉴만 `nested` 를 명시해 그 아래 주소에서도 켠다(실험실 하나).
  assert.ok(nav.includes("path === href") && nav.includes("nested &&") && nav.includes("path.startsWith(`${href}/`)"), "현재 화면 판정이 정확한 일치(또는 명시한 하위 화면)가 아니다");
  assert.ok(nav.includes("nested = false"), "하위 화면 일치가 기본값으로 켜져 있다");
  const side = codeOnly("../src/components/Sidebar.tsx");
  assert.equal((side.match(/ nested/g) ?? []).length, 1, "하위 화면 일치를 쓰는 메뉴가 실험실 하나가 아니다");
  assert.ok(side.includes('<NavLink href="/lab" label="자동 실험 · 결정" nested />'), "실험실 메뉴가 하위 화면에서 꺼진다");
  const on = /current \? "([^"]*)" : "([^"]*)"/.exec(nav);
  assert.ok(on !== null, "현재 화면과 나머지의 모양을 한 식에서 가르지 않는다");
  assert.ok(on[1].includes("font-semibold") && on[1].includes("bg-surface-selected"), "현재 화면 표시가 굵기 + 면이 아니다");
  assert.ok(!on[2].includes("font-semibold") && !on[2].includes("bg-surface-selected"), "현재 화면이 아닌 줄이 같은 표시를 쓴다");
  const sidebar = codeOnly("../src/components/Sidebar.tsx");
  assert.ok(sidebar.includes("OBSERVABILITY.map(") && sidebar.includes("SPRINT_ROUTES.map("), "사이드바가 두 화면군을 모두 그리지 않는다");
  assert.equal((sidebar.match(/<NavLink /g) ?? []).length, 3, "사이드바 줄이 NavLink 를 거치지 않는다");
});

/* ── Customer value screen (/sprint/clv · SRS DB-006 · 2026-12-10) ─────────
 * The file is written by a separate command from the run's per-customer predictions. The screen must not
 * compute, must not turn a customer without a value into a zero, and must always say these are predictions. */
ok("clv screen: a section is drawn only for status ok — a missing one and any other status show their reason", () => {
  assert.deepEqual(clvSection({ status: "ok" }), { kind: "ok" });
  assert.deepEqual(clvSection({ status: "not_run", reason: "근거 없음" }), { kind: "not_run", reason: "근거 없음" });
  assert.deepEqual(clvSection({ status: null }), { kind: "not_run", reason: "사유 미표기" });
  assert.deepEqual(clvSection({}), { kind: "not_run", reason: "사유 미표기" });
  for (const none of [null, undefined]) assert.deepEqual(clvSection(none), { kind: "absent" });
  assert.deepEqual(clvFileState("ok"), { state: "ok", label: "모든 항목 계산" });
  assert.deepEqual(clvFileState("partial"), { state: "gap", label: "일부 항목만 계산" });
  for (const other of ["not_run", "failed", null, undefined]) assert.equal(clvFileState(other).state, "not_run", `status=${other} 를 통과로 그린다`);
});
ok("clv screen: bins keep the file's order and counts — a missing count is not a zero, a measured 0 is", () => {
  const histogram = { status: "ok", bins: [
    { lo_krw: 0, hi_krw: 500000, count: 25531, share: 0.549 },
    { lo_krw: 500000, hi_krw: 1000000, count: 0, share: 0 },
    { lo_krw: 1000000, hi_krw: 1500000, count: null, share: null },
    { lo_krw: 5000000, hi_krw: null, count: 1455, share: 0.031 },
  ] };
  const rows = binRows(histogram);
  assert.deepEqual(rows.map((r) => r.title), ["₩0 ~ ₩500,000", "₩500,000 ~ ₩1,000,000", "₩1,000,000 ~ ₩1,500,000", "₩5,000,000 이상"]);
  assert.deepEqual(rows.map((r) => r.value), [25531, 0, null, 1455], "빈 값이 0 이 됐거나 0 이 사라졌다");
  assert.deepEqual(rows.map((r) => r.display), ["25,531명", "0명", null, "1,455명"]);
  assert.equal(rows[2].sub, null);
  assert.equal(rows[0].sub, "값 있는 고객의 54.9%");
  assert.equal(binLabel({ lo_krw: null, hi_krw: 5 }), null);
  assert.equal(binLabel({ lo_krw: 0 }), null, "위 값이 없는 구간(키 없음)을 열린 구간으로 읽는다");
  for (const not of [{ status: "not_run", bins: histogram.bins }, { bins: histogram.bins }, null, undefined]) assert.deepEqual(binRows(not), [], "ok 가 아닌 분포를 그린다");
  assert.deepEqual(binRows({ status: "ok" }), []);
});
ok("clv screen: reads its own file through the loader, pins the run folder, says prediction, and computes nothing", () => {
  const page = codeOnly("../src/app/(sprint)/sprint/clv/page.tsx");
  const words = codeOnly("../src/lib/format/sprint-clv.ts");
  assert.ok(page.includes("const dir = pinSprintDir();") && page.includes('loadSprint("clv_distribution", dir)'), "고객 가치 화면이 한 실행 폴더에서 로더로 읽지 않는다");
  for (const [rel, code] of [["clv/page.tsx", page], ["sprint-clv.ts", words]]) {
    assert.ok(!/\?\?\s*0\b|\|\|\s*0\b|\bNumber\(|parseFloat\(|toFixed\(|toLocaleString\(/.test(code), `${rel} 에 0 채우기 · 화면 계산 패턴이 있다`);
    assert.ok(!/\.sort\(|\.reduce\(|Math\.(max|min|round)\(|\.filter\(/.test(code), `${rel} 가 순위 · 합계를 내거나 줄을 거른다`);
    assert.ok(!/<details|<[a-z][^>]*\stitle=/.test(code), `${rel} 가 값이나 사유를 접거나 툴팁에 둔다`);
  }
  assert.ok(page.includes('role="note"') && page.includes("예측값 · 가상 고객") && words.includes("실제 12개월 매출이 아닙니다"), "예측값이라는 고지가 늘 보이지 않는다");
  assert.ok(page.includes("a.customers?.n_without_clv") && page.includes("a.customers?.without_reason"), "값 없는 고객 수와 사유를 싣지 않는다");
  assert.ok(page.includes("<LabeledBars rows={bins}") && !/<polyline|<path|CurveChart/.test(page), "분포를 막대가 아닌 것으로 그린다");
  assert.ok(page.indexOf("상위 20% 고객이 예측 가치의 얼마를 차지하나") < page.indexOf("고객 가치 분포 (DB-006)"), "결론(상위 20% 의 몫)이 분포보다 뒤에 있다");
  assert.ok(page.includes("{CLV_COMMAND}") && CLV_COMMAND.startsWith("python -m src.decision.clv_distribution_report "), "파일이 없을 때 만드는 명령을 적지 않는다");
  const routes = readFileSync(new URL("../src/components/sprint/routes.ts", import.meta.url), "utf8");
  assert.ok(routes.includes('{ href: "/sprint/clv", label: "고객 가치", files: ["clv_distribution"] }'), "사이드바 경로 목록에 고객 가치 화면이 없다");
  const loader = readFileSync(new URL("../src/lib/artifacts/sprint.ts", import.meta.url), "utf8");
  assert.ok(/const RUN_FILES[\s\S]*?"clv_distribution",[\s\S]*?\]\);/.test(loader), "clv_distribution 이 run_id 대조 대상(RUN_FILES)이 아니다");
  assert.ok(!/clv_distribution\.json";?\s*$/m.test(loader.split("const MOCK")[0]), "고객 가치 분포에 목업을 묶었다 — 파일이 없으면 미생성이어야 한다");
});

/* ── Experiment lab (2026-12-06) ────────────────────────────────────────────
 * The lab is the one part of the dashboard that runs a command. These pin the three things that
 * could go wrong quietly: a browser value reaching a shell, a missing value drawn as a number, and
 * a gloss standing in for what the engine recorded. */
ok("lab words: strategy names follow the deck, the id is always printed, unknown ids are shown as written", () => {
  assert.equal(strategyPlain("S5"), "AI ④ + 예산 최적화");
  assert.equal(strategyTitle("S1"), "S1 · 기존 규칙");
  assert.equal(strategyTitle("RULE"), "RULE · 사용자 규칙");
  assert.equal(strategyTitle("S9"), "S9");
  assert.equal(strategyTitle(null), "전략 미표기");
  for (const v of ["constructor", "__proto__", "", 5, undefined]) assert.equal(strategyPlain(v), null, String(v));
  assert.equal(churnModelTitle("lstm"), "딥러닝(LSTM) — 이 세계의 과거로 학습");
  assert.equal(churnModelTitle("something"), "something");
  assert.equal(churnModelTitle(undefined), null);
});
ok("lab words: a custom rule is a sentence only when every value is there — never a half-filled one", () => {
  const rule = { min_days_since_last_purchase: 14, max_days_since_last_purchase: 60, min_lifetime_order_count: 1, action: "T2" };
  assert.equal(ruleSentence(rule), "마지막 구매 후 14~60일 · 누적 1회 이상 구매한 고객에게 T2(3,000원 쿠폰)");
  assert.equal(ruleSentence({ ...rule, action: "T9" }), "마지막 구매 후 14~60일 · 누적 1회 이상 구매한 고객에게 T9");
  for (const broken of [null, undefined, {}, { ...rule, min_days_since_last_purchase: "14" }, { ...rule, action: 3 }]) {
    assert.equal(ruleSentence(broken), null);
  }
  assert.equal(stepTitle({ index: 2, kind: "advance", applied: { id: "S5" } }), "적용해 진행 — S5 · AI ④ + 예산 최적화");
  assert.equal(stepTitle({ index: 2, kind: "advance", applied: { id: null } }), "처치 없이 진행");
  assert.equal(stepTitle({ index: 9, kind: "mystery" }), "알 수 없는 단계 · mystery");
});
ok("lab switch: on only where the dashboard listens on this machine, unless the deployment says otherwise", () => {
  // 설정이 없으면 이 기기에서만 여는 주소일 때만 켠다 — 컨테이너(0.0.0.0)에서 포트를 연 것만으로 엔진 실행 버튼이 열리지 않는다
  for (const host of [undefined, "", "127.0.0.1", "localhost", "::1", " 127.0.0.1 "]) {
    assert.equal(labEnabledFor({ AIROI_DASHBOARD_HOST: host }), true, `host=${host}`);
  }
  for (const host of ["0.0.0.0", "::", "192.168.0.10", "dashboard.internal"]) {
    assert.equal(labEnabledFor({ AIROI_DASHBOARD_HOST: host }), false, `host=${host}`);
  }
  // 명시한 값이 이긴다 — 0 은 켬, 그 밖의 비어 있지 않은 값은 끔
  assert.equal(labEnabledFor({ AIROI_DASHBOARD_HOST: "0.0.0.0", AIROI_LAB_DISABLE: "0" }), true);
  for (const flag of ["1", "true", "yes"]) {
    assert.equal(labEnabledFor({ AIROI_DASHBOARD_HOST: "127.0.0.1", AIROI_LAB_DISABLE: flag }), false, `flag=${flag}`);
  }
  assert.equal(labEnabledFor({ AIROI_DASHBOARD_HOST: "0.0.0.0", AIROI_LAB_DISABLE: " " }), false); // 빈 값은 설정이 아니다
  const run = codeOnly("../src/lib/lab/run.ts");
  assert.ok(run.includes("labEnabledFor(process.env)"), "실행기가 같은 판정을 쓰지 않는다");
});
ok("lab runner: arguments go to the engine as an argv array — nothing a browser sends reaches a shell", () => {
  const run = codeOnly("../src/lib/lab/run.ts");
  assert.ok(run.includes('spawn(python, ["-m", module, ...args]'), "엔진을 argv 배열로 띄우지 않는다");
  assert.ok(!/shell\s*:\s*true/.test(run) && !/\bexec(?:Sync)?\(/.test(run), "셸을 거쳐 실행한다");
  assert.ok(run.includes("AIROI_LAB_DISABLE") && run.includes('"application/json"'), "제어 끄기 · 같은 출처 JSON 검사가 없다");
  for (const rel of ["../src/app/api/lab/worlds/route.ts", "../src/app/api/lab/worlds/[world]/steps/route.ts", "../src/app/api/lab/worlds/[world]/agent/route.ts"]) {
    const route = codeOnly(rel);
    assert.ok(route.includes("refuseRequest(request)"), `${rel} 가 요청 검사를 건너뛴다`);
    assert.ok(!route.includes("child_process"), `${rel} 가 실행기를 거치지 않고 직접 실행한다`);
  }
  const steps = codeOnly("../src/app/api/lab/worlds/[world]/steps/route.ts");
  assert.ok(steps.includes("isWorldId(world)") && steps.includes("const ID = /^[A-Z0-9]{2,6}$/"), "세계 ID · 전략 ID 의 형식 검사가 없다");
});
ok("lab runner: exit code 0 is not an acceptance — a world command needs its own accepted record (#380 review 3rd round)", () => {
  const ID = "0123456789abcdef0123456789abcdef";
  // 리뷰의 반례 — 창구가 접수 기록 없이 종료 코드 0 으로 먼저 끝났다. 전에는 { ok: true } 였다.
  for (const record of [null, undefined, "", "ffffffffffffffffffffffffffffffff", 0, {}]) {
    assert.deepEqual(exitAnswer(0, true, record, ID, ""), { ok: false, status: 500, message: NO_ACCEPTED_RECORD }, `record=${String(record)}`);
  }
  assert.ok(NO_ACCEPTED_RECORD.includes("접수 기록을 남기지 않고 끝났습니다"));
  // 이 명령의 기록이 읽히면 접수다(빨리 끝난 명령 — 끝 상태의 기록이어도 같은 job_id 면 그 명령의 기록이다)
  assert.deepEqual(exitAnswer(0, true, ID, ID, ""), { ok: true });
  // 접수 기록을 쓰지 않는 명령(에이전트)은 종료 코드로 답한다
  assert.deepEqual(exitAnswer(0, false, null, ID, ""), { ok: true });
  // 0 이 아닌 종료는 그대로 — 거절(2 · 3)은 400, 나머지는 500, 문장은 엔진의 마지막 줄
  assert.deepEqual(exitAnswer(2, true, ID, ID, "실행하지 않았다: 다른 명령이 돌고 있다"), { ok: false, status: 400, message: "실행하지 않았다: 다른 명령이 돌고 있다" });
  assert.deepEqual(exitAnswer(3, false, null, ID, "거절"), { ok: false, status: 400, message: "거절" });
  assert.deepEqual(exitAnswer(1, true, ID, ID, ""), { ok: false, status: 500, message: "엔진이 종료 코드 1 로 끝났습니다" });
  assert.deepEqual(exitAnswer(null, true, ID, ID, ""), { ok: false, status: 500, message: "엔진이 종료 코드 null 로 끝났습니다" });
  // 실행기가 종료 분기에서 이 규칙을 쓴다 — 종료 뒤에 접수 기록을 다시 읽어 넘기고, 종료 코드만 보고 성공으로 답하는 줄이 없다
  const run = codeOnly("../src/lib/lab/run.ts");
  assert.ok(/const ended = async \(code: number \| null\): Promise<StartResult> => \{[\s\S]*?await loadJob\(worldId\);[\s\S]*?exitAnswer\(code, true, job\.kind === "ok" \? job\.record\.job_id : null, jobId/.test(run),
    "종료 뒤에 이 명령의 접수 기록을 다시 읽지 않는다");
  assert.ok(run.includes("void ended(code).then(finish"), "종료 분기가 접수 기록 확인을 거치지 않는다");
  assert.ok(!/code === 0\s*\?\s*\{ ok: true \}/.test(run), "종료 코드 0 만 보고 성공으로 답한다");
});
ok("lab runner: the front desk is what gets started, and environment paths are read from the dashboard folder", () => {
  const run = codeOnly("../src/lib/lab/run.ts");
  // 접수 기록을 먼저 쓰는 창구를 띄운다 — 엔진을 바로 띄우면 불러오다 죽은 요청이 「시작됨」으로 돌아가고 기록은 없다
  assert.ok(run.includes('return start("src.orchestration.lab_launch", args, worldId);'), "엔진을 접수 창구 없이 바로 띄운다");
  // 「접수됨」은 이 명령의 접수 기록(같은 job_id)이 읽힐 때만 답한다 — 정해진 시간이 지났다고 성공으로 답하지 않는다
  assert.ok(run.includes("AIROI_LAB_JOB_ID: jobId") && run.includes('job.kind === "ok" && job.record.job_id === jobId'), "접수 기록을 확인하지 않고 접수됐다고 답한다");
  assert.ok(run.includes("접수 기록이 준비되지 않았습니다"), "접수 기록이 끝내 안 생긴 경우의 사유가 없다");
  assert.ok(/worldId === null\) \{\s*handles\.timer = setTimeout/.test(run), "접수 기록이 없는 명령(에이전트) 말고도 시간만 보고 답한다");
  assert.ok(run.includes("resolvePython(process.env.AIROI_PYTHON, process.cwd())") && run.includes("resolveFolder(process.env.AIROI_LAB_MODELS, process.cwd())"),
    "환경 변수의 상대 경로를 대시보드 폴더 기준으로 풀지 않는다");
  // 문서의 예: cd dashboard && AIROI_PYTHON=../.venv/bin/python AIROI_LAB_MODELS=../models/RUN npm run dev — 엔진은 저장소 루트에서 돈다
  assert.equal(resolvePython("../.venv/bin/python", "/repo/dashboard"), "/repo/.venv/bin/python");
  assert.equal(resolvePython("./py", "/repo/dashboard"), "/repo/dashboard/py");
  assert.equal(resolvePython("/usr/bin/python3", "/repo/dashboard"), "/usr/bin/python3");
  for (const bare of ["python3", " python3.12 "]) assert.equal(resolvePython(bare, "/repo/dashboard"), bare.trim()); // 이름만이면 PATH 에 맡긴다
  for (const unset of [undefined, "", "  "]) assert.equal(resolvePython(unset, "/repo/dashboard"), "python3");
  assert.equal(resolveFolder("../models/SP-1", "/repo/dashboard"), "/repo/models/SP-1");
  assert.equal(resolveFolder("/data/models/SP-1", "/repo/dashboard"), "/data/models/SP-1");
  for (const unset of [undefined, "", "  "]) assert.equal(resolveFolder(unset, "/repo/dashboard"), null);
});
ok("lab job: a request that was accepted always has something to show — waiting, refused, or failed with how far it got", () => {
  assert.equal(jobNotice(null), null);
  assert.equal(jobNotice({ status: "done" }), null);
  assert.equal(jobActive({ status: "starting" }) && jobActive({ status: "running" }), true);
  for (const idle of [null, undefined, { status: "done" }, { status: "failed" }, { status: "refused" }, {}]) assert.equal(jobActive(idle), false);

  const starting = jobNotice({ status: "starting", command: "create" });
  assert.equal(starting.tone, "starting");
  assert.match(starting.title, /시작 대기/);
  assert.ok(starting.lines.some((l) => l.includes("AIROI_PYTHON")), "오래 대기할 때 볼 곳을 말하지 않는다");

  // 거절은 실패가 아니다 — 아무것도 실행되지 않았다
  const refused = jobNotice({ status: "refused", error: "비교 기간은 7 ~ 180 일 사이로 고른다" });
  assert.equal(refused.tone, "refused");
  assert.equal(refused.lines[0], "비교 기간은 7 ~ 180 일 사이로 고른다");

  // 일정이 앞 구간을 남기고 실패 — 「그대로」라고 말하지 않고 끝난 구간 · 시각 · 멈춘 자리를 말한다
  const schedule = jobNotice({
    status: "failed", command: "schedule", error: "RuntimeError: 시험",
    progress: { kind: "schedule", total: 3, completed: 1, completed_until: "2025-12-09T00:00:00+09:00", steps_recorded: [2], current: { number: 2, days: 60, strategy: "S1" } },
  });
  assert.equal(schedule.lines[0], "RuntimeError: 시험");
  assert.ok(schedule.lines.includes("일정 3구간 중 1구간까지는 끝나 단계로 남았습니다 — 세계의 시각은 2025-12-09 입니다."), schedule.lines.join(" | "));
  assert.ok(schedule.lines.includes("2번째 구간(60일 · S1 · 기존 규칙)에서 멈췄습니다. 그 뒤 구간은 실행되지 않았습니다."), schedule.lines.join(" | "));
  assert.ok(!schedule.lines.join(" ").includes("그대로"), "앞 구간이 기록됐는데 그대로라고 말한다");
  const none = jobNotice({ status: "failed", progress: { kind: "schedule", total: 2, completed: 0, current: { number: 1, days: 30, strategy: null } } });
  assert.ok(none.lines.includes("일정 2구간 중 끝난 구간이 없습니다 — 단계는 늘지 않았습니다."));
  assert.ok(none.lines.some((l) => l.startsWith("1번째 구간(30일 · 처치 없이)")));

  // 비교가 도중에 실패 — 기록에 남지 않았고, 이번 시도의 분기를 지웠고, 같은 조건으로 다시 할 수 있다
  const compare = jobNotice({
    status: "failed", command: "compare", error: "RuntimeError: 시험",
    progress: { kind: "compare", strategies: ["S0", "S1", "S5"], done: ["S0"], current: "S1", recorded: false, cleanup: { removed: 2, not_removed: [] } },
  });
  assert.ok(compare.lines.includes("끝난 전략: S0 · 멈춘 자리: S1"));
  assert.ok(compare.lines.includes("이번 시도가 만든 분기 2개는 지웠습니다."));
  assert.ok(compare.lines.includes("같은 조건으로 다시 실행할 수 있습니다."));
  const early = jobNotice({ status: "failed", progress: { kind: "compare", done: [], current: null, recorded: false, cleanup: { removed: 0, not_removed: [] } } });
  assert.ok(early.lines.includes("끝난 전략: 없음 · 멈춘 자리: 전략을 가르기 전(예측 준비)"));
  assert.ok(early.lines.includes("분기를 만들기 전에 멈췄습니다 — 지울 것이 없습니다."));
  // 기록에 없는 것은 지어내지 않는다
  const bare = jobNotice({ status: "failed" });
  assert.deepEqual(bare.lines, ["사유가 기록되지 않았습니다", "이 명령은 단계로 남지 않았습니다. 조건을 바꿔 다시 실행할 수 있습니다."]);

  const views = codeOnly("../src/components/lab/views.tsx");
  assert.ok(views.includes("const notice = jobNotice(job, world, held);"), "진행 배너가 같은 문구 함수를 쓰지 않는다");
  assert.ok(!views.includes("실패 전 상태 그대로"), "실패 배너가 기록을 보지 않고 「그대로」라고 말한다");
  const page = codeOnly("../src/app/(lab)/lab/[world]/page.tsx");
  assert.ok(page.includes('if (jobLoad.kind !== "ok") notFound();') && page.includes("<JobBanner job={pending} />"), "세계 기록이 아직 없을 때 접수 기록을 보이지 않는다");
  assert.ok(page.includes("const running = jobActive(job) || world.status"), "시작 대기 중에는 화면을 다시 읽지 않는다");
});
ok("lab conditions: 「이걸로 진행」 runs with the comparison's own conditions, read back from its record", () => {
  // 리뷰의 반례 — LSTM · 35,000원 · T2 · 사용자 규칙(18~54일 / 1회 / T2). 전에는 저장 모델 · C_rule · 전체 처치 · 기본 규칙으로 돌아갔다
  const rule = { min_days_since_last_purchase: 18, max_days_since_last_purchase: 54, min_lifetime_order_count: 1, action: "T2" };
  const step = {
    index: 3, kind: "compare", at: "2025-11-09T00:00:00+09:00", days: 30,
    conditions: { strategies: ["S0", "RULE"], arms: ["T2"], rule, churn_model: "lstm", budget: { mode: "explicit", krw: 35000, planning_krw: 35000 } },
  };
  const same = restoreConditions(step, "2025-11-09T00:00:00+09:00");
  assert.deepEqual(
    { i: same.stepIndex, d: same.days, b: same.budgetKrw, a: same.arms, m: same.churnModel, r: same.rule, moved: same.moved },
    { i: 3, d: 30, b: 35000, a: ["T2"], m: "lstm", r: { lo: 18, hi: 54, orders: 1, action: "T2" }, moved: null },
  );
  assert.ok(same.lines.some((l) => l.includes("딥러닝(LSTM)")) && same.lines.some((l) => l.includes("직접 입력")) && same.lines.some((l) => l.includes("18~54일")));
  // 비교 뒤로 세계가 진행됐으면 그 사실을 말한다 — 예전 카드는 지금의 세계에 적용된다
  const later = restoreConditions(step, "2026-01-08T00:00:00+09:00");
  assert.match(later.moved, /2025-11-09 시점의 것이고, 세계는 그 뒤 2026-01-08 까지 진행됐습니다/);
  assert.match(later.moved, /지금 시점의 예측으로 다시 정하므로/);
  // 예산이 기존 규칙의 비용이었으면 금액을 옮기지 않는다(진행하는 시점에 다시 계산된다)
  const cRule = restoreConditions({ ...step, conditions: { ...step.conditions, rule: null, budget: { mode: "c_rule", krw: null, planning_krw: 5553900 } } }, step.at);
  assert.equal(cRule.budgetKrw, null);
  assert.equal(cRule.rule, null);
  assert.ok(cRule.lines.some((l) => l.includes("진행하는 시점에 다시 계산")) && cRule.lines.includes("사용자 규칙 — 쓰지 않음"));
  // 비교 단계가 아니거나 조건 기록이 없으면 불러올 것이 없다 — 기본값으로 채워 「불러왔다」고 하지 않는다
  for (const none of [null, undefined, { index: 1, kind: "advance", conditions: step.conditions }, { index: 1, kind: "compare" }]) {
    assert.equal(restoreConditions(none, step.at), null);
  }
  const views = codeOnly("../src/components/lab/views.tsx");
  assert.ok(views.includes("&from=${step.index}#next"), "「이걸로 진행」 링크가 어느 비교에서 왔는지 싣지 않는다");
  const page = codeOnly("../src/app/(lab)/lab/[world]/page.tsx");
  assert.ok(page.includes("restoreConditions(steps.find((s) => s.index === index), worldNow)"), "조건을 단계 기록에서 다시 읽지 않는다");
  const controls = codeOnly("../src/components/lab/controls.tsx");
  assert.ok(controls.includes("restored.lines.map(") && controls.includes("restored.moved === null ? null"), "불러온 조건 · 시점 차이를 제출 전에 보이지 않는다");
});
ok("lab compare: the two experiments' churn models are a condition row, and each row's shown value and compared value are one entry", () => {
  const page = codeOnly("../src/app/(lab)/lab/compare/page.tsx");
  for (const label of ["이탈 예측 모델", "모델 버전", "모델을 학습한 기록"]) assert.ok(page.includes(`label: "${label}"`), `나란히 보기에 「${label}」 줄이 없다`);
  assert.ok(page.includes("s.step.models?.trained_run"), "모델의 학습 기록을 그 단계가 실제로 불러온 묶음에서 읽지 않는다");
  assert.ok(page.includes("s.step.prediction?.churn?.model ?? s.step.conditions?.churn_model"), "모델을 예측 기록에서 읽지 않는다");
  assert.ok(page.includes("conditions.map(({ label, cell, key })") && !page.includes("function conditionKey("), "조건 줄과 「같은가」의 값이 따로 놓여 있다");
});
ok("lab screens: a value is drawn only when its status is ok, and no missing value becomes a number", () => {
  const views = codeOnly("../src/components/lab/views.tsx");
  assert.ok(views.includes('m.status === "ok" && isNum(m.value) ? m.value : null'), "값의 status 를 보지 않고 그린다");
  for (const rel of ["../src/components/lab/views.tsx", "../src/components/lab/controls.tsx", "../src/app/(lab)/lab/page.tsx", "../src/app/(lab)/lab/[world]/page.tsx", "../src/app/(lab)/lab/compare/page.tsx", "../src/lib/artifacts/lab.ts"]) {
    const code = codeOnly(rel);
    assert.ok(!/\?\?\s*0\b|\|\|\s*0\b|\bNumber\(|parseFloat\(|toFixed\(|toLocaleString\(/.test(code), `${rel} 에 0 채우기 · 화면 계산 패턴이 있다`);
  }
  assert.ok(views.includes("탐색 실행") && views.includes("봉인한 최종 평가"), "탐색 실행 고지가 화면 머리에 없다");
  const page = codeOnly("../src/app/(lab)/lab/[world]/page.tsx");
  assert.ok(page.includes("[...steps].reverse()"), "단계 순서를 기록의 순서에서 뒤집는 것 말고 다르게 바꾼다");
});
ok("lab reader: only plain world ids are opened, through the artifact whitelist", () => {
  const reader = codeOnly("../src/lib/artifacts/lab.ts");
  assert.ok(reader.includes("resolveArtifactPath(") && reader.includes("/^[A-Za-z0-9-]{1,64}$/"), "세계 기록을 화이트리스트 · ID 검사 없이 읽는다");
  assert.ok(!reader.includes("data/"), "화면이 시뮬레이터 출력 폴더를 읽는다");
});

/* ── Automatic experiment (2026-12-06) ──────────────────────────────────────
 * One click runs the standard portfolio; the engine writes a verdict by a rule fixed beforehand and the screen
 * shows it first. These pin what must not drift: the strongest word is 「적용 후보」, a decision belongs to the
 * present time only, the screens add no number of their own, and the agent is asked unprompted only with a key. */
ok("auto verdict: the strongest word is 적용 후보 — never 권장 — and an unknown verdict is 판정하지 못함", () => {
  assert.deepEqual(verdictWords({ verdict: "candidate" }), { state: "provisional", title: "적용 후보 — 확인 네 가지 통과", action: "이 방법으로 진행" });
  assert.equal(verdictWords({ verdict: "keep_rule" }).action, "기존 규칙으로 진행");
  assert.equal(verdictWords({ verdict: "review" }).state, "gap");
  for (const odd of [null, undefined, {}, { verdict: "recommended" }, { verdict: "ok" }]) {
    assert.deepEqual(verdictWords(odd), { state: "not_run", title: "판정하지 못함", action: "진행" });
  }
  for (const v of ["candidate", "keep_rule", "review", "not_run"]) {
    const w = verdictWords({ verdict: v });
    assert.ok(!/권장|추천|확정|입증/.test(`${w.title} ${w.action}`), `${v} 의 문구가 한 번 돌린 결과를 권장으로 부른다`);
    assert.notEqual(w.state, "ok", `${v} 를 통과(ok) 칩으로 그린다`);
  }
});
ok("auto decision: only the latest automatic experiment of the present time waits for a decision", () => {
  const now = "2025-12-21T00:00:00+09:00";
  const explore = (index, at) => ({ index, kind: "explore", at });
  assert.equal(pendingDecision([{ index: 0, kind: "create" }, explore(1, now)], now)?.index, 1);
  assert.equal(pendingDecision([explore(1, "2025-11-09T00:00:00+09:00"), { index: 2, kind: "advance" }, explore(3, now)], now)?.index, 3);
  assert.equal(pendingDecision([explore(1, now), { index: 2, kind: "advance" }], now), null, "진행한 뒤에도 이전 실험이 결정을 기다린다");
  assert.equal(pendingDecision([explore(1, "2025-11-09T00:00:00+09:00")], now), null, "세계의 시각과 다른 실험이 결정을 기다린다");
  assert.equal(pendingDecision([explore(1, now), { index: 2, kind: "compare", at: now }], now)?.index, 1, "직접 실험 하나가 결정을 지운다");
  for (const odd of [null, undefined, []]) assert.equal(pendingDecision(odd, now), null);
  assert.equal(pendingDecision([explore(1, now)], null), null);
  assert.equal(isComparison({ kind: "explore" }), true);
  assert.equal(isComparison({ kind: "compare" }), true);
  assert.equal(isComparison({ kind: "advance" }), false);
  assert.equal(isComparison(null), false);
  assert.equal(stepTitle({ kind: "explore" }).includes("자동"), true, "자동 실험 단계의 이름에 「자동」이 없다");
});
ok("auto words: phases and short strategy lines come from fixed tables, unknown ones are said to be unknown", () => {
  assert.equal(phaseWord("running"), "진행 중");
  assert.equal(phaseWord("done"), "끝남");
  for (const odd of ["toString", "", null, 3]) assert.equal(phaseWord(odd), "상태 미표기");
  for (const id of ["S0", "S1", "S2", "S3", "S4", "S5", "S6"]) assert.ok((strategyShort(id) ?? "").length > 0, `${id} 의 한 줄 설명이 없다`);
  for (const odd of ["S9", "toString", "__proto__", null]) assert.equal(strategyShort(odd), null);
  assert.ok(strategyShort("S5").includes("근사"), "S5 를 최적이라고만 부른다");
});
ok("auto screens: every number is the engine's — no ranking, no arithmetic, no zero-filling on screen", () => {
  const auto = codeOnly("../src/components/lab/auto.tsx");
  assert.ok(auto.includes('m.status === "ok" && isNum(m.value) ? m.value : null'), "값의 status 를 보지 않고 그린다");
  assert.ok(!/\.sort\(|\.reduce\(|Math\.(max|min)\(/.test(auto), "화면이 순위를 매기거나 합계를 낸다");
  assert.ok(auto.includes("step.decision") && auto.includes("decision?.pick") && auto.includes("decision?.cautions"), "판정 · 주의를 기록에서 읽지 않는다");
  assert.ok(auto.includes("b.definitions?.conversion_rate") && auto.includes("b.definitions?.return_per_won"), "예산 표의 정의를 기록에서 읽지 않는다");
  assert.ok(auto.includes("중간 결과로 먼저 판단하지 않기"), "진행 중 순위를 감춘 이유가 화면에 없다");
  for (const rel of ["../src/components/lab/auto.tsx", "../src/app/(lab)/lab/page.tsx"]) {
    const code = codeOnly(rel);
    assert.ok(!/\?\?\s*0\b|\|\|\s*0\b|\bNumber\(|parseFloat\(|toFixed\(|toLocaleString\(/.test(code), `${rel} 에 0 채우기 · 화면 계산 패턴이 있다`);
  }
  const page = codeOnly("../src/app/(lab)/lab/[world]/page.tsx");
  assert.ok(page.includes("pendingDecision(steps, world.timeline?.now)"), "결정 대기를 세계의 시각과 견주지 않는다");
  assert.ok(page.includes("<DecisionHero") && page.indexOf("<DecisionHero") < page.indexOf("<BudgetScenarios"), "결론이 세부보다 뒤에 있다");
  const home = codeOnly("../src/app/(lab)/lab/page.tsx");
  assert.ok(home.includes("<AutoStartForm") && home.indexOf("<AutoStartForm") < home.indexOf("<CreateWorldForm"), "직접 만들기가 자동 실험보다 앞에 있다");
});
ok("auto decision card: answer, the seven ways, the four checks, one button and the cautions sit in one card", () => {
  const auto = codeOnly("../src/components/lab/auto.tsx");
  const hero = auto.slice(auto.indexOf("export function DecisionHero"), auto.indexOf("export function BudgetScenarios"));
  const order = ["{headline}", "<LabeledBars", "<CheckCell", "<DecideButton", "decision?.cautions", "다른 방법으로 진행하기"].map((mark) => hero.indexOf(mark));
  assert.ok(order.every((at) => at >= 0), "결정 카드에 결론 · 일곱 방법 · 확인 · 버튼 · 주의 · 다른 방법 중 빠진 것이 있다");
  assert.deepEqual(order, [...order].sort((x, y) => x - y), "결정 카드의 순서가 결론 → 비교 → 근거 → 버튼 → 주의가 아니다");
  // 주의 문장은 접지 않는다 — 버튼 바로 아래에 늘 보인다(접는 것은 「다른 방법」과 「규칙 전문」뿐)
  const noteAt = hero.indexOf('role="note"');
  const cautions = hero.slice(noteAt, hero.indexOf("</ul>", noteAt));
  assert.ok(cautions.includes("decision?.cautions"), "주의 문장을 기록에서 읽어 버튼 아래에 두지 않는다");
  assert.ok(hero.lastIndexOf("<details", noteAt) < hero.lastIndexOf("</details>", noteAt) || hero.lastIndexOf("<details", noteAt) === -1, "주의 문장을 접어 두었다");
  assert.ok(hero.includes("strategyWho(pick)") && hero.includes("fmtInt(row?.n_targeted)"), "머리 문장이 「누구에게」에 답하지 않는다");
  assert.ok(hero.includes("mark: r.id === pick ? verdictMark(decision) : null") && hero.includes("highlight: r.id === pick"), "고른 줄을 판정의 말로 표시하지 않는다");
  assert.ok(!/권장|추천|권고/.test(auto), "화면이 한 번 돌린 결과를 권장 · 권고로 부른다");
  // 결손을 접지 않는다(DG-11): 예산 세부 표는 값이 빠진 칸이 있으면 열려 있다
  assert.ok(auto.includes("open={rows.some(lacking)}"), "예산 세부 표가 빠진 값을 접어 둔 채로 숨길 수 있다");
});
ok("auto words: the picked row carries the verdict's word, and the headline's who-phrase comes from a fixed table", () => {
  assert.equal(verdictMark({ verdict: "candidate" }), "적용 후보");
  assert.equal(verdictMark({ verdict: "review" }), "검토 필요");
  assert.equal(verdictMark({ verdict: "keep_rule" }), "기존 규칙 유지");
  for (const odd of [null, undefined, {}, { verdict: "recommended" }]) assert.equal(verdictMark(odd), "판정하지 못함");
  for (const id of ["S1", "S2", "S3", "S4", "S5", "S6"]) assert.ok((strategyWho(id) ?? "").endsWith("고객"), `${id} 의 「누구에게」 문구가 없다`);
  for (const odd of ["S0", "S9", "RULE", "toString", null]) assert.equal(strategyWho(odd), null);
  assert.equal(autoEstimate(20000), "이 규모는 한 번 잰 값으로 약 27분 걸렸습니다(참고 실측)");
  assert.ok(!autoEstimate(5000).includes("보통"), "한 번 잰 시간을 「보통」이라고 적는다(#383 재리뷰)");
  for (const odd of [1000, 20001, "20000", null]) assert.equal(autoEstimate(odd), null, "재지 않은 규모의 시간을 적는다");
  assert.deepEqual(AUTO_SIZES.map((x) => x.customers), [2000, 5000, 20000]);
});
ok("auto ledger: the running total is the engine's — the screen shows it with the engine's own caveat and adds nothing", () => {
  const auto = codeOnly("../src/components/lab/auto.tsx");
  const strip = auto.slice(auto.indexOf("export function LedgerStrip"), auto.indexOf("export function DecisionLogLine"));
  assert.ok(strip.includes("ledger.totals?.vs_rule") && strip.includes("ledger.totals?.vs_no_action"), "합계를 장부에서 읽지 않는다");
  assert.ok(strip.includes("ledger.basis"), "합계가 무엇인지(무엇이 아닌지) 적은 엔진의 문장을 보이지 않는다");
  assert.ok(!/\+\s*okValue|\.reduce\(/.test(strip), "화면이 결정들의 값을 스스로 더한다");
  assert.ok(auto.includes("realized?.matches_experiment === true") && auto.includes("realized?.matches_experiment === false"), "적용 뒤 값이 실험과 같았는지 · 달랐는지를 가려 보이지 않는다");
  assert.ok(auto.includes('<StateChip state="violation" label="적용 결과가 실험에서 잰 값과 다름" />'), "적용 결과가 실험과 다를 때 눈에 띄게 표시하지 않는다");
  const page = codeOnly("../src/app/(lab)/lab/[world]/page.tsx");
  assert.ok(page.includes("<LedgerStrip ledger={world.ledger}"), "세계 화면이 장부를 보이지 않는다");
});
ok("auto failure: an applied decision is never reported as lost when only the next experiment failed (#381)", () => {
  const applied = { step: 4, strategy: "S3", at: "2026-01-01T00:00:00+09:00", end: "2026-02-12T00:00:00+09:00", days: 42 };
  const n = jobNotice({ status: "failed", error: "모델 묶음을 읽지 못했다", progress: { kind: "auto", command: "cycle", applied, next_experiment: "started", cleanup: { removed: 3 } } });
  assert.equal(n.title, "적용은 끝났고, 다음 자동 실험이 실패했습니다");
  const text = n.lines.join("\n");
  assert.ok(text.includes("단계 4 로 남았습니다") && text.includes("2026-02-12") && text.includes("모델 묶음을 읽지 못했다"), text);
  assert.ok(text.includes("적용을 다시 할 필요는 없습니다"), "적용을 다시 해야 하는지 말하지 않는다");
  assert.ok(!text.includes("단계로 남지 않았습니다") && !text.includes("기록에 남지 않았"), "저장된 적용을 남지 않았다고 말한다");
  const lost = jobNotice({ status: "failed", error: "x", progress: { kind: "auto", command: "explore", cleanup: { removed: 2 } } });
  assert.equal(lost.title, "자동 실험이 실패했습니다");
  assert.ok(lost.lines.join("\n").includes("세계의 시간도 그대로"), "적용이 없던 실패에서 세계가 그대로임을 말하지 않는다");
  const nothing = jobNotice({ status: "failed", error: "x", progress: { kind: "auto", command: "cycle", applied: { strategy: "S3" } } });
  assert.notEqual(nothing.title, "적용은 끝났고, 다음 자동 실험이 실패했습니다", "단계 번호가 없는 적용 기록을 끝난 적용으로 읽는다");
});
ok("auto failure: applied, not applied and unconfirmed are three different sentences, each from its own proof (#381)", () => {
  const APPLIED = "적용은 끝났고, 다음 자동 실험이 실패했습니다";
  const NOT_APPLIED = "적용하지 못했습니다";
  const UNKNOWN = "적용이 저장됐는지 확인하지 못했습니다";
  const cycle = (progress, extra = {}) => ({ status: "failed", error: "세계 기록을 읽지 못했다", job_id: "job-1", command: "cycle", args: { from_step: 3, strategy: "S3" }, progress: { kind: "auto", command: "cycle", ...progress }, ...extra });
  const said = (n) => n.lines.join("\n");

  // ① 재리뷰 반례 — 단계는 저장됐는데 그 뒤 읽기가 실패해 엔진의 메모(progress.applied)가 없다. 세계 기록에 이 명령의 단계가 있으면 적용이다.
  const world = { steps: [{ index: 3, kind: "explore" }, { index: 4, kind: "advance", job_id: "job-1", at: "2026-01-01T00:00:00+09:00", end: "2026-01-08T00:00:00+09:00", applied: { id: "S3" } }] };
  const found = jobNotice(cycle({ next_experiment: "started" }), world);
  assert.equal(found.title, APPLIED);
  assert.ok(said(found).includes("단계 4 로 남았습니다") && said(found).includes("2026-01-08"), said(found));
  assert.ok(!said(found).includes("세계의 시간도 그대로") && !said(found).includes("다시 실행할 수 있습니다"), "저장된 적용을 두고 세계가 그대로라고 말한다");
  // 엔진이 닫으면서 찾아 적은 경우(세계 기록 없이도)
  const closed = jobNotice(cycle({ next_experiment: "started", apply_state: { state: "applied", reason: null, step: 4, at: "2026-01-01T00:00:00+09:00", end: "2026-01-08T00:00:00+09:00" } }));
  assert.equal(closed.title, APPLIED);
  assert.ok(said(closed).includes("단계 4 로 남았습니다"), said(closed));
  // 다른 명령이 만든 단계는 근거가 아니다
  const others = jobNotice(cycle({}), { steps: [{ index: 4, kind: "advance", job_id: "job-9" }, { index: 5, kind: "explore", job_id: "job-1" }] });
  assert.equal(others.title, UNKNOWN, "다른 명령의 단계나 진행 단계가 아닌 것을 적용의 근거로 읽는다");

  // ② 적용 전에 멈췄다고 엔진이 적었을 때만 「세계의 시간도 그대로」
  const before = jobNotice(cycle({ apply_state: { state: "not_applied", reason: null } }), { steps: [{ index: 3, kind: "explore" }] });
  assert.equal(before.title, NOT_APPLIED);
  assert.ok(said(before).includes("세계의 시간도 그대로입니다") && said(before).includes("다시 실행할 수 있습니다"), said(before));

  // ③ 근거가 없으면 확인하지 못했다고 말한다 — 엔진이 unknown 이라 적었거나, 아무 기록도 남기지 못하고 끝났거나
  const reason = "본선에 적용 · 진행을 시작한 뒤 세계 기록을 저장하기 전에 멈췄다";
  for (const n of [jobNotice(cycle({ apply_state: { state: "unknown", reason } }), { steps: [] }), jobNotice(cycle({})), jobNotice(cycle({}), null)]) {
    assert.equal(n.title, UNKNOWN);
    assert.ok(!said(n).includes("세계의 시간도 그대로입니다"), "확인하지 못한 적용을 두고 세계가 그대로라고 말한다");
    assert.ok(!said(n).includes("다시 실행할 수 있습니다"), "확인하지 못했는데 다시 실행을 권한다");
    assert.ok(said(n).includes("같은 결정을 바로 다시 누르지 않습니다") && said(n).includes("마지막 단계와 시각을 확인"), said(n));
  }
  assert.ok(said(jobNotice(cycle({ apply_state: { state: "unknown", reason } }))).includes(reason), "엔진이 적은 사유를 보이지 않는다");

  // 세 제목은 서로 다르고, 결정을 적용하지 않는 명령(자동 실험만)은 이 갈래에 들지 않는다
  assert.equal(new Set([APPLIED, NOT_APPLIED, UNKNOWN]).size, 3);
  const exploreOnly = jobNotice({ status: "failed", error: "x", job_id: "job-1", command: "explore", progress: { kind: "auto", command: "explore" } });
  assert.equal(exploreOnly.title, "자동 실험이 실패했습니다");
  // 거절은 실패가 아니다 — 아무것도 실행되지 않았다
  assert.equal(jobNotice({ status: "refused", error: "x", command: "cycle", progress: { kind: "auto", command: "cycle", apply_state: { state: "not_applied" } } }).title, "실행하지 않았습니다");

  const views = codeOnly("../src/components/lab/views.tsx");
  assert.ok(views.includes("const notice = jobNotice(job, world, held);"), "실패 배너가 세계 기록을 넘기지 않는다");
  const page = codeOnly("../src/app/(lab)/lab/[world]/page.tsx");
  assert.ok(page.includes("<JobBanner job={job} world={world} held={hold !== null} />"), "세계 화면이 실패 배너에 세계 기록을 넘기지 않는다");
});
ok("auto failure: a stop before the next experiment began is not called an experiment failure (#381 P3)", () => {
  const applied = { step: 4, strategy: "S3", at: "2026-01-01T00:00:00+09:00", end: "2026-01-08T00:00:00+09:00", days: 7 };
  const base = { status: "failed", error: "OSError: 진행 기록을 쓰지 못했다", job_id: "job-1", command: "cycle" };
  const said = (n) => n.lines.join("\n");
  // 리뷰 반례 — 적용 · 결정 · 장부는 저장됐고 진행 기록 쓰기만 실패했다. 다음 실험에는 들어가지 않았다(표시가 없다).
  const before = jobNotice({ ...base, progress: { kind: "auto", command: "cycle", applied, apply_state: { state: "applied", step: 4 }, phases: [{ key: "apply", status: "running" }, { key: "predict", status: "pending" }] } });
  assert.equal(before.title, "적용은 끝났고, 다음 자동 실험은 시작하지 못했습니다");
  assert.ok(said(before).includes("단계 4 로 남았습니다"), "저장된 적용을 말하지 않는다");
  assert.ok(said(before).includes("다음 자동 실험에 들어가기 전에 멈췄습니다") && said(before).includes("진행 기록을 쓰지 못했다"), "실제로 실패한 것을 말하지 않는다");
  assert.ok(!said(before).includes("자동 실험이 실패했습니다"), "시작하지 않은 실험을 실패했다고 말한다");
  assert.ok(said(before).includes("적용을 다시 할 필요는 없습니다"), "적용을 다시 해야 하는지 말하지 않는다");
  // 다음 실험에 들어간 뒤의 실패 — 엔진의 표시가 있다
  const after = jobNotice({ ...base, error: "모델 묶음을 읽지 못했다", progress: { kind: "auto", command: "cycle", applied, next_experiment: "started" } });
  assert.equal(after.title, "적용은 끝났고, 다음 자동 실험이 실패했습니다");
  assert.ok(said(after).includes("그 뒤의 자동 실험이 실패했습니다: 모델 묶음을 읽지 못했다"), said(after));
  // 표시가 생기기 전의 기록은 단계 판으로 읽는다 — 실험 단계가 「대기」를 벗어났으면 시작한 것이다
  const old = jobNotice({ ...base, progress: { kind: "auto", command: "cycle", applied, phases: [{ key: "apply", status: "done" }, { key: "predict", status: "done" }, { key: "branches", status: "running" }] } });
  assert.equal(old.title, "적용은 끝났고, 다음 자동 실험이 실패했습니다");
  assert.notEqual(before.title, after.title);
  const words = codeOnly("../src/lib/format/lab.ts");
  assert.ok(words.includes('job.progress?.next_experiment === "started"'), "다음 실험 시작 여부를 엔진의 표시에서 읽지 않는다");
});
ok("hold: an unconfirmed application locks the buttons that change the main line, and the reason is always on screen (#381 P2)", () => {
  assert.equal(holdNotice(null), null);
  assert.equal(holdNotice(undefined), null);
  const by = { job_id: "job-1", command: "cycle", args: { from_step: 3, strategy: "S3" } };
  const said = (w) => w.lines.join("\n");
  // ① 대조하지 못한 보류 — 본선 확인이 풀 수 있다
  const unknown = holdNotice({ status: "held", created_at: "2026-01-08T10:00:00+09:00", by, reason: "본선에 적용 · 진행을 시작한 뒤 세계 기록을 저장하기 전에 멈췄다 — 본선에 실행 기록이 없어 대조하지 못했다", main_line: { state: "unknown", reason: "본선에 실행 기록이 없어 대조하지 못했다", checked_at: "2026-01-08T10:00:01+09:00" } });
  assert.equal(unknown.unusable, false);
  assert.ok(unknown.title.startsWith("진행을 보류했습니다"), unknown.title);
  assert.ok(said(unknown).includes("세계 기록을 저장하기 전에 멈췄다"), "엔진이 적은 보류 사유를 보이지 않는다");
  assert.ok(said(unknown).includes("단계 3 의 자동 실험") && said(unknown).includes("cycle"), "어느 결정을 적용하던 명령인지 말하지 않는다");
  assert.ok(said(unknown).includes("결정 · 진행 버튼을 잠갔습니다") && said(unknown).includes("보류가 풀리고 다시 진행할 수 있습니다"), said(unknown));
  // ② 본선이 기록보다 앞서 있다 · 어긋났다 — 이어서 쓸 수 없다
  for (const state of ["ahead", "damaged"]) {
    const w = holdNotice({ status: "held", by, reason: "본선의 마지막 실행 기록(r2)이 세계 기록의 것(r1)보다 뒤다", main_line: { state, reason: "본선의 마지막 실행 기록(r2)이 세계 기록의 것(r1)보다 뒤다" } });
    assert.equal(w.unusable, true);
    assert.ok(w.title.startsWith("이 세계는 이어서 쓸 수 없습니다"), w.title);
    assert.ok(said(w).includes("r2") && said(w).includes("결정을 더 적용하지 않습니다") && said(w).includes("새 가상 고객"), said(w));
    assert.ok(!said(w).includes("다시 진행할 수 있습니다"), "이어서 쓸 수 없는 세계에 다시 진행할 수 있다고 말한다");
  }
  // ③ 읽지 못하는 보류 기록도 보류다
  const broken = holdNotice({ status: "held", unreadable: "Unexpected token" });
  assert.ok(broken.title.includes("보류 기록을 읽지 못했습니다") && said(broken).includes("Unexpected token") && said(broken).includes("잠갔습니다"), said(broken));
  for (const w of [unknown, broken]) assert.ok(!/권장|추천|권고/.test(w.title + said(w)));

  // 화면 — 보류가 있으면 「준비됨」이 꺼지고(결정 · 다른 방법 · 자동 실험 · 직접 진행이 모두 그 값으로 잠긴다) 사유가 결정 카드 위에 늘 보인다
  const page = codeOnly("../src/app/(lab)/lab/[world]/page.tsx");
  assert.ok(page.includes("loadHold(worldId)"), "세계 화면이 보류 기록을 읽지 않는다");
  assert.ok(page.includes('holdLoad.kind === "unreadable" ? { status: "held", unreadable: holdLoad.message }'), "읽지 못한 보류 기록을 보류로 다루지 않는다");
  assert.ok(page.includes('const ready = world.status === "ready" && !running && hold === null;'), "보류 중에도 버튼이 눌린다");
  assert.ok(page.includes("canAct={ready && enabled}") && page.includes("<ExploreButton worldId={worldId} disabled={!ready} />"), "결정 카드 · 자동 실험 버튼이 「준비됨」을 따르지 않는다");
  assert.ok(page.includes("{hold !== null ? <HoldNotice hold={hold} worldId={worldId} enabled={enabled} busy={running} /> : null}"), "보류 안내를 그리지 않는다");
  assert.ok(page.indexOf("<HoldNotice") < page.indexOf("<DecisionHero"), "보류 안내가 결정 카드 아래에 있다");
  const hero = codeOnly("../src/components/lab/auto.tsx");
  assert.equal((hero.match(/<DecideButton [^>]*disabled=\{!canAct\}/g) ?? []).length, 2, "결정 버튼 · 다른 방법 버튼 가운데 「준비됨」을 따르지 않는 것이 있다");
  const notice = codeOnly("../src/components/lab/hold.tsx");
  assert.ok(notice.includes('role="alert"') && !notice.includes("<details"), "보류 사유를 접어 두었거나 알림으로 두지 않았다");
  assert.ok(notice.includes("words.lines.map"), "보류 사유 문장을 전부 그리지 않는다");
  assert.ok(notice.includes("<CheckButton worldId={worldId} disabled={busy} />"), "본선 확인을 요청할 길이 없다");
  // 판정은 엔진 한 곳 — 화면과 접수 경로는 보류를 스스로 풀거나 판정하지 않는다
  const controls = codeOnly("../src/components/lab/controls.tsx");
  assert.ok(controls.includes('{ command: "check" }'), "본선 확인 버튼이 check 를 보내지 않는다");
  const route = codeOnly("../src/app/api/lab/worlds/[world]/steps/route.ts");
  assert.ok(route.includes('startLab(["check", "--world", world], world)'), "접수 경로가 본선 확인을 엔진에 넘기지 않는다");
  assert.ok(!route.includes("hold") && !route.includes("unlink"), "접수 경로가 보류를 스스로 판정하거나 지운다");
  for (const [name, code] of [["hold.tsx", notice], ["page.tsx", page], ["controls.tsx", controls]]) {
    assert.ok(!/unlink|rmSync|writeFile/.test(code), `${name} 이 보류 기록을 쓰거나 지운다`);
  }
  // 확인하지 못한 적용의 실패 안내는 보류를 걸었다고 함께 말한다
  const failed = jobNotice({ status: "failed", error: "x", job_id: "job-1", command: "cycle", progress: { kind: "auto", command: "cycle", held: true, apply_state: { state: "unknown", reason: "저장 전에 멈췄다" } } });
  assert.equal(failed.title, "적용이 저장됐는지 확인하지 못했습니다");
  assert.ok(failed.lines.join("\n").includes("이 세계의 진행을 보류했습니다"), "보류를 걸었다고 말하지 않는다");
  // 본선을 맞대 「남은 것이 없다」고 확인된 멈춤은 적용 전 멈춤이다 — 엔진의 사유를 함께 보인다
  const unchanged = jobNotice({ status: "failed", error: "x", job_id: "job-1", command: "cycle", progress: { kind: "auto", command: "cycle", main_line: "unchanged", apply_state: { state: "not_applied", reason: "본선의 마지막 실행 기록이 세계 기록의 것과 같다고 확인했다" } } });
  assert.equal(unchanged.title, "적용하지 못했습니다");
  assert.ok(unchanged.lines.join("\n").includes("같다고 확인했다") && unchanged.lines.join("\n").includes("다시 실행할 수 있습니다"), unchanged.lines.join("\n"));
});
ok("hold: an unknown application keeps the decision locked even when no hold file could be written (#381 4차 리뷰 P2)", () => {
  const said = (w) => w.lines.join("\n");
  const check = { state: "unknown", reason: "본선에 실행 기록이 없어 대조하지 못했다", checked_at: "2026-01-08T10:00:01+09:00" };
  // 리뷰가 화면에 넣어 본 기록 — 본선을 바꾸기 시작했고 · 확인은 unknown · 보류 기록은 쓰지 못했다(held=false)
  const record = {
    status: "failed", error: "x", job_id: "job-1", command: "cycle", args: { from_step: 3, strategy: "S3" }, updated_at: "2026-01-08T10:00:00+09:00",
    progress: { kind: "auto", command: "cycle", main_line: "changing", held: false, main_line_check: check, apply_state: { state: "unknown", reason: "저장 전에 멈췄다" } },
  };
  assert.equal(jobUnsettled(record), true);
  const read = standingHold(null, record);
  assert.ok(read !== null, "보류 기록이 없다고 「적용 불명」 기록을 보류로 읽지 않는다 — 같은 결정 버튼이 눌린다");
  assert.equal(read.status, "unsettled");
  assert.deepEqual(read.by, { job_id: "job-1", command: "cycle", args: { from_step: 3, strategy: "S3" } });
  const words = holdNotice(read);
  assert.equal(words.unusable, false);
  assert.ok(words.title.startsWith("진행을 보류했습니다"), words.title);
  assert.ok(said(words).includes("단계 3 의 자동 실험") && said(words).includes("저장 전에 멈췄다") && said(words).includes("대조하지 못했다"), said(words));
  assert.ok(said(words).includes("결정 · 진행 버튼을 잠갔습니다") && said(words).includes("보류 기록은 남지 않았고"), said(words));
  assert.ok(!/권장|추천|권고/.test(words.title + said(words)));
  // 진행 기록의 확인 결과가 「앞서 있다 · 어긋났다」면 이어서 쓸 수 없다고 말한다
  const ahead = holdNotice(standingHold(null, { ...record, progress: { ...record.progress, main_line_check: { state: "ahead", reason: "본선의 마지막 실행 기록(r2)이 세계 기록의 것(r1)보다 뒤다" } } }));
  assert.equal(ahead.unusable, true);
  assert.ok(said(ahead).includes("r2"), said(ahead));

  // 어떤 진행 기록이 「적용 불명」인가 — 엔진 접수 창구(lab_launch.unsettled)와 같은 판독이다. 같은 표를 엔진 쪽 시험
  // (tests/test_orchestration_lab_auto.py 의 test_which_job_records_count_as_an_unknown_application)도 본다 — 한쪽을 고치면 다른 쪽도 고친다
  const changing = { main_line: "changing" };
  for (const [job, expected, why] of [
    [{ status: "failed", progress: { ...changing, held: true, apply_state: { state: "unknown" } } }, true, "보류를 걸었다는 기록도 불명이다"],
    [{ status: "failed", progress: { ...changing } }, true, "직접 진행 · 일정 — apply_state 가 없다"],
    [{ status: "running", progress: { ...changing } }, true, "닫지 못한 명령"],
    [{ status: "failed", progress: { ...changing, apply_state: { state: "applied", step: 4 } } }, false, "적용은 저장됐다"],
    [{ status: "failed", progress: { ...changing, apply_state: { state: "not_applied" } } }, false, "적용 전에 멈췄다"],
    [{ status: "done", progress: { ...changing } }, false, "끝까지 간 옛 기록"],
    [{ status: "failed", progress: { main_line: "unchanged" } }, false, "본선이 그대로라고 확인됐다"],
    [{ status: "failed", progress: { main_line: "saved" } }, false, "세계 기록을 저장했다"],
    [{ status: "failed", progress: null }, false, "본선을 바꾸기 전"],
    [{ status: "failed" }, false, "진행 기록 없음"],
    [null, false, "기록 없음"],
    [undefined, false, "기록 없음"],
  ]) {
    assert.equal(jobUnsettled(job), expected, why);
  }

  // 엔진이 본선을 바꾸기 전에 남기는 기록(changing) — 그 명령이 도는 동안은 보류가 아니고, 멈춘 뒤에는 보류다
  const mark = { status: "changing", created_at: "2026-01-08T10:00:00+09:00", by: { job_id: "job-1", command: "cycle", args: { from_step: 3, strategy: "S3" } }, main_line: { state: "unknown", reason: "아직 대조하지 않았다" } };
  assert.equal(standingHold(mark, { status: "running", job_id: "job-1", command: "cycle", progress: { main_line: "changing" } }), null, "돌고 있는 명령의 자기 기록을 보류로 보인다");
  for (const job of [{ status: "failed", job_id: "job-1" }, { status: "running", job_id: "job-2" }, { status: "running" }, null]) {
    assert.equal(standingHold(mark, job), mark, "멈춘 명령 · 다른 명령의 「바꾸는 중」 기록을 보류로 보지 않는다");
  }
  const stopped = holdNotice(mark);
  assert.equal(stopped.unusable, false);
  assert.ok(stopped.title.includes("끝을 남기지 않고 멈췄습니다") && said(stopped).includes("결정 · 진행 버튼을 잠갔습니다") && said(stopped).includes("보류가 풀리고 다시 진행할 수 있습니다"), said(stopped));
  // 보류 기록이 있으면 그것이 먼저다 — 진행 기록에서 읽은 것으로 바꾸지 않는다. 돌고 있는 명령은 보류로 읽지 않는다(버튼은 「진행 중」으로 잠긴다)
  const held = { status: "held", reason: "x", main_line: check };
  assert.equal(standingHold(held, record), held);
  assert.equal(standingHold(held, { status: "running", job_id: "job-9" }), held);
  assert.equal(standingHold(null, { ...record, status: "running" }), null);
  assert.equal(standingHold(null, { status: "failed", progress: { main_line: "saved" } }), null);
  assert.equal(standingHold(null, null), null);

  // 화면 — 보류 기록 파일만 보지 않고 그 판독을 거친 값으로 「준비됨」을 끈다
  const page = codeOnly("../src/app/(lab)/lab/[world]/page.tsx");
  assert.ok(page.includes("const hold = standingHold(holdFile, job);"), "세계 화면이 진행 기록의 「적용 불명」을 보류로 읽지 않는다");
  assert.ok(page.indexOf("const hold = standingHold(holdFile, job);") < page.indexOf('const ready = world.status === "ready" && !running && hold === null;'), "「준비됨」이 그 판독보다 먼저 정해진다");
  assert.ok(!/const ready = [^;]*holdFile/.test(page), "「준비됨」이 보류 기록 파일만 본다");
  // 실패 안내 — 보류 기록을 남기지 못했어도 버튼이 잠긴다고 말한다. 본선이 그대로인데 보류 기록을 못 지운 경우도 그렇게 말한다
  const notice = jobNotice(record);
  assert.equal(notice.title, "적용이 저장됐는지 확인하지 못했습니다");
  assert.ok(notice.lines.join("\n").includes("보류 기록은 남기지 못했습니다") && notice.lines.join("\n").includes("결정 · 진행 버튼을 잠급니다"), notice.lines.join("\n"));
  const stuck = jobNotice({ status: "failed", error: "x", job_id: "job-1", command: "cycle", progress: { kind: "auto", command: "cycle", main_line: "unchanged", held: true, apply_state: { state: "not_applied", reason: "같다고 확인했다" } } });
  assert.ok(stuck.lines.join("\n").includes("보류 기록을 지우지 못해 버튼이 잠겨 있습니다") && !stuck.lines.join("\n").includes("다시 실행할 수 있습니다"), stuck.lines.join("\n"));
  // #381 승인 리뷰 P3 — 보류 기록은 썼는데 확인용 읽기만 실패했다: 처치는 실행되지 않았고(not_applied) 진행 기록의 held 는 비어 있지만
  // 보류 파일이 남아 버튼은 잠긴다. 화면이 읽은 보류 상태를 배너도 써서 「다시 실행할 수 있습니다」라고 하지 않는다
  const reread = { status: "failed", error: "보류 기록을 쓰지 못했다 — 쓴 기록이 다시 읽히지 않는다", job_id: "job-1", command: "cycle", progress: { kind: "auto", command: "cycle", apply_state: { state: "not_applied", reason: null } } };
  assert.ok(jobNotice(reread).lines.join("\n").includes("다시 실행할 수 있습니다"), "보류가 없을 때의 안내가 바뀌었다");
  const locked = jobNotice(reread, null, true);
  assert.ok(!locked.lines.join("\n").includes("다시 실행할 수 있습니다") && locked.lines.join("\n").includes("버튼이 잠겨 있습니다"), locked.lines.join("\n"));
  assert.equal(locked.title, jobNotice(reread).title, "보류 상태가 실패의 이름까지 바꾼다");
  for (const other of [{ status: "failed", error: "x", command: "explore", progress: { kind: "auto", command: "explore" } }, { status: "refused", error: "값이 범위 밖이다", command: "advance" }, { status: "failed", error: "x", command: "compare", progress: { kind: "compare" } }]) {
    const n = jobNotice(other, null, true);
    assert.ok(!n.lines.join("\n").includes("다시 실행할 수 있습니다") && n.lines.join("\n").includes("버튼이 잠겨 있습니다"), `${other.command}: ${n.lines.join(" / ")}`);
    assert.ok(n.lines.every((line) => line.length > 0));
  }
  // #383 승인 리뷰 P3 — 보류가 서 있는데 「지금 이어서 할 수 있다」고 안내하던 세 자리: 도중에 멈춘 일정 · 적용 저장 뒤 다음 실험을
  // 시작하지 못함 · 적용 저장 뒤 다음 실험이 실패함. 버튼은 잠겨 있으므로 「보류가 풀린 뒤에」로 말하고, 저장된 적용을 되풀이할
  // 필요가 없다는 말은 그대로 둔다. 보류가 없을 때의 안내는 바뀌지 않는다
  const savedApply = { step: 4, strategy: "S3", at: "2026-01-01T00:00:00+09:00", end: "2026-01-08T00:00:00+09:00", days: 7 };
  const cutShort = { status: "failed", command: "schedule", error: "x", progress: { kind: "schedule", total: 3, completed: 1, completed_until: "2025-12-09T00:00:00+09:00", current: { number: 2, days: 60, strategy: "S1" } } };
  const notStarted = { status: "failed", error: "OSError: 진행 기록을 쓰지 못했다", job_id: "job-1", command: "cycle", progress: { kind: "auto", command: "cycle", applied: savedApply, apply_state: { state: "applied", step: 4 }, phases: [{ key: "apply", status: "running" }, { key: "predict", status: "pending" }] } };
  const experimentFailed = { status: "failed", error: "모델 묶음을 읽지 못했다", job_id: "job-1", command: "cycle", progress: { kind: "auto", command: "cycle", applied: savedApply, next_experiment: "started" } };
  const invites = /(다시 일정을 넣을 수 있습니다|지금 시점에서 자동 실험)/;
  for (const [record, open, onHold, keeps] of [
    [cutShort, "멈춘 구간부터 다시 일정을 넣을 수 있습니다.", "일정은 보류가 풀린 뒤에 멈춘 구간부터 다시 넣을 수 있습니다.", "1구간까지는 끝나 단계로 남았습니다"],
    [notStarted, "지금 시점에서 자동 실험을 돌리면 됩니다.", "자동 실험은 보류가 풀린 뒤에 이 시점에서 돌리면 됩니다.", "적용을 다시 할 필요는 없습니다"],
    [experimentFailed, "지금 시점에서 자동 실험만 다시 돌릴 수 있습니다.", "자동 실험은 보류가 풀린 뒤에 이 시점에서 다시 돌릴 수 있습니다.", "적용을 다시 할 필요는 없습니다"],
  ]) {
    const free = jobNotice(record).lines.join("\n");
    assert.ok(free.includes(open) && !free.includes("보류가 풀린 뒤"), `보류가 없을 때의 안내가 바뀌었다: ${free}`);
    const n = jobNotice(record, null, true);
    const text = n.lines.join("\n");
    assert.ok(!invites.test(text), `보류 중인데 지금 이어서 하라고 안내한다: ${text}`);
    assert.ok(text.includes(onHold) && text.includes(keeps) && text.includes("버튼이 잠겨 있습니다"), text);
    assert.equal(n.title, jobNotice(record).title, "보류 상태가 실패의 이름까지 바꾼다");
    assert.equal(n.lines.length, jobNotice(record).lines.length + 1, "보류 안내 한 줄 말고도 줄이 늘거나 줄었다");
  }
  assert.equal(jobNotice({ status: "running", command: "cycle" }, null, true).tone, "running", "돌고 있는 명령의 안내를 보류 문구로 바꾼다");
  // 이미 잠금을 말한 안내에는 같은 말을 두 번 붙이지 않는다
  const once = jobNotice(record, null, true).lines.filter((line) => /잠(겨|급니다|깁니다)/.test(line));
  assert.equal(once.length, 1, once.join(" / "));
  assert.equal(jobNotice(null, null, true), null);
  const banner = codeOnly("../src/components/lab/views.tsx");
  assert.ok(banner.includes("const notice = jobNotice(job, world, held);"), "실패 배너가 화면의 보류 상태를 받지 않는다");
  assert.ok(page.includes("<JobBanner job={job} world={world} held={hold !== null} />"), "세계 화면이 배너에 보류 상태를 넘기지 않는다");
});
ok("auto decision: its period and conditions come from the experiment's record, never from the request (#381)", () => {
  const route = codeOnly("../src/app/api/lab/worlds/[world]/steps/route.ts");
  assert.ok(route.includes('if (body.command === "cycle") return Response.json({ message: "결정에는 기간을 보내지 않습니다'), "결정 요청이 기간을 받아 넘긴다");
  const controls = codeOnly("../src/components/lab/controls.tsx");
  assert.ok(controls.includes('{ command: "cycle", from, strategy }'), "결정 버튼이 단계 번호와 전략 말고 다른 것을 보낸다");
  const auto = codeOnly("../src/components/lab/auto.tsx");
  assert.ok(auto.includes('label="그 실험과 다른 조건으로 적용됨"') && auto.includes('label="적용 조건을 대조하지 못함"'), "조건이 다르거나 대조하지 못한 적용을 구분해 보이지 않는다");
  assert.ok(auto.indexOf("verified === false") < auto.indexOf("decided.realized?.matches_experiment === true"), "조건 대조보다 금액 일치를 먼저 본다");
  const page = codeOnly("../src/app/(lab)/lab/[world]/page.tsx");
  assert.ok(page.includes("s.decided?.from_step === step.index"), "결정 기록을 출처 단계가 아니라 시각으로 잇는다");
  const run = codeOnly("../src/lib/lab/run.ts");
  assert.ok(run.includes("now.record.job_id !== before.record.job_id"), "재접수 직전에 같은 끝난 기록인지 다시 보지 않는다");
});
ok("auto briefing: asked without a click only when the key is in the server's environment and the lab is on", () => {
  const local = { AIROI_DASHBOARD_HOST: "127.0.0.1" };
  assert.equal(autoBriefFor({ ...local }), false);
  assert.equal(autoBriefFor({ ...local, ANTHROPIC_API_KEY: "  " }), false);
  assert.equal(autoBriefFor({ ...local, ANTHROPIC_API_KEY: "k" }), true);
  assert.equal(autoBriefFor({ ...local, ANTHROPIC_API_KEY: "k", AIROI_LAB_AUTO_BRIEF: "0" }), false);
  assert.equal(autoBriefFor({ AIROI_DASHBOARD_HOST: "0.0.0.0", ANTHROPIC_API_KEY: "k" }), false, "실험 제어가 꺼진 배치에서 에이전트를 부른다");
  for (const rel of ["../src/components/lab/controls.tsx", "../src/components/lab/auto.tsx", "../src/app/(lab)/lab/[world]/page.tsx", "../src/lib/lab/enabled.ts", "../src/lib/lab/run.ts"]) {
    const code = codeOnly(rel);
    assert.ok(!/ANTHROPIC_API_KEY\s*[}`]|\{\s*process\.env\.ANTHROPIC_API_KEY/.test(code), `${rel} 가 키 값을 화면 · 응답에 싣는다`);
  }
});

ok("timeline: days are joined in step order, a day without an amount stays null, and nothing is added up on screen", () => {
  const day = (date, revenue, orders = 1) => ({ date, orders, revenue });
  const seg = (from, to, rows, max) => ({ status: "ok", reason: null, evidence: { status: "ok", basis: "b" }, from, to, rows, revenue_max: max });
  const t = (d) => `2026-01-0${d}T00:00:00+09:00`;
  const steps = [
    { index: 0, kind: "create", at: t(1), end: t(3) },
    { index: 1, kind: "explore", at: t(3), timeline: { note: "n", main: seg(t(1), t(3), [day("2026-01-01", 100), day("2026-01-02", null)], 100), preview: seg(t(3), t(5), [day("2026-01-03", 70), day("2026-01-04", 80)], 80) }, decision: { pick: "S3" } },
    { index: 2, kind: "advance", at: t(3), end: t(5), decided: { from_step: 1, advance_step: 2, applied: "S3" } },
    { index: 3, kind: "explore", at: t(5), timeline: { main: seg(t(3), t(5), [day("2026-01-03", 70), day("2026-01-04", 300)], 300), preview: { ...seg(t(5), t(7), [day("2026-01-05", 90), day("2026-01-06", 0, 0)], 90), strategy: "S4" } }, decision: { pick: "S4" } },
  ];
  const ledger = { entries: [{ advance_step: 2, applied: "S3", measured: { n_targeted: 7 } }] };
  const line = worldTimeline(steps, ledger, t(5));
  assert.deepEqual(line.days.map((d) => [d.date, d.revenue, d.kind]), [
    ["2026-01-01", 100, "main"], ["2026-01-02", null, "main"], ["2026-01-03", 70, "main"], ["2026-01-04", 300, "main"], ["2026-01-05", 90, "preview"], ["2026-01-06", 0, "preview"],
  ]);
  assert.equal(line.mainDays, 4);
  assert.deepEqual([line.from, line.to, line.scale, line.behind], [t(1), t(5), 300, false]);
  assert.deepEqual(line.unknownDates, ["2026-01-02"], "금액이 빈 날을 0 으로 읽거나 빠뜨린다");
  assert.equal(line.days[5].revenue, 0, "측정된 0 을 결손으로 읽는다");
  assert.deepEqual(line.markers.map((m) => [m.number, m.index, m.date, m.entry?.measured?.n_targeted, m.source?.index]), [[1, 2, "2026-01-03", 7, 1]]);
  assert.equal(line.preview?.index, 3);
  assert.deepEqual([line.problems, line.gaps], [[], []]);
  // 결정이 적용된 뒤에는 지난 실험의 미리 보기를 잇지 않는다 — 본선의 실제 기록이 그 자리에 있다
  assert.equal(worldTimeline(steps.slice(0, 3), ledger, t(5)).preview, null);
  assert.equal(worldTimeline(steps.slice(0, 3), ledger, t(5)).behind, true, "본선이 기록보다 앞서 있는 것을 알리지 않는다");
  // 만들지 못한 조각은 줄을 보태지 않고 사유를 남긴다. 이어지지 않는 조각은 그렇게 적는다
  const broken = [steps[0], { index: 1, kind: "explore", at: t(3), timeline: { main: { status: "not_run", reason: "이벤트 표를 읽지 못했다" } }, decision: { pick: "S3" } }];
  const b = worldTimeline(broken, null, t(3));
  assert.equal(b.days.length, 0);
  assert.equal(b.problems[0].reason, "이벤트 표를 읽지 못했다");
  const gapped = [steps[1], { ...steps[3], timeline: { main: seg(t(4), t(5), [day("2026-01-04", 300)], 300) } }];
  assert.deepEqual(worldTimeline(gapped, null, t(5)).gaps, [{ after: t(3), next: t(4) }]);
  assert.equal(worldTimeline([{ index: 0, kind: "create" }, { index: 1, kind: "explore", at: t(3) }], null, t(3)).days.length, 0, "타임라인 기록이 없는 옛 실험에서 줄을 지어낸다");
  // 직접 진행한 구간은 번호 없는 선이다
  const manual = worldTimeline([...steps.slice(0, 2), { index: 2, kind: "advance", at: t(3), end: t(5) }, steps[3]], null, t(5));
  assert.deepEqual(manual.markers.map((m) => [m.number, m.index]), [[null, 2]]);
  // 직접 진행한 구간은 선은 긋되 「결정을 적용한 날」 색을 시작하지 않는다(#383 리뷰) — 색은 번호가 붙은 첫 결정부터다
  assert.deepEqual([manual.appliedFrom, manual.manual], [null, true], "결정 기록이 없는 진행을 결정 적용으로 칠한다");
  assert.deepEqual([line.appliedFrom, line.manual], [2, false]);
  const mixed = worldTimeline([steps[0], steps[1], { index: 2, kind: "advance", at: t(3), end: t(5) }, steps[3], { index: 4, kind: "advance", at: t(5), end: t(7), decided: { from_step: 3, advance_step: 4, applied: "S4" } },
    { index: 5, kind: "explore", at: t(7), timeline: { main: seg(t(5), t(7), [day("2026-01-05", 90), day("2026-01-06", 10)], 90) }, decision: { pick: "S3" } }], null, t(7));
  assert.deepEqual([mixed.markers.map((m) => [m.number, m.index]), mixed.appliedFrom, mixed.manual], [[[null, 2], [1, 4]], 4, true]);
  // 그 뒤의 자동 실험이 아직 없으면 그 구간의 날짜 기록도 아직 없다 — 선을 그릴 자리가 없고(-1), 화면은 기록이 뒤처졌다고 적는다
  const unseen = worldTimeline([...steps.slice(0, 2), { index: 2, kind: "advance", at: t(3), end: t(5) }], null, t(5));
  assert.deepEqual([unseen.markers.map((m) => m.index), unseen.behind], [[-1], true]);
  for (const odd of [null, undefined, "x"]) assert.equal(worldTimeline(odd, null, null).days.length, 0);
});
ok("timeline: one piece of evidence per date — unmarked old segments are not drawn, a re-recorded stretch is drawn once (#383 재리뷰 P2)", () => {
  const day = (date, revenue, orders = 1) => ({ date, orders, revenue });
  const marked = (from, to, rows, max) => ({ status: "ok", reason: null, evidence: { status: "ok", basis: "b" }, from, to, rows, revenue_max: max });
  const old = (from, to, rows, max) => ({ status: "ok", reason: null, from, to, rows, revenue_max: max });   // 근거 확인 규칙 전의 저장 형식 — 표식이 없다
  const t = (d) => `2026-01-0${d}T00:00:00+09:00`;
  const dates = (line) => line.days.map((d) => d.date);
  const once = (line) => assert.equal(new Set(dates(line)).size, dates(line).length, "같은 날짜를 두 번 그린다");
  // ① 리뷰어의 기록 — 옛 형식이 관측되지 않은 이틀을 ok · 0원으로 저장했고, 대기 중 미리보기도 옛 형식의 0원이다
  const legacy = [
    { index: 0, kind: "create", at: t(1), end: t(3) },
    { index: 1, kind: "explore", at: t(3), timeline: { main: old(t(1), t(3), [day("2026-01-01", 0, 0), day("2026-01-02", 0, 0)], 0), preview: old(t(3), t(5), [day("2026-01-03", 0, 0), day("2026-01-04", 0, 0)], 0) }, decision: { pick: "S3" } },
  ];
  const a = worldTimeline(legacy, null, t(3));
  assert.deepEqual(a.days.map((d) => [d.date, d.revenue, d.unverified]), [["2026-01-01", null, true], ["2026-01-02", null, true]], "근거를 확인하지 않은 옛 0 을 값으로 그린다");
  assert.deepEqual([a.scale, a.preview, a.unknownDates], [null, null, []], "옛 형식의 미리보기를 0원으로 그리거나, 옛 기록을 「금액이 빈 날」로 부른다");
  assert.deepEqual(a.unverified, [{ step: 1, from: t(1), to: t(3) }]);
  assert.deepEqual(a.problems, [{ step: 1, block: "미리 본 다음 구간", reason: UNVERIFIED_REASON }]);
  // ② 다음 자동 실험이 근거를 확인하고 처음부터 다시 실었다(구매 120원이 있었다) — 옛 0 은 남지 않고, 날짜는 한 번씩이다
  const healed = [...legacy, { index: 2, kind: "advance", at: t(3), end: t(5), decided: { from_step: 1, advance_step: 2, applied: "S3" } },
    { index: 3, kind: "explore", at: t(5), timeline: { main: marked(t(1), t(5), [day("2026-01-01", 0, 0), day("2026-01-02", 120), day("2026-01-03", 70), day("2026-01-04", 300)], 300) }, decision: { pick: "S4" } }];
  const b = worldTimeline(healed, null, t(5));
  once(b);
  assert.deepEqual(b.days.map((d) => [d.date, d.revenue, d.unverified]), [["2026-01-01", 0, false], ["2026-01-02", 120, false], ["2026-01-03", 70, false], ["2026-01-04", 300, false]]);
  assert.deepEqual([b.unverified, b.replaced, b.gaps, b.scale, b.from, b.to], [[], [], [], 300, t(1), t(5)], "다시 실린 옛 조각을 여전히 미확인으로 적거나 끊긴 기록으로 적는다");
  assert.deepEqual(b.markers.map((m) => [m.number, m.index]), [[1, 2]]);
  // ③ 일부만 다시 실렸으면 나머지 날짜는 여전히 값 없이 자리만 지킨다
  const partly = [legacy[0], legacy[1], { index: 2, kind: "explore", at: t(5), timeline: { main: marked(t(2), t(5), [day("2026-01-02", 120), day("2026-01-03", 70), day("2026-01-04", 300)], 300) } }];
  const c = worldTimeline(partly, null, t(5));
  once(c);
  assert.deepEqual(c.days.map((d) => [d.date, d.revenue, d.unverified]), [["2026-01-01", null, true], ["2026-01-02", 120, false], ["2026-01-03", 70, false], ["2026-01-04", 300, false]]);
  assert.deepEqual(c.unverified, [{ step: 1, from: t(1), to: t(3) }]);
  // ④ 확인된 조각끼리 겹치면(보정 조각) 나중에 실은 값 하나만 쓰고, 그 사실을 적는다 — 「끊긴 기록」이 아니다
  const overlap = [legacy[0], { index: 1, kind: "explore", at: t(3), timeline: { main: marked(t(1), t(3), [day("2026-01-01", 100), day("2026-01-02", 50)], 100) } },
    { index: 2, kind: "explore", at: t(5), timeline: { main: marked(t(2), t(5), [day("2026-01-02", 60), day("2026-01-03", 70), day("2026-01-04", 80)], 80) } }];
  const d = worldTimeline(overlap, null, t(5));
  once(d);
  assert.deepEqual(d.days.map((x) => [x.date, x.revenue]), [["2026-01-01", 100], ["2026-01-02", 60], ["2026-01-03", 70], ["2026-01-04", 80]]);
  assert.deepEqual([d.replaced, d.gaps, d.unverified], [[{ step: 2, from: t(2), to: t(5) }], [], []]);
  // ⑤ 확인된 값이 먼저 있으면 뒤에 온 옛 조각이 그것을 덮지 못한다
  const reversed = [legacy[0], overlap[1], { index: 2, kind: "explore", at: t(5), timeline: { main: old(t(2), t(4), [day("2026-01-02", 0, 0), day("2026-01-03", 0, 0)], 0) } }];
  const e = worldTimeline(reversed, null, t(5));
  once(e);
  assert.deepEqual(e.days.map((x) => [x.date, x.revenue, x.unverified]), [["2026-01-01", 100, false], ["2026-01-02", 50, false], ["2026-01-03", null, true]]);
  // ⑥ 미리 본 구간이 본선이 가진 날짜와 겹치면 본선 것만 그린다
  const clash = [legacy[0], { index: 1, kind: "explore", at: t(3), timeline: { main: marked(t(1), t(3), [day("2026-01-01", 100), day("2026-01-02", 50)], 100), preview: marked(t(3), t(5), [day("2026-01-02", 999), day("2026-01-03", 70)], 999) }, decision: { pick: "S3" } }];
  const f = worldTimeline(clash, null, t(3));
  once(f);
  assert.deepEqual(f.days.map((x) => [x.date, x.revenue, x.kind]), [["2026-01-01", 100, "main"], ["2026-01-02", 50, "main"], ["2026-01-03", 70, "preview"]]);

  // ⑦ 3차 리뷰 P2 — 확인된 [1일, 2일) · [3일, 4일) 사이의 빈 곳은 「이어지지 않음」이다. 그 빈 곳을 [2일, 5일) 보정 조각이 메우면
  //    네 날짜가 모두 그려지고, 경고는 남지 않는다(단계 순서대로 보면 이미 메워진 빈 곳이 끊김으로 남았다)
  const hole = [legacy[0], { index: 1, kind: "explore", at: t(2), timeline: { main: marked(t(1), t(2), [day("2026-01-01", 0, 0)], 0) } },
    { index: 2, kind: "explore", at: t(4), timeline: { main: marked(t(3), t(4), [day("2026-01-03", 0, 0)], 0) } }];
  const g0 = worldTimeline(hole, null, t(4));
  assert.deepEqual([dates(g0), g0.gaps], [["2026-01-01", "2026-01-03"], [{ after: t(2), next: t(3) }]], "남아 있는 빈 곳을 적지 않는다");
  const fixed = [...hole, { index: 3, kind: "explore", at: t(5), timeline: { main: marked(t(2), t(5), [day("2026-01-02", 120), day("2026-01-03", 0, 0), day("2026-01-04", 0, 0)], 120) } }];
  const g1 = worldTimeline(fixed, null, t(5));
  once(g1);
  assert.deepEqual(g1.days.map((x) => [x.date, x.revenue]), [["2026-01-01", 0], ["2026-01-02", 120], ["2026-01-03", 0], ["2026-01-04", 0]]);
  assert.deepEqual([g1.gaps, g1.unverified, g1.from, g1.to, g1.behind], [[], [], t(1), t(5), false], "메워진 빈 곳을 여전히 「이어지지 않음」으로 적는다");
  assert.deepEqual(g1.replaced, [{ step: 3, from: t(2), to: t(5) }]);
  // 단계 순서와 무관하다 — 보정 조각이 기록에서 먼저 나와도 같다. 합친 뒤에도 남은 빈 곳은 여전히 적는다
  assert.deepEqual(worldTimeline([fixed[0], fixed[3], fixed[1], fixed[2]], null, t(5)).gaps, []);
  const still = [...hole, { index: 3, kind: "explore", at: t(7), timeline: { main: marked(t(5), t(7), [day("2026-01-05", 5), day("2026-01-06", 6)], 6) } }];
  assert.deepEqual(worldTimeline(still, null, t(7)).gaps, [{ after: t(2), next: t(3) }, { after: t(4), next: t(5) }]);
  // 표식 없는 옛 조각이 차지한 기간은 빈 곳이 아니다(값만 그리지 않는다)
  assert.deepEqual(worldTimeline([legacy[0], hole[1], { index: 2, kind: "explore", at: t(3), timeline: { main: old(t(2), t(3), [day("2026-01-02", 0, 0)], 0) } }, hole[2]], null, t(4)).gaps, []);

  // ⑧ 3차 리뷰 P3 — 막대 높이의 기준은 실제로 그려지는 날의 값에서 온다. 다른 조각에 날짜를 내준 조각의 최대값(900원)이나
  //    그리지 않는 미리보기 줄의 값(999원)이 축에 남지 않는다
  const swapped = [legacy[0], { index: 1, kind: "explore", at: t(3), timeline: { main: marked(t(1), t(3), [day("2026-01-01", 10), day("2026-01-02", 900)], 900) } },
    { index: 2, kind: "explore", at: t(4), timeline: { main: marked(t(2), t(4), [day("2026-01-02", 60), day("2026-01-03", 70)], 70) } }];
  const h = worldTimeline(swapped, null, t(4));
  assert.deepEqual([h.days.map((x) => x.revenue), h.scale], [[10, 60, 70], 70], "교체된 날짜의 옛 금액이 차트 최대값에 남는다");
  assert.equal(f.scale, 100, "그리지 않는 미리보기 줄의 값이 차트 최대값에 든다");
  assert.equal(a.scale, null, "값이 하나도 그려지지 않는데 기준이 있다");
  assert.equal(b.scale, 300);
  assert.equal(worldTimeline([legacy[0], { index: 1, kind: "explore", at: t(3), timeline: { main: marked(t(1), t(3), [day("2026-01-01", 0, 0), day("2026-01-02", null)], 0) } }], null, t(3)).scale, 0, "측정된 0 뿐인 날들의 기준을 결손으로 읽는다");
  for (const line of [b, c, d, e, f, g1, h]) {
    const drawn = line.days.filter((x) => x.revenue !== null).map((x) => x.revenue);
    assert.ok(drawn.includes(line.scale) && drawn.every((v) => v <= line.scale), "막대 높이의 기준이 그려진 날의 값이 아니다");
  }
  const lib2 = codeOnly("../src/lib/format/lab-timeline.ts");
  assert.ok(!lib2.includes("widen(") && !/scale[^;]*revenue_max/.test(lib2), "조각의 최대값을 막대 높이의 기준으로 쓴다");

  // 조각을 그릴지의 판독은 한 곳 — 기록 없음 · ok 아님 · 표식 없는 ok 는 모두 사유이고 0 이 아니다
  assert.equal(blockReason({ status: "ok", evidence: { status: "ok" } }), null);
  assert.equal(blockReason({ status: "ok" }), UNVERIFIED_REASON);
  assert.equal(blockReason({ status: "ok", evidence: { status: "not_run" } }), UNVERIFIED_REASON);
  assert.equal(blockReason({ status: "ok", evidence: null }), UNVERIFIED_REASON);
  assert.equal(blockReason({ status: "not_run", reason: "읽지 못했다", evidence: { status: "ok" } }), "읽지 못했다");
  for (const none of [undefined, null]) assert.ok(blockReason(none).includes("타임라인 기록이 없습니다"));
  assert.ok(!/권장|추천|권고/.test(UNVERIFIED_REASON));
  // 화면 — 미확인 구간 · 다시 실은 구간을 늘 적고, 고객별 보기도 같은 판독을 쓴다
  const code = codeOnly("../src/components/lab/timeline.tsx");
  assert.ok(code.includes("line.unverified.map") && code.includes("{UNVERIFIED_REASON}") && code.includes("line.replaced.map"), "미확인 구간 · 다시 실은 구간을 화면에 적지 않는다");
  const customers = code.slice(code.indexOf("export function CustomerWorlds"));
  assert.ok(customers.includes("const why = blockReason(view);") && customers.includes("if (why !== null)"), "고객별 보기가 표식 없는 옛 기록을 값으로 그린다");
  assert.ok(!/view\.status !== "ok"\) \{/.test(customers), "고객별 보기가 status 만 보고 그린다");
  const lib = codeOnly("../src/lib/format/lab-timeline.ts");
  assert.ok(lib.includes('main.evidence?.status !== "ok"') && lib.includes("const why = blockReason(block);"), "본선 조각 · 미리보기의 표식을 보지 않는다");
});
ok("timeline: labels and order are read off the record — event names, month ticks, numbers, the loop's stage", () => {
  assert.equal(eventWord("purchase"), "구매");
  assert.equal(eventWord("new_kind"), "new_kind", "모르는 이벤트 이름을 바꾸거나 숨긴다");
  assert.deepEqual(eventOrder(["search", "new_kind", "purchase", "session_start"]), ["session_start", "search", "purchase", "new_kind"]);
  assert.equal(eventOrder(["purchase", "x", "y"]).length, 3, "표시 순서를 정하다 이름을 빠뜨린다");
  assert.equal(dayOf("2026-01-01T00:00:00+09:00"), "2026-01-01");
  for (const odd of [null, 20260101, "어제"]) assert.equal(dayOf(odd), null);
  const days = ["2025-12-30", "2025-12-31", "2026-01-01", "2026-01-02", "2026-02-01"].map((date) => ({ date, orders: 1, revenue: 1, kind: "main" }));
  assert.deepEqual(monthTicks(days), [{ index: 0, label: "2025 · 12월" }, { index: 2, label: "2026 · 1월" }, { index: 4, label: "2월" }]);
  assert.deepEqual([circled(1), circled(3), circled(21), circled(null)], ["①", "③", "21", "직접"]);
  assert.equal(loopStage("auto", "branches", true, false), "experiment");
  assert.equal(loopStage("cycle", "apply", true, false), "apply");
  assert.equal(loopStage("cycle", "branches", true, false), "experiment");
  assert.equal(loopStage(null, undefined, false, true), "decide");
  assert.equal(loopStage(null, undefined, false, false), "idle");
  assert.deepEqual(LOOP.map((x) => x.key), ["experiment", "decide", "apply"]);
});
ok("timeline screens: bars not lines, missing days marked apart, sums and picks are the engine's, caveats always visible", () => {
  const code = codeOnly("../src/components/lab/timeline.tsx");
  assert.ok(!/<(path|polyline|line)\b/.test(code), "시간을 선으로 잇는다(DG-19)");
  assert.ok(!/\.reduce\(/.test(code) && !/\+=\s*(day|week|row)\./.test(code), "화면이 날짜 · 주 · 고객의 값을 더한다(DG-3)");
  const chart = code.slice(code.indexOf("export function WorldTimeline"), code.indexOf("function PairBar"));
  assert.ok(chart.includes("day.revenue === null || line.scale === null") && chart.includes('className="fill-(--obs-notrun-border)"'), "금액이 빈 날을 높이 0 인 막대로 그린다");
  assert.ok(chart.includes("line.unknownDates.join") && chart.includes("line.problems.map") && chart.includes("line.gaps.map"), "빈 날 · 만들지 못한 조각 · 끊긴 기록을 적지 않는다");
  assert.ok(chart.includes("previewBlock.revenue_total") && chart.includes("previewBlock.matches_window === false"), "미리 본 구간의 합을 엔진 값으로 보이지 않거나 구간 매출과 어긋난 것을 표시하지 않는다");
  assert.ok(chart.includes('role="note"') && chart.includes("timeline?.note"), "날짜별 막대가 순매출이고 이익이 아니라는 문장을 늘 보이지 않는다");
  assert.ok(!/<details/.test(chart), "타임라인의 주의 문장 · 결손 표시를 접는다(DG-11 · DG-14)");
  assert.ok(chart.includes("const firstApplied = line.appliedFrom;") && chart.includes("line.manual ?") && chart.includes("결정 기록 없이 직접 실험에서 진행한 구간"), "직접 진행한 구간의 선을 결정처럼 칠하거나 뜻을 밝히지 않는다");
  const live = code.slice(code.indexOf("export function LiveHistory"), code.indexOf("export function RecordedEvents"));
  assert.ok(live.includes("history.days_done") && live.includes("history.events") && live.includes("history.weeks_total"), "만드는 동안의 날 수 · 건수 · 구간 수를 엔진 기록에서 읽지 않는다");
  assert.ok(live.includes("border-dashed"), "아직 살지 않은 주를 0 인 막대로 그린다");
  const events = code.slice(code.indexOf("export function RecordedEvents"), code.indexOf("export function LoopStrip"));
  assert.ok(events.includes('live.status !== "ok"') && events.includes("live.reason"), "종류별 건수를 세지 못했을 때 사유를 보이지 않는다");
  const people = code.slice(code.indexOf("export function CustomerWorlds"));
  assert.ok(people.includes("const why = blockReason(view);") && people.includes("<Txt text={why} />"), "고객별 비교를 만들지 못했을 때 사유를 보이지 않는다");
  for (const key of ["view.buyers_with", "view.buyers_without", "view.bought_more", "view.bought_same", "view.bought_less", "view.revenue_difference", "view.rows_order", "view.others?.changed", "view.amount_unknown", "view.revenue_reason"]) {
    assert.ok(people.includes(key), `고객별 비교가 엔진의 ${key} 를 읽지 않는다`);
  }
  assert.ok(people.includes("view.note") && people.includes('role="note"'), "두 세계 비교가 가상 고객이라 가능하다는 문장을 늘 보이지 않는다");
  assert.ok(!/<details/.test(people), "고객별 비교의 주의 문장을 접는다");
  assert.ok(!/권장|추천|권고/.test(code), "타임라인 화면이 권장 · 추천이라고 말한다");
  const page = codeOnly("../src/app/(lab)/lab/[world]/page.tsx");
  assert.ok(page.includes("<WorldTimeline steps={steps} ledger={world.ledger}") && page.includes("<CustomerWorlds step={pending} />"), "세계 화면이 타임라인 · 고객별 비교를 보이지 않는다");
  assert.ok(page.indexOf("<DecisionHero") < page.indexOf("{timeline}"), "결론(결정 카드)보다 타임라인을 먼저 보인다");
  const auto = codeOnly("../src/components/lab/auto.tsx");
  assert.ok(auto.includes("<LiveHistory history={job.progress?.history} />") && auto.includes("<RecordedEvents created={created} history={job.progress?.history} />"), "진행 화면이 생성 과정을 보이지 않는다");
});

/* ── The agent as a briefing and a conversation (2026-12-10) ────────────────
 * A question must not replace the briefing, the words must stay the agent's, and the panel must not hide
 * the page or its notice. */
ok("lab agent: a question is a turn of the conversation — it never replaces the briefing", () => {
  const records = [
    { index: 0, status: "ok", headline: "첫 브리핑", followups: ["가?", "나?"] },
    { index: 1, status: "ok", question: "가?", followups: [] },
    { index: 2, status: "ok", headline: "새 브리핑", followups: ["다?"] },
    { index: 3, status: "failed", question: "라?" },
  ];
  const thread = agentThread(records);
  assert.equal(thread.brief.headline, "새 브리핑");
  assert.deepEqual(thread.turns.map((t) => t.index), [1, 3]);
  assert.equal(thread.latestIndex, 3);
  for (const none of [null, undefined, []]) assert.deepEqual(agentThread(none), { brief: null, turns: [], latestIndex: null });
  // 빈 질문("" · 공백)은 질문이 아니다 — 브리핑이다
  assert.equal(agentThread([{ index: 0, question: "  " }]).turns.length, 0);
});
ok("lab agent: next questions come from the newest answer, then the briefing, then fixed starters — never one already asked", () => {
  const brief = { index: 0, status: "ok", followups: ["가?", "나?"] };
  assert.deepEqual(nextQuestions(agentThread([brief]), true), ["가?", "나?"]);
  assert.deepEqual(nextQuestions(agentThread([brief, { index: 1, status: "ok", question: "가?", followups: ["다?", "가?"] }]), true), ["다?"]);
  assert.deepEqual(nextQuestions(agentThread([brief, { index: 1, status: "ok", question: "가?", followups: [] }]), true), ["나?"]);
  assert.deepEqual(nextQuestions(agentThread([brief, { index: 1, status: "failed", question: "가?", followups: ["실패한 답의 질문"] }]), true), ["나?"]);
  assert.deepEqual(nextQuestions(agentThread([]), true), starterQuestions(true));
  assert.deepEqual(nextQuestions(agentThread([]), false), starterQuestions(false));
  assert.equal(nextQuestions(agentThread([{ index: 0, status: "ok", followups: ["1", "2", "3", "4"] }]), true).length, 3);
});
ok("lab agent: figures are marked where they stand — the sentence is unchanged, bare numbers and ids are left alone", () => {
  const marked = (text) => emphasize(text).filter((p) => p.strong).map((p) => p.text);
  const sentence = "S3(AI)는 6번 단계에서 501,377원뿐이고 -164,524원, 31만 원, 6,207명에게 13.64%로, 42일, +1.5%p, ROC 0.859, 1원당 이익";
  assert.deepEqual(marked(sentence), ["501,377원", "-164,524원", "31만 원", "6,207명", "13.64%", "42일", "+1.5%p"]);
  for (const text of [sentence, "숫자가 없는 문장", "2026-03-26부터 42일"]) assert.equal(emphasize(text).map((p) => p.text).join(""), text);
  for (const none of [null, undefined, ""]) assert.deepEqual(emphasize(none), []);
});
ok("lab agent: a proposal is shown as its own values — nothing it does not carry is filled in", () => {
  const compare = { command: "compare", strategies: ["S1", "S3"], days: 84, budget_krw: null, arms: ["T1", "T4"], rule: null, rationale: "이유" };
  assert.equal(proposalQuery(compare), "do=compare&strategies=S1,S3&days=84&arms=T1,T4");
  const facts = proposalFacts(compare);
  assert.deepEqual(facts.map((f) => f.label), ["할 일", "방법", "방법", "기간", "예산", "보낼 것"]);
  assert.ok(facts.some((f) => f.value === "84일") && facts.some((f) => f.value === "기존 규칙이 쓰는 비용까지"));
  assert.ok(facts.filter((f) => f.label === "방법").every((f) => /^S[13] · /.test(f.value)), "전략 ID 를 함께 적지 않는다");
  const advance = proposalFacts({ command: "advance", strategy: null, budget_krw: 5000000, arms: [] });
  assert.deepEqual(advance.map((f) => f.value), ["시간 보내기", "처치 없이", "₩5,000,000"].slice(0, advance.length));
  assert.ok(!advance.some((f) => f.label === "기간"), "없는 기간을 지어 적는다");
  for (const none of [null, undefined]) { assert.equal(proposalQuery(none), null); assert.deepEqual(proposalFacts(none), []); }
});
ok("lab agent screens: cautions are never folded, the panel is not a modal, and it keeps its notice", () => {
  const answer = codeOnly("../src/components/lab/agent.tsx");
  const chat = codeOnly("../src/components/lab/chat.tsx");
  for (const [rel, code] of [["agent.tsx", answer], ["chat.tsx", chat], ["lab-agent.ts", codeOnly("../src/lib/format/lab-agent.ts")]]) {
    assert.ok(!/\?\?\s*0\b|\|\|\s*0\b|\bNumber\(|parseFloat\(|toFixed\(|toLocaleString\(/.test(code), `${rel} 에 0 채우기 · 화면 계산 패턴이 있다`);
    assert.ok(!/<details|title=/.test(code), `${rel} 가 에이전트의 말을 접거나 툴팁에 둔다`);
    assert.ok(!/권장|추천|권고/.test(code), `${rel} 가 권장 · 추천이라고 말한다`);
  }
  assert.ok(answer.includes('record.status !== "ok"') && answer.indexOf('record.status !== "ok"') < answer.indexOf("record.summary"), "답의 status 를 보기 전에 내용을 그린다");
  assert.ok(answer.includes("채우기만 합니다"), "제안이 채우기만 한다는 문장이 없다");
  assert.ok(!/backdrop|aria-modal|role="dialog"/.test(chat), "대화 패널이 모달이다");
  assert.ok(chat.includes("탐색 실행") && chat.includes("가상 고객") && chat.includes("사람이 승인해야 실행"), "대화 패널 머리에 고지가 없다");
  assert.ok(chat.includes("if (!waiting) return;"), "답을 기다리지 않을 때에도 화면을 다시 읽는다");
  assert.ok(chat.includes("isComposing"), "한글 조합 중의 Enter 로 질문이 나간다");
  const page = codeOnly("../src/app/(lab)/lab/[world]/page.tsx");
  assert.ok(page.includes("const thread = agentThread(agentRecords);") && page.includes("const agent = thread.brief;"), "질문의 답이 브리핑 자리를 차지한다");
  assert.ok(page.includes("<ChatDock") && page.indexOf("<ChatDock") > page.indexOf("{running ? null : (") - 2000, "세계 화면에 대화 패널이 없다");
  assert.ok(page.indexOf("<ChatDock") < page.indexOf('<details id="next"'), "대화 패널이 진행 중에는 사라지는 블록 안에 있다");
});

console.log(`\n${passed} assertions passed.`);
