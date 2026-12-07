/**
 * Where the lab's environment paths point (#380 review P2).
 *
 * `AIROI_PYTHON` and `AIROI_LAB_MODELS` are typed by whoever starts the dashboard, in the dashboard folder
 * (`cd dashboard && AIROI_PYTHON=../.venv/bin/python npm run dev`). The engine, however, runs with the
 * repository root as its working directory — handed over as written, `../.venv/bin/python` would be looked up
 * one level above the repository and fail with ENOENT. So a relative path is resolved against the dashboard
 * folder here, before the engine is started.
 *
 * A bare command name (`python3`) has no folder in it and is left to PATH.
 * Kept free of project imports so `scripts/check-state-map.mjs` can load it with plain Node.
 */
import { isAbsolute, resolve } from "node:path";

export const DEFAULT_PYTHON = "python3";

export function resolvePython(value: string | undefined, dashboardDir: string): string {
  const text = typeof value === "string" ? value.trim() : "";
  if (text === "") return DEFAULT_PYTHON;
  if (isAbsolute(text) || !/[\\/]/.test(text)) return text;
  return resolve(dashboardDir, text);
}

/** A folder path from the environment as an absolute path, or null when it is not set. */
export function resolveFolder(value: string | undefined, dashboardDir: string): string | null {
  const text = typeof value === "string" ? value.trim() : "";
  if (text === "") return null;
  return isAbsolute(text) ? text : resolve(dashboardDir, text);
}
