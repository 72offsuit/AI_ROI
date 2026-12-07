/**
 * POST /api/lab/worlds/:world/agent — ask the analysis agent to read this world's record and
 * propose the next experiment. The agent only writes a record; a person decides whether to run it.
 */
import { isWorldId } from "@/lib/artifacts/lab";
import { refuseRequest, startAgent } from "@/lib/lab/run";

export const dynamic = "force-dynamic";

export async function POST(request: Request, { params }: { params: Promise<{ world: string }> }) {
  const refused = refuseRequest(request);
  if (refused !== null && !refused.ok) return Response.json({ message: refused.message }, { status: refused.status });
  const { world } = await params;
  if (!isWorldId(world)) return Response.json({ message: "세계 ID 형식이 아닙니다" }, { status: 400 });
  let question: string | null = null;
  try {
    const body = (await request.json()) as Record<string, unknown>;
    if (typeof body.question === "string" && body.question.trim().length > 0) question = body.question.trim().slice(0, 300);
  } catch {
    question = null;
  }
  const args = ["--world", world];
  if (question !== null) args.push("--question", question);
  const started = await startAgent(args);
  if (!started.ok) return Response.json({ message: started.message }, { status: started.status });
  return Response.json({ world_id: world });
}
