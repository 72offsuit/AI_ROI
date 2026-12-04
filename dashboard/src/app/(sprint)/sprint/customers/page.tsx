/**
 * Customer contrast (issue 147 · DR-147-customer-contrast): two customers of one run, side by
 * side — by default one the run classified "Persuadables" and one it classified "Sleeping Dogs" —
 * with what the run predicted for each and, where the run kept one, the per-customer explanation.
 *
 * ★ Every number is looked up in the run's own files and shown as written (DG-3). The screen
 *   does not score, rank or search customers: WHO is shown follows file order (the rule is in
 *   `pickCustomer` and is printed on the screen), or the address names the customer (`?a=`·`?b=`).
 * ★ The classes are predictions. No customer's own treatment effect was observed — the screen
 *   says so next to the cards, not in a tooltip (DG-14).
 */
import type { Metadata } from "next";
import Link from "next/link";

import { loadSprint, sprintSource } from "@/lib/artifacts/sprint";
import {
  loadCateRows,
  loadSegmentRows,
  type CateRow,
  type CsvRow,
} from "@/lib/artifacts/sprint-customers";
import type { DataFileRef, ShapLocal, ShapLocalRow } from "@/lib/artifacts/sprint-types";
import { fmtAuto, fmtInt, fmtKrw, fmtPct, fmtPp, fmtSigned, isNum, outcomeName } from "@/lib/format/sprint";
import {
  CATE_ARMS,
  QUADRANT_PERSUADABLE,
  QUADRANT_SLEEPING_DOG,
  armGloss,
  csvNum,
  customerIdParam,
  dataFileName,
  directionLabel,
  pickCustomer,
  pickRuleSentence,
  quadrantGloss,
  segmentGloss,
  type CustomerPick,
  type IdParam,
} from "@/lib/format/sprint-customers";
import { blockState, type BlockState } from "@/lib/format/sprint-run";
import { BarChart } from "@/components/sprint/charts";
import { Section, SprintGate, SprintHeader, TableWrap, TD, TDR, TH, THR } from "@/components/sprint/SprintFrame";
import { StateChip } from "@/components/StateChip";
import { Txt, Val } from "@/components/sprint/Value";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "스프린트 결과 · 고객 대조" };

const TITLE = "고객 대조";
const DESCRIPTION =
  "같은 실행의 고객 두 명을 나란히 봅니다 — 쿠폰을 받아야 살 것으로 예측된 고객과 역효과가 예측된 고객. 값은 실행이 쓴 고객별 파일에서 찾아 그대로 보이며, 누구를 보일지는 파일 순서가 정합니다.";

/** How many links the "다른 고객 보기" list offers — a navigation aid, the rest is reachable by address. */
const SWAP_LINKS = 5;

/** Why a file reference in a JSON file cannot be followed, or null when it can. */
function refProblem(ref: DataFileRef | null | undefined, state: BlockState, key: string, extension: "csv" | "jsonl"): string | null {
  if (state.kind === "absent") return `${key} 가 파일에 없습니다.`;
  if (state.kind === "not_ok") return `${key} 상태 ${state.status}${state.reason === null ? "" : ` — ${state.reason}`}`;
  if (dataFileName(ref?.file, extension) === null) return `${key}.file 이 허용 형식(이름.${extension})이 아닙니다.`;
  return null;
}

type CateState =
  | { kind: "ok"; path: string; rows: Map<string, CateRow>; t0: string }
  /** The CATE file was not read; `reason` says why. */
  | { kind: "unavailable"; reason: string };

interface CardData {
  slot: "A" | "B";
  pick: CustomerPick;
  /** The class the default pick looks for — used only in the "none" sentence and the rule sentence. */
  wanted: string;
  row: CsvRow | undefined;
  explained: ShapLocalRow | undefined;
}

export default async function CustomersPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const params = await searchParams;
  const source = sprintSource();
  const [seg, churn, uplift] = await Promise.all([
    loadSprint("segments"),
    loadSprint("churn_eval"),
    loadSprint("uplift_eval"),
  ]);

  // The customer file is named by segments.json. Without that file nothing says which file to read.
  if (seg.kind !== "ok") {
    return (
      <div className="flex flex-col gap-lg">
        <SprintHeader title={TITLE} description={DESCRIPTION} source={source} header={null} />
        <SprintGate result={seg} />
      </div>
    );
  }
  const segRef = seg.artifact.segments_file;
  const segProblem = refProblem(segRef, blockState(segRef), "segments.json 의 segments_file", "csv");
  if (segProblem !== null) {
    return (
      <div className="flex flex-col gap-lg">
        <SprintHeader title={TITLE} description={DESCRIPTION} source={source} header={seg.artifact} />
        <section className="rounded-lg border border-border bg-surface px-base py-md" aria-live="polite">
          <StateChip state="not_run" label="미생성 · 고객별 파일을 알 수 없습니다" />
          <p className="mt-sm text-body-sm text-text">{segProblem}</p>
          <p className="mt-xs text-caption text-text-secondary">
            이 화면은 segments.json 이 이름을 적은 고객별 파일만 읽습니다. 값을 0 으로 채우지 않고 화면을 비워 둡니다.
          </p>
        </section>
      </div>
    );
  }
  const segName = segRef?.file as string;

  // Customers the run explained, in the run's own order.
  const local: ShapLocal | null | undefined = churn.kind === "ok" ? churn.artifact.shap_local : undefined;
  const localState: BlockState = churn.kind === "ok" ? blockState(local) : { kind: "absent" };
  const explained: ShapLocalRow[] =
    localState.kind === "ok" && Array.isArray(local?.rows)
      ? local.rows.filter((r) => typeof r?.customer_id === "string" && r.customer_id.length > 0)
      : [];
  const explainedOrder = explained.map((r) => r.customer_id as string);

  const paramA = customerIdParam(params.a);
  const paramB = customerIdParam(params.b);
  const wanted = new Set(explainedOrder);
  for (const param of [paramA, paramB]) if (param.kind === "ok") wanted.add(param.id);

  const segRows = await loadSegmentRows(segName, wanted, [QUADRANT_PERSUADABLE, QUADRANT_SLEEPING_DOG]);
  if (segRows.kind !== "ok") {
    return (
      <div className="flex flex-col gap-lg">
        <SprintHeader title={TITLE} description={DESCRIPTION} source={source} header={seg.artifact} />
        <SprintGate result={segRows} />
      </div>
    );
  }

  const rowOf = (id: string): CsvRow | undefined => {
    const direct = segRows.rows.get(id);
    if (direct !== undefined) return direct;
    for (const row of segRows.firstByQuadrant.values()) if (row.customer_id === id) return row;
    return undefined;
  };
  const card = (slot: "A" | "B", param: IdParam, quadrant: string): CardData => {
    const pick = pickCustomer({
      param,
      quadrant,
      explainedOrder,
      quadrantOf: (id) => segRows.rows.get(id)?.quadrant,
      firstInFile: segRows.firstByQuadrant.get(quadrant)?.customer_id,
    });
    const id = pick.kind === "chosen" ? pick.id : null;
    return {
      slot,
      pick,
      wanted: quadrant,
      row: id === null ? undefined : rowOf(id),
      explained: id === null ? undefined : explained.find((r) => r.customer_id === id),
    };
  };
  const cards = [card("A", paramA, QUADRANT_PERSUADABLE), card("B", paramB, QUADRANT_SLEEPING_DOG)];

  // Per-arm CATE of the shown customers, at the moment the segments file was built.
  const shownIds = new Set<string>();
  for (const c of cards) if (c.row !== undefined) shownIds.add(c.row.customer_id);
  const cateRef = uplift.kind === "ok" ? uplift.artifact.cate_file : undefined;
  const indexTime = seg.artifact.index_time;
  let cate: CateState;
  if (uplift.kind !== "ok") {
    cate = { kind: "unavailable", reason: `uplift_eval.json 을 읽을 수 없습니다(${uplift.kind}) — CATE 파일 이름을 알 수 없습니다.` };
  } else {
    const problem = refProblem(cateRef, blockState(cateRef), "uplift_eval.json 의 cate_file", "jsonl");
    if (problem !== null) {
      cate = { kind: "unavailable", reason: problem };
    } else if (typeof indexTime !== "string" || indexTime.length === 0) {
      cate = { kind: "unavailable", reason: "segments.json 에 기준 시점(index_time)이 없어 CATE 파일의 어느 시점 행인지 고를 수 없습니다." };
    } else if (shownIds.size === 0) {
      cate = { kind: "unavailable", reason: "보일 고객이 없습니다." };
    } else {
      const loaded = await loadCateRows(cateRef?.file as string, shownIds, indexTime);
      cate =
        loaded.kind === "ok"
          ? { kind: "ok", path: loaded.path, rows: loaded.rows, t0: indexTime }
          : {
              kind: "unavailable",
              reason: loaded.kind === "missing" ? `${loaded.path} 가 없습니다.` : `${loaded.path} — ${loaded.message}`,
            };
    }
  }

  const outcome = uplift.kind === "ok" ? outcomeName(uplift.artifact.primary_outcome, uplift.artifact.outcome_window_days) : null;
  const cateOf = (c: CardData, arm: string): number | null => {
    if (cate.kind !== "ok" || c.row === undefined) return null;
    const value = cate.rows.get(c.row.customer_id)?.[`cate_${arm}`];
    return isNum(value) ? value : null;
  };
  const otherParam = (slot: "A" | "B") => {
    const other = slot === "A" ? paramB : paramA;
    return other.kind === "ok" ? `&${slot === "A" ? "b" : "a"}=${other.id}` : "";
  };

  return (
    <div className="flex flex-col gap-lg">
      <SprintHeader title={TITLE} description={DESCRIPTION} source={source} header={seg.artifact} />

      <section className="rounded-lg border border-(--obs-provisional-border) bg-(--obs-gap-surface) px-base py-md" role="note">
        <StateChip state="provisional" label="예측 분류 · 개인별 실제 효과는 관찰되지 않았습니다" />
        <p className="mt-xs text-body-sm text-text">
          4분면과 고객군은 모델 예측으로 나눈 분류입니다. 한 고객이 쿠폰을 받았을 때와 받지 않았을 때를 함께 볼 수는 없으므로, 아래
          「예상 효과」는 실제로 관찰한 값이 아니라 예측값입니다.
        </p>
      </section>

      <div className="grid grid-cols-1 gap-base lg:grid-cols-2">
        {cards.map((c) => (
          <CustomerCard
            key={c.slot}
            card={c}
            cate={cate}
            local={local}
            localState={localState}
            churnKind={churn.kind}
            cateOf={(arm) => cateOf(c, arm)}
          />
        ))}
      </div>

      <Section
        title="쿠폰 종류별 예상 효과 — 두 고객 비교"
        note={
          "위 두 카드의 처치별 예상 효과(CATE)를 한 축에 놓은 그림입니다. 0 선 왼쪽은 보내면 오히려 줄어든다고 예측된 처치입니다." +
          (outcome === null || outcome.label === null ? "" : ` 효과의 단위는 ${outcome.label} 차이의 예측입니다.`)
        }
      >
        {cate.kind !== "ok" ? (
          <>
            <StateChip state="not_run" label="미생성 · 처치별 예상 효과를 읽지 못했습니다" />
            <p className="text-body-sm text-text">{cate.reason}</p>
          </>
        ) : (
          <BarChart
            ariaLabel="두 고객의 처치별 예상 효과"
            rows={cards.flatMap((c) =>
              c.row === undefined
                ? []
                : CATE_ARMS.map((arm) => ({
                    key: `${c.slot}-${arm}`,
                    label: `${c.row?.customer_id} · ${arm}${armGloss(arm) === null ? "" : ` ${armGloss(arm)}`}`,
                    emphasis: c.slot === "A",
                    value: cateOf(c, arm),
                    display: fmtPp(cateOf(c, arm)),
                  })),
            )}
          />
        )}
      </Section>

      <Section title="누구를 보이나 — 고르는 규칙">
        <ul className="flex list-disc flex-col gap-xs pl-base text-body-sm text-text">
          <li>
            기본은 파일 순서입니다. 실행이 개별 설명을 남긴 고객 목록(churn_eval.json 의 shap_local)에서 처음 나오는 해당 분류 고객을
            보이고, 그 목록에 해당 분류가 없으면 고객 파일({segRows.path})의 순서로 처음 나오는 고객을 보입니다. 점수로 고르지 않습니다.
          </li>
          <li>
            두 고객은 예시입니다. 각 분류의 평균이나 대표가 아닙니다 — 분류별 평균은{" "}
            <Link href="/sprint/segments" className="text-primary underline">
              세그먼트 화면
            </Link>
            에 있습니다. 개별 설명 목록의 순서는 실행이 정한 것이고, 이 화면은 그 순서의 뜻을 해석하지 않습니다.
          </li>
          <li>
            다른 고객은 주소로 지정합니다 — <code className="font-mono">/sprint/customers?a=고객ID&amp;b=고객ID</code>. 이때는 그 고객의
            분류가 무엇이든 그대로 보입니다.
          </li>
          <li>
            고객별 파일({segName} · CATE 파일)에는 run_id 가 없습니다. 이 화면은 run_id 가 확인된 segments.json · uplift_eval.json 이
            이름을 적은, 같은 폴더의 파일만 읽습니다.
          </li>
          <li>처치 이름(배송비 면제 등)은 config/economic_config.yaml 기준이고, 결과 파일에는 코드(T1~T4)만 있습니다.</li>
        </ul>
        {explainedOrder.length === 0 ? null : (
          <p className="text-body-sm text-text">
            A 자리에 다른 고객 보기 — 개별 설명이 있는 고객 <Val text={fmtInt(explainedOrder.length)} />명 중 파일 순서 앞{" "}
            {Math.min(SWAP_LINKS, explainedOrder.length)}명:{" "}
            {explainedOrder.slice(0, SWAP_LINKS).map((id) => (
              <Link
                key={id}
                href={`?a=${id}${otherParam("A")}`}
                prefetch={false}
                className="mr-sm font-mono text-primary underline"
              >
                {id}
              </Link>
            ))}
          </p>
        )}
      </Section>

      <Section title="파일의 설명">
        <dl className="flex flex-col gap-sm text-body-sm text-text">
          <div>
            <dt className="text-caption text-text-secondary">segments.json · segments_file.note</dt>
            <dd>
              <Txt text={segRef?.note} />
            </dd>
          </div>
          <div>
            <dt className="text-caption text-text-secondary">uplift_eval.json · cate_file.note</dt>
            <dd>
              <Txt text={cateRef?.note} />
            </dd>
          </div>
        </dl>
      </Section>
    </div>
  );
}

/** One line of the summary table: what the value is, which column of the file it is, and the value. */
function SummaryRow({
  label,
  column,
  children,
}: {
  label: string;
  /** Column of the customer file, or null when the value is not in any file. */
  column: string | null;
  children: React.ReactNode;
}) {
  return (
    <tr>
      <td className={TD}>
        {label}
        {column === null ? null : <code className="block font-mono text-caption text-text-secondary">{column}</code>}
      </td>
      <td className={TDR}>{children}</td>
    </tr>
  );
}

function CustomerCard({
  card,
  cate,
  local,
  localState,
  churnKind,
  cateOf,
}: {
  card: CardData;
  cate: CateState;
  local: ShapLocal | null | undefined;
  localState: BlockState;
  churnKind: string;
  cateOf: (arm: string) => number | null;
}) {
  const { slot, pick, row } = card;
  const heading = `고객 ${slot}`;

  if (pick.kind === "invalid-param") {
    return (
      <Section title={heading}>
        <StateChip state="violation" label="주소의 고객 ID 형식이 올바르지 않습니다" />
        <p className="text-body-sm text-text">
          <code className="font-mono">{pick.raw}</code> — 영문 · 숫자 · 밑줄 · 하이픈 32자 이내만 고객 ID 로 찾습니다.
        </p>
      </Section>
    );
  }
  if (pick.kind === "none") {
    return (
      <Section title={heading}>
        <StateChip state="not_run" label={`이 실행에 ${card.wanted} 로 분류된 고객이 없습니다`} />
        <p className="text-body-sm text-text">고객 파일을 끝까지 읽었지만 해당 분류의 행이 없습니다. 다른 고객으로 채우지 않습니다.</p>
      </Section>
    );
  }
  if (row === undefined) {
    return (
      <Section title={heading}>
        <StateChip state="not_run" label="이 실행에 없는 고객입니다" />
        <p className="text-body-sm text-text">
          <code className="font-mono">{pick.id}</code> 는 이 실행의 고객 파일에 없습니다.
        </p>
      </Section>
    );
  }

  const quadrant = row.quadrant;
  const explained = card.explained;
  const tops = Array.isArray(explained?.top) ? explained.top : [];
  const armCell = (code: string | undefined) => (
    <>
      <Txt text={code} className="font-mono" />
      {armGloss(code) === null ? null : <span className="text-text-secondary"> {armGloss(code)}</span>}
    </>
  );

  return (
    <Section title={heading}>
      <div className="flex flex-col gap-xs">
        <p className="text-headline-sm text-text">
          <Txt text={quadrantGloss(quadrant) ?? quadrant} />
        </p>
        <p className="text-body-sm text-text">
          고객 ID <code className="font-mono">{row.customer_id}</code> · 4분면 <Txt text={quadrant} className="font-mono" />
        </p>
        <p className="text-caption text-text-secondary">{pickRuleSentence(pick.rule, card.wanted)}</p>
      </div>

      <TableWrap label={`${heading} 예측 요약`}>
        <thead>
          <tr>
            <th className={TH}>항목 · 파일의 열</th>
            <th className={THR}>값</th>
          </tr>
        </thead>
        <tbody>
          <SummaryRow label="고객군" column="segment">
            <Txt text={row.segment} className="font-mono" />
            {segmentGloss(row.segment) === null ? null : (
              <span className="block text-text-secondary">{segmentGloss(row.segment)}</span>
            )}
          </SummaryRow>
          <SummaryRow label="떠날 확률(예측)" column="churn_probability">
            <Val text={fmtPct(csvNum(row.churn_probability))} />
          </SummaryRow>
          <SummaryRow label="고객 가치 예측(12개월)" column="predicted_clv_12m">
            <Val text={fmtKrw(csvNum(row.predicted_clv_12m))} />
          </SummaryRow>
          <SummaryRow label="예상 효과가 가장 큰 처치" column="uplift_arm">
            {armCell(row.uplift_arm)}
          </SummaryRow>
          <SummaryRow label="그 처치의 예상 효과" column="uplift_score">
            <Val text={fmtPp(csvNum(row.uplift_score))} />
          </SummaryRow>
          <SummaryRow label="순가치 최대 후보 처치" column="net_arm">
            {armCell(row.net_arm)}
          </SummaryRow>
          <SummaryRow label="그 처치의 예상 순가치" column="expected_net_value_krw">
            <Val text={fmtKrw(csvNum(row.expected_net_value_krw), true)} />
          </SummaryRow>
          <SummaryRow label="우선순위 점수" column="priority_score">
            <Val text={fmtAuto(csvNum(row.priority_score), 0)} />
          </SummaryRow>
          <SummaryRow label="실제 배정된 처치(S5)" column={null}>
            <span className="text-(--obs-absent-ink)">없음</span>
          </SummaryRow>
        </tbody>
      </TableWrap>
      <p className="text-caption text-text-secondary">
        실제 배정: 이 결과 폴더에는 고객별 배정 파일이 없습니다. 위 「후보 처치」는 배정이 아닙니다 — 값이 비어 「계산 불가」인 칸은
        파일에서 빈 칸(결손)이고 0 이 아닙니다.
      </p>

      <h3 className="text-label-md text-text">쿠폰 종류별 예상 효과(CATE)</h3>
      {cate.kind !== "ok" ? (
        <>
          <StateChip state="not_run" label="미생성 · 처치별 예상 효과를 읽지 못했습니다" />
          <p className="text-body-sm text-text">{cate.reason}</p>
        </>
      ) : !cate.rows.has(row.customer_id) ? (
        <>
          <StateChip state="not_run" label="이 고객의 처치별 예상 효과 행이 없습니다" />
          <p className="text-body-sm text-text">
            <code className="font-mono">{cate.path}</code> 에 기준 시점 <code className="font-mono">{cate.t0}</code> 의 이 고객 행이
            없습니다.
          </p>
        </>
      ) : (
        <TableWrap label={`${heading} 처치별 예상 효과`}>
          <thead>
            <tr>
              <th className={TH}>처치 · 파일이 표시한 것</th>
              <th className={THR}>예상 효과</th>
            </tr>
          </thead>
          <tbody>
            {CATE_ARMS.map((arm) => (
              <tr key={arm}>
                <td className={TD}>
                  {armCell(arm)}
                  {row.uplift_arm === arm ? (
                    <span className="block text-caption text-text-secondary">예상 효과 최대(uplift_arm)</span>
                  ) : null}
                  {row.net_arm === arm ? (
                    <span className="block text-caption text-text-secondary">순가치 최대 후보(net_arm)</span>
                  ) : null}
                </td>
                <td className={TDR}>
                  <Val text={fmtPp(cateOf(arm))} />
                </td>
              </tr>
            ))}
          </tbody>
        </TableWrap>
      )}

      <h3 className="text-label-md text-text">예측 이유 — 떠날 확률을 움직인 상위 Feature</h3>
      {explained === undefined ? (
        <>
          <StateChip state="not_run" label="개별 설명 없음 · 이 고객은 실행이 설명을 남긴 목록에 없습니다" />
          <p className="text-body-sm text-text">
            {churnKind !== "ok"
              ? `churn_eval.json 을 읽을 수 없습니다(${churnKind}).`
              : localState.kind === "absent"
                ? "이 실행의 churn_eval.json 에 개별 설명(shap_local)이 없습니다."
                : localState.kind === "not_ok"
                  ? `개별 설명(shap_local) 상태 ${localState.status}${localState.reason === null ? "" : ` — ${localState.reason}`}`
                  : null}
            {churnKind === "ok" && localState.kind === "ok" ? (
              <>
                실행은 <Txt text={local?.population} className="font-mono" /> <Val text={fmtInt(local?.n_pool)} />명 가운데{" "}
                <Val text={fmtInt(local?.n)} />명에게만 개별 설명을 남겼습니다(누구에게 남길지는 실행이 정했습니다). 이 고객은 그 안에
                없습니다.
              </>
            ) : null}
          </p>
        </>
      ) : (
        <>
          <TableWrap label={`${heading} 예측 이유`}>
            <thead>
              <tr>
                <th className={TH}>Feature</th>
                <th className={THR}>이 고객의 값</th>
                <th className={THR}>기여(SHAP)</th>
                <th className={TH}>방향</th>
              </tr>
            </thead>
            <tbody>
              {tops.map((t, index) => (
                <tr key={`${t.feature ?? "?"}-${index}`}>
                  <td className={TD}>
                    <Txt text={t.feature} className="font-mono" />
                  </td>
                  <td className={TDR}>
                    <Val text={fmtAuto(t.value, 2)} />
                  </td>
                  <td className={TDR}>
                    <Val text={fmtSigned(t.shap, 3)} />
                  </td>
                  <td className={TD}>
                    <Txt text={directionLabel(t.direction) ?? t.direction} />
                  </td>
                </tr>
              ))}
            </tbody>
          </TableWrap>
          <p className="text-caption text-text-secondary">
            출처 churn_eval.json · shap_local — 모델 <Txt text={local?.model} className="font-mono" /> · 단위{" "}
            <Txt text={local?.shap_unit} className="font-mono" /> · 이 목록이 적은 떠날 확률 <Val text={fmtPct(explained.churn_proba)} /> ·
            고객마다 상위 <Val text={fmtInt(local?.top_features)} />개만 남겼습니다.
          </p>
        </>
      )}
    </Section>
  );
}
