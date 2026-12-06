/**
 * POST /api/lab/worlds/:world/steps — run one step on a world.
 *   { command: "compare", strategies: [...], days, budget_krw?, arms?, rule?, note? }
 *   { command: "advance", days, strategy?, budget_krw?, arms?, rule?, note? }
 *   { command: "schedule", steps: [{ days, strategy|null }, …], budget_krw?, arms?, rule?, note? }
 *   { command: "explore", days? }                          — the standard portfolio at the present time
 *   { command: "check" }                                   — compare the world record with the main line; lifts a hold if equal
 *   { command: "cycle", from: <explore step>, strategy|null } — apply the decision under that experiment's own period and
 *       conditions (the engine reads them from the step's record; a period is not accepted here), move on, explore again
 * Shape is checked here; what is *allowed* (ids, ranges, a running job) is the engine's call.
 */
import { isWorldId } from "@/lib/artifacts/lab";
import { isInt, refuseRequest, startLab } from "@/lib/lab/run";

export const dynamic = "force-dynamic";

const ID = /^[A-Z0-9]{2,6}$/;
const isId = (value: unknown): value is string => typeof value === "string" && ID.test(value);

function conditionArgs(body: Record<string, unknown>): string[] | string {
  const args: string[] = [];
  if (body.budget_krw !== undefined && body.budget_krw !== null) {
    if (!isInt(body.budget_krw)) return "예산은 정수(원)로 보냅니다";
    args.push("--budget-krw", String(body.budget_krw));
  }
  if (body.arms !== undefined) {
    if (!Array.isArray(body.arms) || !body.arms.every(isId)) return "처치 목록의 형식이 맞지 않습니다";
    args.push("--arms", body.arms.join(","));
  }
  if (body.rule !== undefined && body.rule !== null) {
    const rule = body.rule as Record<string, unknown>;
    const { min_days_since_last_purchase: lo, max_days_since_last_purchase: hi, min_lifetime_order_count: orders, action } = rule;
    if (!isInt(lo) || !isInt(hi) || !isInt(orders) || !isId(action)) return "사용자 규칙 값의 형식이 맞지 않습니다";
    args.push("--rule-min-days", String(lo), "--rule-max-days", String(hi), "--rule-min-orders", String(orders), "--rule-action", action);
  }
  if (body.churn_model !== undefined && body.churn_model !== null) {
    if (body.churn_model !== "hist_gb" && body.churn_model !== "lstm") return "이탈 예측 모델 값이 맞지 않습니다";
    args.push("--churn-model", body.churn_model);
  }
  if (typeof body.note === "string" && body.note.trim().length > 0) args.push("--note", body.note.trim().slice(0, 200));
  return args;
}

export async function POST(request: Request, { params }: { params: Promise<{ world: string }> }) {
  const refused = refuseRequest(request);
  if (refused !== null && !refused.ok) return Response.json({ message: refused.message }, { status: refused.status });
  const { world } = await params;
  if (!isWorldId(world)) return Response.json({ message: "세계 ID 형식이 아닙니다" }, { status: 400 });
  let body: Record<string, unknown>;
  try {
    body = (await request.json()) as Record<string, unknown>;
  } catch {
    return Response.json({ message: "요청 본문이 JSON 이 아닙니다" }, { status: 400 });
  }
  // 본선 확인 — 세계 기록과 본선의 실행 기록을 맞대는 것도, 보류를 풀지 유지할지도 엔진이 정한다. 화면은 요청만 전한다.
  // 보류 중인 세계에 본선을 바꾸는 명령이 와도 여기서 막지 않는다 — 엔진이 같은 확인을 하고, 거절하면 그 사유가 진행 기록에 남는다.
  if (body.command === "check") {
    const begun = await startLab(["check", "--world", world], world);
    if (!begun.ok) return Response.json({ message: begun.message }, { status: begun.status });
    return Response.json({ world_id: world });
  }
  // 자동 실험 — 조건을 받지 않는다(표준 묶음). explore = 지금 시점에서 실험만, cycle = 결정한 전략을 적용해 진행한 뒤 다시 실험.
  if (body.command === "explore" || body.command === "cycle") {
    const auto: string[] = [body.command, "--world", world];
    if (body.days !== undefined && body.days !== null) {
      // 결정의 기간은 그 자동 실험의 기록에서 온다 — 화면이 본 기간과 다른 기간이 적용되는 길을 두지 않는다(#381 리뷰).
      if (body.command === "cycle") return Response.json({ message: "결정에는 기간을 보내지 않습니다 — 그 자동 실험의 기간으로 적용합니다" }, { status: 400 });
      if (!isInt(body.days)) return Response.json({ message: "기간(일)은 정수로 보냅니다" }, { status: 400 });
      auto.push("--days", String(body.days));
    }
    if (body.command === "cycle") {
      if (!isInt(body.from)) return Response.json({ message: "결정의 근거가 된 자동 실험 단계 번호가 없습니다" }, { status: 400 });
      auto.push("--from-step", String(body.from));
      if (body.strategy !== undefined && body.strategy !== null) {
        if (!isId(body.strategy)) return Response.json({ message: "전략 ID 형식이 맞지 않습니다" }, { status: 400 });
        auto.push("--strategy", body.strategy);
      }
    }
    const begun = await startLab(auto, world);
    if (!begun.ok) return Response.json({ message: begun.message }, { status: begun.status });
    return Response.json({ world_id: world });
  }

  const extra = conditionArgs(body);
  if (typeof extra === "string") return Response.json({ message: extra }, { status: 400 });

  let args: string[];
  if (body.command === "schedule") {
    // 구간을 차례로 — [{ days, strategy|null }, …] 를 엔진의 "일수:전략" 목록으로 옮긴다.
    if (!Array.isArray(body.steps) || body.steps.length === 0) return Response.json({ message: "일정이 비어 있습니다" }, { status: 400 });
    const parts: string[] = [];
    for (const item of body.steps as unknown[]) {
      const row = (typeof item === "object" && item !== null ? item : {}) as Record<string, unknown>;
      if (!isInt(row.days)) return Response.json({ message: "일정의 기간(일)은 정수로 보냅니다" }, { status: 400 });
      if (row.strategy !== null && row.strategy !== undefined && !isId(row.strategy)) {
        return Response.json({ message: "일정의 전략 ID 형식이 맞지 않습니다" }, { status: 400 });
      }
      parts.push(`${row.days}:${typeof row.strategy === "string" ? row.strategy : ""}`);
    }
    const started = await startLab(["schedule", "--world", world, "--steps", parts.join(","), ...extra], world);
    if (!started.ok) return Response.json({ message: started.message }, { status: started.status });
    return Response.json({ world_id: world });
  }
  if (!isInt(body.days)) return Response.json({ message: "기간(일)은 정수로 보냅니다" }, { status: 400 });
  if (body.command === "compare") {
    if (!Array.isArray(body.strategies) || !body.strategies.every(isId)) {
      return Response.json({ message: "전략 목록의 형식이 맞지 않습니다" }, { status: 400 });
    }
    args = ["compare", "--world", world, "--strategies", body.strategies.join(","), "--days", String(body.days), ...extra];
  } else if (body.command === "advance") {
    args = ["advance", "--world", world, "--days", String(body.days)];
    if (body.strategy !== undefined && body.strategy !== null) {
      if (!isId(body.strategy)) return Response.json({ message: "전략 ID 형식이 맞지 않습니다" }, { status: 400 });
      args.push("--strategy", body.strategy, ...extra);
    } else if (typeof body.note === "string" && body.note.trim().length > 0) {
      args.push("--note", body.note.trim().slice(0, 200));
    }
  } else {
    return Response.json({ message: "command 는 compare · advance · schedule 중 하나입니다" }, { status: 400 });
  }
  const started = await startLab(args, world);
  if (!started.ok) return Response.json({ message: started.message }, { status: started.status });
  return Response.json({ world_id: world });
}
