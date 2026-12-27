/** A board before it is saved: the assistant's draft, or one being typed in building by building. */

import { useEffect, useRef, useState, type Dispatch, type SetStateAction } from "react";
import { answerBuild, approveBuild, checkPlace, createBoard, ApiError, type Op, type Preview, type Situation, type Spot } from "../api";
import { Icon } from "../icons";
import { EMERGENCY_INFO, Plate, Prompt } from "../ui";
import { count, evacuationsDown, keepBoard, ranked, whereChecked } from "./lib";
import { Ask, Form, Row, Steps, type Build } from "./pieces";
import { Foot } from "./shell";

type Saved = (id: string, token: string) => void;

export function Unavailable() {
  return (
    <Plate level="unknown" word="Evacuation records unavailable" title="FireLens cannot tell which buildings are under an order">
      <p>This does not mean there are none.</p>
      <div className="end"><a href={EMERGENCY_INFO} target="_blank" rel="noreferrer">Check EmergencyInfoBC<Icon name="out" size={19} weight={2} /></a></div>
    </Plate>
  );
}

/** The buildings of a board that is not saved yet, numbered as on the map. */
function Buildings({ rows, onRemove }: {
  rows: { id: string; name: string; detail: string; spot: Spot; person: string; situation: Situation }[];
  onRemove?: (id: string) => void;
}) {
  return (
    <ul className="card rows sites" aria-label="Buildings">
      {rows.map((r, i) => (
        <Row key={r.id} n={i + 1} of={r.situation} after={onRemove && (
          <button type="button" className="round" aria-label={`Remove ${r.name}`} onClick={() => onRemove(r.id)}><Icon name="close" size={19} /></button>
        )}>
          <b>{r.name}</b>
          {r.detail && <span className="soft">{r.detail}</span>}
          <span className="soft">{whereChecked(r.spot)}</span>
          <span className="soft">{r.person ? `Looked after by ${r.person}` : "Nobody assigned"}</span>
        </Row>
      ))}
    </ul>
  );
}

const approximate = (spots: Spot[]) => spots.some((s) => !s.exact) &&
  <p className="fine">Town centres are approximate. Add a street address to check the building itself.</p>;

/** The assistant's questions and preview. Nothing is saved before "Save board". */
export function Draft({ build, onSaved, onDiscard }: { build: Build; onSaved: Saved; onDiscard: () => void }) {
  const shown = build.shown!;
  const preview = shown.type === "preview" ? shown : null;
  const [words, setWords] = useState("");
  const [saving, setSaving] = useState(false);
  // Each new question or preview is read from its heading. Nothing that saves has the focus when it arrives.
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => { setWords(""); heading.current?.focus(); }, [shown]);

  const save = async (p: Preview) => {
    setSaving(true); build.setError("");
    try {
      const done = await approveBuild(p);
      keepBoard({ id: done.id, token: done.edit_token!, role: "edit", title: p.board.title });
      onSaved(done.id, done.edit_token!);
    } catch (e) {
      // A later preview that never reached this page: show it, say so, and let them save again.
      if (e instanceof ApiError && e.preview) build.setShown(e.preview);
      build.setError((e as Error).message);
      setSaving(false);
    }
  };

  const board = preview?.board;
  const names = new Map(board?.people.map((p) => [p.id, p.name]));
  const rows = preview ? ranked(preview.board.sites, preview.sites).map((s) => ({ ...s, person: names.get(s.person ?? "") ?? "" })) : [];
  const down = evacuationsDown(rows.flatMap((r) => r.situation.notices));
  const busy = build.busy || saving;

  return (
    <>
      <h1 ref={heading} tabIndex={-1}>Check your board before it is saved</h1>
      {down && <Unavailable />}
      {shown.type === "question" && (
        <Ask id="ask" key={shown.sites.map((s) => `${s.name} ${s.address}`).join()} question={shown}
          onAnswer={(choices) => { if (!build.busy) void build.run((on, signal) => answerBuild(shown, { choices }, on, signal)); }} />
      )}
      {preview && board && <>
        {preview.note && <p className="gap">{preview.note}</p>}
        <section>
          <h2>{count(board.sites.length, "building", "buildings")}, {count(board.people.length, "person", "people")}</h2>
          <p className="soft">Board name: {board.title}</p>
          <Buildings rows={rows} />
          {approximate(board.sites.map((s) => s.spot))}
        </section>
        {board.tasks.length > 0 && (
          <section>
            <h2>{count(board.tasks.length, "task", "tasks")}</h2>
            <ul className="card rows said">
              {board.tasks.map((t) => {
                const rest = [board.sites.find((s) => s.id === t.site)?.name, names.get(t.person ?? "")].filter(Boolean).join(", ");
                return <li key={t.id}>{t.text.replace(/\.$/, "")}.{rest && ` ${rest}.`}</li>;
              })}
            </ul>
          </section>
        )}
        {board.people.some((p) => p.phone || p.role) && (
          <section>
            <h2>People</h2>
            <ul className="card rows said">{board.people.map((p) => <li key={p.id}>{[p.name, p.role, p.phone].filter(Boolean).join(", ")}</li>)}</ul>
          </section>
        )}
        {board.blocks.filter((b) => b.type === "note" && b.text).map((b) => (
          <section key={b.id}><h2>Note</h2><p className="box pre">{b.text}</p></section>
        ))}
      </>}
      <Foot>
        {build.busy && <Steps steps={build.steps} />}
        {build.error && <p className="error" role="alert">{build.error}</p>}
        <div className="row">
          {preview
            ? <button key="save" type="button" className="primary" disabled={busy} onClick={() => void save(preview)}>Save board</button>
            : <button key="continue" className="primary" disabled={busy} form="ask">Continue</button>}
          <button type="button" disabled={saving} onClick={onDiscard}>Discard</button>
        </div>
        <Prompt label="What should be different?" placeholder="Say what to change" go="Update" max={4000} busy={busy} onStop={build.stop}
          value={words} onChange={setWords} onSubmit={(text) => void build.run((on, signal) => answerBuild(shown, { text }, on, signal))} />
      </Foot>
    </>
  );
}

export type Added = { id: string; name: string; address: string; detail: string; person: string; spot: Spot; situation: Situation };

/** The path without the assistant. Each address is looked up as it is added; nothing is saved until "Save board". */
export function ByHand({ sites, setSites, onSaved, onDiscard }: {
  sites: Added[]; setSites: Dispatch<SetStateAction<Added[]>>; onSaved: Saved; onDiscard: () => void;
}) {
  const [title, setTitle] = useState("My buildings");
  const [next, setNext] = useState(0);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const form = useRef<HTMLElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const toName = () => form.current?.querySelector("input")?.focus();
  // The button that opened this is gone; then the empty form that follows each building takes the focus.
  useEffect(() => { if (next) toName(); else heading.current?.focus(); }, [next]);

  const add = async (v: Record<string, string>, spot?: Spot) => {
    const name = v.name!.trim(), address = v.address!.trim();
    if (sites.some((s) => s.name.toLowerCase() === name.toLowerCase())) throw new Error(`“${name}” is already on this board.`);
    let situation: Situation;
    try {
      situation = await checkPlace(spot ? { point: spot } : { place: address });
    } catch (e) { // the map page's words for this speak of a pin, which this page does not have
      if (e instanceof ApiError && e.status === 503) throw new Error("Place lookup is unavailable. Try again shortly.");
      throw e;
    }
    const { label, lat, lon, exact } = situation.place;
    setSites((all) => [...all, {
      id: `new-${next}`, name, address, detail: v.detail!.trim(), person: v.person!.trim(),
      spot: { label: label.slice(0, 120), lat, lon, exact }, situation,
    }]);
    setNext((n) => n + 1); // a fresh, empty form
  };

  const save = async () => {
    setSaving(true); setError("");
    const people = new Map(sites.filter((s) => s.person).map((s) => [s.person.toLowerCase(), s.person]));
    const ops: Op[] = [
      ...[...people.values()].map((name): Op => ({ op: "add_person", name })),
      ...sites.map((s): Op => ({
        op: "add_site", name: s.name, address: s.address, detail: s.detail, spot: s.spot,
        ...(s.person ? { person: people.get(s.person.toLowerCase())! } : {}),
      })),
    ];
    try {
      const made = await createBoard(title.trim(), ops);
      keepBoard({ id: made.id, token: made.edit_token, role: "edit", title: title.trim() });
      onSaved(made.id, made.edit_token);
    } catch (e) {
      setError((e as Error).message);
      setSaving(false);
    }
  };

  const listed = ranked(sites, Object.fromEntries(sites.map((s) => [s.id, s])));
  return (
    <>
      <h1 ref={heading} tabIndex={-1}>Add your buildings one by one</h1>
      {evacuationsDown(sites.flatMap((s) => s.situation.notices)) && <Unavailable />}
      <label className="field">Name of this board
        <input type="text" maxLength={80} value={title} onChange={(e) => setTitle(e.target.value)} />
      </label>
      {sites.length > 0 && (
        <section>
          <h2>{count(sites.length, "building", "buildings")}</h2>
          <Buildings rows={listed} onRemove={(id) => { toName(); setSites((all) => all.filter((s) => s.id !== id)); }} />
          {approximate(sites.map((s) => s.spot))}
        </section>
      )}
      <section ref={form}>
        <h2>{sites.length ? "Add another building" : "Add a building"}</h2>
        <Form key={next} go="Add building" onSave={add} fields={[
          { key: "name", label: "Building name", required: true, max: 80 },
          { key: "address", label: "Address or community", required: true, max: 120 },
          { key: "detail", label: "Detail (optional)", placeholder: "24 homes", max: 120 },
          { key: "person", label: "Looked after by (optional)", max: 80 },
        ]} />
        <p className="fine">Do not enter tenants’ names, numbers or health needs.</p>
      </section>
      <Foot>
        {error && <p className="error" role="alert">{error}</p>}
        <div className="row">
          <button type="button" className="primary" disabled={saving || !sites.length || !title.trim()} onClick={() => void save()}>Save board</button>
          <button type="button" onClick={onDiscard}>Discard</button>
        </div>
      </Foot>
    </>
  );
}
