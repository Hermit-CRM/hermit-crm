# Contacts

`/contacts` lists every person across companies; a contact page holds the fields, this person's interactions, notes and a button that opens Outreach for them.

## The table

Columns: name, company, title, email (a mailto link), phone (a
[call link](/help/contacts#call) per number), LinkedIn, last touch and
interaction count, with a filter control per column and sort arrows. The search
box matches name, email, title and company.

## The contact page

`/companies/<slug>/contacts/<contact-slug>` is three columns, like the
[company page](/help/companies#the-company-page): the person on the left, what
happened and what is planned in the middle, their company on the right.

**Left: the person.**

- The header card: name, title at the company, the stage and role badges, then
  **Call** (below), **Save to phone** (below), **Generate outreach** (below),
  LinkedIn and **Enrich** when an AI CLI is available.
- **Details**, read only: title, role (`champion`, `decision-maker`,
  `influencer`, `gatekeeper` or none), email (stored lower case, with a copy
  button), phone, LinkedIn, draft language and your own fields. **Edit** opens
  them in a form; first or last name is required. There is no notes field: what
  you know about a person is a **note** in their activity.
- **More**, closed, at the foot: **Opted out**, **Merge** another contact of the
  same company into this one (only when the company has more than one
  contact), **Delete contact** (asks first; their interactions stay on the
  company with the contact cleared, and git keeps the file's history), then
  slug and dates.

**Middle: activity.**

- Three facts on top: the last touch, who is waiting on whom, and the history
  in numbers.
- **Add note**, **Log interaction** (the person is fixed), **Add task**, and
  **Add company note** for a note about the company as a whole.
- **Upcoming**: only this person's open tasks, due first, with a reply you owe
  them on top. The company page has everyone's.
- **Activity**: this person's interactions and done tasks, plus the notes about
  the whole company (marked **company**), newest first under a heading per
  month, with a filter per kind as on the company page. **Everyone at** the
  company widens it to the whole company's activity; entries about someone
  else name that person. The chip with the person's first name narrows it again.

**Right: the company.**

- **Company**: its name (a link), stage, one-liner, website, LinkedIn, country
  and last touch.
- **Deal**: the stage (move it here; you stay on this page), days in stage and
  the value per month.
- **People at** the company: the others, with their titles, and **New
  contact**.
- **Files**: the company's client folder (see [Client folders](/help/companies#client-folders)),
  then the files attached to this person's notes.

New contacts come from the company page's New contact link
(`/companies/<slug>/contacts/new`), from Import in contacts mode, and from the
BCC and calendar imports (a new person at a company whose domain is known).

## Call

Press **Call** on a contact page and a menu opens with every phone number on
file for this person, and for their company if it has one. Click a number to
call it.

Hermit does not place the call: your own phone does. The person you call sees
your own number, can call you back on it, and the call costs what your phone
plan says. Nothing goes through Hermit or anyone else, and there is no account
to set up.

**How the number reaches your phone.** Pick one under **Device** in the menu,
or in [Settings](/settings#calling):

- **This device**: the number is a `tel:` link. On a Mac it opens FaceTime,
  which calls through your iPhone once both are set up for it (see
  [below](/help/contacts#iphone-calls-not-available-on-a-mac)). Any other phone app that
  handles call links works too. On a phone, it opens the dialler; nothing else
  is needed. The browser first asks whether to open the app.
- **My phone (QR code)**: each number unfolds a code. Point your phone's camera
  at it and tap the number it offers. Any phone with a camera works, and it
  does not need to reach Hermit.
- **Another app**: a link your calling app documents, with `{number}` or
  `{digits}` where the number goes (for example `sip:{number}`), set in
  Settings > Calling.

**Several numbers.** A phone field can hold more than one number. Put a comma,
semicolon, `|` or a new line between them, and a label before the number with a
colon or after it in brackets:
`mobile: +49 30 23125 111; office: +49 30 23125 222` or
`+44 20 7946 0123 (direct)`. Each number gets its own row in the menu, and the
Details section shows each one as a link.

**No country code.** A number written without one (`030 23125 222`) is
dialled as written, and its row says your phone dials it as a local number:
that only reaches the right person when you are in the same country. To fix
it, edit the contact and write the number with its country code
(`+49 30 23125 222`). Hermit never guesses one.

**Company numbers.** A company has no phone field of its own. Make a company
field with the key `phone` in [Settings](/settings#fields) and its numbers show
in the menu under the company's name.

**After the click**, the Log an interaction form on the page switches to an
outbound call, with the subject filled in ("Called +44 20 7946 0123") and the
call outcome and call type showing, and the cursor goes to the notes. Type
while you talk, pick the outcome when you hang up, and press save. Nothing is
logged until you do. With the QR code, use **Log this call** next to the
number; **Log a call without dialling** opens the same form.

**From a list.** The phone column of the Contacts table and of the contacts
on a company page holds the same numbers as links: a click calls, the way you
set under Device. With the QR code, the click opens that person's page with
the Call menu already open, since a table row has no room for a code. A call
you start from a list is logged on the person's page, as any other.

**Call from.** Register your own numbers in [Settings](/settings#calling) and
the menu shows which one you call from. With more than one, pick the one you
use now; the subject of the call you log then says which line it was
("Called ... from mobile"). Hermit does not set the caller ID: that is the
phone you dial on.

### "iPhone Calls Not Available" on a Mac

If FaceTime opens and macOS says **iPhone Calls Not Available**: "Your iPhone
is not configured to allow calls using this Mac", the Call link worked. The
message comes from macOS, not from Hermit: FaceTime could not use your iPhone
for the call. To fix it:

1. **On the iPhone**: open Settings > Apps > Phone > Calls on Other Devices,
   turn on **Allow Calls on Other Devices**, and turn on this Mac in the list
   under it. The wording can differ a little between iOS versions; on older
   ones it is under Settings > Phone.
2. **On the Mac**: open FaceTime > Settings and tick **Calls from iPhone**.

It only works at all when:

- the iPhone and the Mac are signed in to the same Apple Account;
- both are on the same Wi-Fi network (the Mac may be on Ethernet on that
  network);
- the iPhone is nearby (Apple says within about 10 metres) and has an active
  carrier plan;
- a Mac without a built-in microphone has a headset or microphone attached.

Apple's own steps are on [its support page about phone calls on a
Mac](https://support.apple.com/en-us/102405).

The way round it: switch **Device** in the Call menu to **My phone (QR code)**.
Your phone scans the code and calls from there, and none of the above is
needed.

## Save to phone

Press **Save to phone** on a contact page and point your phone's camera at the
code. Tap what the phone offers and save the new contact. Your phone does not
need to reach Hermit, and nothing is sent anywhere: the contact is in the code
on your screen.

- The code holds the contact's name, company, title, phone number, email and
  LinkedIn address, where on file. Notes, tasks, interactions and your own
  fields never go in it.
- A contact without a phone number can still be saved; the panel offers to add
  the number first.
- The phone keeps its own copy: a change you make in Hermit later does not
  reach it. To update it, scan the code again and, if your phone offers it, add
  the details to the contact you already have.
- Very long details (more than a couple of thousand characters) do not fit in
  one code; the panel says so.

## Keep in touch

The follow-up radar and the silent list are about deals. **Keep in touch**,
the last group of the [Today list](/help#today) on Home, is about everyone
else: people you have not spoken to in `keep_in_touch_days` days (default 180,
about six months) who are not in an open deal. Longest quiet first, one row
per company naming its people; **Show all** on Home lists every row, and
`hermitcrm keep-in-touch` (and the `keep_in_touch` tool for an AI client)
prints them too.

- **Last touch** is the latest interaction logged against that person, in
  either direction: an email, a message, a call or a meeting. Notes do not
  count, and neither does an interaction logged against the company with no
  person on it.
- **Left out**: people at a company in an open stage (prospect, engaged,
  discovery, offer, or whatever your open stages are), so the list holds
  customers, lost and disqualified deals and parked companies; anyone tagged
  `do-not-contact`, on the company or on the person; people you never had any
  interaction with; and the sample account.
- Logging anything with a person takes them off the list.
- Change the threshold in `config.toml` (`keep_in_touch_days = 90`), move
  or hide the section with `layout.toml` (`keep-in-touch`, see
  [Make it yours: layout](/help/adjust-layout)).

## Tasks

**Upcoming** on the contact page lists the tasks you owe this person, with
**Edit**, **Done**, **Delete** and a form to add one. A task you tick off moves
into their activity. Their tasks also show in the company's Upcoming, and when
one of them is the company's task due first, the Companies list and the board
call it the company's next step.

## Generate outreach

The **Generate outreach** button in the action row opens [Outreach](/help/outreach)
with this person ready to draft: channel, draft type, signal, a language, a box
to add a note, and the notes the draft will be written from. Nothing runs
until you press **Generate**. When the person already has an open draft, the
button says **Open outreach draft** and goes to its card.

The no-AI **Message drafts** box that used to sit here is gone; its signal,
language picker and note box moved to that panel, and what you write there is
kept as notes. The contact's **draft language** (set on the contact, say for a
German speaker at a Dutch company) is where the panel starts, else the language
of the company's country. The wording of reply and follow-up templates lives in
the package's `default_messages.toml`; a `messages.toml` in the data folder
overrides any part of it, and `MESSAGING.md` there is your playbook.

Related: [Companies](/help/companies), [Interactions](/help/interactions), [Messages](/help/messages), [Merge](/help/merge)
