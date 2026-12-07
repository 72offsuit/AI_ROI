/**
 * The automatic experiment's screens: the live board while it runs, and the decision once it is done.
 *
 * The lab used to be a long form — pick strategies, a budget, treatments, a model, then read tables. The product
 * is not for designing experiments; it is for deciding what to send. So the engine runs the standard portfolio on
 * one click and these components answer, in this order: who to send to and how much more it left → the seven ways
 * side by side → the four checks → one button. Everything else (budget scenarios, the customer list, the
 * prediction) sits below, and hand-made experiments stay available one step further down.
 *
 * Reading rules are unchanged (AGENTS.md): every number is one the engine wrote (`world.json`), a value whose
 * status is not "ok" is the words 계산 불가 with its reason, row order is the record's order, and nothing here ranks
 * or recomputes. The verdict is the engine's, by a rule fixed before the results (`decision.rule`); the strongest
 * word it has is 적용 후보 — one run of one world is not a recommendation to ship, and the screen says so.
 */
import type { LabDecided, LabDecisionCheck, LabJob, LabLedger, LabMetric, LabStep, LabStrategyRow } from "@/lib/artifacts/lab-types";
import { armTitle, jobNotice, phaseWord, strategyPlain, strategyTitle, strategyWho, verdictMark, verdictWords } from "@/lib/format/lab";
import { fmtDec, fmtInt, fmtKrw, fmtPct, fmtSeconds, fmtStamp, isNum } from "@/lib/format/sprint";
import { StateChip } from "@/components/StateChip";
import { DecideButton } from "@/components/lab/controls";
import { LiveHistory, RecordedEvents } from "@/components/lab/timeline";
import { Prediction, QUADRANT } from "@/components/lab/views";
import { LabeledBars } from "@/components/sprint/charts";
import { Section, TableWrap, TD, TDR, TH, THR } from "@/components/sprint/SprintFrame";
import { Txt, Val } from "@/components/sprint/Value";

/** How many rows of the target list the screen shows — the record's first rows, in the record's order. */
const TARGET_ROWS = 5;
const okValue = (m: LabMetric | undefined | null): number | null => (m && m.status === "ok" && isNum(m.value) ? m.value : null);

/** "S3" → "S3 · AI ② + 쿠폰 효과 예측"; "S3 · 예산 50%" keeps its budget tail. Labels are the engine's. */
function branchName(label: string): string {
  const [id, ...rest] = label.split(" · ");
  const name = strategyPlain(id);
  return name === null ? label : [`${id} · ${name}`, ...rest].join(" · ");
}

/**
 * The start screen promises three things; the board shows the same three, with the engine's own stages as ticks
 * inside each. A stage the table does not know lands in the middle group and is shown as the engine named it.
 */
const GROUPS: { title: string; keys: string[] }[] = [
  { title: "가상 고객을 만듭니다", keys: ["create", "history"] },
  { title: "일곱 가지 방법을 한꺼번에 실험합니다", keys: ["predict", "branches", "budget"] },
  { title: "무엇을 고를지 정리합니다", keys: ["decide"] },
];
const APPLY_GROUP = { title: "고른 방법을 적용해 시간을 보냅니다", keys: ["apply"] };

/** What is happening now, as a sentence. `made` and `span` are the engine's own words for the size and the length. */
function nowLine(key: string | undefined, made: string | null, span: string | null): string | null {
  if (key === "create") return made === null ? "가상 고객을 만드는 중입니다" : `가상 고객 ${made}을 만드는 중입니다`;
  if (key === "history") return made === null || span === null ? "고객의 지난 생활을 만드는 중입니다" : `고객 ${made}의 ${span}을 만드는 중입니다`;
  if (key === "predict") return "누가 떠날지, 쿠폰이 통할지 예측하는 중입니다";
  if (key === "branches") return "일곱 가지 방법을 평행 세계에서 실험하는 중입니다";
  if (key === "budget") return "예산을 절반 · 두 배로 바꿔 다시 실험하는 중입니다";
  if (key === "decide") return "결과를 정리하는 중입니다";
  if (key === "apply") return "고른 방법을 적용해 시간을 보내는 중입니다";
  return null;
}

/** The live board: where the run is, and which parallel worlds have finished. Re-read by the page while it runs. */
export function AutoProgress({ job, estimate = null, created = null }: { job: LabJob; estimate?: string | null; created?: LabStep | null }) {
  const notice = jobNotice(job);
  const phases = job.progress?.phases ?? [];
  const branches = job.progress?.branches;
  const done = Array.isArray(branches?.done) ? branches.done : [];
  const current = typeof branches?.current === "string" ? branches.current : null;
  const log = Array.isArray(job.log) ? job.log : [];
  const running = phases.find((phase) => phase.status === "running");
  const detailOf = (key: string): string | null => {
    const detail = phases.find((phase) => phase.key === key)?.detail;
    return typeof detail === "string" && detail.length > 0 ? detail : null;
  };
  const headline = job.status === "starting" ? "준비 중 — 곧 시작합니다" : (nowLine(running?.key, detailOf("create"), detailOf("history")) ?? running?.label ?? notice?.title ?? "진행 상황을 읽는 중입니다");
  const groups = phases.some((phase) => phase.key === "apply") ? [APPLY_GROUP, GROUPS[1], GROUPS[2]] : GROUPS;
  const known = new Set(groups.flatMap((group) => group.keys));
  const stray = phases.filter((phase) => typeof phase.key !== "string" || !known.has(phase.key));
  return (
    <section className="flex flex-col gap-lg rounded-lg border border-primary bg-surface p-lg" aria-live="polite">
      <div>
        <p className="text-label-md text-primary">{job.status === "starting" ? "시작 대기" : "자동 실험 중"}</p>
        <h2 className="mt-xs text-headline-lg text-text">{headline}</h2>
        <p className="mt-xs text-body-md text-text-secondary">
          끝나면 이 화면이 결정 화면으로 바뀝니다{estimate === null ? "" : ` · ${estimate}`}. 다른 화면을 보다가 돌아와도 됩니다.
        </p>
      </div>

      {phases.length === 0 ? (
        <div className="flex flex-col gap-xs rounded-lg border border-border bg-surface-muted px-base py-md">
          <p className="text-label-md text-text">요청을 접수했습니다. 엔진이 뜨면 단계가 여기에 차례로 나옵니다.</p>
          <p className="text-body-sm text-text-secondary">보통 몇 초 안에 바뀝니다. 1분이 넘도록 이 상태면 엔진이 뜨지 못한 것입니다 — 대시보드를 띄운 터미널의 출력과 AIROI_PYTHON 을 확인합니다.</p>
        </div>
      ) : (
        <ol className="grid grid-cols-1 gap-sm md:grid-cols-3" aria-label="자동 실험 단계">
          {groups.map((group, i) => {
            const mine = [...phases.filter((phase) => typeof phase.key === "string" && group.keys.includes(phase.key)), ...(i === 1 ? stray : [])];
            const on = mine.some((phase) => phase.status === "running");
            const over = mine.length > 0 && mine.every((phase) => phase.status === "done" || phase.status === "skipped");
            return (
              <li
                key={group.title}
                aria-current={on ? "step" : undefined}
                className={`flex gap-md rounded-lg border px-base py-md ${on ? "border-primary bg-surface-selected" : over ? "border-border bg-surface" : "border-border bg-surface-muted"}`}
              >
                <span
                  aria-hidden="true"
                  className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-full font-mono text-label-md ${on || over ? "bg-primary text-on-primary" : "border border-border-control bg-surface text-text-secondary"}`}
                >
                  {i + 1}
                </span>
                <div className="min-w-0">
                  <p className={`text-label-md ${on || over ? "text-text" : "text-text-secondary"}`}>{group.title}</p>
                  <ul className="mt-xs flex flex-col gap-xs">
                    {mine.map((phase, k) => (
                      <li key={phase.key ?? k} className="text-body-sm text-text-secondary">
                        <span className={phase.status === "running" ? "font-semibold text-primary" : ""}>{phaseWord(phase.status)}</span> · {phase.label ?? "단계 미표기"}
                        {typeof phase.detail === "string" && phase.detail.length > 0 ? <span className="text-text"> · {phase.detail}</span> : null}
                      </li>
                    ))}
                  </ul>
                </div>
              </li>
            );
          })}
        </ol>
      )}

      {/* 가상 고객의 지난 생활이 기록되는 과정 — 엔진이 주마다 적는 값을 그대로 그린다. 세계가 다 만들어지면 그 기록의 종류별 건수 */}
      <LiveHistory history={job.progress?.history} />
      <RecordedEvents created={created} history={job.progress?.history} />

      {isNum(branches?.total) && branches.total > 0 ? (
        <div className="flex flex-col gap-sm">
          <p className="text-label-md text-text">
            평행 세계 — 같은 고객 · 같은 시점에서 갈라 방법마다 따로 돌립니다 · <Val text={fmtInt(done.length)} /> / <Val text={fmtInt(branches.total)} /> 끝남
          </p>
          {/* 끝난 세계의 수를 그대로 그린 막대 — 순위나 결과가 아니다 */}
          <div className="h-2 w-full overflow-hidden rounded-full bg-surface-muted" aria-hidden="true">
            <div className="obs-transition h-full rounded-full bg-primary" style={{ width: `${(done.length / branches.total) * 100}%` }} />
          </div>
          <ul className="grid grid-cols-2 gap-sm md:grid-cols-3 xl:grid-cols-5">
            {done.map((label) => (
              <li key={label} className="rounded-md border border-border bg-surface px-md py-sm">
                <StateChip state="ok" label="끝남" />
                <span className="mt-xs block text-body-sm text-text">{branchName(label)}</span>
              </li>
            ))}
            {current === null ? null : (
              <li className="rounded-md border border-primary bg-surface-selected px-md py-sm">
                <span className="text-body-sm font-semibold text-primary">진행 중</span>
                <span className="mt-xs block text-body-sm text-text">{branchName(current)}</span>
              </li>
            )}
          </ul>
          <p className="text-body-sm text-text-secondary">실험이 다 끝나기 전의 순서는 보여 주지 않습니다 — 중간 결과로 먼저 판단하지 않기 위해서입니다.</p>
        </div>
      ) : null}

      <details className="text-body-sm text-text-secondary">
        <summary className="cursor-pointer">엔진 기록 보기</summary>
        <ol className="mt-sm flex flex-col gap-xs text-text">
          {log.map((line, i) => (
            <li key={i} className="flex gap-md">
              <span className="w-16 shrink-0 text-right font-mono text-text-secondary">{fmtSeconds(line.t)}</span>
              <span>{line.message}</span>
            </li>
          ))}
        </ol>
        <p className="mt-sm">
          접수 <Txt text={fmtStamp(job.accepted_at ?? job.started_at)} /> · 마지막 기록 <Txt text={fmtStamp(job.updated_at)} />
        </p>
      </details>
    </section>
  );
}

/** One check as a compact cell: pass chip, the question, and the number it rests on. */
function CheckCell({ check }: { check: LabDecisionCheck }) {
  const figure =
    check.unit === "rate" ? (
      <>
        <Val text={fmtPct(check.value)} /> <span className="text-text-secondary">(전체 <Val text={fmtPct(check.limit)} />)</span>
      </>
    ) : check.key === "within_budget" ? (
      <>
        <Val text={fmtKrw(check.value)} /> <span className="text-text-secondary">/ 상한 <Val text={fmtKrw(check.limit)} /></span>
      </>
    ) : (
      <Val text={fmtKrw(check.value, true)} />
    );
  return (
    <li className="flex flex-col gap-xs rounded-md border border-border bg-surface-muted px-md py-sm">
      <span className="flex items-center gap-sm">
        <span className="shrink-0 whitespace-nowrap">
          {check.pass === true ? <StateChip state="ok" label="통과" /> : check.pass === false ? <StateChip state="violation" label="통과하지 못함" /> : <StateChip state="not_run" label="판정하지 못함" />}
        </span>
        <span className="text-body-sm text-text-secondary">{check.label ?? "확인 항목 미표기"}</span>
      </span>
      <span className="text-label-md text-text">{figure}</span>
    </li>
  );
}

/**
 * The answer, first — and the whole argument in one view: who to send to and how much more it left, the seven ways
 * side by side, the four checks of the rule each with its number, the one button, and two light lines of caution
 * right under it. Choosing a different way is one step down, in the same card.
 */
export function DecisionHero({ step, worldId, canAct }: { step: LabStep; worldId: string; canAct: boolean }) {
  const decision = step.decision;
  const words = verdictWords(decision);
  const pick = typeof decision?.pick === "string" ? decision.pick : null;
  const rows = step.strategies ?? [];
  const row = rows.find((r) => r.id === pick);
  const keep = decision?.verdict === "keep_rule";
  const checks = decision?.checks ?? [];
  const who = strategyWho(pick);
  const headline =
    pick === null
      ? "이번 실험으로는 무엇을 고를지 정하지 못했습니다"
      : keep
        ? "이번에는 기존 규칙대로 보낼 때 가장 많이 남았습니다"
        : who === null
          ? `「${strategyPlain(pick) ?? pick}」(으)로 보낼 때 가장 많이 남았습니다`
          : `${who} ${fmtInt(row?.n_targeted) ?? "?"}명에게 보낼 때 가장 많이 남았습니다`;
  return (
    <section className="flex flex-col gap-md rounded-lg border border-primary bg-surface p-lg">
      <div className="flex flex-col gap-sm">
        <p className="text-label-md text-text-secondary">
          결정할 것 — <Txt text={fmtStamp(step.at)} /> 시점, 다음 <Val text={fmtInt(step.days)} />일 동안 누구에게 무엇을 보낼까
        </p>
        <h2 className="text-headline-lg text-text">{headline}</h2>
        {pick === null || keep ? null : (
          <p className="flex flex-wrap items-baseline gap-x-md gap-y-xs">
            <span className="text-body-md text-text-secondary">기존 규칙보다</span>
            <span className="text-headline-lg text-primary"><Val text={fmtKrw(okValue(row?.incremental_profit), true)} /></span>
            <span className="text-body-md text-text-secondary">
              · <Val text={fmtInt(step.days)} />일 · 아무것도 하지 않을 때보다 <Val text={fmtKrw(okValue(row?.vs_no_action), true)} />
            </span>
          </p>
        )}
        <div className="flex flex-wrap items-center gap-sm">
          <StateChip state={words.state} label={words.title} />
          {pick === null ? null : <span className="text-body-sm text-text-secondary">{strategyTitle(pick)}</span>}
        </div>
      </div>

      {rows.length === 0 ? null : (
        <div id="others" className="scroll-mt-lg">
          <p className="text-label-md text-text-secondary">
            일곱 가지 방법을 같은 고객 · 같은 <Val text={fmtInt(step.days)} />일로 실험한 결과 — 기존 규칙보다 얼마나 더 남겼나(0 선 왼쪽은 손해)
          </p>
          <LabeledBars
            ariaLabel="방법별 기존 규칙 대비 이익 차이"
            rows={rows.map((r) => {
              const v = okValue(r.incremental_profit);
              return {
                key: r.id,
                title: strategyTitle(r.id),
                sub: r.status === "ok" ? null : `계산하지 못함 — ${r.reason ?? "사유 미표기"}`,
                value: v,
                display: fmtKrw(v, true),
                mark: r.id === pick ? verdictMark(decision) : null,
                highlight: r.id === pick,
              };
            })}
          />
        </div>
      )}

      {checks.length === 0 ? (
        <p className="text-body-md text-text"><StateChip state="not_run" label="확인하지 못함" /> <Txt text={decision?.reason} /></p>
      ) : (
        <div className="flex flex-col gap-xs">
          <p className="text-label-md text-text-secondary">근거 — 결과를 보기 전에 정해 둔 확인 네 가지</p>
          <ul className="grid grid-cols-1 gap-sm md:grid-cols-2 xl:grid-cols-4">
            {checks.map((check) => (
              <CheckCell key={check.key ?? check.label} check={check} />
            ))}
          </ul>
        </div>
      )}

      <div className="flex flex-col gap-sm">
        <div className="flex flex-wrap items-start gap-md">
          {pick === null ? null : (
            <DecideButton worldId={worldId} from={step.index} strategy={pick} label={`${words.action} — ${fmtInt(step.days) ?? "?"}일 뒤 다음 실험까지`} disabled={!canAct} />
          )}
        </div>
        <ul className="flex flex-col gap-xs border-l-2 border-(--obs-provisional-border) pl-md text-body-sm text-text-secondary" role="note">
          {(decision?.cautions ?? []).map((line) => (
            <li key={line}>{line}</li>
          ))}
          <li>고르는 것은 사람입니다. 누르면 이 방법으로 <Val text={fmtInt(step.days)} />일을 보낸 뒤 다시 실험합니다.</li>
        </ul>
        {(decision?.not_ok ?? []).length === 0 ? null : (
          <ul className="text-body-sm text-text">
            {(decision?.not_ok ?? []).map((line) => (
              <li key={line}><StateChip state="not_run" label="끝나지 않은 방법" /> {line}</li>
            ))}
          </ul>
        )}
        <details className="text-body-sm text-text-secondary">
          <summary className="cursor-pointer">다른 방법으로 진행하기</summary>
          <div className="mt-sm flex flex-wrap gap-sm">
            {rows.filter((r) => r.status === "ok" && r.id !== pick).map((r) => (
              <DecideButton key={r.id} worldId={worldId} from={step.index} strategy={r.id} label={r.id === "S0" ? "S0 · 보내지 않고 진행" : `${strategyTitle(r.id)}(으)로 진행`} tone="quiet" disabled={!canAct} />
            ))}
          </div>
        </details>
        <details className="text-body-sm text-text-secondary">
          <summary className="cursor-pointer">결정 규칙 전문</summary>
          <p className="mt-xs text-text"><Txt text={decision?.rule} /></p>
        </details>
      </div>
    </section>
  );
}

/** True when a scenario row lacks any of the figures its detail table shows. */
const lacking = (r: LabStrategyRow): boolean =>
  okValue(r.conversion_rate) === null || okValue(r.saved_customers) === null || okValue(r.metrics?.revenue) === null || okValue(r.incremental_profit) === null || okValue(r.return_per_won) === null;

/** The assignment's budget scenarios (50 · 100 · 200 %), measured by re-running the best AI strategy — not estimated. */
export function BudgetScenarios({ step }: { step: LabStep }) {
  const b = step.budget_scenarios;
  if (b === undefined || b === null) return null;
  const rows: LabStrategyRow[] = b.rows ?? [];
  return (
    <Section
      title="예산을 바꾸면"
      note={`가장 많이 남긴 AI 방법(${strategyTitle(b.strategy)})을 기준 예산의 절반과 두 배로 다시 실험했습니다. 기준 예산은 기존 규칙이 지금 쓰겠다고 계획한 비용입니다.`}
    >
      {b.status !== "ok" || rows.length === 0 ? (
        <p className="text-body-md text-text"><StateChip state="not_run" label="예산 실험 없음" /> <Txt text={b.reason} /></p>
      ) : (
        <>
          <LabeledBars
            ariaLabel="예산별 기존 규칙 대비 이익 차이"
            rows={rows.map((r) => {
              const v = okValue(r.incremental_profit);
              return {
                key: String(r.share),
                title: `예산 ${isNum(r.share) ? (fmtInt(r.share * 100) ?? "?") : "?"}% · ${fmtKrw(r.budget_krw) ?? "계산 불가"}`,
                sub: `보내는 고객 ${fmtInt(r.n_targeted) ?? "계산 불가"}명 · 계획 비용 ${fmtKrw(r.planned_cost_krw) ?? "계산 불가"}`,
                value: v,
                display: fmtKrw(v, true),
                highlight: r.share === 1,
              };
            })}
          />
          {/* 값이 빠진 칸이 하나라도 있으면 열어 둔다 — 결손을 접어서 숨기지 않는다(DG-11) */}
          <details className="text-body-sm text-text-secondary" open={rows.some(lacking)}>
            <summary className="cursor-pointer">나머지 지표 — 구매한 비율 · 지킨 고객 · 매출 · 쓴 돈 1원당</summary>
            <div className="mt-sm">
              <TableWrap label="예산 시나리오별 결과">
                <thead>
                  <tr>
                    <th className={TH}>예산</th>
                    <th className={THR}>보내는 고객</th>
                    <th className={THR}>구매한 비율</th>
                    <th className={THR}>지킨 고객</th>
                    <th className={THR}>매출</th>
                    <th className={THR}>기존 규칙 대비 이익</th>
                    <th className={THR}>쓴 돈 1원당</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r) => (
                    <tr key={String(r.share)}>
                      <td className={TD}>{isNum(r.share) ? `${fmtInt(r.share * 100) ?? "?"}%` : "비율 미표기"}</td>
                      <td className={TDR}><Val text={fmtInt(r.n_targeted)} />명</td>
                      <td className={TDR}><Val text={fmtPct(okValue(r.conversion_rate))} /></td>
                      <td className={TDR}><Val text={fmtInt(okValue(r.saved_customers))} />명</td>
                      <td className={TDR}><Val text={fmtKrw(okValue(r.metrics?.revenue))} /></td>
                      <td className={TDR}><Val text={fmtKrw(okValue(r.incremental_profit), true)} /></td>
                      <td className={TDR}>
                        <Val text={fmtDec(okValue(r.return_per_won), 2)} />
                        {okValue(r.return_per_won) === null && r.return_per_won?.reason ? <span className="block max-w-40 whitespace-normal text-body-sm text-text-secondary">{r.return_per_won.reason}</span> : "원"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </TableWrap>
              <ul className="mt-sm">
                <li>구매한 비율 — <Txt text={b.definitions?.conversion_rate} /></li>
                <li>지킨 고객 — <Txt text={b.definitions?.saved_customers} /></li>
                <li>쓴 돈 1원당 — <Txt text={b.definitions?.return_per_won} /></li>
              </ul>
            </div>
          </details>
        </>
      )}
    </Section>
  );
}

/**
 * Who gets what: the four kinds of customers the prediction sees, then the picked strategy's customers with the
 * seven columns the assignment asks for. A preview; the file has all. The prediction's detail is one step down.
 */
export function TargetList({ step }: { step: LabStep }) {
  const t = step.targets;
  if (t === undefined || t === null) return null;
  const rows = (t.preview ?? []).slice(0, TARGET_ROWS);
  const missing = Object.entries(t.missing ?? {});
  const kinds = Object.entries(step.prediction?.quadrants?.counts ?? {}).filter(([name]) => name !== "UNSCORED");
  return (
    <Section
      title="누구에게 무엇을 보내나"
      note={
        t.status === "ok"
          ? `${strategyTitle(t.strategy)} 이(가) 고른 고객 ${fmtInt(t.n) ?? "?"}명입니다. 표의 순서는 과제가 정한 우선순위(쿠폰 효과 × 고객 가치)이고, 이 방법이 고객을 고른 기준과는 다를 수 있습니다.`
          : undefined
      }
    >
      {kinds.length === 0 ? null : (
        <dl className="grid grid-cols-2 gap-sm md:grid-cols-4" aria-label="예측으로 나눈 고객 네 종류">
          {kinds.map(([name, n]) => (
            <div key={name} className="rounded-md border border-border bg-surface-muted px-md py-sm">
              <dt className="text-body-sm text-text-secondary">{QUADRANT[name] ?? name}</dt>
              <dd className="text-headline-sm text-text"><Val text={fmtInt(n)} />명</dd>
            </div>
          ))}
        </dl>
      )}
      {t.status !== "ok" ? (
        <p className="text-body-md text-text"><StateChip state="not_run" label="대상 목록 없음" /> <Txt text={t.reason} /></p>
      ) : (
        <>
          <TableWrap label="대상 고객 목록(미리 보기)">
            <thead>
              <tr>
                <th className={TH}>고객</th>
                <th className={THR}>떠날 확률</th>
                <th className={THR}>쿠폰 효과</th>
                <th className={THR}>고객 가치(12개월)</th>
                <th className={TH}>고객 종류(예측)</th>
                <th className={THR}>우선순위</th>
                <th className={TH}>보낼 것</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.customer_id}>
                  <td className={TD}><code className="font-mono text-body-sm"><Txt text={r.customer_id} /></code></td>
                  <td className={TDR}><Val text={fmtPct(r.churn_probability)} /></td>
                  <td className={TDR}><Val text={fmtPct(r.uplift_score)} /></td>
                  <td className={TDR}><Val text={fmtKrw(r.clv)} /></td>
                  <td className={TD}><Txt text={typeof r.segment === "string" ? (QUADRANT[r.segment] ?? r.segment) : null} /></td>
                  <td className={TDR}><Val text={fmtKrw(r.priority_score)} /></td>
                  <td className={TD}><Txt text={typeof r.recommended_action === "string" ? armTitle(r.recommended_action) : null} /></td>
                </tr>
              ))}
            </tbody>
          </TableWrap>
          <p className="text-body-sm text-text-secondary">
            전체 <Val text={fmtInt(t.n)} />명 중 위에서 <Val text={fmtInt(rows.length)} />명입니다. 전체 목록은 결과 폴더에 파일(<code className="font-mono"><Txt text={t.file} /></code>)로 저장됩니다. 고객 종류는 예측이고, 한 사람 한 사람의 실제 효과는 관찰되지 않습니다.
          </p>
          {missing.length === 0 ? null : (
            <ul className="text-body-sm text-text">
              {missing.map(([key, why]) => (
                <li key={key}><StateChip state="not_run" label={`${key} 없음`} /> {why}</li>
              ))}
            </ul>
          )}
        </>
      )}
      <details className="text-body-sm text-text-secondary" open={Object.keys(step.prediction?.scores_missing ?? {}).length > 0}>
        <summary className="cursor-pointer">예측 자세히 — 떠날 확률 분포와 모델</summary>
        <div className="mt-sm"><Prediction step={step} /></div>
      </details>
    </Section>
  );
}

/**
 * What the decisions so far added up to, in one line — the engine's ledger, shown as it is. The total is the sum of
 * what each automatic experiment measured for the chosen strategy; the engine's own sentence says what it is not.
 */
export function LedgerStrip({ ledger }: { ledger: LabLedger | null | undefined }) {
  if (ledger === null || ledger === undefined || !isNum(ledger.n_decisions) || ledger.n_decisions < 1) return null;
  const rule = ledger.totals?.vs_rule;
  const nothing = ledger.totals?.vs_no_action;
  return (
    <section className="flex flex-col gap-xs rounded-lg border border-border bg-surface px-base py-sm" aria-label="지금까지의 결정이 남긴 것">
      <p className="flex flex-wrap items-baseline gap-x-md gap-y-xs text-body-md text-text">
        <span>지금까지 결정 <span className="text-label-md"><Val text={fmtInt(ledger.n_decisions)} />번</span></span>
        <span aria-hidden="true" className="text-text-secondary">·</span>
        <span>기존 규칙보다 <span className="text-headline-sm text-primary"><Val text={fmtKrw(okValue(rule), true)} /></span></span>
        <span aria-hidden="true" className="text-text-secondary">·</span>
        <span>아무것도 하지 않을 때보다 <span className="text-label-md"><Val text={fmtKrw(okValue(nothing), true)} /></span></span>
      </p>
      {okValue(rule) === null && rule?.reason ? <p className="text-body-sm text-text">기존 규칙 대비 합계 — {rule.reason}</p> : null}
      {okValue(nothing) === null && nothing?.reason && nothing.reason !== rule?.reason ? <p className="text-body-sm text-text">아무것도 하지 않을 때 대비 합계 — {nothing.reason}</p> : null}
      <p className="text-body-sm text-text-secondary"><Txt text={ledger.basis} /></p>
    </section>
  );
}

/**
 * One automatic experiment as one line of the decision log — when, what was applied, and what that experiment measured.
 * `entry` is the ledger's line for the applied step (re-derived by the engine from the step records); a decision applied
 * under other conditions than its experiment, or one that could not be checked, says so instead of being called the same.
 */
export function DecisionLogLine({ step, applied, entry }: { step: LabStep; applied: LabStep | null; entry: LabDecided | null }) {
  const pick = step.decision?.pick ?? null;
  const decided = entry ?? applied?.decided ?? null;
  const took = decided?.applied ?? applied?.applied?.id ?? null;
  const shown = applied === null ? pick : took;
  const row = (step.strategies ?? []).find((r) => r.id === shown);
  const verified = decided?.conditions?.verified;
  return (
    <li className="flex flex-wrap items-center gap-x-md gap-y-xs border-t border-border py-sm text-body-sm text-text first:border-t-0">
      <span className="whitespace-nowrap text-label-md">
        <Txt text={fmtStamp(step.at)} />{applied === null ? null : <> ~ <Txt text={fmtStamp(applied.end)} /></>}
      </span>
      <span>{typeof shown === "string" && shown.length > 0 && shown !== "S0" ? strategyTitle(shown) : shown === "S0" ? "S0 · 보내지 않고 진행" : "선택 없음"}{applied === null ? "" : " 적용"}</span>
      <span className="whitespace-nowrap text-text-secondary">기존 규칙보다 <Val text={fmtKrw(okValue(row?.incremental_profit), true)} /></span>
      {applied === null ? (
        <StateChip state="provisional" label="결정 대기" />
      ) : decided?.followed === false ? (
        <span className="text-text-secondary">엔진이 고른 것은 {typeof pick === "string" ? strategyTitle(pick) : "없음"}</span>
      ) : null}
      {applied === null || decided === null ? null : verified === false ? (
        <span className="flex flex-wrap items-center gap-xs"><StateChip state="violation" label="그 실험과 다른 조건으로 적용됨" /> <Txt text={decided.conditions?.reason} /></span>
      ) : verified !== true ? (
        <span className="flex flex-wrap items-center gap-xs"><StateChip state="not_run" label="적용 조건을 대조하지 못함" /> <Txt text={decided.conditions?.reason} /></span>
      ) : decided.realized?.matches_experiment === false ? (
        <StateChip state="violation" label="적용 결과가 실험에서 잰 값과 다름" />
      ) : decided.realized?.matches_experiment === true ? (
        <span className="text-text-secondary">· 적용 결과는 실험에서 잰 값과 같음</span>
      ) : null}
    </li>
  );
}
