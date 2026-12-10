/**
 * Shapes of the sprint-v0 result files (`results/sprint-v0/latest/*.json`, issue 147).
 *
 * ★ These files are NOT the measurement publish contract (`types.ts`). They have no
 *   JSON Schema yet, no `metric_value` envelope and no `value_formatted`. Every field is
 *   therefore typed as possibly `null` (or absent): the producer was written in the same
 *   three-hour sprint, and a field this build expected but did not get must render as
 *   "계산 불가", never as 0 and never as a crash.
 */

/** Common header of the seven pipeline files. */
export interface SprintHeader {
  sprint: string;
  sealed: boolean;
  run_id: string;
  generated_at: string;
}

export type StageStatus = "ok" | "not_run" | "failed";

export interface RunMeta extends SprintHeader {
  seed?: number | null;
  N?: number | null;
  profile?: string | null;
  simulator_version?: string | null;
  stages?: { name: string; status: StageStatus | string; reason?: string | null; seconds?: number | null }[];
}

/** Cross-validation summaries are `{mean, std}`; a holdout may be a bare number. */
export type MeanStd = { mean?: number | null; std?: number | null } | number | null;

export type ModelKind = "baseline" | "proposed" | string;

export interface ChurnModel {
  name: string;
  kind: ModelKind;
  cv?: Record<string, MeanStd> | null;
  temporal_holdout?: Record<string, MeanStd> | null;
  /** Earlier-origin validation scores (#215) — what files written before #303 were chosen by. */
  temporal_validation?: Record<string, unknown> | null;
}

/** One candidate in `churn_eval.selection` (#303 ML-011): the score it was chosen by, kept apart from random CV. */
export interface SelectionCandidate {
  name: string;
  kind: ModelKind;
  eligible?: boolean | null;
  selection_score?: number | null;
  random_cv_score?: number | null;
  lift_at_20?: number | null;
  ece?: number | null;
  brier?: number | null;
  chosen?: boolean | null;
  rank?: number | null;
}

/** `churn_eval.selection` — how the model was chosen (#303 · DR-303-model-selection). */
export interface ChurnSelection {
  basis?: string | null;
  metric?: string | null;
  /** True only for temporal validation scored by ROC-AUC (DR-303); otherwise `official_reason` says why not. */
  official?: boolean | null;
  official_reason?: string | null;
  official_criterion?: string | null;
  basis_label?: string | null;
  reference_label?: string | null;
  chosen?: string | null;
  chosen_score?: number | null;
  candidates?: SelectionCandidate[];
  rule?: Record<string, string> | null;
}

/**
 * Fields a run writes when it scored models handed to it (`--load-models`) instead of fitting them
 * (final evaluation run, DR-226). Such a run does not train, tune or choose — its files carry
 * `fitted_evaluation` in place of `models` · `selection`, and name the run that trained the model.
 */
export interface LoadedModelInfo {
  model_source?: string | null;
  loaded_from?: string | null;
  trained_run?: string | null;
  model_version?: string | null;
}

/** Scores every churn block of the run loop shares (`evaluate_fitted` · `temporal_holdout`). */
export interface ChurnScores {
  roc_auc?: number | null;
  pr_auc?: number | null;
  f1?: number | null;
  lift_at_10?: number | null;
  lift_at_20?: number | null;
  lift_at_30?: number | null;
  brier?: number | null;
  ece?: number | null;
}

/** `churn_eval.fitted_evaluation` — the given model scored once on this run's data, nothing refit. */
export interface ChurnFittedEvaluation extends ChurnScores {
  status?: string | null;
  reason?: string | null;
  name?: string | null;
  model_source?: string | null;
  n?: number | null;
  pos_rate?: number | null;
  threshold?: number | null;
  threshold_rule?: string | null;
}

/** Top-level `churn_eval.temporal_holdout` — the confirmed model on a later period (one model, not a comparison). */
export interface ChurnHoldoutBlock extends ChurnScores {
  status?: string | null;
  reason?: string | null;
  name?: string | null;
  model_source?: string | null;
  n_test?: number | null;
  pos_rate_test?: number | null;
  population?: string | null;
}

export interface ChurnEval extends SprintHeader, LoadedModelInfo {
  label_def?: string | null;
  n?: number | null;
  pos_rate?: number | null;
  models?: ChurnModel[];
  shap_top?: { feature: string; mean_abs?: number | null }[];
  importance_method?: string | null;
  best_proposed?: string | null;
  selection_basis?: string | null;
  selection_metric?: string | null;
  /** Absent in result files written before #303 — the screen then says so instead of guessing. */
  selection?: ChurnSelection | null;
  /** Short label name the run loop always writes, e.g. "churn (t1, 42일)" — shown when `label_def` is absent. */
  label?: string | null;
  /** Same quantity as `pos_rate`; the only one of the two a loaded-model run writes. */
  positive_rate?: number | null;
  population?: string | null;
  fitted_evaluation?: ChurnFittedEvaluation | null;
  temporal_holdout?: ChurnHoldoutBlock | null;
  temporal_holdout_design?: string | null;
  /** The SHAP summary picture the run wrote next to this file (`file` is a bare file name). */
  shap_summary?: {
    status?: string | null;
    reason?: string | null;
    file?: string | null;
    model?: string | null;
    method?: string | null;
    n_sample?: number | null;
  } | null;
  /**
   * Per-customer explanations the run chose to keep (`rows` is in the run's own order). Read by the
   * customer contrast screen only — which customers are in it is the run's decision, not the screen's.
   */
  shap_local?: ShapLocal | null;
}

export interface ShapLocalRow {
  customer_id?: string | null;
  churn_proba?: number | null;
  top?: {
    feature?: string | null;
    shap?: number | null;
    value?: number | null;
    direction?: string | null;
  }[] | null;
}

export interface ShapLocal {
  status?: string | null;
  reason?: string | null;
  /** Which customers the rows were drawn from, e.g. "candidates". */
  population?: string | null;
  n_pool?: number | null;
  n?: number | null;
  top_features?: number | null;
  model?: string | null;
  shap_unit?: string | null;
  rows?: ShapLocalRow[] | null;
}

/** A data file the run wrote next to a JSON file and named in it (`file` is a bare file name). */
export interface DataFileRef {
  status?: string | null;
  reason?: string | null;
  file?: string | null;
  columns?: string[] | null;
  note?: string | null;
}

export interface ClvEval extends SprintHeader, LoadedModelInfo {
  horizon_days?: number | null;
  /** What the regression predicts, in the file's words (e.g. "t1 이후 42일 매출(원)"). */
  target?: string | null;
  /** Loaded-model run: the given model scored on this run's data — no `models` comparison. */
  fitted_evaluation?: {
    status?: string | null;
    reason?: string | null;
    name?: string | null;
    n?: number | null;
    mae?: number | null;
    rmse?: number | null;
    spearman?: number | null;
    top20_hit?: number | null;
  } | null;
  models?: {
    name: string;
    kind: ModelKind;
    mae?: number | null;
    rmse?: number | null;
    spearman?: number | null;
    top20_hit?: number | null;
  }[];
}

export interface UpliftEval extends SprintHeader {
  /** The per-customer CATE file (`cate.jsonl`) — `customer_id` · `t0` · `cate_T1`~`cate_T4`, null = 계산 불가. */
  cate_file?: DataFileRef | null;
  /** Outcome the ATE is a difference in, e.g. "retention" (#299). Display name: `outcomeName`. */
  primary_outcome?: string | null;
  /** Label window of that outcome in days (#299). */
  outcome_window_days?: number | null;
  n?: number | null;
  /** Method actually fitted and why (#303 ML-011). */
  fitted_method?: string | null;
  fitted_method_source?: string | null;
  /** Chosen by Validation Qini — Test Qini in `models` is reported after the choice, not used for it. */
  best_method_selection?: {
    /** Null when no candidate had a usable Validation Qini — the run then fits the default method. */
    best_method?: string | null;
    basis?: string | null;
    reason?: string | null;
    /** Per meta-learner at the chosen regularization only; the full grid is `tuning.grid`. */
    validation_qini?: Record<string, number | null> | null;
    base_learner?: Record<string, unknown> | null;
    base_learner_is_current?: boolean | null;
    /** Absent in files written before #294 — the meta-learner was then chosen without a regularization grid. */
    tuning?: {
      /** False when there was a single regularization candidate, so only the meta-learner was chosen. */
      enabled?: boolean | null;
      grid?: { config_id?: number | null; method?: string | null; qini?: number | null }[] | null;
    } | null;
    n_validation?: number | null;
  } | null;
  tuning_report?: { selection_ok?: boolean | null; selection_reason?: string | null } | null;
  /** Present when the model was loaded instead of fitted in this run (`--load-models`). */
  model_source?: string | null;
  loaded_from?: string | null;
  trained_run?: string | null;
  arms?: Record<string, number | null>;
  /** Same counts as `arms`; the only one of the two a loaded-model run writes. */
  arm_counts?: Record<string, number | null>;
  /** Loaded-model run: the given model scored per treatment arm on this run's data — no `models` · `ate`. */
  fitted_evaluation?: {
    status?: string | null;
    reason?: string | null;
    method?: string | null;
    model_source?: string | null;
    n?: number | null;
    by_arm?: {
      arm: string;
      status?: string | null;
      reason?: string | null;
      n?: number | null;
      name?: string | null;
      qini?: number | null;
      auuc?: number | null;
      uplift_at_k?: Record<string, number | null> | null;
    }[] | null;
  } | null;
  /** Train/test split report; a loaded-model run writes `not_run` with the reason. */
  test_report?: { status?: string | null; reason?: string | null } | null;
  ate?: Record<string, { value?: number | null; ci95?: [number | null, number | null] | null } | null>;
  models?: {
    name: string;
    kind: ModelKind;
    qini?: number | null;
    auuc?: number | null;
    uplift_at_k?: Record<string, number | null> | null;
    qini_curve?: [number | null, number | null][] | null;
  }[];
}

export interface Segments extends SprintHeader {
  /** The moment the customers were scored — the `t0` of the matching rows in `cate.jsonl`. */
  index_time?: string | null;
  /** The per-customer file (`segments_6plus.csv`) — one row per scored customer, in customer-id order. */
  segments_file?: DataFileRef | null;
  segments?: {
    id: string;
    name?: string | null;
    n?: number | null;
    share?: number | null;
    avg_churn_p?: number | null;
    avg_cate?: number | null;
    avg_clv?: number | null;
  }[];
}

export interface StrategyComparison extends SprintHeader {
  window?: { start?: string | null; end?: string | null } | null;
  budget_krw?: number | null;
  strategies?: {
    id: string;
    name?: string | null;
    n_targeted?: number | null;
    treatment_mix?: Record<string, number | null> | null;
    revenue?: number | null;
    marketing_cost?: number | null;
    contribution_profit?: number | null;
    churn_rate?: number | null;
    incremental_profit_vs_S1?: number | null;
    incremental_profit_basis?: string | null;
    /** "ok" or "계산 불가 — …" (issue 169). A null increment always carries its reason here. */
    incremental_profit_status?: string | null;
    /** Direction check only — Δ(revenue − marketing cost), COGS not deducted. Never the increment. */
    directional_revenue_minus_marketing_vs_S1?: number | null;
    directional_status?: string | null;
    flags?: string[] | null;
    roi?: number | null;
    /** "ok" or "계산 불가 — …". The screen also requires `incremental_profit_status === "ok"` (issue 169). */
    roi_status?: string | null;
    /** Why the ratio is undefined in the producer's words, e.g. "S1 보다 비용 절감 · 더 큰 이익 — ROI 는 정의상 계산 불가". */
    roi_case_note?: string | null;
    /** The ratio the producer computes, e.g. "incremental_profit_vs_S1 / (marketing_cost − marketing_cost_S1)". */
    roi_definition?: string | null;
  }[];
}

export interface AbTest extends SprintHeader {
  /** Name of the control arm, e.g. "T0". */
  control?: string | null;
  /** Outcome the arms compare, e.g. "retention" = 1 − churn (#154). The screen reads its name from here (#299). */
  primary_outcome?: string | null;
  /** Label window of that outcome in days (#299). */
  outcome_window_days?: number | null;
  srm?: { chi2?: number | null; p?: number | null; ok?: boolean | null } | null;
  arms?: {
    arm: string;
    n?: number | null;
    rate?: number | null;
    diff_vs_control?: number | null;
    ci95?: [number | null, number | null] | null;
    p_raw?: number | null;
    p_holm?: number | null;
  }[];
  power?: Record<string, number | string | boolean | null> | null;
}

/**
 * The public research version `docs/research/realism_public.json`, read from the run loop's copy
 * `results/sprint-v0/latest/realism_report.json` (DG-1 — the dashboard reads `results/` only; #163). It is produced by research, not by the
 * pipeline run, so it carries no `run_id` and is not compared against `run_meta`.
 */
export interface RealismReport {
  generated_at?: string | null;
  metrics?: {
    id?: string | null;
    name: string;
    unit?: string | null;
    /** A number, or a record of named sub-values (e.g. median · mean · p75) — scripts/research/realism_check.py. */
    synthetic?: number | Record<string, unknown> | null;
    reference?: {
      dataset?: string | null;
      value?: number | Record<string, unknown> | null;
      band?: unknown;
      source_url?: string | null;
    } | null;
    /** realism_check.py's own verdict: pass · borderline · fail · no_data. */
    verdict?: string | null;
    /** The same verdict in the dashboard vocabulary: consistent · deviates · no_reference. */
    dashboard_verdict?: "consistent" | "deviates" | "no_reference" | string | null;
  }[];
}

/**
 * `cohort_journey.json` — signup-month cohorts, pre-churn behaviour and the customer journey (#221 · SRS ANA-001~006).
 * Written by a separate command (`python -m src.decision.cohort_report`), not by the run loop, so a results run without
 * it shows "미생성". Every rate the producer could not compute is `null` — never 0.
 */
export interface CohortSectionBase {
  status?: "ok" | "not_run" | string | null;
  reason?: string | null;
  definition?: string | null;
}

export interface CohortRetention extends CohortSectionBase {
  observed?: { start?: string | null; end?: string | null } | null;
  max_offset?: number | null;
  cohorts?: {
    cohort: string;
    size?: number | null;
    /** Months since signup ("1".."12") → share with an order that month; `null` = month not observed. `null` as a whole = not computable. */
    retention?: Record<string, number | null> | null;
    reason?: string | null;
  }[];
  ana001?: Record<string, { value?: number | null; n_cohorts?: number | null; n_customers?: number | null } | null> | null;
  /** Months since signup ("1".."12") → size-weighted mean over the cohorts observed that month. */
  average_by_month?: Record<string, { value?: number | null; n_cohorts?: number | null; n_customers?: number | null } | null> | null;
  flagged_months?: string[] | null;
  n_purchasers_outside_roster?: number | null;
}

export interface CohortChurn extends CohortSectionBase {
  cohorts?: { cohort: string; n_roster?: number | null; n_population?: number | null; n_churn?: number | null; churn_rate?: number | null }[];
  overall?: { n_population?: number | null; n_churn?: number | null; churn_rate?: number | null } | null;
  n_population_outside_roster?: number | null;
  n_excluded?: number | null;
}

export interface PreChurnPatterns extends CohortSectionBase {
  window?: { start?: string | null; end?: string | null; days?: number | null } | null;
  n_churned?: number | null;
  n_retained?: number | null;
  n_patterns_churned?: number | null;
  top?: {
    pattern: string;
    n_churned?: number | null;
    share_churned?: number | null;
    n_retained?: number | null;
    share_retained?: number | null;
    ratio?: number | null;
  }[];
}

export interface PreChurnFrequency extends CohortSectionBase {
  window?: { start?: string | null; end?: string | null; days?: number | null } | null;
  n_churned?: number | null;
  n_retained?: number | null;
  items?: {
    item: string;
    name?: string | null;
    churned?: { mean?: number | null; share_any?: number | null } | null;
    retained?: { mean?: number | null; share_any?: number | null } | null;
    mean_ratio?: number | null;
  }[];
}

export interface JourneyFunnel extends CohortSectionBase {
  loyal_rule?: { min_orders?: number | null; basis?: string | null } | null;
  index_time?: string | null;
  n_population?: number | null;
  n_purchase_before_signup?: number | null;
  stages?: {
    stage: string;
    name?: string | null;
    n?: number | null;
    conversion_from_previous?: number | null;
    drop_off?: number | null;
    overall_from_signup?: number | null;
    days_from_previous?: { n?: number | null; mean_days?: number | null; median_days?: number | null } | null;
  }[];
  churn_by_last_stage?: {
    last_stage: string;
    name?: string | null;
    n?: number | null;
    n_population?: number | null;
    n_excluded?: number | null;
    n_outside_label_population?: number | null;
    n_churn?: number | null;
    churn_rate?: number | null;
  }[];
  censoring_note?: string | null;
}

export interface CohortJourney extends SprintHeader {
  report?: string | null;
  decision?: string | null;
  status?: "ok" | "partial" | "not_run" | string | null;
  status_reasons?: string[] | null;
  timeline?: { start?: string | null; t1?: string | null; t2?: string | null; end?: string | null } | null;
  inputs?: Record<string, unknown> | null;
  retention?: CohortRetention | null;
  cohort_churn?: CohortChurn | null;
  pre_churn_patterns?: PreChurnPatterns | null;
  pre_churn_frequency?: PreChurnFrequency | null;
  journey_funnel?: JourneyFunnel | null;
  retention_curve?: { file?: string | null; status?: string | null; reason?: string | null; sha256?: string | null; bytes?: number | null } | null;
  not_done?: { item: string; reason?: string | null }[] | null;
}

/**
 * `clv_distribution.json` — written into the run folder by `python -m src.decision.clv_distribution_report`
 * (SRS DB-006 · DR-147-clv-view). The run loop does not write it. Every section carries its own `status`;
 * a customer without a predicted value is counted in `customers.n_without_clv`, never as 0.
 */
export interface ClvSectionBase {
  status?: string | null;
  reason?: string | null;
}

export interface ClvBin {
  lo_krw?: number | null;
  /** `null` for the open last bin ("이상"). */
  hi_krw?: number | null;
  count?: number | null;
  share?: number | null;
}

export interface ClvTopCustomer {
  rank?: number | null;
  customer_id?: string | null;
  predicted_clv_12m?: number | null;
  clv_percentile?: number | null;
  high_value?: boolean | null;
  segment?: string | null;
  quadrant?: string | null;
  churn_probability?: number | null;
}

export interface ClvDistribution extends SprintHeader {
  report?: string | null;
  decision?: string | null;
  status?: "ok" | "partial" | "not_run" | string | null;
  status_reasons?: string[] | null;
  what?: string | null;
  basis?: string | null;
  settings?: { horizon_months?: number | null; annual_discount_rate?: number | null; high_value_share?: number | null } | null;
  source?: {
    predictions?: { file?: string | null; rows?: number | null; clv_model_version?: string | null; checked_against?: string | null } | null;
    segments?: (ClvSectionBase & { file?: string | null; rows?: number | null; checked_against?: string | null }) | null;
  } | null;
  customers?: { n?: number | null; n_with_clv?: number | null; n_without_clv?: number | null; without_reason?: string | null } | null;
  summary?: (ClvSectionBase & {
    n?: number | null;
    total_krw?: number | null;
    mean_krw?: number | null;
    median_krw?: number | null;
    p10_krw?: number | null;
    p90_krw?: number | null;
    max_krw?: number | null;
  }) | null;
  histogram?: (ClvSectionBase & { step_krw?: number | null; n?: number | null; bins?: ClvBin[] | null; rule?: string | null }) | null;
  high_value?: (ClvSectionBase & {
    n?: number | null;
    share_of_valued_customers?: number | null;
    threshold_krw?: number | null;
    total_krw?: number | null;
    share_of_total?: number | null;
    mean_krw?: number | null;
    rest?: { n?: number | null; mean_krw?: number | null } | null;
    rule?: string | null;
    configured_share?: number | null;
    by_segment?: { segment?: string | null; n?: number | null; share?: number | null }[] | null;
  }) | null;
  top_customers?: (ClvSectionBase & { n?: number | null; rows?: ClvTopCustomer[] | null; rule?: string | null }) | null;
}

export interface SprintFiles {
  run_meta: RunMeta;
  churn_eval: ChurnEval;
  clv_eval: ClvEval;
  uplift_eval: UpliftEval;
  segments: Segments;
  strategy_comparison: StrategyComparison;
  ab_test: AbTest;
  realism_report: RealismReport;
  cohort_journey: CohortJourney;
  clv_distribution: ClvDistribution;
}

export type SprintFileName = keyof SprintFiles;
