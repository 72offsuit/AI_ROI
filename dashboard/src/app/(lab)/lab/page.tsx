/**
 * Experiment lab — the list of worlds and the form that makes a new one.
 *
 * This is where the product starts: choose how many customers and how long a history, make the
 * world, then predict → compare strategies → adopt one and move time forward → predict again.
 * Every world keeps its steps, so past experiments can be reopened and set side by side.
 */
import type { Metadata } from "next";
import Link from "next/link";

import { listWorlds } from "@/lib/artifacts/lab";
import type { LabStep } from "@/lib/artifacts/lab-types";
import { strategyTitle } from "@/lib/format/lab";
import { labEnabled } from "@/lib/lab/run";
import { fmtId, fmtInt, fmtKrw, fmtStamp, isNum } from "@/lib/format/sprint";
import { StateChip } from "@/components/StateChip";
import { CreateWorldForm } from "@/components/lab/controls";
import { LabFlow, LabHeader } from "@/components/lab/views";
import { Section, TableWrap, TD, TDR, TH, THR } from "@/components/sprint/SprintFrame";
import { Txt, Val } from "@/components/sprint/Value";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "실험실" };

/** The best row of a world's most recent comparison — as recorded, not re-ranked across steps. */
function lastComparison(steps: LabStep[]): { step: LabStep; best: { id: string; value: number } | null } | null {
  for (let i = steps.length - 1; i >= 0; i--) {
    const step = steps[i];
    if (step.kind !== "compare") continue;
    let best: { id: string; value: number } | null = null;
    for (const row of step.strategies ?? []) {
      const m = row.incremental_profit;
      if (m?.status !== "ok" || !isNum(m.value)) continue;
      if (best === null || m.value > best.value) best = { id: row.id, value: m.value };
    }
    return { step, best };
  }
  return null;
}

export default async function LabPage() {
  const worlds = await listWorlds();
  const enabled = labEnabled();
  return (
    <div className="flex flex-col gap-lg">
      <LabHeader title="실험실" description="가상 고객을 원하는 인원 · 기간으로 만들고, 시점마다 예측을 보고, 전략을 골라 견준 뒤 하나를 적용해 시간을 보냅니다. 그 과정을 되풀이하며 실험 기록을 쌓습니다." />
      <LabFlow />

      <Section title="새 세계 만들기" note="고객의 성향은 시뮬레이터가 정합니다. 여기서는 인원 · 과거 기간 · seed 만 고릅니다.">
        {enabled ? <CreateWorldForm disabled={false} /> : <StateChip state="env_blocked" label="이 배치에서는 실험 제어가 꺼져 있습니다" />}
      </Section>

      <Section title="실험 기록" note="만든 순서의 역순입니다. 세계를 열면 단계별 예측과 결과가 그대로 남아 있습니다.">
        {worlds.length === 0 ? (
          <p className="text-body-md text-text">아직 만든 세계가 없습니다. 위에서 하나 만들어 시작합니다.</p>
        ) : (
          <TableWrap label="실험 기록 표">
            <thead>
              <tr>
                <th className={TH}>세계</th>
                <th className={THR}>고객</th>
                <th className={TH}>기간</th>
                <th className={THR}>단계</th>
                <th className={TH}>마지막 비교에서 가장 높았던 전략</th>
                <th className={TH}>상태</th>
              </tr>
            </thead>
            <tbody>
              {worlds.map(({ worldId, load }) => {
                if (load.kind !== "ok") {
                  return (
                    <tr key={worldId}>
                      <td className={TD}><code className="font-mono">{worldId}</code></td>
                      <td className={TD} colSpan={5}><StateChip state="violation" label="기록을 읽을 수 없습니다" /> {load.kind === "unreadable" ? load.message : ""}</td>
                    </tr>
                  );
                }
                const w = load.record;
                const steps = w.steps ?? [];
                const last = lastComparison(steps);
                return (
                  <tr key={worldId}>
                    <td className={TD}>
                      <Link href={`/lab/${worldId}`} className="text-label-md text-primary underline">{typeof w.name === "string" && w.name.length > 0 ? w.name : worldId}</Link>
                      <span className="block text-body-sm text-text-secondary">seed <Val text={fmtId(w.config?.seed)} /> · 만든 때 <Txt text={fmtStamp(w.created_at)} /></span>
                    </td>
                    <td className={TDR}><Val text={fmtInt(w.config?.num_customers)} /></td>
                    <td className={`${TD} whitespace-nowrap`}><Txt text={fmtStamp(w.timeline?.start)} /> ~ <Txt text={fmtStamp(w.timeline?.now)} /></td>
                    <td className={TDR}><Val text={fmtInt(steps.length)} /></td>
                    <td className={TD}>
                      {last === null ? (
                        <span className="text-text-secondary">아직 비교하지 않았습니다</span>
                      ) : last.best === null ? (
                        <span className="text-(--obs-absent-ink)">계산 불가</span>
                      ) : (
                        <>
                          {strategyTitle(last.best.id)}
                          <span className="block text-body-sm text-text-secondary">
                            기준({typeof last.step.baseline === "string" ? last.step.baseline : "미표기"}) 대비 <Val text={fmtKrw(last.best.value, true)} /> · <Txt text={fmtStamp(last.step.at)} /> 시점
                          </span>
                        </>
                      )}
                    </td>
                    <td className={TD}>
                      {w.status === "ready" ? <StateChip state="ok" label="준비됨" /> : w.status === "running" ? <StateChip state="provisional" label="만드는 중" /> : <StateChip state="violation" label={`실패 · ${w.error ?? "사유 미표기"}`} />}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </TableWrap>
        )}
      </Section>
    </div>
  );
}
