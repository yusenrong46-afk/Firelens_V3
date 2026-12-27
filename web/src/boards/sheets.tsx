/** What opens over a saved board: a typed change, a message, sharing, and editing one thing. */

import { useEffect, useRef, useState, type MutableRefObject } from "react";
import {
  answerBuild, deleteBoard, dropViewLink, newViewLink,
  type BoardView, type Op, type Preview, type Site, type Spot, type Step,
} from "../api";
import { Drill, Num, Prompt, Sheet, Tag, useCopy } from "../ui";
import { Ask, Confirm, Form, Steps, who, type Build } from "./pieces";

export function ChangeSheet({ build, asked, onApply, onCancel }: {
  build: Build; asked: string; onApply: (preview: Preview) => Promise<void>; onCancel: () => void;
}) {
  const shown = build.shown!;
  const [words, setWords] = useState("");
  const [applying, setApplying] = useState(false);
  const lines = useRef<HTMLUListElement>(null);
  useEffect(() => { setWords(""); lines.current?.focus(); }, [shown]); // what would change, before the button that applies it
  const busy = build.busy || applying;
  return (
    <Sheet title={shown.type === "preview" ? "Check this change" : "One question first"} onClose={onCancel}>
      <div className="change">
        <p className="quote">{asked}</p>
        {shown.type === "preview" ? (
          <ul className="diff" ref={lines} tabIndex={-1}>
            {shown.changes.map((line, i) => {
              const at = line.indexOf(": ");
              return <li key={i}><b>{line.slice(0, at)}</b><span>{line.slice(at + 2)}</span></li>;
            })}
          </ul>
        ) : (
          <Ask id="change-ask" key={shown.sites.map((s) => `${s.name} ${s.address}`).join()} question={shown}
            onAnswer={(choices) => { if (!build.busy) void build.run((on, signal) => answerBuild(shown, { choices }, on, signal)); }} />
        )}
        {shown.type === "preview" && shown.note && <p>{shown.note}</p>}
        {build.busy && <Steps steps={build.steps} />}
        {build.error && <p className="error" role="alert">{build.error}</p>}
        <div className="row">
          {shown.type === "preview"
            ? <button key="apply" type="button" className="primary" disabled={busy}
                onClick={async () => { setApplying(true); await onApply(shown); setApplying(false); }}>Apply change</button>
            : <button key="continue" className="primary" disabled={busy} form="change-ask">Continue</button>}
          <button type="button" onClick={onCancel}>Cancel</button>
        </div>
        {shown.type === "preview" && <p className="soft">You can undo this afterwards.</p>}
        <Prompt label="Not quite? Say what to change" placeholder="" go="Update" max={4000} busy={busy} onStop={build.stop}
          value={words} onChange={setWords} onSubmit={(text) => build.run((on, signal) => answerBuild(shown, { text }, on, signal))} />
      </div>
    </Sheet>
  );
}

/** The official words for one building, which cannot be edited, with the person's own note under them. */
export function Message({ view, sites }: { view: BoardView; sites: Site[] }) {
  const [id, setId] = useState("");
  const [note, setNote] = useState("");
  const { said, copy } = useCopy();
  const site = sites.find((s) => s.id === id) ?? sites[0];
  if (!site) return <p className="soft">There are no buildings on this board yet.</p>;
  const official = view.sites[site.id]!.message;
  const text = note.trim() ? `${official}\n\n${note.trim()}` : official;
  return (
    <div className="message">
      <label className="field">Building
        <select value={site.id} onChange={(e) => setId(e.target.value)}>
          {sites.map((s) => <option key={s.id} value={s.id}>{s.name}, {view.sites[s.id]!.situation.status}</option>)}
        </select>
      </label>
      <div>
        <p><b>From official records</b></p>
        <p className="official">{official}</p>
      </div>
      <label className="field">Your own note (optional)
        <textarea rows={2} maxLength={1000} placeholder="Dana is in the lobby with a sign-out list." value={note} onChange={(e) => setNote(e.target.value)} />
      </label>
      <div className="row">
        <button type="button" className="primary" onClick={() => copy(text, "Message copied")}>Copy message</button>
        <a className="button" href={`mailto:?subject=${encodeURIComponent(site.name)}&body=${encodeURIComponent(text)}`}>Open in email</a>
      </div>
      <p role="status">{said}</p>
      <p className="soft">FireLens does not send anything for you.</p>
    </div>
  );
}

/** A link on screen, for when the browser will not copy it. */
export const LinkText = ({ url }: { url: string }) =>
  <input type="text" className="link-text" readOnly aria-label="Link" value={url} onFocus={(e) => e.target.select()} />;

export function ShareSheet({ view, token, viewToken, onClose, onDeleted }: {
  view: BoardView; token: string; viewToken: MutableRefObject<string>; onClose: () => void; onDeleted: () => void;
}) {
  const { said, copy } = useCopy();
  const [link, setLink] = useState("");
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const [at, setAt] = useState<"view" | "edit">("view");
  const url = (t: string) => `${location.origin}/b/${view.id}#${t}`;
  const run = async (section: "view" | "edit", act: () => Promise<void>) => {
    setAt(section); setError(""); setStatus("");
    try { await act(); } catch (e) { setError((e as Error).message); }
  };
  // The server keeps no view token, only its hash: one made here is copied again rather than replaced.
  const copyView = () => run("view", async () => {
    const fresh = !viewToken.current;
    if (fresh) viewToken.current = (await newViewLink(view.id, token)).view_token;
    setLink(url(viewToken.current));
    await copy(url(viewToken.current), fresh ? "View link copied. Any earlier view link has stopped working." : "View link copied.");
  });
  const turnOff = () => run("view", async () => {
    await dropViewLink(view.id, token);
    viewToken.current = "";
    setLink("");
    setStatus("The view link is off.");
  });
  const copyEdit = () => run("edit", async () => { setLink(url(token)); await copy(url(token), "Edit link copied."); });
  const outcome = (section: "view" | "edit") => at === section && <>
    <p role="status">{status || (link && said)}</p>
    {link && said.startsWith("Could not") && <LinkText url={link} />}
    {error && <p className="error" role="alert">{error}</p>}
  </>;

  return (
    <Sheet title="Share this board" onClose={onClose}>
      <section className="share">
        <h2>View link</h2>
        <p>People can see statuses and tasks. They cannot change anything or see phone numbers. Making a new link stops the old one.</p>
        <div className="row">
          <button type="button" className="primary" onClick={copyView}>Copy view link</button>
          <button type="button" onClick={turnOff}>Turn off</button>
        </div>
        {outcome("view")}
      </section>
      <section className="share">
        <h2>Edit link</h2>
        <p>Anyone with this link can change the board. Keep a copy: without an account it is the only way back in.</p>
        <div className="row"><button type="button" onClick={copyEdit}>Copy edit link</button></div>
        {outcome("edit")}
      </section>
      <section className="share">
        <h2>Delete board</h2>
        <p>Removes the board, its history and both links for everyone. This cannot be undone.</p>
        <Confirm go="Delete board" ask={`Delete “${view.board.title}” for everyone?`} yes="Delete this board"
          onYes={async () => { await deleteBoard(view.id, token); onDeleted(); }} />
      </section>
    </Sheet>
  );
}

export const StepList = ({ steps }: { steps: Step[] }) => (
  <ul className="todo">
    {steps.map((s) => <li key={s.id}>{s.text} <a href={s.link} target="_blank" rel="noreferrer">Source</a></li>)}
  </ul>
);

export type Change = (ops: Op[]) => Promise<void>;
type Edit = { view: BoardView; change: Change; onClose: () => void; onRemoved: () => void };
const added = (name: string | undefined): Op[] => (name ? [{ op: "add_person", name }] : []);

/** One building: everything the records say about it, and for an editor, what can be changed. */
export function SiteSheet({ view, id, n, note, change, onClose, onRemoved }: Edit & { id: string; n: number; note: string }) {
  const site = view.board.sites.find((s) => s.id === id);
  const [was] = useState(site); // only what the person changes is sent, so another's change is not undone
  if (!site || !was) return null;
  const { situation, steps } = view.sites[id]!;
  const records = [
    ...situation.evacuations.slice(0, 3).map((r) => ({ ...r, about: [r.status, r.issuer] })),
    ...situation.fires.slice(0, 3).map((r) => ({ ...r, about: [r.status, r.size] })),
  ];
  const save = async (v: Record<string, string>, spot?: Spot) => {
    const name = v.name!.trim(), detail = v.detail!.trim(), address = v.address!.trim(), person = who(v, "person", view.board.people);
    const op: Op = {
      op: "update_site", site: id,
      ...(name !== was.name && { name }), ...(detail !== was.detail && { detail }),
      ...(person.ref !== (was.person ?? "") && { person: person.ref }),
      ...(address && { address, ...(spot && { spot }) }),
    };
    if (Object.keys(op).length > 2) await change([...added(person.add), op]);
    onClose();
  };
  return (
    <Sheet title={site.name} onClose={onClose}>
      <div className="site-sheet">
        <Drill source={view.source} />
        <p className="row"><Num n={n} level={situation.level} /> <Tag of={situation} /></p>
        <p>{situation.headline}</p>
        {note && <p><b>{note}</b></p>}
        <ul className="records">
          {records.map((r) => (
            <li key={r.ref}>
              <a href={r.url} target="_blank" rel="noreferrer">{r.name}</a>
              <span className="soft">{r.about.filter(Boolean).join(", ")}</span>
            </li>
          ))}
        </ul>
        {situation.notices.map((text) => <p key={text} className="soft">{text}</p>)}
        <h2>What to do</h2>
        <StepList steps={steps} />
        {view.role === "edit" && <>
          <h2>Change this building</h2>
          <Form go="Save" people={view.board.people} onSave={save} fields={[
            { key: "name", label: "Building name", value: was.name, required: true, max: 80 },
            { key: "person", label: "Looked after by", value: was.person ?? "", kind: "person", max: 80 },
            { key: "detail", label: "Detail (optional)", value: was.detail, max: 120 },
            { key: "address", label: "New address, only if it moved", placeholder: was.spot.label, max: 120 },
          ]} />
          <Confirm go="Remove building" ask={`Remove “${site.name}” and its tasks from this board?`} yes="Remove it"
            onYes={async () => { await change([{ op: "remove_site", site: id }]); onRemoved(); }} />
        </>}
      </div>
    </Sheet>
  );
}

export function AddSiteSheet({ view, change, onClose }: Omit<Edit, "onRemoved">) {
  const save = async (v: Record<string, string>, spot?: Spot) => {
    const person = who(v, "person", view.board.people);
    await change([...added(person.add), {
      op: "add_site", name: v.name!.trim(), address: v.address!.trim(), detail: v.detail!.trim(),
      ...(person.ref && { person: person.ref }), ...(spot && { spot }),
    }]);
    onClose();
  };
  return (
    <Sheet title="Add a building" onClose={onClose}>
      <Form go="Add building" people={view.board.people} onSave={save} fields={[
        { key: "name", label: "Building name", required: true, max: 80 },
        { key: "address", label: "Address or community", required: true, max: 120 },
        { key: "detail", label: "Detail (optional)", placeholder: "24 homes", max: 120 },
        { key: "person", label: "Looked after by (optional)", kind: "person", max: 80 },
      ]} />
      <p className="soft">Do not enter tenants’ names, numbers or health needs.</p>
    </Sheet>
  );
}

/** A new task, or with `id` the words and person of one already there. */
export function TaskSheet({ view, id, change, onClose, onRemoved }: Edit & { id?: string }) {
  const [was] = useState(() => view.board.tasks.find((t) => t.id === id));
  const save = async (v: Record<string, string>) => {
    const text = v.text!.trim(), person = who(v, "person", view.board.people);
    const op: Op = was
      ? { op: "update_task", task: was.id, ...(text !== was.text && { text }), ...(person.ref !== (was.person ?? "") && { person: person.ref }) }
      : { op: "add_task", text, ...(v.site && { site: v.site }), ...(person.ref && { person: person.ref }) };
    if (Object.keys(op).length > 2 || !was) await change([...added(person.add), op]);
    onClose();
  };
  const buildings: [string, string][] = [["", "No particular building"], ...view.board.sites.map((s): [string, string] => [s.id, s.name])];
  return (
    <Sheet title={was ? "Change this task" : "Add a task"} onClose={onClose}>
      <Form go={was ? "Save" : "Add task"} people={view.board.people} onSave={save} fields={[
        { key: "text", label: "What needs doing", value: was?.text, required: true, max: 300 },
        ...(was ? [] : [{ key: "site", label: "Building", kind: "choice" as const, options: buildings, max: 80 }]),
        { key: "person", label: "Who does it", value: was?.person ?? undefined, kind: "person", max: 80 },
      ]} />
      {was && <Confirm go="Remove task" ask="Remove this task?" yes="Remove it"
        onYes={async () => { await change([{ op: "remove_task", task: was.id }]); onRemoved(); }} />}
    </Sheet>
  );
}

export function PersonSheet({ view, id, change, onClose, onRemoved }: Edit & { id?: string }) {
  const [was] = useState(() => view.board.people.find((p) => p.id === id));
  const save = async (v: Record<string, string>) => {
    const name = v.name!.trim(), role = v.role!.trim(), phone = v.phone!.trim();
    const op: Op = was
      ? { op: "update_person", person: was.id, ...(name !== was.name && { name }), ...(role !== was.role && { role }), ...(phone !== was.phone && { phone }) }
      : { op: "add_person", name, role, phone };
    if (Object.keys(op).length > 2) await change([op]);
    onClose();
  };
  return (
    <Sheet title={was ? "Change this person" : "Add a person"} onClose={onClose}>
      <Form go={was ? "Save" : "Add person"} onSave={save} fields={[
        { key: "name", label: "Name", value: was?.name, required: true, max: 80 },
        { key: "role", label: "Role (optional)", value: was?.role, max: 80 },
        { key: "phone", label: "Work phone (optional)", value: was?.phone, max: 40 },
      ]} />
      <p className="soft">Your own staff only. Do not enter tenants’ details.</p>
      {was && <Confirm go="Remove person" ask={`Remove ${was.name}? Their buildings and tasks stay, with nobody assigned.`} yes="Remove them"
        onYes={async () => { await change([{ op: "remove_person", person: was.id }]); onRemoved(); }} />}
    </Sheet>
  );
}

export function TitleSheet({ view, change, onClose }: Omit<Edit, "onRemoved">) {
  const [was] = useState(view.board.title);
  return (
    <Sheet title="Rename this board" onClose={onClose}>
      <Form go="Save" fields={[{ key: "title", label: "Name of this board", value: was, required: true, max: 80 }]}
        onSave={async (v) => {
          if (v.title!.trim() !== was) await change([{ op: "set_title", title: v.title!.trim() }]);
          onClose();
        }} />
    </Sheet>
  );
}
