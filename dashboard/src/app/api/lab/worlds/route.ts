/**
 * POST /api/lab/worlds — create a world (customers · history days · seed) and simulate its history.
 * The body is validated only for shape; ranges and reserved seeds are the engine's rules and its
 * refusal sentence is passed through (src/lib/lab/run.ts).
 */
import { isInt, refuseRequest, startLab } from "@/lib/lab/run";

export const dynamic = "force-dynamic";

function worldId(): string {
  const now = new Date();
  const pad = (n: number) => String(n).padStart(2, "0");
  const stamp = `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}-${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`;
  const tail = Math.floor(Math.random() * 0xffff).toString(16).padStart(4, "0");
  return `W-${stamp}-${tail}`;
}

export async function POST(request: Request) {
  const refused = refuseRequest(request);
  if (refused !== null && !refused.ok) return Response.json({ message: refused.message }, { status: refused.status });
  let body: Record<string, unknown>;
  try {
    body = (await request.json()) as Record<string, unknown>;
  } catch {
    return Response.json({ message: "요청 본문이 JSON 이 아닙니다" }, { status: 400 });
  }
  const { customers, seed, warmup_days: warmupDays, name } = body;
  if (!isInt(customers) || !isInt(seed) || !isInt(warmupDays)) {
    return Response.json({ message: "고객 수 · seed · 과거 기간은 정수로 보냅니다" }, { status: 400 });
  }
  const id = worldId();
  // `auto: true` — 세계를 만들고 곧바로 표준 묶음(일곱 전략 + 예산 시나리오)을 돈다. 화면의 「자동 실험 시작」이 이것이다.
  const command = body.auto === true ? "auto" : "create";
  const args = [command, "--world", id, "--customers", String(customers), "--seed", String(seed), "--warmup-days", String(warmupDays)];
  if (typeof name === "string" && name.trim().length > 0) args.push("--name", name.trim().slice(0, 60));
  const started = await startLab(args, id);
  if (!started.ok) return Response.json({ message: started.message }, { status: started.status });
  return Response.json({ world_id: id });
}
