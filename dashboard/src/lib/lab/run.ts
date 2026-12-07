/**
 * Starts the experiment-lab engine (`python -m src.orchestration.lab …`) from the dashboard.
 *
 * ★ This is the one place the dashboard runs a command. Until 2026-12-06 the dashboard only read
 *   published files; the lead decided the product has to *control* generation and experiments, not
 *   only display a finished run. The reading rules (DG-1 ~ DG-19) are unchanged — the engine writes
 *   records under `results/lab/` and the screens read them like any other artifact.
 *
 * Guard rails
 *   - Arguments are built here from validated values and passed as an argv array. Nothing a browser
 *     sends is ever interpolated into a shell string.
 *   - The engine is the authority on what is allowed (seed, ranges, strategy ids). When it refuses
 *     (exit code 2) its own sentence is returned to the screen — the route does not restate rules.
 *   - The child is detached: a step may run longer than the request. Progress is the engine's
 *     `job.json`, which the world page re-reads.
 *   - What is started is the engine's front desk (`src.orchestration.lab_launch`), not the engine itself.
 *     It writes the accepted record (`status: "starting"`) with the standard library alone, then runs the
 *     engine and records how it ended — so a request that came back "started" always has a record, even
 *     when the engine dies while loading (#380 review P2).
 *   - `AIROI_PYTHON` · `AIROI_LAB_MODELS` given as relative paths are resolved from the dashboard folder,
 *     where they were typed; the engine runs at the repository root (`./paths.ts`).
 *   - The controls are on only where the dashboard listens on this machine. Bound to anything else (the
 *     container image binds 0.0.0.0) they are off unless `AIROI_LAB_DISABLE=0` says otherwise, and
 *     `AIROI_LAB_DISABLE=1` turns them off anywhere (`./enabled.ts`).
 */
import { spawn } from "node:child_process";
import { randomUUID } from "node:crypto";
import { resolve } from "node:path";

import { loadJob } from "@/lib/artifacts/lab";
import { RESULTS_DIR } from "@/lib/artifacts/paths";

import { autoBriefFor, labEnabledFor } from "./enabled";
import { resolveFolder, resolvePython } from "./paths";
import { exitAnswer } from "./accept";

const REPO_ROOT = resolve(process.cwd(), "..");
/** How long the agent route waits to hear a refusal before answering "started" (the agent writes no accepted record). */
const GRACE_MS = 1500;
/** How often the accepted record is looked for, and for how long, before the request is answered. */
const ACCEPT_POLL_MS = 100;
const ACCEPT_TIMEOUT_MS = 15000;

export function labEnabled(): boolean {
  return labEnabledFor(process.env);
}

/** Whether the agent's key is in this server's environment — only that it is there; its value is never read here. */
export function agentKeyPresent(): boolean {
  const key = process.env.ANTHROPIC_API_KEY;
  return typeof key === "string" && key.trim().length > 0;
}

/** True when the briefing agent may be asked without a click (key present in this server's environment, lab on). */
export function autoBrief(): boolean {
  return autoBriefFor(process.env);
}

export type StartResult = { ok: true } | { ok: false; status: number; message: string };

/**
 * Starts `python -m <module> …args`.
 *
 * With `worldId` (the lab engine): the request is answered "accepted" only once the accepted record of THIS
 * command can be read — `job.json` carrying the command id handed to the front desk (#380 review, 2nd round).
 * A front desk that ends before writing it is reported back to the form with its last line, not as a success
 * that leads to a page with no record. The same holds when it ends with exit code 0: the record is read once
 * more after the exit, and without this command's record the answer is a failure (`./accept.ts`, 3rd round).
 * Without `worldId` (the agent, which writes no accepted record) the old grace period is used.
 */
function start(module: string, args: string[], worldId: string | null): Promise<StartResult> {
  const python = resolvePython(process.env.AIROI_PYTHON, process.cwd());
  const models = resolveFolder(process.env.AIROI_LAB_MODELS, process.cwd());
  const jobId = randomUUID().replace(/-/g, "");
  return new Promise((done) => {
    let settled = false;
    let stderr = "";
    let exited: number | null | undefined;
    const handles: { poll?: ReturnType<typeof setInterval>; timer?: ReturnType<typeof setTimeout> } = {};
    const finish = (result: StartResult) => {
      if (settled) return;
      settled = true;
      if (handles.poll !== undefined) clearInterval(handles.poll);
      if (handles.timer !== undefined) clearTimeout(handles.timer);
      done(result);
    };
    // 종료가 먼저 온 경우의 답 — 종료 코드 0 이어도 세계 명령은 이 명령의 접수 기록이 읽혀야 「접수됨」이다.
    const ended = async (code: number | null): Promise<StartResult> => {
      if (code !== 0 || worldId === null) return exitAnswer(code, worldId !== null, null, jobId, lastLine(stderr));
      const job = await loadJob(worldId);
      return exitAnswer(code, true, job.kind === "ok" ? job.record.job_id : null, jobId, lastLine(stderr));
    };
    const child = spawn(python, ["-m", module, ...args], {
      cwd: REPO_ROOT,
      detached: true,
      stdio: ["ignore", "ignore", "pipe"],
      env: {
        ...process.env,
        AIROI_LAB_RESULTS: resolve(RESULTS_DIR, "lab"),
        AIROI_LAB_JOB_ID: jobId,
        ...(models === null ? {} : { AIROI_LAB_MODELS: models }),
        PYTHONUNBUFFERED: "1",
      },
    });
    child.stderr.on("data", (chunk: Buffer) => {
      if (stderr.length < 8000) stderr += chunk.toString("utf8");
    });
    child.on("error", (error) => finish({ ok: false, status: 500, message: `엔진을 시작하지 못했습니다 — ${error.message}` }));
    child.on("exit", (code) => {
      exited = code;
      // 접수 기록을 쓰기 전에 끝났거나(기록 없음) 곧바로 거절 · 실패한 경우 — 사유를 요청 화면에 돌려준다.
      void ended(code).then(finish, (error: unknown) =>
        finish({ ok: false, status: 500, message: `접수 기록을 읽지 못했습니다 — ${error instanceof Error ? error.message : String(error)}` }));
    });
    if (worldId === null) {
      handles.timer = setTimeout(() => {
        child.unref();
        finish({ ok: true });
      }, GRACE_MS);
      return;
    }
    handles.poll = setInterval(() => {
      void loadJob(worldId).then((job) => {
        if (settled || exited !== undefined) return;
        if (job.kind === "ok" && job.record.job_id === jobId) {
          child.unref();
          finish({ ok: true });
        }
      });
    }, ACCEPT_POLL_MS);
    handles.timer = setTimeout(() => {
      child.unref();
      finish({ ok: false, status: 500, message: "접수 기록이 준비되지 않았습니다 — 엔진이 뜨지 못했을 수 있습니다. 대시보드를 띄운 터미널의 출력과 AIROI_PYTHON 을 확인합니다." });
    }, ACCEPT_TIMEOUT_MS);
  });
}

function lastLine(text: string): string {
  const lines = text.split("\n").map((l) => l.trim()).filter((l) => l.length > 0);
  return lines.length === 0 ? "" : lines[lines.length - 1];
}

/** Starts a lab command on `worldId` through the front desk and answers once its accepted record is readable. */
export async function startLab(args: string[], worldId: string): Promise<StartResult> {
  const first = await start("src.orchestration.lab_launch", args, worldId);
  if (first.ok || !first.message.includes("다른 명령이 돌고 있다")) return first;
  // 방금 끝난 명령은 「끝남」을 적은 뒤에 자리를 비운다. 그 짧은 틈에 온 요청이 「돌고 있다」로 거절됐고 기록은 이미
  // 끝났다고 말하면, 잠깐 뒤 한 번만 다시 접수한다. 정말 돌고 있는 명령(기록이 진행 중)에는 다시 시도하지 않는다.
  const ended = (status: unknown): boolean => status === "done" || status === "failed" || status === "refused";
  const before = await loadJob(worldId);
  if (before.kind !== "ok" || !ended(before.record.status)) return first;
  await new Promise((resolve) => setTimeout(resolve, 1500));
  // 기다리는 사이 다른 명령이 접수됐을 수 있다 — 같은 끝난 기록이 그대로일 때만 다시 접수한다.
  const now = await loadJob(worldId);
  if (now.kind !== "ok" || !ended(now.record.status) || now.record.job_id !== before.record.job_id) return first;
  return start("src.orchestration.lab_launch", args, worldId);
}

export function startAgent(args: string[]): Promise<StartResult> {
  return start("src.orchestration.lab_agent", args, null);
}

/** Same-origin JSON only — a cross-site form post cannot carry `application/json` without a preflight. */
export function refuseRequest(request: Request): StartResult | null {
  if (!labEnabled()) return { ok: false, status: 403, message: "이 배치에서는 실험 제어가 꺼져 있습니다 — 이 기기에서만 여는 주소가 아니거나 AIROI_LAB_DISABLE 로 껐습니다" };
  const type = request.headers.get("content-type") || "";
  if (!type.toLowerCase().startsWith("application/json")) return { ok: false, status: 415, message: "application/json 요청만 받습니다" };
  const origin = request.headers.get("origin");
  const host = request.headers.get("host");
  if (origin !== null && host !== null) {
    let originHost = "";
    try {
      originHost = new URL(origin).host;
    } catch {
      originHost = "";
    }
    if (originHost !== host) return { ok: false, status: 403, message: "다른 출처의 요청은 받지 않습니다" };
  }
  return null;
}

export const isInt = (value: unknown): value is number => typeof value === "number" && Number.isInteger(value);
