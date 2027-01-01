/** Places the user chose to keep. They stay in this browser. */

import type { Near, Situation } from "./api";

export type Saved = { source: string; seen: Situation };
/** The last check of each saved place, by label. A place with none yet is still being checked. */
export type News = Record<string, { now: Situation; what: string[] } | "failed">;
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

type Layer = "evacuations" | "fires";
const NEARBY = "An evacuation order or alert is now nearby";
const area = (e: Near) => `evacuation ${e.status.toLowerCase()}${e.issuer ? ` from ${e.issuer}` : ""}`;
const away = (km: number) => (km === 0 ? "covering this point" : `${km} km away`);
/** Enough to matter, and more than a redrawn edge. */
const closer = (was: Near, now: Near) => now.km < was.km && (now.km === 0 || was.km - now.km >= Math.max(0.5, was.km / 5));

function levelChange(before: Situation, now: Situation): string {
  const was = before.level;
  if (was === now.level) return "";
  if (now.level === "inside_order") return "Now inside an evacuation order";
  if (now.level === "inside_alert") return "Now inside an evacuation alert";
  if (was === "unknown") return `Official records can be checked again: ${now.status}`;
  if (was === "inside_order" || was === "inside_alert")
    return `No longer inside a mapped evacuation area${now.level === "evacuation_nearby" ? "; one is still nearby" : ""}`;
  if (now.level === "evacuation_nearby") return NEARBY;
  return was === "evacuation_nearby" ? "No longer beside a mapped evacuation area" : "";
}

/** What a returning user should hear about, most serious first. What either check could not read is never a change. */
export function changes(before: Situation, now: Situation): string[] {
  if (now.level === "unknown") return ["Official records could not be checked"];
  const level = levelChange(before, now);
  const reach = Math.min(before.radius_km, now.radius_km); // beyond it, one of the two did not look
  const edges = !before.gaps?.perimeters && !now.gaps?.perimeters; // without them a fire is measured from one point
  const earlier = (layer: Layer, n: Near) => before[layer].find((x) => x.ref === n.ref);
  const isNew = (layer: Layer, n: Near) => n.km <= reach && !earlier(layer, n);
  const gap = (s: Situation, layer: Layer) => s.gaps?.[layer] ?? (layer === "fires" && s.gaps?.perimeters ? "unreadable" : undefined);
  const fresh = (layer: Layer) => (before.level === "unknown" || gap(before, layer) ? "Now listed" : "New");
  const gone = (layer: Layer, name: (n: Near) => string, said: (n: Near) => boolean = () => false): string[] => {
    const names = before[layer].filter((n) => n.km <= reach && !said(n) && !now[layer].some((x) => x.ref === n.ref)).map(name).join("; ");
    if (!names || gap(now, layer) === "unavailable") return [];
    return [gap(now, layer) ? `Could not be checked, as some records are missing: ${names}` : `No longer listed within ${reach} km: ${names}`];
  };

  // The line about the level already speaks for an area that came to cover this point, or stopped.
  const entered = level.startsWith("Now inside"), left = level.startsWith("No longer inside");
  const areas = [...now.evacuations].sort((a, b) => Number(b.status === "Order") - Number(a.status === "Order"))
    .filter((e) => !(entered && e.km === 0))
    .flatMap((e) => {
      const was = earlier("evacuations", e);
      if (isNew("evacuations", e)) return [`${fresh("evacuations")}: ${area(e)}, ${away(e.km)}`];
      if (!was) return [];
      if (was.status !== e.status) return [`An evacuation ${was.status.toLowerCase()} became an ${e.status.toLowerCase()}: ${e.issuer ? `${e.issuer}, ` : ""}${away(e.km)}`];
      return closer(was, e) ? [`Closer: ${area(e)}, ${away(e.km)}, was ${was.km} km`] : [];
    });
  const fires = now.fires.flatMap((f) => {
    const was = earlier("fires", f);
    if (isNew("fires", f)) return [`${fresh("fires")}: ${f.name}, ${f.status}, ${away(f.km)}`];
    return !was ? [] : [
      ...(edges && closer(was, f) ? [`Closer: ${f.name}, ${away(f.km)}, was ${was.km} km`] : []),
      ...(was.status !== f.status ? [`${f.name} went from ${was.status} to ${f.status}`] : []),
      ...(was.size !== f.size ? [`${f.name} went from ${was.size} to ${f.size}`] : []),
    ];
  });
  return [
    ...(level && !(level === NEARBY && areas.length) ? [level] : []), ...areas, ...fires,
    ...gone("evacuations", area, (e) => left && e.km === 0), ...gone("fires", (f) => f.name),
  ];
}

const RECORDS = { evacuations: "evacuation", fires: "wildfire", perimeters: "fire perimeter" } as const;

/** The line or lines for a saved place: what changed, then what could not be checked, so that neither hides the other. */
export const report = (before: Situation, now: Situation): string[] => [
  ...changes(before, now),
  ...(now.level === "unknown" ? [] : (Object.keys(RECORDS) as (keyof typeof RECORDS)[]).flatMap((k) =>
    now.gaps?.[k] ? [now.gaps[k] === "unavailable" ? `The ${RECORDS[k]} records could not be checked` : `Some ${RECORDS[k]} records could not be read`] : [])),
];
