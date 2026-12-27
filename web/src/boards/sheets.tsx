/** What opens over a saved board: a message, sharing, and editing one thing. */

import { useState, type MutableRefObject } from "react";
import { deleteBoard, dropViewLink, newViewLink, type BoardView, type MapData, type Op, type Site, type Spot } from "../api";
import { Checklist, Official, Records } from "../cards";
import { Icon } from "../icons";
import { Drill, Num, Sheet, useCopy } from "../ui";
import { Confirm, Form, who } from "./pieces";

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
        <h2 className="label">From official records</h2>
        <p className="quoted">{official}</p>
      </div>
      <label className="field">Your own note (optional)
        <textarea rows={2} maxLength={1000} placeholder="Dana is in the lobby with a sign-out list." value={note} onChange={(e) => setNote(e.target.value)} />
      </label>
      <div className="row">
        <button type="button" className="primary" onClick={() => copy(text, "Message copied")}><Icon name="copy" size={18} />Copy message</button>
        <a className="button" href={`mailto:?subject=${encodeURIComponent(site.name)}&body=${encodeURIComponent(text)}`}><Icon name="message" size={18} />Open in email</a>
      </div>
      <p role="status">{said}</p>
      <p className="fine">FireLens does not send anything for you.</p>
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
      <section className="box">
        <h2>View link</h2>
        <p>People can see statuses and tasks. They cannot change anything or see phone numbers. Making a new link stops the old one.</p>
        <div className="row">
          <button type="button" className="primary" onClick={copyView}>Copy view link</button>
          <button type="button" onClick={turnOff}>Turn off</button>
        </div>
        {outcome("view")}
      </section>
      <section className="box">
        <h2>Edit link</h2>
        <p>Anyone with this link can change the board. Keep a copy: without an account it is the only way back in.</p>
        <div className="row"><button type="button" onClick={copyEdit}>Copy edit link</button></div>
        {outcome("edit")}
      </section>
      <section className="box">
        <h2>Delete board</h2>
        <p>Removes the board, its history and both links for everyone. This cannot be undone.</p>
        <Confirm go="Delete board" ask={`Delete “${view.board.title}” for everyone?`} yes="Delete this board"
          onYes={async () => { await deleteBoard(view.id, token); onDeleted(); }} />
      </section>
    </Sheet>
  );
}

export type Change = (ops: Op[]) => Promise<void>;
type Edit = { view: BoardView; change: Change; onClose: () => void; onRemoved: () => void };
const added = (name: string | undefined): Op[] => (name ? [{ op: "add_person", name }] : []);

/** One building: everything the records say about it, set out as the map page does, and what an editor can change. */
export function SiteSheet({ view, data, id, n, note, change, onClose, onRemoved }: Edit & { data: MapData | null; id: string; n: number; note: string }) {
  const site = view.board.sites.find((s) => s.id === id);
  const [was] = useState(site); // only what the person changes is sent, so another's change is not undone
  if (!site || !was) return null;
  const { situation, steps } = view.sites[id]!;
  const person = view.board.people.find((p) => p.id === site.person)?.name;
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
        <p className="where"><Num n={n} level={situation.level} /><span className="soft">{[site.spot.label, site.detail, person].filter(Boolean).join(", ")}</span></p>
        <Official s={situation} data={data} slim={false} />
        {note && <p><b>{note}</b></p>}
        <Records s={situation} title={false} />
        {situation.notices.map((text) => <p key={text} className="fine">{text}</p>)}
        <div className="plan">
          <h2>What to do</h2>
          <Checklist steps={steps} ticks={false} />
        </div>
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
      <p className="fine">Do not enter tenants’ names, numbers or health needs.</p>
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
      <p className="fine">Your own staff only. Do not enter tenants’ details.</p>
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
