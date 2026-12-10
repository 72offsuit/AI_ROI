/**
 * Shapes of the experiment-lab records written by `src/orchestration/lab.py` (`lab-v0`) and
 * `src/orchestration/lab_agent.py`.
 *
 * ★ Every value that the engine may fail to produce is `{ status, value, reason }` — the screen
 *   branches on `status` and never treats a missing value as 0 (DG-5 · DG-9). Fields are optional
 *   on purpose: a record written by an older engine, or cut short by a failure, must still be
 *   drawable as "what is there" + "what is missing and why".
 */
export interface LabMetric {
  status?: string;
  value?: number | null;
  reason?: string | null;
  n?: number;
}

export interface LabRule {
  min_days_since_last_purchase?: number;
  max_days_since_last_purchase?: number;
  min_lifetime_order_count?: number;
  action?: string;
}

export interface LabBudget {
  mode?: string;
  krw?: number | null;
  c_rule_krw?: number | null;
  planning_krw?: number | null;
  c_rule_reason?: string;
}

export interface LabConditions {
  strategies?: string[];
  arms?: string[];
  rule?: LabRule | null;
  churn_model?: string;
  budget?: LabBudget;
  costs?: Record<string, number>;
  cost_source?: string;
}

export interface LabPrediction {
  index_time?: string;
  n_scored?: number;
  eligible?: Record<string, number>;
  scores_available?: string[];
  scores_missing?: Record<string, string>;
  churn?: {
    mean?: number | null;
    histogram?: { edges?: number[]; counts?: number[] };
    threshold?: number | null;
    n_at_risk?: number | null;
    model?: string | null;
    model_version?: string | null;
    training?: { validation_roc_auc?: number; n_fit?: number; treated_in_label_windows?: number; note?: string } | null;
  };
  quadrants?: { counts?: Record<string, number>; shares?: Record<string, number>; status?: string; reason?: string };
  clv?: { median?: number | null; n_missing?: number };
}

export interface LabPredictionCheck {
  status?: string;
  reason?: string;
  n?: number;
  roc_auc?: number;
  top10_hit_rate?: number;
  base_rate?: number;
  population?: string;
}

export interface LabStrategyRow {
  id: string;
  name?: string | null;
  status?: string;
  reason?: string | null;
  n_targeted?: number;
  treatment_mix?: Record<string, number>;
  planned_cost_krw?: number;
  /** Who was assigned what, and when — the measurement layer's assignment key, or "<ms>-empty". Absent on older records. */
  assignment_id?: string | null;
  metrics?: { revenue?: LabMetric; contribution_profit?: LabMetric; marketing_cost?: LabMetric };
  churn_rate?: LabMetric;
  incremental_profit?: LabMetric;
  // derived by the engine for automatic experiments — never computed on screen
  vs_no_action?: LabMetric;
  conversion_rate?: LabMetric;
  saved_customers?: LabMetric;
  return_per_won?: LabMetric;
  /** budget scenario rows only: the share of the rule's planned cost, and the budget it gives */
  share?: number;
  budget_krw?: number;
  source?: string;
}

/** One check of the pre-agreed decision rule. `pass` is null when it could not be judged — that is not a pass. */
export interface LabDecisionCheck {
  key?: string;
  label?: string;
  pass?: boolean | null;
  value?: number | null;
  limit?: number | null;
  unit?: string;
  detail?: string;
}

/** The engine's recommendation for an automatic experiment (`kind: "explore"`). The rule text is the engine's. */
export interface LabDecision {
  /** `candidate` (all four checks passed) · `keep_rule` · `review` · `not_run`. Never "recommended" — one run only. */
  verdict?: string;
  pick?: string | null;
  best?: string | null;
  runner_up?: string | null;
  baseline?: string;
  ranking?: string[];
  checks?: LabDecisionCheck[];
  reason?: string;
  rule?: string;
  cautions?: string[];
  not_ok?: string[];
}

export interface LabTargetRow {
  customer_id?: string;
  churn_probability?: number | null;
  uplift_score?: number | null;
  clv?: number | null;
  segment?: string | null;
  priority_score?: number | null;
  recommended_action?: string | null;
}

export interface LabStep {
  index: number;
  kind: "create" | "compare" | "advance" | "explore" | string;
  at?: string;
  end?: string;
  days?: number;
  note?: string | null;
  created_at?: string;
  seconds?: number;
  // create
  customers?: number;
  event_count?: number;
  /** create: the past as it was recorded, stretch by stretch — the same rows the progress screen showed while it ran. */
  weeks?: LabWeek[];
  /** explore: days of purchases, the previewed next stretch, and the picked strategy's customers in two worlds. */
  timeline?: LabTimelineBlock;
  metrics?: {
    revenue?: LabMetric;
    contribution_profit?: LabMetric;
    marketing_cost?: LabMetric;
    events_total?: LabMetric;
    events_by_type?: Record<string, number | null>;
  };
  // compare
  conditions?: LabConditions;
  prediction?: LabPrediction | null;
  prediction_check?: LabPredictionCheck;
  baseline?: string | null;
  strategies?: LabStrategyRow[];
  /** Name of the attempt that produced this comparison — branch folders are per attempt. */
  attempt?: string;
  /** The model bundle this step actually loaded (read from its manifest at that moment), not the one noted when the world was made. */
  models?: { path?: string | null; kinds?: string[]; trained_run?: string | null };
  // explore — the standard portfolio run in one go, with the engine's recommendation
  decision?: LabDecision;
  /** On an advance step that came from a decision: what the experiment measured for the chosen strategy and what then happened. */
  decided?: LabDecided;
  budget_scenarios?: {
    status?: string;
    strategy?: string | null;
    c_rule_krw?: number | null;
    reason?: string | null;
    rows?: LabStrategyRow[];
    definitions?: Record<string, string>;
  };
  targets?: {
    status?: string;
    reason?: string | null;
    strategy?: string;
    n?: number;
    file?: string;
    order?: string;
    preview?: LabTargetRow[];
    missing?: Record<string, string>;
  };
  // advance
  applied?: {
    id?: string | null;
    name?: string | null;
    n_targeted?: number;
    treatment_mix?: Record<string, number>;
    planned_cost_krw?: number;
    assignment_id?: string | null;
    conditions?: LabConditions;
    /** The per-treatment planning costs this application used — compared with the experiment's when the ledger is rebuilt. */
    costs?: Record<string, number>;
    cost_source?: string;
  };
  /** On an advance step made by a decision (`cycle`): the id of the command that saved it — the proof that its application was recorded. */
  job_id?: string;
  world_advanced?: boolean;
  measure?: string;
}

/** One decision in the world's ledger — the engine's pick, the person's choice, the measured and the realized value. */
export interface LabDecided {
  from_step?: number;
  advance_step?: number;
  at?: string;
  end?: string;
  engine_pick?: string | null;
  verdict?: string;
  applied?: string;
  /** Whether the person chose what the engine picked; null when the engine had no pick. */
  followed?: boolean | null;
  /** Whether the choice was applied under the experiment's own conditions (period · models · budget · arms · plan). null = could not be checked. */
  conditions?: { verified?: boolean | null; reason?: string | null };
  measured?: { incremental_profit?: LabMetric; vs_no_action?: LabMetric; saved_customers?: LabMetric; n_targeted?: number; contribution_profit?: LabMetric };
  realized?: { contribution_profit?: LabMetric; matches_experiment?: boolean | null; note?: string };
}

/** The running total of a world's decisions. The engine adds; the screen only shows. `basis` says what the total is — and is not. */
export interface LabLedger {
  n_decisions?: number;
  n_followed?: number;
  totals?: { vs_rule?: LabMetric; vs_no_action?: LabMetric };
  basis?: string;
  entries?: LabDecided[];
}

export interface LabWorld {
  lab?: string;
  world_id: string;
  name?: string;
  created_at?: string;
  status?: string;
  error?: string;
  config?: { seed?: number; num_customers?: number; profile?: string; warmup_days?: number };
  timeline?: { start?: string | null; now?: string | null };
  models?: { path?: string | null; kinds?: string[]; trained_run?: string | null };
  note?: string;
  steps?: LabStep[];
  ledger?: LabLedger;
}

/**
 * How far a command got — written by the engine as it goes, so a failure can say what was recorded and where it stopped.
 * `kind: "compare"` uses `strategies · done · current · recorded · cleanup`; `kind: "schedule"` uses
 * `total · completed · completed_until · steps_recorded · current`.
 */
export interface LabJobProgress {
  kind?: string;
  // compare
  step_index?: number;
  attempt?: string;
  strategies?: string[];
  done?: string[];
  recorded?: boolean;
  cleanup?: { removed?: number; not_removed?: { path?: string; reason?: string }[] };
  // schedule
  total?: number;
  completed?: number;
  completed_until?: string | null;
  steps_recorded?: number[];
  /** compare: the strategy id being run · schedule: the segment being run. */
  current?: string | { number?: number; days?: number; strategy?: string | null } | null;
  // auto (`auto` · `explore` · `cycle`): the phase board and the parallel-world counter
  command?: string;
  phases?: { key?: string; label?: string; status?: string; detail?: string | null }[];
  branches?: { total?: number; done?: string[]; current?: string | null };
  /** `cycle` only: the chosen strategy was applied and recorded as this step — written before the next experiment starts. */
  applied?: { step?: number; strategy?: string; at?: string; end?: string; days?: number };
  /**
   * The main-line check the engine ran when a command stopped between changing the main line and saving the world
   * record. When it found the main line no further than the record, `main_line` below reads "unchanged" instead of "changing".
   */
  main_line_check?: LabMainLineCheck;
  /** Whether a hold record (`hold.json`) is on the world after that stop — false when the engine could not leave one. */
  held?: boolean;
  /** Set by a command that found the main line equal to the world record and lifted an earlier hold. */
  hold_released?: { by?: LabHold["by"]; reason?: string | null; held_since?: string; main_line?: LabMainLineCheck };
  /** `cycle` only: "started" once the engine has entered the next automatic experiment — absent if it stopped before that. */
  next_experiment?: string;
  /**
   * `cycle` only: whether the application reached the world record — "applied" (a step carrying this command's id is in
   * the record), "not_applied" (it stopped before the main line was touched), "unknown" (the record could not be read, or
   * it stopped after the main line started changing and before the record was saved). Written when the command closes.
   */
  apply_state?: { state?: string; reason?: string | null; step?: number; at?: string; end?: string };
  /**
   * "changing" from the moment the engine starts changing the main line (applying a treatment or advancing time),
   * "saved" once the world record is written, "unchanged" when a stop was checked and the main line had not moved.
   * A record that ended while this still reads "changing" does not know whether its application was saved.
   */
  main_line?: string;
  /** While a world is being made: customers created and the past recorded so far, week by week. Sums are the engine's. */
  history?: LabHistoryProgress;
}

/** One stretch of simulated time the engine recorded in one go while making a world (a week; the first may be shorter). */
export interface LabWeek {
  start?: string;
  end?: string;
  days?: number;
  events?: number;
}

export interface LabHistoryProgress {
  customers?: number;
  days_total?: number;
  days_done?: number;
  events?: number;
  /** How many stretches the engine planned — the screen draws that many slots and fills them as they finish. */
  weeks_total?: number;
  weeks?: LabWeek[];
  /** Events recorded so far by type — counted from the recorded days and checked against each stretch's own count. */
  by_type?: { status?: string; reason?: string | null; counts?: Record<string, number | null> | null };
}

/** One day of observed purchases. `revenue` is null when a purchase that day had no amount — it is never drawn as 0. */
export interface LabDayRow {
  date?: string;
  orders?: number;
  revenue?: number | null;
}

/**
 * The engine's mark that a timeline block was recorded only after its observation evidence was checked (complete read,
 * no rejected writes, purchases observable). A block that reads "ok" without it was saved before that rule: its zeros
 * may be unread days, so the screen draws none of its values (`blockReason`).
 */
export interface LabEvidence {
  status?: string;
  basis?: string;
}

/** A run of days with the engine's own totals. `status` other than "ok" means there are no rows, and `reason` says why. */
export interface LabDaySeries {
  status?: string;
  reason?: string | null;
  evidence?: LabEvidence | null;
  from?: string;
  to?: string;
  rows?: LabDayRow[];
  days?: number;
  days_without_amount?: number;
  revenue_max?: number | null;
  revenue_total?: number | null;
  orders_total?: number | null;
  /** preview only */
  strategy?: string;
  /** preview only: the branch's own window revenue, and whether the days add up to it (null = could not be compared). */
  window_revenue?: number | null;
  matches_window?: boolean | null;
  note?: string;
}

export interface LabCustomerPair {
  customer_id?: string;
  treatment?: string;
  orders_with?: number;
  orders_without?: number;
  revenue_with?: number;
  revenue_without?: number;
  difference?: number;
}

/** The customers the picked strategy sent something to, seen in two worlds: the one where it was sent and the one where nothing was. */
export interface LabCustomerWorlds {
  status?: string;
  reason?: string | null;
  evidence?: LabEvidence | null;
  strategy?: string;
  against?: string;
  n_targeted?: number;
  buyers_with?: number;
  buyers_without?: number;
  orders_with?: number;
  orders_without?: number;
  bought_more?: number;
  bought_same?: number;
  bought_less?: number;
  amount_unknown?: number;
  revenue_with?: number | null;
  revenue_without?: number | null;
  revenue_difference?: number | null;
  revenue_reason?: string | null;
  others?: { n_with_purchases?: number; changed?: number };
  rows?: LabCustomerPair[];
  rows_order?: string;
  row_scale?: number | null;
  note?: string;
}

/** What an automatic experiment adds to the world's timeline (`step.timeline`). Each block has its own status. */
export interface LabTimelineBlock {
  note?: string;
  /** The main line's days since the last experiment's record (the first one starts at the world's beginning). */
  main?: LabDaySeries;
  /** The next stretch as the picked strategy's parallel world ran it — before any decision. */
  preview?: LabDaySeries;
  customers?: LabCustomerWorlds;
}

export interface LabJob {
  world_id?: string;
  /** The command's own id — the front desk, the engine and the request that started it all check it. */
  job_id?: string;
  command?: string;
  /** What the command was asked to do, as the engine recorded it (for `cycle`: `from_step` · `strategy`). */
  args?: Record<string, unknown>;
  /** `starting` (accepted, engine loading) · `running` · `done` · `failed` · `refused` (the engine declined the request). */
  status?: string;
  stage?: string;
  accepted_at?: string | null;
  started_at?: string;
  updated_at?: string;
  seconds?: number;
  error?: string | null;
  log?: { t?: number; message?: string }[];
  progress?: LabJobProgress | null;
  /** Set when the front desk closed the record because the engine ended without doing so. */
  closed_by?: string;
}

export interface LabProposal {
  command?: string;
  strategies?: string[];
  strategy?: string | null;
  days?: number;
  budget_krw?: number | null;
  arms?: string[];
  rule?: LabRule | null;
  rationale?: string;
}

export interface LabAgentRecord {
  index?: number;
  created_at?: string;
  status?: string;
  reason?: string | null;
  model?: string | null;
  based_on_steps?: number;
  question?: string | null;
  /** How many earlier turns were sent along with this question (conversation). */
  history_turns?: number;
  /** One-line conclusion — absent in records written before 2026-12-10. */
  headline?: string | null;
  summary?: string | null;
  findings?: string[];
  cautions?: string[];
  /** Questions the agent suggests asking next — the screen draws them as buttons. */
  followups?: string[];
  proposal?: LabProposal | null;
  proposal_rejected_reason?: string | null;
}

/** The world record's main line compared with the main root's own run records — the engine's judgement, read as is. */
export interface LabMainLineCheck {
  /** "same" · "ahead" (the main line advanced, the record was not saved) · "damaged" · "unknown" (could not be compared). */
  state?: string;
  reason?: string | null;
  recorded_run_id?: string | null;
  head_run_id?: string | null;
  checked_at?: string;
}

/**
 * `hold.json` — left on a world when a command's application could not be confirmed as saved (#381 re-review). While
 * it exists the engine refuses to change the main line, and the screen locks the buttons that would. Only the engine
 * writes or removes it: it is lifted when a main-line check finds the main line equal to the world record.
 *
 * The engine writes it **before** it changes the main line (`status: "changing"`) and removes it once the world record
 * is saved, so a command that dies in between leaves it behind. A stop that could still run its check rewrites it as
 * `"held"` with the result. `"unsettled"` is never in the file: the page uses it for a hold it read off the last
 * command's own record (`standingHold`) when that record says the application is unknown and no hold file exists.
 */
export interface LabHold {
  /** "changing" · "held" in the file; "unsettled" when read off the job record by the page. */
  status?: string;
  /** "job.json" when the engine moved the hold here from the previous command's record before a new command replaced it. */
  carried_from?: string;
  created_at?: string;
  updated_at?: string;
  /** The command that left the hold. */
  by?: { job_id?: string; command?: string; args?: Record<string, unknown> } | null;
  reason?: string | null;
  main_line?: LabMainLineCheck;
  /** The engine's own sentence on what lifts it. */
  release?: string;
  /** Set by the reader when the file exists but cannot be parsed — still a hold. */
  unreadable?: string;
}
