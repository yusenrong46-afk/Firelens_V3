/** What the map page shows about a turn, a place and the province. The official words come from the server. */

import { Fragment, useEffect, useRef, useState, type Ref } from "react";
import { getPlan, type Answer, type Hop, type MapData, type Place, type Situation, type Step, type Ui } from "./api";
import type { Saved } from "./saved";
import { EMERGENCY_INFO, Plate, Tag } from "./ui";

export type Work = { tool: string; place: string; done: boolean };
export type Turn = {
  id: number; question: string | null; work: Work[]; places: Situation[]; ui: Ui[]; answer: Answer | null; error: string | null;
};

const OUT = { target: "_blank", rel: "noreferrer" };
const inside = (s: Situation | undefined) => s?.level === "inside_order" || s?.level === "inside_alert";
/** The record the plate speaks for. */
const covering = (s: Situation) =>
  inside(s) ? s.evacuations.find((e) => e.km === 0 && e.status === (s.level === "inside_order" ? "Order" : "Alert")) : undefined;

const LAYER = { fires: "Wildfire", perimeters: "Fire perimeter", evacuations: "Evacuation" };
const whole = (data: MapData | null) => !!data && Object.values(data.layers).every((l) => l.state === "ok");

/** Missing is not none: what could not be loaded or refreshed. */
export function Gaps({ data }: { data: MapData }) {
  const lines = (Object.keys(LAYER) as (keyof typeof LAYER)[]).flatMap((k) =>
    data.layers[k].state === "unavailable" ? [`${LAYER[k]} records are unavailable. Missing records do not mean there are none.`]
    : data.layers[k].state === "stale" ? [`${LAYER[k]} records could not be refreshed. Showing an older copy.`] : []);
  return lines.length > 0 && <p className="gap" role="alert">{lines.join(" ")}</p>;
}

export function OnTheMap({ data, error }: { data: MapData | null; error: string }) {
  const count = (layer: string, status?: string) =>
    data!.features.filter(({ properties: p }) => p.layer === layer && (!status || p.status === status)).length;
  const many = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;
  return (
    <section className="now">
      <h2>On the map now</h2>
      {!data ? <p>{error || "Loading official records"}</p> : <>
        <p>{[
          data.layers.fires.state !== "unavailable" &&
            `${many(count("fires"), "active fire")}, ${count("fires", "Out of Control")} of them out of control.`,
          data.layers.evacuations.state !== "unavailable" &&
            `${many(count("evacuations", "Order"), "evacuation order")} and ${many(count("evacuations", "Alert"), "alert")}.`,
        ].filter(Boolean).join(" ")}</p>
        <Gaps data={data} />
        <p className="soft">Records from {data.taken_at_text}. They can lag what is happening on the ground.</p>
      </>}
    </section>
  );
}

export function SavedPlaces({ saved, news, onOpen, onRemove }: {
  saved: Saved[]; news: Record<string, { now: Situation; what: string[] }>;
  onOpen: (place: Place, now?: Situation) => void; onRemove: (label: string) => void;
}) {
  if (!saved.length) return null;
  return (
    <section className="saved">
      <h2>Saved places</h2>
      <ul aria-label="Saved places">
        {saved.map(({ seen: { place, as_of } }) => {
          const item = news[place.label];
          return (
            <li key={place.label}>
              <button onClick={() => onOpen(place, item?.now)}>
                <strong>{place.label}</strong>
                {item?.what.length ? <span className="changed">{item.what[0]}{item.what.length > 1 && `, and ${item.what.length - 1} more`}</span>
                  : <span className="soft">No change since {new Date(as_of).toLocaleDateString("en-CA", { month: "short", day: "numeric" })}</span>}
              </button>
              <button className="quiet" aria-label={`Remove ${place.label}`} onClick={(e) => {
                const row = e.currentTarget.parentElement!;
                (row.nextElementSibling ?? row.previousElementSibling)?.querySelector("button")?.focus();
                onRemove(place.label);
              }}>Remove</button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

/** The official line about a place. It is shown as soon as the records say it, before any words from a model. */
function Official({ s, data }: { s: Situation; data: MapData | null }) {
  if (!inside(s) && s.level !== "unknown") return (
    <section className="status" aria-label={`Official status for ${s.place.label}`}>
      <Tag of={s} />
      <h2>{s.headline}</h2>
    </section>
  );
  const from = covering(s);
  const updated = data?.features.find((f) => f.properties.ref === from?.ref)?.properties.updated;
  const who = [from?.issuer && `From ${from.issuer}`, updated && `${from?.issuer ? "updated" : "Updated"} ${updated}`].filter(Boolean).join(", ");
  return (
    <Plate level={s.level} word={s.status} title={s.headline}>
      {who && <p>{who}</p>}
      <a href={from?.url ?? EMERGENCY_INFO} {...OUT}>{from ? "Open the official notice" : "Check EmergencyInfoBC"}</a>
    </Plate>
  );
}

function Records({ s, title }: { s: Situation; title: boolean }) {
  const [all, setAll] = useState(false);
  const list = useRef<HTMLUListElement>(null);
  useEffect(() => { if (all) list.current?.querySelector("a")?.focus(); }, [all]); // the button that had focus is gone
  const shown = covering(s);
  const rows = [
    ...s.evacuations.filter((e) => e !== shown).map((e) => ({ ...e, name: `Evacuation ${e.status}`, detail: e.issuer })),
    ...s.fires.map((f) => ({ ...f, detail: [f.status, f.size].filter(Boolean).join(", ") })),
  ];
  if (!rows.length) return null;
  // Orders and alerts are never the rows left behind "Show all"; what is shown reads nearest first.
  const listed = (all ? rows : rows.slice(0, 4)).sort((a, b) => a.km - b.km);
  return (
    <section aria-label={`Official records for ${s.place.label}`}>
      {title && <h3>{s.place.label}</h3>}
      <ul className="records" ref={list}>
        {listed.map((r) => (
          <li key={r.ref}>
            <span><a href={r.url} {...OUT}>{r.name}</a><span className="soft">{r.detail}</span></span>
            <b>{r.km === 0 ? "covers this point" : `${r.km} km`}</b>
          </li>
        ))}
      </ul>
      {rows.length > 4 && !all && <button className="quiet" onClick={() => setAll(true)}>Show all {rows.length} records</button>}
    </section>
  );
}

/** What a tool does, while it does it and after. */
const TOOLS: Record<string, [string, string]> = {
  find_fires: ["Looking for fires across B.C.", "Looked for fires across B.C."],
  find_evacuations: ["Looking for evacuation orders and alerts", "Looked for evacuation orders and alerts"],
  show_on_map: ["Moving the map", "Moved the map"],
  make_plan: ["Building your checklist", "Built your checklist"],
  draft_message: ["Drafting a message", "Drafted a message"],
  watch_place: ["Setting up a saved place", "Set up a saved place"],
  search_guidance: ["Looking up the guidance", "Looked up the guidance"],
};

function Progress({ turn: { question, work, places }, data }: { turn: Turn; data: MapData | null }) {
  const checked = whole(data) && places.every((s) => s.level !== "unknown")
    ? "Checked orders, alerts and fires" : "Looked at the records that loaded";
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
      {lines.map(([text, done], i) => <li key={i} className={done ? "done" : undefined}>{text}</li>)}
    </ul>
  );
}

const WHEN = { now: "Do now", next: "Do next", prepare: "Get ready" } as const;

function Checklist({ steps }: { steps: Step[] }) {
  const [done, setDone] = useState<Set<string>>(new Set());
  const toggle = (id: string) => setDone((d) => { const n = new Set(d); if (!n.delete(id)) n.add(id); return n; });
  return <>
    {(["now", "next", "prepare"] as const).map((w) => {
      const group = steps.filter((s) => s.when === w);
      return group.length > 0 && (
        <Fragment key={w}>
          <h2>{WHEN[w]}</h2>
          <ul className="checks">
            {group.map((s) => (
              <li key={s.id}>
                <label><input type="checkbox" checked={done.has(s.id)} onChange={() => toggle(s.id)} /><span>{s.text}</span></label>
                <a className="soft" href={s.link} {...OUT} aria-label={`Official source for: ${s.text}`}>Source</a>
              </li>
            ))}
          </ul>
        </Fragment>
      );
    })}
    <p className="soft">General steps written by FireLens. Instructions from your local authority come first.</p>
  </>;
}

function Message({ text }: { text: string }) {
  const [value, setValue] = useState(text);
  const [copied, setCopied] = useState("");
  const send = async () => {
    try {
      if (navigator.share) await navigator.share({ text: value });
      else { await navigator.clipboard.writeText(value); setCopied("Copied"); }
    } catch (e) { if ((e as Error).name !== "AbortError") setCopied("Select the text to copy it"); }
  };
  return <>
    <textarea aria-label="Message text" rows={7} value={value} onChange={(e) => { setValue(e.target.value); setCopied(""); }} />
    <div className="row"><button className="primary" onClick={send}>{"share" in navigator ? "Share" : "Copy"}</button><span role="status">{copied}</span></div>
  </>;
}

/** Something a tool made. `about` is the place already named above it. */
function Extra({ ui, about, hidden, onSave, savedLabels }: {
  ui: Ui; about: string | undefined; hidden: boolean; onSave: (s: Situation) => void; savedLabels: string[];
}) {
  const card = { className: ui.type, tabIndex: -1, hidden };
  if (ui.type === "plan") return (
    <section {...card} aria-label={`Checklist for ${ui.place}`}>
      {ui.place !== about && <h3>Checklist for {ui.place}</h3>}
      <Checklist steps={ui.steps} />
    </section>
  );
  if (ui.type === "message") return <section {...card}><h2>Message about {ui.place}</h2><Message text={ui.text} /></section>;
  if (ui.type === "source") return <section {...card}><h2>{ui.topic}</h2><p>{ui.text}</p><a href={ui.link} {...OUT}>Official source</a></section>;
  if (ui.type === "watch") {
    const { label } = ui.situation.place, saved = savedLabels.includes(label);
    return (
      <section {...card}>
        <h2>Save {label}?</h2>
        <p>FireLens will show what changed there when you come back. It does not send alerts.</p>
        <button className="primary" disabled={saved} onClick={() => onSave(ui.situation)}>{saved ? "Saved" : `Save ${label}`}</button>
      </section>
    );
  }
  return null;
}

const NEEDS = [["pets", "Pets"], ["livestock", "Livestock"], ["children", "Children"], ["mobility", "Mobility help"],
  ["medical", "Medical needs"], ["no_vehicle", "No vehicle"]] as const;

/** Act without the assistant: the same checklist and message, straight from records. */
function Actions({ s, phone, planned, saved, onSeePlan, onSave, onShow, onResult }: {
  s: Situation; phone: boolean;
  /** "none": there is no checklist yet. "hidden": there is one behind a button, on a phone. */
  planned: "none" | "hidden" | "shown";
  saved: boolean; onSeePlan: () => void; onSave: (s: Situation) => void; onShow: (s: Situation) => void;
  onResult: (ui: Ui) => void;
}) {
  const [needs, setNeeds] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [open, setOpen] = useState(false);
  const run = async (kind: "plan" | "message") => {
    const place = s.place;
    try {
      const r = await getPlan(place, needs);
      setOpen(false); setError("");
      onResult(kind === "plan" ? { type: "plan", place: place.label, level: r.level, steps: r.steps }
        : { type: "message", place: place.label, text: r.message });
    } catch (e) { setError((e as Error).message); }
  };
  return (
    <div className="actions">
      <div className="row">
        {planned !== "shown" && (
          <button className="primary" aria-expanded={planned === "none" ? open : false}
            onClick={() => (planned === "hidden" ? onSeePlan() : setOpen(!open))}>{phone ? "See what to do" : "Make a checklist"}</button>
        )}
        <button onClick={() => run("message")}>{phone ? "Message" : "Draft a message"}</button>
        <button onClick={() => onSave(s)} disabled={saved}>{saved ? "Saved" : "Save this place"}</button>
        <button className="quiet" onClick={() => onShow(s)}>Show on map</button>
      </div>
      {open && planned === "none" && (
        <div className="needs">
          <p>Who or what do you need to plan for?</p>
          <div className="row">
            {NEEDS.map(([id, label]) => (
              <button key={id} aria-pressed={needs.includes(id)}
                onClick={() => setNeeds((n) => n.includes(id) ? n.filter((x) => x !== id) : [...n, id])}>{label}</button>
            ))}
          </div>
          <button className="primary" onClick={() => run("plan")}>Build checklist</button>
        </div>
      )}
      {error && <p className="error" role="alert">{error}</p>}
    </div>
  );
}

const TIER: Record<string, string> = { front: "Read by", main: "Answered by", expert: "Answered by" };

function Route({ answer }: { answer: Answer }) {
  if (!answer.route.length) return null;
  const last = answer.route.at(-1) as Hop;
  const seconds = answer.route.reduce((t, h) => t + h.ms, 0) / 1000;
  return (
    <details className="route">
      <summary>{answer.written_by === "model" ? `Written by ${last.model.split("/")[1]}, facts from official records` : "Written from official records"}</summary>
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

export function TurnView({ turn: t, data, phone, followUps, savedLabels, onSave, onShow, onResult, onAsk, ref }: {
  turn: Turn; data: MapData | null; phone: boolean; followUps: boolean; savedLabels: string[];
  onSave: (s: Situation) => void; onShow: (s: Situation) => void; onResult: (ui: Ui) => void; onAsk: (question: string) => void;
  ref?: Ref<HTMLElement>;
}) {
  const [seen, setSeen] = useState(false); // on a phone the checklist waits behind a button
  const extras = useRef<HTMLDivElement>(null);
  const reveal = useRef<Ui["type"] | null>(null); // a card the person just asked for gets the focus
  useEffect(() => {
    if (!reveal.current) return;
    const card = [...extras.current!.querySelectorAll<HTMLElement>(`:scope > .${reveal.current}`)].at(-1);
    reveal.current = null;
    card?.focus({ preventScroll: true });
    card?.scrollIntoView?.({ block: "nearest" });
  }, [t.ui.length, seen]);

  const [first] = t.places;
  const working = !t.answer && !t.error && (t.question !== null || !first);
  // A place inside an order or alert, with every layer loaded, keeps its notes under the actions.
  const notesLast = inside(first) && whole(data);
  const notes = (s: Situation) => s.notices.map((n) => <p className="soft" key={n}>{n}</p>);
  const planned = t.ui.some((u) => u.type === "plan") ? (phone && !seen ? "hidden" : "shown") : "none";
  return (
    <article ref={ref} tabIndex={-1}>
      {t.question && <p className="question">{t.question}</p>}
      {t.places.map((s) => <Official key={s.place.label} s={s} data={data} />)}
      {working && <Progress turn={t} data={data} />}
      {working && inside(first) && (
        <p className="soft">The {first!.level === "inside_order" ? "order" : "alert"} above comes straight from official records. You do not need to wait for the rest.</p>
      )}
      {t.answer && <div className="answer"><Prose text={t.answer.text} /></div>}
      {t.places.map((s) => (
        <Fragment key={s.place.label}>
          {!working && <Records s={s} title={t.places.length > 1} />}
          {!notesLast && notes(s)}
        </Fragment>
      ))}
      <div className="extras" ref={extras}>
        {t.ui.map((u, k) => (
          <Extra key={k} ui={u} about={first?.place.label} hidden={u.type === "plan" && planned === "hidden"} onSave={onSave} savedLabels={savedLabels} />
        ))}
      </div>
      {first && !working && (
        <Actions s={first} phone={phone} planned={planned} saved={savedLabels.includes(first.place.label)}
          onSeePlan={() => { reveal.current = "plan"; setSeen(true); }} onSave={onSave} onShow={onShow}
          onResult={(ui) => { reveal.current = ui.type; if (ui.type === "plan") setSeen(true); onResult(ui); }} />
      )}
      {notesLast && !working && t.places.map((s) => <Fragment key={s.place.label}>{notes(s)}</Fragment>)}
      {t.answer && <Route answer={t.answer} />}
      {t.error && <p className="error" role="alert">{t.error}</p>}
      {followUps && !!t.answer?.follow_ups.length && (
        <div className="choices">{t.answer.follow_ups.map((q) => <button key={q} onClick={() => onAsk(q)}>{q}</button>)}</div>
      )}
    </article>
  );
}
