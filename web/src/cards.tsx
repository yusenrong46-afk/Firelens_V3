import { useState } from "react";
import { getPlan, type Answer, type Hop, type Place, type Situation, type Step, type Ui } from "./api";

export function Status({ s, onSave, saved, onShow }: { s: Situation; onSave: (s: Situation) => void; saved: boolean; onShow: () => void }) {
  const [all, setAll] = useState(false);
  const rows = [...s.evacuations.map((e) => ({ ...e, evac: true })), ...s.fires.map((f) => ({ ...f, evac: false }))];
  return (
    <section className={`status ${s.level}`} aria-label={`Official records for ${s.place.label}`}>
      <h2>{s.headline}</h2>
      {rows.length > 0 && (
        <ul className="records">
          {rows.slice(0, all ? undefined : 4).map((r) => (
            <li key={r.ref}>
              <a href={r.url} target="_blank" rel="noreferrer">{r.evac ? `Evacuation ${r.status}` : r.name}</a>
              <span>{r.evac ? r.issuer : [r.status, r.size].filter(Boolean).join(", ")}</span>
              <b>{r.km === 0 ? "covers this point" : `${r.km} km`}</b>
            </li>
          ))}
        </ul>
      )}
      {rows.length > 4 && !all && <button className="link" onClick={() => setAll(true)}>Show all {rows.length} records</button>}
      {s.notices.map((n) => <p className="notice" key={n}>{n}</p>)}
      <div className="row">
        <button onClick={onShow}>Show on map</button>
        <button onClick={() => onSave(s)} disabled={saved}>{saved ? "Saved" : "Save this place"}</button>
      </div>
    </section>
  );
}

const WHEN = { now: "Do now", next: "Do next", prepare: "Get ready" } as const;

export function Plan({ place, steps }: { place: string; steps: Step[] }) {
  const [done, setDone] = useState<Set<string>>(new Set());
  const toggle = (id: string) => setDone((d) => { const n = new Set(d); if (!n.delete(id)) n.add(id); return n; });
  return (
    <section className="card">
      <h3>Checklist for {place}</h3>
      {(["now", "next", "prepare"] as const).map((w) => {
        const group = steps.filter((s) => s.when === w);
        return group.length > 0 && (
          <fieldset key={w}>
            <legend>{WHEN[w]}</legend>
            {group.map((s) => (
              <div className="step" key={s.id}>
                <label><input type="checkbox" checked={done.has(s.id)} onChange={() => toggle(s.id)} /><span>{s.text}</span></label>
                <a href={s.link} target="_blank" rel="noreferrer" aria-label={`Official source for: ${s.text}`}>Source</a>
              </div>
            ))}
          </fieldset>
        );
      })}
      <p className="notice">General steps written by FireLens. Instructions from your local authority come first.</p>
    </section>
  );
}

const NEEDS = [["pets", "Pets"], ["livestock", "Livestock"], ["children", "Children"], ["mobility", "Mobility help"],
  ["medical", "Medical needs"], ["no_vehicle", "No vehicle"]] as const;

/** Act without the assistant: the same checklist and message, straight from records. */
export function Actions({ place, onResult }: { place: Place; onResult: (ui: Ui[]) => void }) {
  const [needs, setNeeds] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [open, setOpen] = useState(false);
  const run = async (kind: "plan" | "message") => {
    try {
      const r = await getPlan(place, needs);
      setOpen(false);
      onResult([kind === "plan" ? { type: "plan", place: place.label, level: r.level, steps: r.steps }
        : { type: "message", place: place.label, text: r.message }]);
    } catch (e) { setError((e as Error).message); }
  };
  return (
    <div className="actions">
      <div className="row">
        <button className="primary" aria-expanded={open} onClick={() => setOpen(!open)}>Make a checklist</button>
        <button onClick={() => run("message")}>Draft a message</button>
      </div>
      {open && (
        <div className="needs">
          <p>Who or what do you need to plan for?</p>
          <div className="chips">
            {NEEDS.map(([id, label]) => (
              <button key={id} aria-pressed={needs.includes(id)}
                onClick={() => setNeeds((n) => n.includes(id) ? n.filter((x) => x !== id) : [...n, id])}>{label}</button>
            ))}
          </div>
          <button className="primary" onClick={() => run("plan")}>Build checklist</button>
        </div>
      )}
      {error && <p role="alert">{error}</p>}
    </div>
  );
}

export function Message({ place, text }: { place: string; text: string }) {
  const [value, setValue] = useState(text);
  const [copied, setCopied] = useState("");
  const send = async () => {
    try {
      if (navigator.share) await navigator.share({ text: value });
      else { await navigator.clipboard.writeText(value); setCopied("Copied"); }
    } catch (e) { if ((e as Error).name !== "AbortError") setCopied("Select the text to copy it"); }
  };
  return (
    <section className="card">
      <h3>Message about {place}</h3>
      <textarea aria-label="Message text" rows={7} value={value} onChange={(e) => { setValue(e.target.value); setCopied(""); }} />
      <div className="row"><button className="primary" onClick={send}>{"share" in navigator ? "Share" : "Copy"}</button><span role="status">{copied}</span></div>
    </section>
  );
}

const TOPIC: Record<string, string> = {
  evacuation_stages: "Evacuation alerts and orders", stages_of_control: "Stages of control", perimeters: "Mapped perimeters",
  smoke: "Smoke", official_contacts: "Who to contact",
};

export function Extra({ ui, onSave, savedLabels }: { ui: Ui; onSave: (s: Situation) => void; savedLabels: string[] }) {
  if (ui.type === "plan") return <Plan place={ui.place} steps={ui.steps} />;
  if (ui.type === "message") return <Message place={ui.place} text={ui.text} />;
  if (ui.type === "source") return (
    <section className="card"><h3>{TOPIC[ui.topic]}</h3><p>{ui.text}</p><a href={ui.link} target="_blank" rel="noreferrer">Official source</a></section>
  );
  if (ui.type === "watch") {
    const { label } = ui.situation.place, saved = savedLabels.includes(label);
    return (
      <section className="card">
        <h3>Save {label}?</h3>
        <p>FireLens will show what changed there when you come back. It does not send alerts.</p>
        <button className="primary" disabled={saved} onClick={() => onSave(ui.situation)}>{saved ? "Saved" : `Save ${label}`}</button>
      </section>
    );
  }
  return null;
}

const TIER: Record<string, string> = { triage: "Sorted by", fast: "Answered by", careful: "Answered by" };

export function Route({ answer }: { answer: Answer }) {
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
