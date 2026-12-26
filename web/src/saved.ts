/** Places the user chose to keep. They stay in this browser. */

import type { Situation } from "./api";

export type Saved = { source: string; seen: Situation };
const KEY = "firelens.saved.v1";

export function loadSaved(): Saved[] {
  try {
    const value = JSON.parse(localStorage.getItem(KEY) ?? "[]");
    return Array.isArray(value) ? value : [];
  } catch { return []; }
}

export function storeSaved(saved: Saved[]): void {
  try { localStorage.setItem(KEY, JSON.stringify(saved)); } catch { /* private mode: keep for this visit only */ }
}

const LEVEL: Record<Situation["level"], string> = {
  inside_order: "Now inside an evacuation order",
  inside_alert: "Now inside an evacuation alert",
  evacuation_nearby: "No longer inside a mapped evacuation area; one is still nearby",
  fire_nearby: "No longer inside or beside a mapped evacuation area",
  nothing_found: "No active records found nearby any more",
  unknown: "",
};

/** What a returning user should hear about, most serious first. */
export function changes(before: Situation, now: Situation): string[] {
  if (now.level === "unknown") return ["Official records could not be checked"];
  const out: string[] = [];
  if (before.level !== now.level) {
    const rising = now.level === "evacuation_nearby" && (before.level === "fire_nearby" || before.level === "nothing_found");
    const appeared = now.level === "fire_nearby" && before.level === "nothing_found";
    if (rising) out.push("An evacuation order or alert is now nearby");
    else if (!appeared) out.push(LEVEL[now.level]);
  }
  const old = new Map(before.fires.map((f) => [f.ref, f]));
  for (const f of now.fires) {
    const was = old.get(f.ref);
    if (!was) out.push(`New: ${f.name}, ${f.status}, ${f.km} km away`);
    else {
      if (was.status !== f.status) out.push(`${f.name} went from ${was.status} to ${f.status}`);
      if (was.size !== f.size) out.push(`${f.name} went from ${was.size} to ${f.size}`);
    }
  }
  const current = new Set(now.fires.map((f) => f.ref));
  const gone = before.fires.filter((f) => !current.has(f.ref));
  if (gone.length) out.push(`No longer listed as active: ${gone.map((f) => f.name).join(", ")}`);
  return out;
}
