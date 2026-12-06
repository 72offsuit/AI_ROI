/**
 * Two comparison steps side by side — from the same world or from two different ones.
 *
 * `?a=<world>:<step>&b=<world>:<step>`. With only `a`, the page lists every other comparison so
 * `b` can be picked. The page lines the recorded numbers up; it does not declare a winner, and it
 * prints what differed between the two experiments first — two results are comparable only as far
 * as their conditions are.
 */
import type { Metadata } from "next";
import Link from "next/link";

import { isWorldId, listWorlds, loadWorld } from "@/lib/artifacts/lab";
import type { LabStep, LabWorld } from "@/lib/artifacts/lab-types";
import { churnModelTitle, ruleSentence, strategyTitle } from "@/lib/format/lab";
import { fmtDec, fmtId, fmtInt, fmtKrw, fmtPct, fmtStamp, isNum } from "@/lib/format/sprint";
import { StateChip } from "@/components/StateChip";
import { LabHeader } from "@/components/lab/views";
import { Section, TableWrap, TD, TDR, TH, THR } from "@/components/sprint/SprintFrame";
import { Txt, Val } from "@/components/sprint/Value";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "실험실 · 나란히 보기" };

type Query = { [key: string]: string | string[] | undefined };
interface Side {
  ref: string;
  world: LabWorld;
  step: LabStep;
}

async function side(value: string | string[] | undefined): Promise<Side | null> {
  if (typeof value !== "string") return null;
  const [worldId, index] = value.split(":");
  if (!isWorldId(worldId) || index === undefined || !/^\d{1,4}$/.test(index)) return null;
  const loaded = await loadWorld(worldId);
  if (loaded.kind !== "ok") return null;
  const step = (loaded.record.steps ?? []).find((s) => s.index === parseInt(index, 10) && (s.kind === "compare" || s.kind === "explore"));
  return step === undefined ? null : { ref: `${worldId}:${index}`, world: loaded.record, step };
}

const name = (s: Side) => `${typeof s.world.name === "string" && s.world.name.length > 0 ? s.world.name : s.world.world_id} · 단계 ${s.step.index}`;

export default async function ComparePage({ searchParams }: { searchParams: Promise<Query> }) {
  const query = await searchParams;
  const [a, b] = await Promise.all([side(query.a), side(query.b)]);

  if (a === null || b === null) {
    const worlds = await listWorlds();
    const picks: { ref: string; label: string; at: string | undefined }[] = [];
    for (const { worldId, load } of worlds) {
      if (load.kind !== "ok") continue;
      for (const step of load.record.steps ?? []) {
        if (step.kind !== "compare" && step.kind !== "explore") continue;
        picks.push({ ref: `${worldId}:${step.index}`, label: `${load.record.name ?? worldId} · 단계 ${step.index}`, at: step.at });
      }
    }
    const fixed = a ?? b;
    return (
      <div className="flex flex-col gap-lg">
        <LabHeader title="나란히 보기" description="두 번의 전략 비교를 나란히 놓습니다. 같은 세계의 다른 시점이어도, 다른 세계여도 됩니다." />
        <Section title={fixed === null ? "첫 번째 비교 고르기" : `${name(fixed)} 와(과) 견줄 비교 고르기`}>
          {picks.length === 0 ? (
            <p className="text-body-md text-text">아직 전략 비교를 한 세계가 없습니다.</p>
          ) : (
            <ul className="flex flex-col gap-xs">
              {picks
                .filter((p) => fixed === null || p.ref !== fixed.ref)
                .map((p) => (
                  <li key={p.ref}>
                    <Link href={fixed === null ? `/lab/compare?a=${p.ref}` : `/lab/compare?a=${fixed.ref}&b=${p.ref}`} className="text-primary underline" prefetch={false}>
                      {p.label}
                    </Link>{" "}
                    <span className="text-body-sm text-text-secondary">· <Txt text={fmtStamp(p.at)} /> 시점</span>
                  </li>
                ))}
            </ul>
          )}
        </Section>
      </div>
    );
  }

  const ids: string[] = [];
  for (const s of [a, b]) for (const row of s.step.strategies ?? []) if (!ids.includes(row.id)) ids.push(row.id);
  const row = (s: Side, id: string) => (s.step.strategies ?? []).find((r) => r.id === id);
  const inc = (s: Side, id: string) => {
    const m = row(s, id)?.incremental_profit;
    return m?.status === "ok" && isNum(m.value) ? m.value : null;
  };
  // 조건 한 줄 = 화면에 보이는 칸(cell) + 「같은가」를 가르는 기록 값(key). 한 벌로 둔다 — 따로 두면 줄을 더할 때 어긋난다.
  // 이탈 예측 모델이 다르면 떠날 확률을 쓰는 전략(S2 · S3)의 대상이 달라진다 — 그 차이를 조건으로 보인다(PR #380 리뷰 P2).
  const model = (s: Side) => s.step.prediction?.churn?.model ?? s.step.conditions?.churn_model ?? null;
  const trainedOn = (s: Side): string | null =>
    model(s) === "lstm"
      ? `이 세계의 과거(${fmtStamp(s.step.at) ?? "시점 미표기"} 까지) — 그 자리에서 학습`
      : // 그 단계가 실제로 불러온 묶음의 출처가 먼저다. 그 기록이 없는 옛 단계만 세계를 만들 때 적은 값을 쓴다.
        typeof s.step.models?.trained_run === "string"
        ? s.step.models.trained_run
        : typeof s.world.models?.trained_run === "string"
          ? `${s.world.models.trained_run} (세계를 만들 때 기록)`
          : null;
  const conditions: { label: string; cell: (s: Side) => React.ReactNode; key: (s: Side) => unknown }[] = [
    { label: "고객 수", cell: (s) => <><Val text={fmtInt(s.world.config?.num_customers)} />명</>, key: (s) => s.world.config?.num_customers },
    { label: "seed", cell: (s) => <Val text={fmtId(s.world.config?.seed)} />, key: (s) => s.world.config?.seed },
    { label: "비교 시점", cell: (s) => <Txt text={fmtStamp(s.step.at)} />, key: (s) => s.step.at },
    { label: "기간", cell: (s) => <><Val text={fmtInt(s.step.days)} />일</>, key: (s) => s.step.days },
    { label: "기준 전략", cell: (s) => <Txt text={typeof s.step.baseline === "string" ? strategyTitle(s.step.baseline) : null} />, key: (s) => s.step.baseline },
    { label: "이탈 예측 모델", cell: (s) => <Txt text={churnModelTitle(model(s))} />, key: (s) => model(s) },
    { label: "모델 버전", cell: (s) => <Txt text={s.step.prediction?.churn?.model_version ?? null} />, key: (s) => s.step.prediction?.churn?.model_version ?? null },
    { label: "모델을 학습한 기록", cell: (s) => <Txt text={trainedOn(s)} />, key: (s) => trainedOn(s) },
    { label: "예산 상한", cell: (s) => <Val text={fmtKrw(s.step.conditions?.budget?.planning_krw)} />, key: (s) => s.step.conditions?.budget?.planning_krw },
    { label: "고를 수 있는 처치", cell: (s) => <Txt text={(s.step.conditions?.arms ?? []).join(" · ")} />, key: (s) => s.step.conditions?.arms },
    { label: "사용자 규칙", cell: (s) => <Txt text={ruleSentence(s.step.conditions?.rule) ?? "쓰지 않음"} />, key: (s) => s.step.conditions?.rule ?? null },
    { label: "떠날 위험 고객(예측)", cell: (s) => <><Val text={fmtInt(s.step.prediction?.churn?.n_at_risk)} />명</>, key: (s) => s.step.prediction?.churn?.n_at_risk },
    { label: "예측 구별 점수(S0 대조)", cell: (s) => <Val text={s.step.prediction_check?.status === "ok" ? fmtDec(s.step.prediction_check.roc_auc) : null} />, key: (s) => s.step.prediction_check?.roc_auc },
  ];

  return (
    <div className="flex flex-col gap-lg">
      <LabHeader title="나란히 보기" description="두 번의 전략 비교를 조건과 함께 나란히 놓습니다. 조건이 다르면 숫자의 크기를 그대로 견줄 수 없습니다 — 먼저 무엇이 달랐는지 봅니다.">
        <Link href="/lab" className="obs-transition inline-flex h-control-md shrink-0 items-center rounded-md border border-primary bg-surface px-base text-label-md text-primary hover:bg-surface-selected">
          실험 기록으로
        </Link>
      </LabHeader>

      <Section title="무엇이 달랐나" note="두 실험의 조건입니다. 값이 다른 줄에 표시가 붙습니다.">
        <TableWrap label="두 실험의 조건">
          <thead>
            <tr>
              <th className={TH}>조건</th>
              <th className={TH}><Link href={`/lab/${a.world.world_id}#step-${a.step.index}`} className="text-primary underline">A — {name(a)}</Link></th>
              <th className={TH}><Link href={`/lab/${b.world.world_id}#step-${b.step.index}`} className="text-primary underline">B — {name(b)}</Link></th>
              <th className={TH}>같은가</th>
            </tr>
          </thead>
          <tbody>
            {conditions.map(({ label, cell, key }) => {
              // 기록된 값 그대로 견준다(파생 없음). undefined 는 JSON 에서 사라지므로 null 로 맞춘다.
              const raw = (s: Side) => JSON.stringify(key(s) ?? null);
              const same = raw(a) === raw(b);
              return (
                <tr key={label}>
                  <td className={TD}>{label}</td>
                  <td className={TD}>{cell(a)}</td>
                  <td className={TD}>{cell(b)}</td>
                  <td className={TD}>{same ? <span className="text-text-secondary">같음</span> : <StateChip state="provisional" label="다름" />}</td>
                </tr>
              );
            })}
          </tbody>
        </TableWrap>
      </Section>

      <Section title="전략별 결과" note="각 실험 안에서 그 실험의 기준 전략보다 얼마나 더 남겼는지입니다. 한쪽에만 있는 전략은 다른 쪽이 비어 있습니다.">
        <TableWrap label="전략별 기준 대비 이익 차이">
          <thead>
            <tr>
              <th className={TH}>전략</th>
              <th className={THR}>A 기준 대비</th>
              <th className={THR}>A 떠난 비율</th>
              <th className={THR}>B 기준 대비</th>
              <th className={THR}>B 떠난 비율</th>
            </tr>
          </thead>
          <tbody>
            {ids.map((id) => (
              <tr key={id}>
                <td className={TD}>{strategyTitle(id)}</td>
                {[a, b].map((s) => {
                  const r = row(s, id);
                  const churn = r?.churn_rate?.status === "ok" && isNum(r.churn_rate.value) ? r.churn_rate.value : null;
                  return r === undefined ? (
                    <td key={s.ref} className={TDR} colSpan={2}><span className="text-text-secondary">이 실험에서는 비교하지 않음</span></td>
                  ) : (
                    [
                      <td key={`${s.ref}-p`} className={`${TDR} text-label-md`}><Val text={fmtKrw(inc(s, id), true)} /></td>,
                      <td key={`${s.ref}-c`} className={TDR}><Val text={fmtPct(churn)} /></td>,
                    ]
                  );
                })}
              </tr>
            ))}
          </tbody>
        </TableWrap>
      </Section>
    </div>
  );
}
