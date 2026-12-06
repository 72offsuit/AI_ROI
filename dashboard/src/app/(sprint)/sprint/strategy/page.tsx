/**
 * Strategy & ROI (issue 147 · S6 = issue 305): incremental profit vs S1 as bars, the S0~S6 comparison
 * table, and ROI. Strategy order is the file's order (S0 … S6); nothing is ranked by profit.
 *
 * Reading order (2026-12-06): conditions → the incremental-profit chart → the full table → ROI. The
 * chart is the one comparison the screen exists for and used to sit below a nine-column table. The
 * same values are in the table directly under it; no value moved, and no row is reordered or hidden.
 */
import type { Metadata } from "next";

import { loadSprint, sprintSource } from "@/lib/artifacts/sprint";
import { fmtDec, fmtInt, fmtKrw, fmtPct, fmtStamp, isNum } from "@/lib/format/sprint";
import { armGloss, CATE_ARMS } from "@/lib/format/sprint-customers";
import { roiReason } from "@/lib/format/sprint-run";
import { strategyGloss } from "@/lib/format/sprint-strategy";
import { BarChart, LabeledBars } from "@/components/sprint/charts";
import { Fact, Section, SprintGate, SprintHeader, TableWrap, TD, TDR, TH, THR } from "@/components/sprint/SprintFrame";
import { Txt, Val } from "@/components/sprint/Value";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "스프린트 결과 · 전략·ROI" };

/** A row without `incremental_profit_status` predates issue 169's format. */
const LEGACY_TEXT = "구형 결과(#169 이전 형식) — 증분이익 상태 필드가 없습니다.";

export default async function StrategyPage() {
  const source = sprintSource();
  const st = await loadSprint("strategy_comparison");
  const rows = st.kind === "ok" ? (st.artifact.strategies ?? []) : [];
  type Row = (typeof rows)[number];
  const label = (s: Row) => `${s.id} ${typeof s.name === "string" ? s.name : ""}`.trim();
  // 정식 증분이익 · ROI 는 상태가 "ok" 일 때만 숫자로 그린다(DG-5 · #169). 상태 필드가 없는 행은 #169 이전
  // 형식의 구형 결과다 — 그때는 정식 필드에 Δ(매출 − 마케팅 비용) 대체값이 들어갈 수 있었다. ROI 는
  // roi_status 만 보지 않는다: 구형 결과의 roi_status 는 그 대체값 위에서도 "ok" 다.
  const legacy = (s: Row) => typeof s.incremental_profit_status !== "string";
  const profitOk = (s: Row) => s.incremental_profit_status === "ok";
  const profitShown = (s: Row) => (profitOk(s) ? s.incremental_profit_vs_S1 : null);
  const roiShown = (s: Row) => (profitOk(s) && s.roi_status === "ok" ? s.roi : null);
  // ROI 가 숫자로 그려지지 않는 전략에는 파일이 적은 사유(roi_status · roi_case_note)를 함께 보인다(DG-14).
  // 사유 없이 전 전략이 "계산 불가" 면 화면 고장처럼 읽힌다 — 예: S1 보다 비용을 덜 쓰고 이익이 더 큰 전략은
  // 분모(추가 마케팅비)가 0 이하라 ROI 가 정의되지 않는다(DR-147-loaded-model-run-display).
  const roiWhy = (s: Row) => (isNum(roiShown(s)) ? null : roiReason(s));
  const anyRoiWhy = rows.some((s) => roiWhy(s) !== null);
  const roiDefinitions = Array.from(
    new Set(rows.map((s) => s.roi_definition).filter((d): d is string => typeof d === "string" && d.length > 0)),
  );
  const anyLegacy = rows.some(legacy);
  // 증분이익의 계산 근거(DG-13). 실측 기여이익이 없으면 증분이익은 계산 불가이고, roi.py 가 방향 확인용
  // 대체값을 별도 필드(directional_revenue_minus_marketing_vs_S1)에 싣고 이 플래그를 붙인다(#169).
  // 구형 결과에는 플래그만 있고 그 필드가 없다 — 재생성 안내로 대신한다.
  const revenueFallback = (s: Row) => !legacy(s) && (s.flags ?? []).includes("PROFIT_FALLBACK_REVENUE_BASED");
  const anyFallback = rows.some(revenueFallback);
  const legacyNote = anyLegacy
    ? ` ⚠ ${LEGACY_TEXT} 증분이익 · ROI 를 숫자로 그리지 않습니다. 결과를 다시 생성하세요 (이슈 #169).`
    : "";

  return (
    <div className="flex flex-col gap-lg">
      <SprintHeader
        title="전략·ROI"
        description="같은 기간·같은 고객에 대해 처치 전략 S0~S6 을 비교합니다. 증분이익은 S1(Rule 기준선 — 28~90일 미구매 · 구매 2회 이상 고객에게 윈백 쿠폰 T3) 대비입니다. S6 은 S1 과 같은 고객에게 처치만 AI 가 고른 혼합 전략입니다."
        source={source}
        header={st.kind === "ok" ? st.artifact : null}
      />

      {st.kind !== "ok" ? (
        <SprintGate result={st} />
      ) : (
        <>
          <Section title="비교 조건">
            <dl className="flex flex-wrap gap-x-2xl gap-y-md">
              <Fact label="평가 기간" strong>
                <Txt text={fmtStamp(st.artifact.window?.start)} /> ~ <Txt text={fmtStamp(st.artifact.window?.end)} />
              </Fact>
              <Fact label="예산" strong>
                <Val text={fmtKrw(st.artifact.budget_krw)} />
              </Fact>
            </dl>
          </Section>

          <Section
            title="증분이익 (vs S1)"
            note={
              (anyFallback
                ? "0 선 왼쪽은 S1 보다 손해입니다. ⚠ 실측 공헌이익이 없는 전략은 증분이익이 계산 불가입니다. 표의 '방향 확인용' 값은 Δ(매출 − 마케팅 비용)으로 원가(COGS)를 빼지 않아 증분이익이 아니며 막대에 그리지 않습니다 (이슈 #169)."
                : "0 선 왼쪽은 S1 보다 손해입니다.") +
                " 전략 이름 아래 문장은 src/decision/strategies.py 의 정의를 풀어 쓴 설명입니다(결과 파일의 값이 아닙니다)." +
                legacyNote
            }
          >
            <LabeledBars
              ariaLabel="전략별 S1 대비 증분이익"
              rows={rows.map((s) => {
                const v = profitShown(s);
                return { key: s.id, title: label(s), sub: strategyGloss(s.id), value: isNum(v) ? v : null, display: fmtKrw(v, true) };
              })}
            />
          </Section>
          <Section
            title="전략 비교표"
            note={`매출은 순매출(할인 후, 배송비 제외), 공헌이익은 원가·마케팅 비용 차감 후 값입니다 (DR-101). 처치 코드 · ${CATE_ARMS.map((t) => `${t} ${armGloss(t)}`).join(" · ")} (config/economic_config.yaml 기준 — 결과 파일에는 코드만 있습니다).`}
          >
            <TableWrap label="전략 비교표">
              <thead>
                <tr>
                  <th className={TH}>전략</th>
                  <th className={THR}>대상 고객</th>
                  <th className={TH}>처치 구성</th>
                  <th className={THR}>매출</th>
                  <th className={THR}>마케팅 비용</th>
                  <th className={THR}>공헌이익</th>
                  <th className={THR}>이탈률</th>
                  <th className={THR}>증분이익 (vs S1)</th>
                  <th className={THR}>ROI</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((s) => {
                  const mix = Object.entries(s.treatment_mix ?? {});
                  return (
                    <tr key={s.id}>
                      <td className={`${TD} whitespace-nowrap`}>
                        <code className="font-mono">{s.id}</code> <Txt text={s.name} />
                      </td>
                      <td className={TDR}>
                        <Val text={fmtInt(s.n_targeted)} />
                      </td>
                      <td className={TD}>
                        {mix.length === 0 ? (
                          <span className="text-text-secondary">처치 없음</span>
                        ) : (
                          mix.map(([t, n]) => (
                            <span key={t} className="flex justify-between gap-md whitespace-nowrap">
                              <span>{t}</span>
                              <Val text={fmtInt(n)} />
                            </span>
                          ))
                        )}
                      </td>
                      <td className={TDR}>
                        <Val text={fmtKrw(s.revenue)} />
                      </td>
                      <td className={TDR}>
                        <Val text={fmtKrw(s.marketing_cost)} />
                      </td>
                      <td className={TDR}>
                        <Val text={fmtKrw(s.contribution_profit)} />
                      </td>
                      <td className={TDR}>
                        <Val text={fmtPct(s.churn_rate)} />
                      </td>
                      <td className={TDR}>
                        <Val text={fmtKrw(profitShown(s), true)} />
                        {legacy(s) ? (
                          <span className="block text-text-secondary">{LEGACY_TEXT} 재생성 필요</span>
                        ) : !profitOk(s) ? (
                          <span className="block text-text-secondary">{s.incremental_profit_status}</span>
                        ) : null}
                        {revenueFallback(s) ? (
                          <span className="block whitespace-nowrap text-text-secondary">
                            방향 확인용 Δ(매출 − 마케팅 비용){" "}
                            <Val text={fmtKrw(s.directional_revenue_minus_marketing_vs_S1, true)} /> · COGS 미차감 — 증분이익 아님
                          </span>
                        ) : null}
                      </td>
                      <td className={TDR}>
                        <Val text={fmtDec(roiShown(s), 2)} />
                        {roiWhy(s) === null ? null : (
                          // 사유 문장은 길어서 표를 밀어낸다 — 칸에는 안내만 두고 전문은 아래 「ROI」 절의 사유 표에 싣는다.
                          <span className="block text-body-sm text-text-secondary">사유는 아래 ROI 절</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </TableWrap>
          </Section>

          <Section
            title="ROI"
            note={
              "파일에 ROI 값이 없는 전략(예: 마케팅 비용이 0 이라 분모가 없는 경우)과 정식 증분이익이 계산 불가인 전략은 0 이 아니라 계산 불가로 표시합니다." +
              (roiDefinitions.length > 0 ? ` 파일의 ROI 정의 · ${roiDefinitions.join(" / ")}.` : "") +
              legacyNote
            }
          >
            <BarChart
              ariaLabel="전략별 ROI"
              rows={rows.map((s) => {
                const v = roiShown(s);
                return { key: s.id, label: label(s), emphasis: true, value: isNum(v) ? v : null, display: fmtDec(v, 2) };
              })}
            />
            {anyRoiWhy ? (
              <TableWrap label="전략별 ROI 계산 불가 사유 표">
                <thead>
                  <tr>
                    <th className={TH}>전략</th>
                    <th className={TH}>ROI 를 그리지 않는 사유 (파일의 roi_status · roi_case_note)</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((s) => (
                    <tr key={s.id}>
                      <td className={TD}>{label(s)}</td>
                      <td className={TD}>
                        {isNum(roiShown(s)) ? (
                          <span className="text-text-secondary">해당 없음 — ROI 값이 있습니다</span>
                        ) : (
                          <Txt text={roiWhy(s)} />
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </TableWrap>
            ) : null}
          </Section>
        </>
      )}
    </div>
  );
}
