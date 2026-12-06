/**
 * Whether the experiment-lab controls (forms · `api/lab/*`) are on for this deployment.
 *
 * The lab starts a process on the machine that serves the dashboard, so the default follows where the
 * dashboard listens:
 *   - `AIROI_LAB_DISABLE` set          → it decides. `0` = on, anything else = off.
 *   - not set, bound to this machine   → on  (`AIROI_DASHBOARD_HOST` empty · 127.0.0.1 · localhost · ::1).
 *   - not set, bound to anything else  → off (the container image binds 0.0.0.0). Opening the port must not
 *     hand everyone who can reach it a button that runs the engine; turning it on there is an explicit choice.
 *
 * Kept free of imports so `scripts/check-state-map.mjs` can load it with plain Node.
 */
const LOCAL_HOSTS: ReadonlySet<string> = new Set(["", "127.0.0.1", "localhost", "::1"]);

export function labEnabledFor(env: Readonly<Record<string, string | undefined>>): boolean {
  const flag = typeof env.AIROI_LAB_DISABLE === "string" ? env.AIROI_LAB_DISABLE.trim() : "";
  if (flag !== "") return flag === "0";
  const host = typeof env.AIROI_DASHBOARD_HOST === "string" ? env.AIROI_DASHBOARD_HOST.trim() : "";
  return LOCAL_HOSTS.has(host);
}
