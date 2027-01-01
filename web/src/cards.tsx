/** What the map page shows about a turn, a place and the province. The official words come from the server. */

import { Fragment, useEffect, useRef, useState, type Ref } from "react";
import {
  getPlan, type Answer, type Hop, type MapData, type Near, type Place, type Situation, type Step, type Suggestion, type Ui,
} from "./api";
import { Icon } from "./icons";
import type { News, Saved } from "./saved";
import { EMERGENCY_INFO, Plate, SIGN } from "./ui";

export type Work = { tool: string; place: string; done: boolean };
export type Turn = {
  id: number; question: string | null; work: Work[]; places: Situation[]; answer: Answer | null; error: string | null;
  ui: Ui[]; made: Ui[]; // what the assistant made, and what the buttons under a place made
  suggestions: Suggestion[]; // they arrive after the rest
};

const OUT = { target: "_blank", rel: "noreferrer" };
const inside = (s: Situation | undefined) => s?.level === "inside_order" || s?.level === "inside_alert";
/** The record the plate speaks for. */
const covering = (s: Situation) =>
  inside(s) ? s.evacuations.find((e) => e.km === 0 && e.status === (s.level === "inside_order" ? "Order" : "Alert")) : undefined;

const LAYER = { fires: "Wildfire", perimeters: "Fire perimeter", evacuations: "Evacuation" };
const whole = (data: MapData | null) => !!data && Object.values(data.layers).every((l) => l.state === "ok" && !l.unread);

/** Missing is not none: what could not be loaded or refreshed. */
export function Gaps({ data }: { data: MapData }) {
  const lines = (Object.keys(LAYER) as (keyof typeof LAYER)[]).flatMap((k) =>
    data.layers[k].state === "unavailable" ? [`${LAYER[k]} records are unavailable. Missing records do not mean there are none.`]
    : [
      ...(data.layers[k].state === "stale" ? [`${LAYER[k]} records could not be refreshed. Showing an older copy.`] : []),
      ...(data.layers[k].unread ? [`${data.layers[k].unread} ${LAYER[k].toLowerCase()} record(s) could not be read and are not shown.`] : []),
    ]);
  return lines.length > 0 && <p className="gap" role="alert">{lines.join(" ")}</p>;
}

const many = (n: number, word: string) => (n === 1 ? word : `${word}s`);
const TILES = [
  { kind: "order", layer: "evacuations", status: "Order", sign: "octagon", name: (n: number) => many(n, "Evacuation order") },
  { kind: "alert", layer: "evacuations", status: "Alert", sign: "triangle", name: (n: number) => many(n, "Evacuation alert") },
  { kind: "fire", layer: "fires", status: "", sign: "flame", name: (n: number) => many(n, "Fire") },
] as const;

/** The province in three numbers. Each shows its records on the map. */
export function Counts({ data, error, onShow }: { data: MapData | null; error: string; onShow: (refs: string[]) => void }) {
  return (
    <section aria-label="On the map now">
      <div className="tiles">
        {TILES.map(({ kind, layer, status, sign, name }) => {
          const records = data?.features.filter(({ properties: p }) => p.layer === layer && (!status || p.status === status)) ?? [];
          const missing = data ? data.layers[layer].state === "unavailable" : !!error;
          const known = !!data && !missing;
          const maybe = known && !records.length && !!data.layers[layer].unread; // none, or one that could not be read
          const burning = records.filter((r) => r.properties.status === "Out of Control").length;
          return (
            <button key={kind} className={`tile ${kind}`} disabled={!known || !records.length}
              onClick={() => onShow(records.map((r) => r.properties.ref))}>
              <span className="figure">
                {missing || maybe ? <b className="none">{missing ? "Unavailable" : "Unknown"}</b> : <><b>{known ? records.length : ""}</b><Icon name={sign} size={24} weight={1.9} /></>}
              </span>{" "}
              <span>{name(known ? records.length : 0)}{known && kind === "fire" && !maybe && `, ${burning} out of control`}</span>
            </button>
          );
        })}
      </div>
      {data && <Gaps data={data} />}
      {data ? <p className="time">Records from {data.taken_at_text}. They can lag what is happening on the ground. Orders and alerts here are for wildfires only.</p>
        : <p className="time" role={error ? "alert" : undefined}>{error || "Loading official records"}</p>}
    </section>
  );
}

export function SavedPlaces({ saved, news, title, onOpen, onRemove }: {
  saved: Saved[]; news: News; title?: boolean;
  onOpen: (place: Place, now?: Situation) => void; onRemove: (label: string) => void;
}) {
  if (!saved.length) return null;
  return (
    <section className="saved">
      {title && <h3>Saved places</h3>}
      <ul className="card rows" aria-label="Saved places">
        {saved.map(({ seen: { place, as_of } }) => {
          const item = news[place.label], checked = item === "failed" ? undefined : item;
          const since = new Date(as_of).toLocaleDateString("en-CA", { month: "short", day: "numeric" });
          return (
            <li key={place.label}>
              <button className="open" onClick={() => onOpen(place, checked?.now)}>
                <Icon name="bookmark" />
                <strong>{place.label}</strong>
                {item === "failed" ? <span className="changed">Could not be checked</span>
                  : !checked ? <span className="soft">Checking</span>
                  : checked.what.length ? <span className="changed">{checked.what[0]}{checked.what.length > 1 && `, and ${checked.what.length - 1} more`}</span>
                  : <span className="soft">No change since {since}</span>}
              </button>
              <button className="remove" aria-label={`Remove ${place.label}`} onClick={(e) => {
                const row = e.currentTarget.parentElement!;
                (row.nextElementSibling ?? row.previousElementSibling)?.querySelector("button")?.focus();
                onRemove(place.label);
              }}><Icon name="close" size={17} /></button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

/**
 * The official line about a place. It is shown as soon as the records say it, before any words from a model.
 * `slim` is for an order or alert already told in full further up.
 */
export function Official({ s, data, slim }: { s: Situation; data: MapData | null; slim: boolean }) {
  const label = `Official status for ${s.place.label}`;
  const from = covering(s);
  const link = { href: from?.url ?? EMERGENCY_INFO, ...OUT };
  const words = from ? "Official notice" : "EmergencyInfoBC";
  if (slim) return (
    <section className={`plate slim ${s.level}`} aria-label={label}>
      <Icon name={SIGN[s.level]} size={22} weight={2} />
      <p><b>{s.act}</b> {s.status}, {s.place.label}</p>
      <a {...link} aria-label={words}><Icon name="out" size={21} weight={2} /></a>
    </section>
  );
  if (!inside(s) && s.level !== "unknown") return <Plate level={s.level} word={s.status} label={label}><h2>{s.headline}</h2></Plate>;
  const updated = data?.features.find((f) => f.properties.ref === from?.ref)?.properties.updated;
  return (
    <Plate level={s.level} word={s.status} label={label}>
      <h2 className="act">{s.act}</h2>
      <p>{inside(s) ? s.covering : s.headline}</p>
      <div className="end">
        {updated && <span>Updated {updated}</span>}
        <a {...link}>{words}<Icon name="out" size={19} weight={2} /></a>
      </div>
    </Plate>
  );
}

/** Places asked about earlier that are not checked now. It is not a status, so it never looks like one being fine. */
function Unchecked({ status, act, text }: Extract<Ui, { type: "unchecked" }>) {
  return (
    <Plate level="unknown" word={status} label={status}>
      <h2 className="act">{act}</h2>
      <p>{text}</p>
      <div className="end"><a href={EMERGENCY_INFO} {...OUT}>EmergencyInfoBC<Icon name="out" size={19} weight={2} /></a></div>
    </Plate>
  );
}

const STAGE: Record<string, string> = { "Out of Control": "out", "Being Held": "held" };

export function Records({ s, title }: { s: Situation; title: boolean }) {
  const [all, setAll] = useState(false);
  const list = useRef<HTMLUListElement>(null);
  useEffect(() => { if (all) list.current?.querySelector("a")?.focus(); }, [all]); // the button that had focus is gone
  const shown = covering(s);
  const rows: (Near & { detail: string | null; sign: string })[] = [
    ...s.evacuations.filter((e) => e !== shown)
      .map((e) => ({ ...e, name: `Evacuation ${e.status}`, detail: e.issuer, sign: e.status === "Order" ? "order" : "alert" })),
    ...s.fires.map((f) => ({ ...f, detail: [f.status, f.size].filter(Boolean).join(", "), sign: STAGE[f.status] ?? "under" })),
  ];
  if (!rows.length) return null;
  // Orders and alerts are never the rows left behind "Show all"; what is shown reads nearest first.
  const listed = (all ? rows : rows.slice(0, 4)).sort((a, b) => a.km - b.km);
  return (
    <section className="records" aria-label={`Official records for ${s.place.label}`}>
      {title && <h3>{s.place.label}</h3>}
      <div className="card">
        <ul className="rows" ref={list}>
          {listed.map((r) => (
            <li key={r.ref}>
              <a href={r.url} {...OUT}>
                <span className={`sign ${r.sign}`}>
                  {r.sign === "alert" ? <Icon name="triangle" weight={2} /> : r.sign === "order" ? <Icon name="octagon" weight={2} />
                    : r.sign !== "under" && <Icon name="flame" weight={1.4} fill />}
                </span>
                <span className="what"><span className="name">{r.name}</span> <span className="soft">{r.detail}</span></span>
                <b>{r.km === 0 ? "covers this point" : `${r.km} km`}</b>
                <Icon name="out" size={17} weight={2} />
              </a>
            </li>
          ))}
        </ul>
        {rows.length > 4 && !all && <button className="all" onClick={() => setAll(true)}>Show all {rows.length} records<Icon name="down" size={17} /></button>}
      </div>
    </section>
  );
}

/** What a tool does, while it does it and after. */
const TOOLS: Record<string, [string, string]> = {
  find_fires: ["Looking for fires across B.C.", "Looked for fires across B.C."],
  find_evacuations: ["Looking for wildfire orders and alerts", "Looked for wildfire orders and alerts"],
  show_on_map: ["Moving the map", "Moved the map"],
  make_plan: ["Building your checklist", "Built your checklist"],
  draft_message: ["Drafting a message", "Drafted a message"],
  watch_place: ["Setting up a saved place", "Set up a saved place"],
  search_guidance: ["Looking up the guidance", "Looked up the guidance"],
};

function Progress({ turn: { question, work, places, ui }, data }: { turn: Turn; data: MapData | null }) {
  const checked = whole(data) && places.every((s) => s.level !== "unknown") && !ui.some((u) => u.type === "unchecked")
    ? "Checked wildfire orders, alerts and fires" : "Looked at the records that loaded";
  const lines: [string, boolean][] = [
    ...places.map((s): [string, boolean] => [`Found ${s.place.label}`, true]),
    ...(places.length ? [[checked, true] as [string, boolean]] : []),
    ...work.filter((w) => !(w.tool === "check_place" && w.done)).map((w): [string, boolean] =>
      w.tool === "check_place" ? [`Looking up ${w.place === "pin" ? "your pin" : w.place}`, false]
        : [(TOOLS[w.tool] ?? ["Working", "Worked"])[w.done ? 1 : 0], w.done]),
  ];
  if (lines.every(([, done]) => done))
    lines.push([lines.length ? "Writing the answer" : question ? "Reading your question" : "Looking at official records", false]);
  return (
    <ul className="progress" aria-label="Progress">
      {lines.map(([text, done], i) => <li key={i} className={done ? "done" : undefined}>{done && <Icon name="check" size={18} weight={2} />}<span>{text}</span></li>)}
    </ul>
  );
}

const WHEN = { now: "Do now", next: "Do next", prepare: "Get ready" } as const;

/** `ticks` is off where a tick would look shared and is not, as on a board. */
export function Checklist({ steps, ticks = true }: { steps: Step[]; ticks?: boolean }) {
  const [done, setDone] = useState<Set<string>>(new Set());
  const toggle = (id: string) => setDone((d) => { const n = new Set(d); if (!n.delete(id)) n.add(id); return n; });
  return <>
    {(["now", "next", "prepare"] as const).map((w) => {
      const group = steps.filter((s) => s.when === w);
      return group.length > 0 && (
        <Fragment key={w}>
          <h3>{WHEN[w]}</h3>
          <ul className="card rows checks">
            {group.map((s) => (
              <li key={s.id}>
                {ticks ? <label><input type="checkbox" checked={done.has(s.id)} onChange={() => toggle(s.id)} /><span>{s.text}</span></label> : <div>{s.text}</div>}
                <a href={s.link} {...OUT} aria-label={`Official source for: ${s.text}`}><Icon name="out" size={19} /></a>
              </li>
            ))}
          </ul>
        </Fragment>
      );
    })}
    <p className="fine">General steps written by FireLens. Instructions from your local authority come first.</p>
  </>;
}

function Message({ text, phone }: { text: string; phone: boolean }) {
  const [value, setValue] = useState(text);
  const [copied, setCopied] = useState("");
  const send = async () => {
    try {
      if (navigator.share) await navigator.share({ text: value });
      else { await navigator.clipboard.writeText(value); setCopied("Copied"); }
    } catch (e) { if ((e as Error).name !== "AbortError") setCopied("Select the text to copy it"); }
  };
  const share = "share" in navigator;
  return <>
    <div className="grow" data-value={value}>
      <textarea aria-label="Message text" rows={1} value={value} onChange={(e) => { setValue(e.target.value); setCopied(""); }} />
    </div>
    <div className="end">
      <span role="status">{copied || `${phone ? "Tap" : "Click"} the text to edit it`}</span>
      <button className="primary" onClick={send}><Icon name={share ? "share" : "copy"} size={19} weight={1.9} />{share ? "Share" : "Copy"}</button>
    </div>
  </>;
}

/** Something a tool or a button made. `about` is the place already named above it. */
function Extra({ ui, about, hidden, phone, onSave, isSaved }: {
  ui: Ui; about: string | undefined; hidden: boolean; phone: boolean; onSave: (s: Situation) => void; isSaved: (place: Place) => boolean;
}) {
  const card = (look = "") => ({ className: `extra ${ui.type}${look}`, tabIndex: -1, hidden });
  if (ui.type === "plan") return (
    <section {...card()} aria-label={`Checklist for ${ui.place}`}>
      {ui.place !== about && <h2>Checklist for {ui.place}</h2>}
      <Checklist steps={ui.steps} />
    </section>
  );
  if (ui.type === "message") return <section {...card(" card")}><h3>Message about {ui.place}</h3><Message text={ui.text} phone={phone} /></section>;
  if (ui.type === "build") return <section {...card()}><a className="button primary" href="/boards"><Icon name="building" size={19} />Build a board</a></section>;
  if (ui.type === "watch") {
    const { label } = ui.situation.place, saved = isSaved(ui.situation.place);
    return (
      <section {...card(" card")}>
        <h2>Save {label}?</h2>
        <p>FireLens will show what changed there when you come back. It does not send alerts.</p>
        <button className="primary" disabled={saved} onClick={() => onSave(ui.situation)}>
          <Icon name="bookmark" size={19} fill={saved} />{saved ? "Saved" : `Save ${label}`}</button>
      </section>
    );
  }
  return null;
}

const NEEDS = [["pets", "Pets"], ["livestock", "Livestock"], ["children", "Children"], ["mobility", "Mobility help"],
  ["medical", "Medical needs"], ["no_vehicle", "No vehicle"]] as const;

/** A checklist or a message, straight from records. */
async function make(kind: "plan" | "message", place: Place, needs: string[]): Promise<Ui> {
  const r = await getPlan(place, needs);
  return kind === "plan" ? { type: "plan", place: place.label, level: r.level, steps: r.steps }
    : { type: "message", place: place.label, text: r.message };
}

/** Act without the assistant: the same checklist and message, straight from records. */
function Actions({ s, planned, saved, onSeePlan, onSave, onShow, onResult }: {
  s: Situation;
  /** "none": there is no checklist yet. "hidden": there is one behind the button, on a phone. */
  planned: "none" | "hidden" | "shown";
  saved: boolean; onSeePlan: () => void; onSave: (s: Situation) => void; onShow: (s: Situation) => void;
  onResult: (ui: Ui) => void;
}) {
  const [needs, setNeeds] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [open, setOpen] = useState(false);
  const run = async (kind: "plan" | "message") => {
    try {
      const ui = await make(kind, s.place, needs);
      setOpen(false); setError("");
      onResult(ui);
    } catch (e) { setError((e as Error).message); }
  };
  return (
    <div className="actions">
      <div>
        {planned !== "shown" && (
          <button className="primary" aria-expanded={planned === "none" ? open : false}
            onClick={() => (planned === "hidden" ? onSeePlan() : setOpen(!open))}><Icon name="list" size={19} weight={1.9} />Checklist</button>
        )}
        <button onClick={() => run("message")}><Icon name="message" size={19} weight={1.9} />Message</button>
        <span>
          <button className="round" aria-label={saved ? "Saved" : "Save this place"} disabled={saved} onClick={() => onSave(s)}>
            <Icon name="bookmark" fill={saved} /></button>
          <button className="round" aria-label="Show on map" onClick={() => onShow(s)}><Icon name="pin" /></button>
        </span>
      </div>
      {open && planned === "none" && (
        <section className="needs card">
          <p>Who or what do you need to plan for?</p>
          <div>
            {NEEDS.map(([id, label]) => (
              <button key={id} aria-pressed={needs.includes(id)}
                onClick={() => setNeeds((n) => n.includes(id) ? n.filter((x) => x !== id) : [...n, id])}>{label}</button>
            ))}
          </div>
          <button className="primary" onClick={() => run("plan")}>Build checklist</button>
        </section>
      )}
      {error && <p className="error" role="alert">{error}</p>}
    </div>
  );
}

/** What FireLens offers unasked. Its words are fixed and code decides what fits; at most, a model chose which to show. */
function Suggestions({ s, list, saved, onSave, onResult }: {
  s: Situation; list: Suggestion[]; saved: boolean; onSave: (s: Situation) => void; onResult: (ui: Ui) => void;
}) {
  const [error, setError] = useState("");
  const run = async (x: Suggestion) => {
    if (x.action === "save") return onSave(s);
    if (x.action !== "plan" && x.action !== "message") return;
    try { const ui = await make(x.action, s.place, x.needs); setError(""); onResult(ui); } catch (e) { setError((e as Error).message); }
  };
  return (
    <section className="next" aria-label="Next steps">
      <h3>Next steps</h3>
      <ul className="card rows">
        {list.map((x, i) => (
          <li key={x.id}>
            {x.chosen_by === "model" && <p className="chosen">AI-chosen</p>}
            <p className="text">{x.text}</p>
            {x.why !== list[i - 1]?.why && <p className="soft">{x.why}</p>}
            {x.action === "open" ? <a className="button" href={x.link} {...OUT}>{x.label}<Icon name="out" size={18} /></a>
              : x.action === "call" ? <a className="button" href="tel:911"><Icon name="phone" size={18} />{x.label}</a>
              : x.action === "save" ? <button disabled={saved} onClick={() => run(x)}><Icon name="bookmark" size={18} fill={saved} />{saved ? "Saved" : x.label}</button>
              : <button onClick={() => run(x)}><Icon name={x.action === "plan" ? "list" : "message"} size={18} />{x.label}</button>}
          </li>
        ))}
      </ul>
      {error && <p className="error" role="alert">{error}</p>}
    </section>
  );
}

/** The passages an answer was written from, after what can be acted on. With no place in the answer, the first is open. */
function Guidance({ passages, open }: { passages: Extract<Ui, { type: "source" }>[]; open: boolean }) {
  return (
    <section className="guidance card" aria-label="Official guidance">
      {passages.map((p, i) => (
        <details key={p.topic} open={open && i === 0}>
          <summary><Icon name="book" size={20} /><span>{p.topic}</span><Icon name="down" size={18} weight={1.9} /></summary>
          <p>{p.text}</p>
          <a className="button" href={p.link} {...OUT}>Official source<Icon name="out" size={18} /></a>
        </details>
      ))}
    </section>
  );
}

const TIER: Record<string, string> = { front: "Read by", main: "Answered by", expert: "Answered by" };

function Route({ answer, records }: { answer: Answer; records: boolean }) {
  if (!answer.route.length) return null;
  const last = answer.route.at(-1) as Hop;
  const seconds = answer.route.reduce((t, h) => t + h.ms, 0) / 1000;
  return (
    <details className="route">
      <summary>
        {answer.written_by === "model" ? `Written by ${last.model.split("/")[1]}${records ? ", facts from official records" : ""}` : "Written from official records"}
        <Icon name="down" size={16} weight={1.9} />
      </summary>
      <ol>{answer.route.map((h, i) => <li key={i}>{TIER[h.tier]} {h.model.split("/")[1]} ({h.why}){h.error && ": failed"}</li>)}</ol>
      <p>{seconds.toFixed(1)} s, US${answer.usd.toFixed(4)}{answer.route.some((h) => h.usd_estimated) && " estimated"}</p>
    </details>
  );
}

/** Only **bold** and "- " lists; everything else is plain text. */
function Prose({ text }: { text: string }) {
  const bold = (s: string) => s.split(/\*\*(.+?)\*\*/g).map((p, i) => (i % 2 ? <strong key={i}>{p}</strong> : p));
  return <>{text.split(/\n+/).filter(Boolean).map((l, i) =>
    /^[-*] /.test(l) ? <p className="item" key={i}>{bold(l.slice(2))}</p> : <p key={i}>{bold(l)}</p>)}</>;
}

export function TurnView({ turn: t, earlier, data, phone, newest, followUps, isSaved, onSave, onShow, onResult, onAsk, ref }: {
  turn: Turn; earlier: Turn[]; data: MapData | null; phone: boolean; newest: boolean; followUps: boolean; isSaved: (place: Place) => boolean;
  onSave: (s: Situation) => void; onShow: (s: Situation) => void; onResult: (ui: Ui) => void; onAsk: (question: string) => void;
  ref?: Ref<HTMLElement>;
}) {
  const [seen, setSeen] = useState(false); // on a phone the checklist waits behind a button
  const said = useRef<HTMLDivElement>(null), made = useRef<HTMLDivElement>(null);
  const reveal = useRef<[typeof said, Ui["type"]] | null>(null); // a card the person just asked for gets the focus
  useEffect(() => {
    if (!reveal.current) return;
    const [box, type] = reveal.current;
    const card = [...box.current!.querySelectorAll<HTMLElement>(`:scope > .${type}`)].at(-1);
    reveal.current = null;
    card?.focus({ preventScroll: true });
    card?.scrollIntoView?.({ block: "nearest" });
  }, [t.ui.length, t.made.length, seen]);

  /** An order or alert said in full further up, unchanged since. */
  const told = (s: Situation) => inside(s) && earlier.some((x) =>
    x.places.some((p) => p.place.label === s.place.label && p.level === s.level && p.covering === s.covering));
  const [first] = t.places;
  const passages = t.ui.filter((u) => u.type === "source");
  const working = !t.answer && !t.error && (t.question !== null || !first);
  // With every layer loaded the notes read under the actions; with one missing, before the records.
  const notesLast = whole(data) && first?.level !== "unknown";
  const notes = t.places.length > 0 && (
    <div className="notes">
      {[...new Set(t.places.flatMap((s) => [...s.notices, `Records from ${s.as_of_text}`]))].map((n) => <p key={n}>{n}</p>)}
    </div>
  );
  const planIn = (list: Ui[]) => list.some((u) => u.type === "plan");
  const planned = planIn(t.made) ? "shown" : !planIn(t.ui) ? "none" : phone && !seen ? "hidden" : "shown";
  const extra = { about: first?.place.label, phone, onSave, isSaved };
  // On a phone the buttons come right under a full status card, so that they are reachable without scrolling.
  const top = phone && !!first && !told(first);
  const result = (ui: Ui) => { reveal.current = [made, ui.type]; onResult(ui); };
  const offered = t.suggestions.filter((x) => !t.made.some((u) => u.type === x.action)); // what it made stands below instead
  const actions = first && !working && <>
    <Actions s={first} planned={planned} saved={isSaved(first.place)}
      onSeePlan={() => { reveal.current = [said, "plan"]; setSeen(true); }} onSave={onSave} onShow={onShow} onResult={result} />
    <div className="extras" ref={made}>{t.made.map((u, k) => <Extra key={k} ui={u} hidden={false} {...extra} />)}</div>
  </>;
  const urgent = (s: Situation) => inside(s) || s.level === "unknown";
  return (
    <article ref={ref} tabIndex={-1} className="turn">
      {t.question && <p className="question">{t.question}</p>}
      {t.places.filter(urgent).map((s) => <Official key={s.place.label} s={s} data={data} slim={told(s)} />)}
      {t.ui.map((u, k) => u.type === "unchecked" && <Unchecked key={k} {...u} />)}
      {t.places.filter((s) => !urgent(s)).map((s) => <Official key={s.place.label} s={s} data={data} slim={told(s)} />)}
      {working && <Progress turn={t} data={data} />}
      {working && inside(first) && (
        <p className="wait">The {first!.level === "inside_order" ? "order" : "alert"} above comes straight from official records. You do not need to wait for the rest.</p>
      )}
      {top && actions}
      {t.answer && <div className="answer"><Prose text={t.answer.text} /></div>}
      {newest && first && offered.length > 0 && (
        <Suggestions s={first} list={offered} saved={isSaved(first.place)} onSave={onSave} onResult={result} />
      )}
      {!notesLast && notes}
      <div className="extras" ref={said}>
        {t.ui.map((u, k) => <Extra key={k} ui={u} hidden={u.type === "plan" && phone && !seen} {...extra} />)}
      </div>
      {passages.length > 0 && <Guidance passages={passages} open={!first} />}
      {!working && t.places.map((s) => <Records key={s.place.label} s={s} title={t.places.length > 1} />)}
      {!top && actions}
      {notesLast && !working && notes}
      {t.answer && <Route answer={t.answer} records={t.places.length > 0} />}
      {t.error && <p className="error" role="alert">{t.error}</p>}
      {followUps && !!t.answer?.follow_ups.length && (
        <div className="follow">{t.answer.follow_ups.map((q) => <button key={q} onClick={() => onAsk(q)}><Icon name="turn" size={18} />{q}</button>)}</div>
      )}
    </article>
  );
}
