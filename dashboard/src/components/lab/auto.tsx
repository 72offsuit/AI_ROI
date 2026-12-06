/**
 * The automatic experiment's screens: the live board while it runs, and the decision once it is done.
 *
 * The lab used to be a long form — pick strategies, a budget, treatments, a model, then read tables. The product
 * is not for designing experiments; it is for deciding what to send. So the engine runs the standard portfolio on
 * one click and these components answer, in this order: what should I do → why → what else was tried → what if
 * the budget changes → who exactly gets what. Hand-made experiments stay available one step down.
 *
 * Reading rules are unchanged (AGENTS.md): every number is one the engine wrote (`world.json`), a value whose
 * status is not "ok" is the words 계산 불가 with its reason, row order is the record's order, and nothing here ranks
 * or recomputes. The verdict is the engine's, by a rule fixed before the results (`decision.rule`); the strongest
 * word it has is 적용 후보 — one run of one world is not a recommendation to ship, and the screen says so.
 */
import type { LabDecisionCheck, LabJob, LabLedger, LabMetric, LabStep, LabStrategyRow } from "@/lib/artifacts/lab-types";
import { armTitle, jobNotice, phaseWord, strategyPlain, strategyShort, strategyTitle, verdictWords } from "@/lib/format/lab";
import { fmtDec, fmtInt, fmtKrw, fmtPct, fmtSeconds, fmtStamp, isNum } from "@/lib/format/sprint";
import { quadrantGloss } from "@/lib/format/sprint-customers";
import { StateChip } from "@/components/StateChip";
import { DecideButton } from "@/components/lab/controls";
import { LabeledBars } from "@/components/sprint/charts";
import { Section, TableWrap, TD, TDR, TH, THR } from "@/components/sprint/SprintFrame";
import { Txt, Val } from "@/components/sprint/Value";

/** How many rows of the target list the screen shows — the record's first rows, in the record's order. */
const TARGET_ROWS = 8;
const okValue = (m: LabMetric | undefined | null): number | null => (m && m.status === "ok" && isNum(m.value) ? m.value : null);
const plain = (id: unknown): string => strategyPlain(id) ?? (typeof id === "string" ? id : "전략 미표기");

/** The live board: where the run is, and which parallel worlds have finished. Re-read by the page while it runs. */
export function AutoProgress({ job }: { job: LabJob }) {
  const notice = jobNotice(job);
  const phases = job.progress?.phases ?? [];
  const branches = job.progress?.branches;
  const done = Array.isArray(branches?.done) ? branches.done : [];
  const current = typeof branches?.current === "string" ? branches.current : null;
  const log = Array.isArray(job.log) ? job.log : [];
  const running = phases.find((phase) => phase.status === "running");
  return (
    <section className="flex flex-col gap-lg rounded-lg border border-primary bg-surface p-lg" aria-live="polite">
      <div>
        <p className="text-label-md text-primary">{job.status === "starting" ? "시작 대기" : "자동 실험 중"}</p>
        <h2 className="mt-xs text-headline-lg text-text">
          {job.status === "starting" ? "준비 중 — 곧 시작합니다" : typeof running?.label === "string" ? running.label : (notice?.title ?? "진행 상황을 읽는 중입니다")}
        </h2>
        <p className="mt-xs text-body-md text-text-secondary">
          {current === null ? "끝나면 이 화면이 결정 화면으로 바뀝니다. 다른 화면을 보다가 돌아와도 됩니다." : `지금 — ${branchName(current)} · 끝나면 이 화면이 결정 화면으로 바뀝니다.`}
        </p>
      </div>
      {phases.length > 0 ? null : (
        <div className="flex flex-col gap-xs rounded-lg border border-border bg-surface-muted px-base py-md">
          <p className="text-label-md text-text">요청을 접수했습니다. 엔진이 뜨면 단계가 여기에 차례로 나옵니다.</p>
          <p className="text-body-sm text-text-secondary">보통 몇 초 안에 바뀝니다. 1분이 넘도록 이 상태면 엔진이 뜨지 못한 것입니다 — 대시보드를 띄운 터미널의 출력과 AIROI_PYTHON 을 확인합니다.</p>
        </div>
      )}

      <ol className="grid grid-cols-1 gap-sm md:grid-cols-3 xl:grid-cols-6" aria-label="자동 실험 단계">
        {phases.map((phase, i) => {
          const on = phase.status === "running";
          const over = phase.status === "done";
          return (
            <li
              key={phase.key ?? i}
              aria-current={on ? "step" : undefined}
              className={`flex flex-col gap-xs rounded-lg border px-base py-md ${
                on ? "border-primary bg-surface-selected" : over ? "border-border bg-surface" : "border-border bg-surface-muted"
              }`}
            >
              <span className={`text-body-sm ${on ? "font-semibold text-primary" : "text-text-secondary"}`}>
                <span className="font-mono">{i + 1}</span> · {phaseWord(phase.status)}
              </span>
              <span className={`text-label-md ${on || over ? "text-text" : "text-text-secondary"}`}>{phase.label ?? "단계 미표기"}</span>
              {typeof phase.detail === "string" && phase.detail.length > 0 ? <span className="text-body-sm text-text-secondary">{phase.detail}</span> : null}
            </li>
          );
        })}
      </ol>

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

      <details className="rounded-md border border-border bg-surface-muted px-base py-sm">
        <summary className="cursor-pointer text-label-md text-text">엔진 기록 보기</summary>
        <ol className="mt-sm flex flex-col gap-xs text-body-sm text-text">
          {log.map((line, i) => (
            <li key={i} className="flex gap-md">
              <span className="w-16 shrink-0 text-right font-mono text-text-secondary">{fmtSeconds(line.t)}</span>
              <span>{line.message}</span>
            </li>
          ))}
        </ol>
        <p className="mt-sm text-body-sm text-text-secondary">
          접수 <Txt text={fmtStamp(job.accepted_at ?? job.started_at)} /> · 마지막 기록 <Txt text={fmtStamp(job.updated_at)} />
        </p>
      </details>
    </section>
  );
}

/** "S3" → "S3 · AI ② + 쿠폰 효과 예측"; "S3 · 예산 50%" keeps its budget tail. Labels are the engine's. */
function branchName(label: string): string {
  const [id, ...rest] = label.split(" · ");
  const name = strategyPlain(id);
  return name === null ? label : [`${id} · ${name}`, ...rest].join(" · ");
}

/** The number a check rests on, as its card's big figure. A check that could not be judged shows 계산 불가. */
function checkFigure(check: LabDecisionCheck): React.ReactNode {
  if (check.unit === "rate") return <Val text={fmtPct(check.value)} />;
  if (check.key === "within_budget") return <Val text={fmtKrw(check.value)} />;
  return <Val text={fmtKrw(check.value, true)} />;
}

/** The line under the figure — what the number is, and the number it is held against. */
function checkNote(check: LabDecisionCheck, row: LabStrategyRow | undefined, days: number | undefined): React.ReactNode {
  if (check.key === "beats_rule") return <>같은 고객 · 같은 <Val text={fmtInt(days)} />일의 이익 차이</>;
  if (check.key === "beats_nothing") return <>지킨 고객 <Val text={fmtInt(okValue(row?.saved_customers))} />명</>;
  if (check.key === "within_budget") return <>계획 비용 · 상한 <Val text={fmtKrw(check.limit)} /> · 보내는 고객 <Val text={fmtInt(row?.n_targeted)} />명</>;
  if (check.key === "prediction_sound") return <>떠날 확률 상위 10% 의 실제 이탈 · 전체는 <Val text={fmtPct(check.limit)} /></>;
  return <Txt text={check.detail} />;
}

/**
 * The answer, first — and the whole argument in one view: what the engine picked, the four checks of the rule each
 * with the number behind it, the one button, and the cautions right under it (lighter, never hidden).
 */
export function DecisionHero({ step, worldId, canAct }: { step: LabStep; worldId: string; canAct: boolean }) {
  const decision = step.decision;
  const words = verdictWords(decision);
  const pick = typeof decision?.pick === "string" ? decision.pick : null;
  const row = (step.strategies ?? []).find((r) => r.id === pick);
  const keep = decision?.verdict === "keep_rule";
  const checks = decision?.checks ?? [];
  const headline =
    pick === null
      ? "이번 실험으로는 무엇을 고를지 정하지 못했습니다"
      : keep
        ? "이번에는 기존 규칙을 그대로 쓰는 편이 낫습니다"
        : `가장 많이 남긴 방법은 「${plain(pick)}」입니다`;
  return (
    <section className="flex flex-col gap-lg rounded-lg border border-primary bg-surface p-lg">
      <div className="flex flex-col gap-sm">
        <p className="text-label-md text-text-secondary">
          결정할 것 — <Txt text={fmtStamp(step.at)} /> 시점, 다음 <Val text={fmtInt(step.days)} />일 동안 누구에게 무엇을 보낼까
        </p>
        <h2 className="text-headline-lg text-text">{headline}</h2>
        <div className="flex flex-wrap items-center gap-sm">
          <StateChip state={words.state} label={words.title} />
          {pick === null ? null : <code className="font-mono text-body-sm text-text-secondary">{pick}</code>}
          {pick === null ? null : <span className="text-body-md text-text">{strategyShort(pick)}</span>}
        </div>
      </div>

      {checks.length === 0 ? (
        <p className="text-body-md text-text"><StateChip state="not_run" label="확인하지 못함" /> <Txt text={decision?.reason} /></p>
      ) : (
        <div className="flex flex-col gap-sm">
          <p className="text-label-md text-text-secondary">근거 — 결과를 보기 전에 정해 둔 확인 네 가지</p>
          <ul className="grid grid-cols-1 gap-md md:grid-cols-2 xl:grid-cols-4">
            {checks.map((check) => (
              <li key={check.key ?? check.label} className="flex flex-col gap-xs rounded-lg border border-border bg-surface-muted px-base py-md">
                <div className="flex items-start justify-between gap-sm">
                  <span className="text-label-md text-text-secondary">{check.label ?? "확인 항목 미표기"}</span>
                  <span className="shrink-0 whitespace-nowrap">
                    {check.pass === true ? <StateChip state="ok" label="통과" /> : check.pass === false ? <StateChip state="violation" label="통과하지 못함" /> : <StateChip state="not_run" label="판정하지 못함" />}
                  </span>
                </div>
                <p className="text-headline-md text-text">{checkFigure(check)}</p>
                <p className="text-body-sm text-text-secondary">{checkNote(check, row, step.days)}</p>
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="flex flex-col gap-sm">
        <div className="flex flex-wrap items-start gap-md">
          {pick === null ? null : (
            <DecideButton worldId={worldId} from={step.index} strategy={pick} label={`${words.action} — ${fmtInt(step.days) ?? "?"}일 뒤 다음 실험까지`} disabled={!canAct} />
          )}
          {pick === null || keep ? null : (
            <DecideButton worldId={worldId} from={step.index} strategy={decision?.baseline ?? "S1"} label="기존 규칙으로 진행" tone="secondary" disabled={!canAct} />
          )}
          <a href="#others" className="inline-flex h-control-lg items-center text-label-md text-primary underline">다른 방법 고르기</a>
        </div>
        <ul className="flex flex-col gap-xs border-l-2 border-(--obs-provisional-border) pl-md text-body-sm text-text-secondary" role="note">
          <li className="text-text">권고는 강제가 아닙니다 — 고르는 것은 사람입니다. 누르면 고른 방법을 적용해 <Val text={fmtInt(step.days)} />일을 보내고, 그 시점에서 다시 실험합니다.</li>
          {(decision?.cautions ?? []).map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
        {(decision?.not_ok ?? []).length === 0 ? null : (
          <ul className="text-body-sm text-text">
            {(decision?.not_ok ?? []).map((line) => (
              <li key={line}><StateChip state="not_run" label="끝나지 않은 방법" /> {line}</li>
            ))}
          </ul>
        )}
        <details className="text-body-sm text-text-secondary">
          <summary className="cursor-pointer text-label-md text-text-secondary">결정 규칙 전문</summary>
          <p className="mt-xs text-text"><Txt text={decision?.rule} /></p>
        </details>
      </div>
    </section>
  );
}

/** Everything that was tried, in the record's order (S0 … S6), with the engine's pick tagged and a button on each row. */
export function StrategyBoard({ step, worldId, canAct }: { step: LabStep; worldId: string; canAct: boolean }) {
  const rows = step.strategies ?? [];
  const pick = step.decision?.pick ?? null;
  return (
    <section id="others" className="scroll-mt-lg">
      <Section
        title="일곱 가지 방법, 한꺼번에 실험한 결과"
        note={`같은 시점 · 같은 고객에서 세계를 갈라 방법마다 ${fmtInt(step.days) ?? "?"}일씩 돌렸습니다. 막대는 기존 규칙(S1)보다 얼마나 더 남겼는지이고, 0 선 왼쪽은 손해입니다. 줄 순서는 방법 번호 순서이고, 방법 설명은 결과가 아니라 풀이입니다.`}
      >
        <LabeledBars
          ariaLabel="방법별 기존 규칙 대비 이익 차이"
          rows={rows.map((r) => {
            const v = okValue(r.incremental_profit);
            const sub = r.status === "ok" ? `${strategyShort(r.id) ?? ""} · 보낸 고객 ${fmtInt(r.n_targeted) ?? "계산 불가"}명 · 지킨 고객 ${fmtInt(okValue(r.saved_customers)) ?? "계산 불가"}명` : `계산하지 못함 — ${r.reason ?? "사유 미표기"}`;
            return {
              key: r.id,
              title: strategyTitle(r.id),
              sub,
              value: v,
              display: fmtKrw(v, true),
              mark: r.id === pick ? "엔진의 선택" : null,
              highlight: r.id === pick,
              action: r.status === "ok" ? <DecideButton worldId={worldId} from={step.index} strategy={r.id} label={r.id === "S0" ? "보내지 않고 진행" : "이걸로 진행"} tone="quiet" disabled={!canAct} /> : null,
            };
          })}
        />
      </Section>
    </section>
  );
}

/** The assignment's budget scenarios (50 · 100 · 200 %), measured by re-running the best AI strategy — not estimated. */
export function BudgetScenarios({ step }: { step: LabStep }) {
  const b = step.budget_scenarios;
  if (b === undefined || b === null) return null;
  const rows: LabStrategyRow[] = b.rows ?? [];
  return (
    <Section
      title="예산을 바꾸면"
      note={`가장 많이 남긴 AI 방법(${strategyTitle(b.strategy)})을 기준 예산의 50% · 200% 로 다시 실험했습니다. 기준 예산은 기존 규칙이 지금 쓰겠다고 계획한 비용입니다.`}
    >
      {b.status !== "ok" || rows.length === 0 ? (
        <p className="text-body-md text-text"><StateChip state="not_run" label="예산 실험 없음" /> <Txt text={b.reason} /></p>
      ) : (
        <>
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
                  <td className={TD}>
                    <span className="text-label-md">{isNum(r.share) ? `${fmtInt(r.share * 100) ?? "?"}%` : "비율 미표기"}</span>
                    <span className="block text-body-sm text-text-secondary"><Val text={fmtKrw(r.budget_krw)} /></span>
                  </td>
                  <td className={TDR}>
                    <Val text={fmtInt(r.n_targeted)} />명
                    <span className="block text-body-sm text-text-secondary">계획 <Val text={fmtKrw(r.planned_cost_krw)} /></span>
                  </td>
                  <td className={TDR}><Val text={fmtPct(okValue(r.conversion_rate))} /></td>
                  <td className={TDR}><Val text={fmtInt(okValue(r.saved_customers))} />명</td>
                  <td className={TDR}><Val text={fmtKrw(okValue(r.metrics?.revenue))} /></td>
                  <td className={`${TDR} text-label-md`}><Val text={fmtKrw(okValue(r.incremental_profit), true)} /></td>
                  <td className={TDR}>
                    <Val text={fmtDec(okValue(r.return_per_won), 2)} />
                    {okValue(r.return_per_won) === null && r.return_per_won?.reason ? <span className="block max-w-40 whitespace-normal text-body-sm text-text-secondary">{r.return_per_won.reason}</span> : "원"}
                  </td>
                </tr>
              ))}
            </tbody>
          </TableWrap>
          <ul className="text-body-sm text-text-secondary">
            <li>구매한 비율 — <Txt text={b.definitions?.conversion_rate} /></li>
            <li>지킨 고객 — <Txt text={b.definitions?.saved_customers} /></li>
            <li>쓴 돈 1원당 — <Txt text={b.definitions?.return_per_won} /></li>
          </ul>
        </>
      )}
    </Section>
  );
}

/** Who gets what: the picked strategy's customers with the seven columns the assignment asks for. A preview; the file has all. */
export function TargetList({ step }: { step: LabStep }) {
  const t = step.targets;
  if (t === undefined || t === null) return null;
  const rows = (t.preview ?? []).slice(0, TARGET_ROWS);
  const missing = Object.entries(t.missing ?? {});
  return (
    <Section
      title="누구에게 무엇을 보내나"
      note={t.status === "ok" ? `${strategyTitle(t.strategy)} 이(가) 고른 고객입니다. ${t.order ?? ""}. 고객군은 예측이고, 개인별 실제 효과는 관찰되지 않습니다.` : undefined}
    >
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
                <th className={TH}>고객군(예측)</th>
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
                  <td className={TD}>
                    <Txt text={r.segment} />
                    {quadrantGloss(r.segment) === null ? null : <span className="block text-body-sm text-text-secondary">{quadrantGloss(r.segment)}</span>}
                  </td>
                  <td className={TDR}><Val text={fmtKrw(r.priority_score)} /></td>
                  <td className={TD}><Txt text={typeof r.recommended_action === "string" ? armTitle(r.recommended_action) : null} /></td>
                </tr>
              ))}
            </tbody>
          </TableWrap>
          <p className="text-body-sm text-text-secondary">
            전체 <Val text={fmtInt(t.n)} />명 중 위에서 <Val text={fmtInt(rows.length)} />명입니다. 전체 목록은 결과 폴더의 <code className="font-mono"><Txt text={t.file} /></code> 에 있습니다. 우선순위 = 쿠폰 효과 × 고객 가치(과제 정의).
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
    </Section>
  );
}

/**
 * What the decisions so far added up to — the engine's ledger, shown as it is. The total is the sum of what each
 * automatic experiment measured for the chosen strategy; the engine's own sentence says what it is not.
 */
export function LedgerStrip({ ledger }: { ledger: LabLedger | null | undefined }) {
  if (ledger === null || ledger === undefined || !isNum(ledger.n_decisions) || ledger.n_decisions < 1) return null;
  const rule = ledger.totals?.vs_rule;
  const nothing = ledger.totals?.vs_no_action;
  return (
    <section className="flex flex-col gap-sm rounded-lg border border-border bg-surface px-base py-md" aria-label="지금까지의 결정이 남긴 것">
      <dl className="grid grid-cols-1 gap-md md:grid-cols-3">
        <div>
          <dt className="text-label-md text-text-secondary">지금까지 내린 결정</dt>
          <dd className="mt-xs text-headline-md text-text"><Val text={fmtInt(ledger.n_decisions)} />번</dd>
          <dd className="text-body-sm text-text-secondary">엔진이 고른 대로 <Val text={fmtInt(ledger.n_followed)} />번</dd>
        </div>
        <div>
          <dt className="text-label-md text-text-secondary">결정으로 더 남긴 이익 — 기존 규칙 대비</dt>
          <dd className="mt-xs text-headline-md text-text"><Val text={fmtKrw(okValue(rule), true)} /></dd>
          {okValue(rule) === null && rule?.reason ? <dd className="text-body-sm text-text-secondary">{rule.reason}</dd> : null}
        </div>
        <div>
          <dt className="text-label-md text-text-secondary">아무것도 하지 않을 때보다</dt>
          <dd className="mt-xs text-headline-md text-text"><Val text={fmtKrw(okValue(nothing), true)} /></dd>
          {okValue(nothing) === null && nothing?.reason ? <dd className="text-body-sm text-text-secondary">{nothing.reason}</dd> : null}
        </div>
      </dl>
      <p className="text-body-sm text-text-secondary"><Txt text={ledger.basis} /></p>
    </section>
  );
}

/** One past automatic experiment as a single line of the decision log — what was picked then, and by how much. */
export function DecisionLogLine({ step, applied }: { step: LabStep; applied: LabStep | null }) {
  const words = verdictWords(step.decision);
  const pick = step.decision?.pick ?? null;
  const row = (step.strategies ?? []).find((r) => r.id === pick);
  const took = applied?.applied?.id ?? null;
  return (
    <li className="grid grid-cols-1 items-start gap-sm border-t border-border py-md first:border-t-0 md:grid-cols-[8rem_minmax(0,1.2fr)_minmax(0,1fr)]">
      <span className="text-label-md text-text"><Txt text={fmtStamp(step.at)} /></span>
      <span className="flex flex-col gap-xs text-body-sm text-text">
        <span className="text-label-md">{pick === null ? "선택 없음" : strategyTitle(pick)}</span>
        <span className="whitespace-nowrap text-text-secondary">기존 규칙 대비 <Val text={fmtKrw(okValue(row?.incremental_profit), true)} /></span>
        <span><StateChip state={words.state} label={words.title} /></span>
      </span>
      <span className="text-body-sm text-text">
        {applied === null ? (
          <span className="text-text-secondary">아직 진행하지 않았습니다</span>
        ) : (
          <>
            실제로 진행한 것 — {typeof took === "string" && took.length > 0 ? strategyTitle(took) : "처치 없이"} · <Txt text={fmtStamp(applied.at)} /> ~ <Txt text={fmtStamp(applied.end)} />
            {applied.decided === undefined || applied.decided === null ? null : (
              <span className="mt-xs flex flex-wrap items-center gap-xs text-text-secondary">
                적용 뒤 이익 <Val text={fmtKrw(okValue(applied.decided.realized?.contribution_profit))} />
                {applied.decided.realized?.matches_experiment === true ? (
                  <StateChip state="ok" label="실험에서 본 값 그대로" />
                ) : applied.decided.realized?.matches_experiment === false ? (
                  <StateChip state="violation" label="실험에서 본 값과 다름" />
                ) : (
                  <StateChip state="not_run" label="견주지 못함" />
                )}
              </span>
            )}
          </>
        )}
      </span>
    </li>
  );
}
