/**
 * Reader for the experiment-lab records under `results/lab/` (written by `src/orchestration/lab.py`).
 *
 * Like every other reader here it goes through `resolveArtifactPath()` — the lab folder is inside
 * `results/`, which is the area DB-014 lets the dashboard read. The simulator's own output
 * (`data/lab/…`) is never opened from this app.
 *
 * A world folder is listed only if its name is a plain id and it holds a readable `world.json`;
 * anything else in the folder is ignored rather than guessed at. A record that cannot be parsed is
 * reported as such — never replaced with an empty world.
 */
import { readdir, readFile } from "node:fs/promises";

import { resolveArtifactPath } from "./paths";
import type { LabAgentRecord, LabHold, LabJob, LabWorld } from "./lab-types";

export const LAB_DIR = "results/lab";
const WORLD_ID = /^[A-Za-z0-9-]{1,64}$/;

export function isWorldId(value: unknown): value is string {
  return typeof value === "string" && WORLD_ID.test(value);
}

export type LabLoad<T> = { kind: "ok"; record: T } | { kind: "missing" } | { kind: "unreadable"; message: string };

async function readJson<T>(relative: string): Promise<LabLoad<T>> {
  let text: string;
  try {
    text = await readFile(resolveArtifactPath(relative), "utf8");
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ENOENT") return { kind: "missing" };
    return { kind: "unreadable", message: (error as Error).message };
  }
  try {
    const body: unknown = JSON.parse(text);
    if (typeof body !== "object" || body === null || Array.isArray(body)) {
      return { kind: "unreadable", message: "JSON 객체가 아닙니다" };
    }
    return { kind: "ok", record: body as T };
  } catch (error) {
    return { kind: "unreadable", message: (error as Error).message };
  }
}

export async function loadWorld(worldId: string): Promise<LabLoad<LabWorld>> {
  if (!isWorldId(worldId)) return { kind: "missing" };
  return readJson<LabWorld>(`${LAB_DIR}/${worldId}/world.json`);
}

export async function loadJob(worldId: string): Promise<LabLoad<LabJob>> {
  if (!isWorldId(worldId)) return { kind: "missing" };
  return readJson<LabJob>(`${LAB_DIR}/${worldId}/job.json`);
}

/**
 * The world's hold record, if the engine left one (`hold.json`). Missing means no hold. A file that exists but cannot
 * be read is still a hold — there is no ground to call it lifted — so the caller treats "unreadable" as held.
 */
export async function loadHold(worldId: string): Promise<LabLoad<LabHold>> {
  if (!isWorldId(worldId)) return { kind: "missing" };
  return readJson<LabHold>(`${LAB_DIR}/${worldId}/hold.json`);
}

/** How many of the newest agent records the world page reads — the briefing and the recent conversation. */
const AGENT_THREAD_LIMIT = 30;

/**
 * The agent's records of a world, oldest first — the newest `AGENT_THREAD_LIMIT` files by number. A file that
 * cannot be read is left out (the conversation shows what is readable); a missing folder is an empty list.
 */
export async function loadAgents(worldId: string): Promise<LabAgentRecord[]> {
  if (!isWorldId(worldId)) return [];
  let names: string[];
  try {
    names = await readdir(resolveArtifactPath(`${LAB_DIR}/${worldId}/agent`));
  } catch {
    return [];
  }
  const files = names.filter((n) => /^\d+\.json$/.test(n)).sort((a, b) => parseInt(a, 10) - parseInt(b, 10)).slice(-AGENT_THREAD_LIMIT);
  const loads = await Promise.all(files.map((file) => readJson<LabAgentRecord>(`${LAB_DIR}/${worldId}/agent/${file}`)));
  return loads.flatMap((load) => (load.kind === "ok" ? [load.record] : []));
}

/** The newest agent record of a world, by file name order (`01.json`, `02.json`, …). */
export async function loadLatestAgent(worldId: string): Promise<LabLoad<LabAgentRecord>> {
  if (!isWorldId(worldId)) return { kind: "missing" };
  let names: string[];
  try {
    names = await readdir(resolveArtifactPath(`${LAB_DIR}/${worldId}/agent`));
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ENOENT") return { kind: "missing" };
    return { kind: "unreadable", message: (error as Error).message };
  }
  const files = names.filter((n) => /^\d+\.json$/.test(n)).sort((a, b) => parseInt(a, 10) - parseInt(b, 10));
  if (files.length === 0) return { kind: "missing" };
  return readJson<LabAgentRecord>(`${LAB_DIR}/${worldId}/agent/${files[files.length - 1]}`);
}

export interface LabWorldEntry {
  worldId: string;
  load: LabLoad<LabWorld>;
}

/** Every world folder, newest record first (by `created_at`; unreadable ones last, by name). */
export async function listWorlds(): Promise<LabWorldEntry[]> {
  let names: string[];
  try {
    names = await readdir(resolveArtifactPath(LAB_DIR));
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ENOENT") return [];
    throw error;
  }
  const entries: LabWorldEntry[] = [];
  for (const worldId of names.filter(isWorldId)) {
    const load = await loadWorld(worldId);
    if (load.kind === "missing") continue;
    entries.push({ worldId, load });
  }
  const stamp = (e: LabWorldEntry) => (e.load.kind === "ok" && typeof e.load.record.created_at === "string" ? e.load.record.created_at : "");
  return entries.sort((a, b) => (stamp(a) === stamp(b) ? a.worldId.localeCompare(b.worldId) : stamp(a) < stamp(b) ? 1 : -1));
}
