/** The order of buildings, what this browser remembers about boards, and small words and times. */

import type { BoardView, Level, Near, SiteView, Situation, Spot } from "../api";
import { changes } from "../saved";

const RANK: Record<Level, number> = {
  inside_order: 0, inside_alert: 1, unknown: 2, evacuation_nearby: 3, fire_nearby: 4, nothing_found: 5,
};
export const urgent = (level: Level) => level === "inside_order" || level === "inside_alert";

/** Most urgent first, then the nearest evacuation area, then the nearest fire. Ties keep the board's order. */
export function ordered<T extends { id: string }>(sites: T[], views: Record<string, { situation: Situation }>): T[] {
  const nearest = (list: Near[]) => Math.min(...list.map((n) => n.km), Number.MAX_VALUE);
  const key = (site: T) => {
    const s = views[site.id]?.situation;
    return s ? [RANK[s.level], nearest(s.evacuations), nearest(s.fires)] : [RANK.unknown, Number.MAX_VALUE, Number.MAX_VALUE];
  };
  return sites.map((site) => ({ site, key: key(site) }))
    .sort((a, b) => a.key[0]! - b.key[0]! || a.key[1]! - b.key[1]! || a.key[2]! - b.key[2]!)
    .map((x) => x.site);
}

/** Buildings in that order, each with its situation. */
export const ranked = <T extends { id: string }>(sites: T[], views: Record<string, { situation: Situation }>) =>
  ordered(sites, views).map((site) => ({ ...site, situation: views[site.id]!.situation }));

/** Every building is in B.C., so a short list does not say it again. */
export const where = (spot: Spot) => spot.label.replace(/, BC$/, "");

/** What the map numbers, as the lists beside it do. */
export const marks = (rows: { id: string; name: string; spot: Spot; situation: Situation }[]) =>
  rows.map((r, i) => ({ id: r.id, n: i + 1, name: r.name, lat: r.spot.lat, lon: r.spot.lon, level: r.situation.level }));

/** What the map frames first: the areas over the buildings inside one, and the fire nearest each. */
export const urgentRefs = (views: { situation: Situation }[]) => views.filter((v) => urgent(v.situation.level)).flatMap(
  ({ situation }) => [...situation.evacuations.filter((e) => e.km === 0), ...situation.fires.slice(0, 1)].map((r) => r.ref));

/** What the server says it could not check or refresh, once each. */
export const problems = (views: Record<string, SiteView>) =>
  [...new Set(Object.values(views).flatMap((v) => v.situation.notices).filter((n) => n.includes("could not be")))];
export const evacuationsDown = (notices: string[]) => notices.some((n) => n.startsWith("Evacuation records could not be loaded"));

export const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;
export const whereChecked = (spot: Spot) =>
  spot.exact ? spot.label : `${spot.label} (${spot.label.includes(",") ? "approximate" : "town centre"})`;

export function offView(numbers: number[]): string {
  const n = [...numbers].sort((a, b) => a - b);
  if (n.length === 1) return `${n[0]} is off this view.`;
  if (n.length > 3) return `${n.length} buildings are off this view.`;
  return `${n.slice(0, -1).join(", ")} and ${n.at(-1)} are off this view.`;
}

const BC = { timeZone: "America/Vancouver" };
const CLOCK = new Intl.DateTimeFormat("en-CA", { ...BC, hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const DAY = new Intl.DateTimeFormat("en-US", { ...BC, month: "short", day: "numeric" });
const DATE = new Intl.DateTimeFormat("en-US", { ...BC, dateStyle: "short" });
const today = (at: Date) => DATE.format(at) === DATE.format(new Date());

/** "10:00" today, "Aug 14, 10:00" otherwise. B.C. time. */
export function shortTime(iso: string): string {
  const at = new Date(iso);
  return today(at) ? CLOCK.format(at) : `${DAY.format(at)}, ${CLOCK.format(at)}`;
}

export type Seen = Record<string, { at: string; situation: Situation }>;

/** What changed about a building since this browser last showed it, in words, with when that was. */
export function news(last: Seen[string] | undefined, now: Situation): string {
  if (!last || now.level === "unknown") return "";
  // A building that moved has not changed: it is being checked somewhere else.
  if (last.situation.place.lat !== now.place.lat || last.situation.place.lon !== now.place.lon) return "";
  const what = changes(last.situation, now);
  if (!what.length) return "";
  const at = new Date(last.at);
  const since = today(at) ? `${CLOCK.format(at)} today` : shortTime(last.at);
  // A new order or alert is already named where this is shown.
  if (urgent(now.level) && last.situation.level !== now.level)
    return [`New since ${since}.`, ...what.slice(1).map((line) => `${line}.`)].join(" ");
  return `Since ${since}: ${what.join(". ")}.`;
}

export type Kept = { id: string; token: string; role: "edit" | "view"; title: string };
const BOARDS = "firelens.boards.v1";

function read(key: string): unknown {
  try { return JSON.parse(localStorage.getItem(key) ?? "null"); } catch { return null; }
}
function write(key: string, value: unknown): void {
  try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* private mode: the link still works */ }
}

export function myBoards(): Kept[] {
  const value = read(BOARDS);
  return Array.isArray(value) ? value : [];
}

/** Last opened first. A view link never replaces an edit link already held here. */
export function keepBoard(board: Kept): void {
  const all = myBoards(), old = all.find((b) => b.id === board.id);
  const best = old?.role === "edit" && board.role === "view" ? { ...board, role: old.role, token: old.token } : board;
  write(BOARDS, [best, ...all.filter((b) => b.id !== board.id)]);
}

// Drills and live records are remembered apart, so that neither is ever compared with the other.
const seenKey = (id: string, source: string) => `firelens.seen.${id}.${source === "live" ? "live" : "drill"}`;
export const lastSeen = (id: string, source: string) => (read(seenKey(id, source)) ?? {}) as Seen;

/** Remember what is being shown now. A building whose records could not be checked keeps what was known. */
export function see(view: BoardView): Seen {
  const before = lastSeen(view.id, view.source), at = new Date().toISOString(), next: Seen = {};
  for (const [site, { situation }] of Object.entries(view.sites)) {
    const entry = situation.level === "unknown" ? before[site] : { at, situation };
    if (entry) next[site] = entry;
  }
  write(seenKey(view.id, view.source), next);
  return next;
}

/** A browser may print the address at the foot of a page, and a board's address holds its key: it is taken out until
    the printing is over. Chromium reads the address before `beforeprint`, so its own menu is covered by `@page` in
    boards.css; call this before `print()`. */
export function hideKey(): void {
  const { pathname, hash } = location;
  if (!hash) return;
  history.replaceState(history.state, "", pathname);
  window.addEventListener("afterprint", () => history.replaceState(history.state, "", pathname + hash), { once: true });
}

export function forgetBoard(id: string): void {
  write(BOARDS, myBoards().filter((b) => b.id !== id));
  try { for (const source of ["live", "drill"]) localStorage.removeItem(seenKey(id, source)); } catch { /* nothing kept */ }
}
