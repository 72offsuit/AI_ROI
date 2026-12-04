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

import { deriveCheckState, deriveMetricState } from "../src/lib/format/state.ts";
import {
  EM_DASH,
  NOT_RUN_TEXT,
  PENDING_CONTRACT_TEXT,
  formatMetricValue,
} from "../src/lib/format/metric.ts";
import { outcomeName } from "../src/lib/format/sprint.ts";
import { blockState, isLoadedRun, roiReason, sprintImageName } from "../src/lib/format/sprint-run.ts";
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
  quadrantGloss,
  segmentGloss,
} from "../src/lib/format/sprint-customers.ts";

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

console.log(`\n${passed} assertions passed.`);
