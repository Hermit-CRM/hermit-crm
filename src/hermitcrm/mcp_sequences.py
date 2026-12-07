# Copyright 2026 Gijs Bos
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""MCP tools for sequences and their enrolments: read only, on purpose.

An agent may see which sequences there are and where each enrolment stands.
Enrolling a contact, approving, moving a step, editing a definition and sending
all stay a person's acts in the web app, so no tool here does any of them, and
`sequences.toml` is not among the files `adjust_write` may change. The texts of
a sequence's mail stay with `show_outreach`.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

from .mcp import READS, Folder, Tool, ToolError, more, page, paging_fields, schema, text

NEXT = {"type": "object", "properties": {
    "type": {"type": "string"},
    "due": {"type": "string", "description": "The day it is due, empty when not yet."},
}, "required": ["type", "due"]}

ROW = {"type": "object", "properties": {
    "id": {"type": "string"}, "state": {"type": "string"}, "sequence": {"type": "string"},
    "company": {"type": "string"}, "contact": {"type": "string"},
    "step": {"type": "integer", "description": "The step it is at, 1-based."},
    "next": {**NEXT, "description": "The step it is at; empty type once all are behind it."},
    "mailbox": {"type": "string"},
}, "required": ["id", "state", "sequence", "company", "contact", "step", "next", "mailbox"]}

LIST_OUTPUT = {"type": "object", "properties": {
    "state": {"type": "string"}, "total": {"type": "integer"},
    "items": {"type": "array", "items": ROW},
    "next_cursor": {"type": "string"},
}, "required": ["state", "total", "items"]}

SEQUENCES_OUTPUT = {"type": "object", "properties": {
    "sequences": {"type": "array", "items": {"type": "object", "properties": {
        "id": {"type": "string"}, "name": {"type": "string"},
        "steps": {"type": "array", "items": {"type": "string"}},
        "shipped": {"type": "boolean",
                    "description": "Ships with Hermit and the folder has not replaced it."},
        "open": {"type": "integer", "description": "Open enrolments."},
    }, "required": ["id", "name", "steps", "shipped", "open"]}},
    "gone": {"type": "array", "description": "Ids with open enrolments that are no longer "
                                              "in the library.",
             "items": {"type": "object", "properties": {
                 "id": {"type": "string"}, "name": {"type": "string"},
                 "open": {"type": "integer"}}, "required": ["id", "name", "open"]}},
    "problems": {"type": "array", "items": {"type": "string"}},
}, "required": ["sequences", "gone", "problems"]}

STEP = {"type": "object", "properties": {
    "n": {"type": "integer"}, "type": {"type": "string"}, "state": {"type": "string"},
    "due": {"type": "string"}, "done": {"type": "string"},
    "item": {"type": "string", "description": "The outreach id of a text step."},
}, "required": ["n", "type", "state", "due", "done", "item"]}

SHOW_OUTPUT = {"type": "object", "properties": {
    **{k: v for k, v in ROW["properties"].items() if k != "next"},
    "name": {"type": "string"}, "steps": {"type": "array", "items": STEP},
    "stop_reason": {"type": "string"}, "stop_note": {"type": "string"},
}, "required": [*(k for k in ROW["required"] if k != "next"), "name", "steps",
                "stop_reason", "stop_note"]}


def when(value, fmt: str) -> str:
    return value.strftime(fmt) if value else ""


def row(e) -> dict:
    cur = e.current
    return {"id": e.id, "state": e.state, "sequence": e.sequence, "company": e.company,
            "contact": e.contact, "step": e.step,
            "next": {"type": cur.type if cur else "", "due": when(cur.due if cur else None,
                                                                  "%Y-%m-%d")},
            "mailbox": e.mailbox}


def own_ids(root) -> set[str]:
    """The sequence ids the folder's own `sequences.toml` defines."""
    from .sequences import FILENAME

    path = Path(root) / FILENAME
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return set()
    return {str(t.get("id")) for t in raw.get("sequence", []) if isinstance(t, dict)}


def tools(folder: Folder) -> list[Tool]:
    from . import enrolments, sequences

    def states() -> tuple[str, ...]:
        return ("open", "all", *enrolments.STATES)

    def list_sequences_tool(args: dict):
        library = sequences.load(folder.root)
        shipped = set(sequences.parse(sequences.default_text()).sequences)
        mine = own_ids(folder.root)
        open_by: dict[str, list] = {}
        for e in enrolments.every(folder.root):
            if e.is_open:
                open_by.setdefault(e.sequence, []).append(e)
        rows = [{"id": s.id, "name": s.name, "steps": s.types,
                 "shipped": s.id in shipped and s.id not in mine,
                 "open": len(open_by.get(s.id, []))}
                for s in library.sequences.values()]
        gone = [{"id": sid, "name": es[0].name, "open": len(es)}
                for sid, es in open_by.items() if sid not in library.sequences]
        data = {"sequences": rows, "gone": gone, "problems": list(library.problems)}
        lines = [f"- {r['id']} | {r['name']} | {' > '.join(r['steps'])} | "
                 f"{'shipped' if r['shipped'] else 'yours'} | {r['open']} open"
                 for r in rows]
        lines += [f"- {g['id']} | {g['name']} | no longer in the library | {g['open']} open"
                  for g in gone]
        lines += [f"Problem: {p}" for p in data["problems"]]
        return "\n".join(lines) or "There are no sequences.", data

    def list_enrolments_tool(args: dict):
        state = str(args.get("state") or "open").strip()
        if state not in states():
            raise ToolError(f"state is one of {', '.join(states())}, not {state!r}")
        sequence = str(args.get("sequence") or "").strip()
        rows = [row(e) for e in enrolments.every(folder.root)
                if (state == "all" or (state == "open" and e.is_open) or e.state == state)
                and (not sequence or e.sequence == sequence)]
        shown, cursor = page(rows, args, "list_enrolments")
        data = {"state": state, "total": len(rows), "items": shown}
        if cursor:
            data["next_cursor"] = cursor
        if not rows:
            return f"No enrolments are {state}.", data
        lines = [f"- {r['id']} | {r['state']} | {r['sequence']} | "
                 f"{r['company']}/{r['contact']} | step {r['step']}"
                 + (f" {r['next']['type']}" if r["next"]["type"] else "")
                 + (f" due {r['next']['due']}" if r["next"]["due"] else "")
                 + (f" | {r['mailbox']}" if r["mailbox"] else "")
                 for r in shown]
        return "\n".join(lines) + more(cursor, len(shown), len(rows)), data

    def show_enrolment_tool(args: dict):
        eid = str(args.get("id") or "").strip()
        if not eid:
            raise ToolError("id is required: an enrolment id, as list_enrolments gives it")
        e = None if "/" in eid or ".." in eid else enrolments.get(folder.root, eid)
        if e is None:
            raise ToolError(f"unknown enrolment {eid!r}; list_enrolments gives the ids")
        steps = [{"n": s.n, "type": s.type, "state": s.state,
                  "due": when(s.due, "%Y-%m-%d"),
                  "done": when(s.done, "%Y-%m-%dT%H:%M") if s.state == "done" else "",
                  "item": s.item} for s in e.steps]
        data = {**{k: v for k, v in row(e).items() if k != "next"}, "name": e.name,
                "steps": steps, "stop_reason": e.stop_reason, "stop_note": e.stop_note}
        head = (f"{e.id}: {e.state}, {e.name}, {e.company}/{e.contact}, at step {e.step}"
                + (f", mailbox {e.mailbox}" if e.mailbox else ""))
        lines = [f"- step {s['n']} | {s['type']} | {s['state']}"
                 + (f" | due {s['due']}" if s["due"] else "")
                 + (f" | done {s['done']}" if s["done"] else "")
                 + (f" | {s['item']}" if s["item"] else "") for s in steps]
        if e.stop_reason:
            lines.append(f"Stopped: {e.stop_reason}" + (f", {e.stop_note}" if e.stop_note else ""))
        lines.append("The texts of its mail are in show_outreach, by the ids above.")
        return head + "\n" + "\n".join(lines), data

    return [
        Tool("list_sequences",
             "Every usable sequence (id, name, the types of its steps, whether it ships "
             "with Hermit or is the folder's own), how many enrolments each has open, "
             "the ids that have open enrolments but are no longer in the library, and "
             "the problems the library has. Read only: enrolling, approving and "
             "editing a sequence stay with the user in the web app.",
             schema({}), list_sequences_tool, title="List sequences", annotations=READS,
             output_schema=SEQUENCES_OUTPUT),
        Tool("list_enrolments",
             "Who is in a sequence and where each one stands: state, step and when the "
             "step is due, and the mailbox. Open ones by default (preparing, review, "
             "active, paused), or all, or one state. Newest first. Read only.",
             schema({"state": text(description="Which enrolments (default open).",
                                   enum=list(states())),
                     "sequence": text(description="Only this sequence id."),
                     **paging_fields()}),
             list_enrolments_tool, title="List enrolments", annotations=READS,
             output_schema=LIST_OUTPUT),
        Tool("show_enrolment",
             "One enrolment: every step with its type, state, due day, when it was done "
             "and its outreach id, and why it stopped. The texts of its mail are in "
             "show_outreach. Read only.",
             schema({"id": text(description="The enrolment id, from list_enrolments.")},
                    ["id"]),
             show_enrolment_tool, title="Show an enrolment", annotations=READS,
             output_schema=SHOW_OUTPUT),
    ]
