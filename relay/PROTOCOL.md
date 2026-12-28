# The open-tracking relay

Hermit CRM can count, roughly, how often a sequence's email was opened. It is off
by default, and it is only for contacts where you are allowed to do it: in the EU
a tracking pixel needs the recipient's consent (ePrivacy Directive, article
5(3)). Read `hermitcrm help sending` ("Open tracking") before you turn it on.

Hermit listens on your own computer only, so it cannot see a mail being opened.
A small relay that you host does that: the mail carries a 1x1 image from the
relay, the relay notes that it was fetched, and Hermit asks the relay for those
notes every 15 minutes. This folder holds one relay you can use (a Cloudflare
Worker, `worker.mjs`) and the two endpoints any other small server must answer to
do the same job. The Hermit CRM project hosts no relay, and nothing here is
deployed, paid for or run by the project.

## The two endpoints

Host the relay on a subdomain of your sending domain, for example
`https://t.example.com` for mail sent from `sam@example.com`. Plain `http` is
refused, except on `localhost`.

### `GET /o/<token>.gif`

`<token>` is 32 lowercase hexadecimal characters: a random 128-bit value Hermit
writes on the outreach item when the mail is queued. It names no person and no
address.

- Answer `200` with a 1x1 GIF, `Content-Type: image/gif`,
  `Cache-Control: no-store`, and no cookie.
- Store one event: `{"token": "<token>", "time": "YYYY-MM-DDTHH:MM", "class":
  "<class>"}`, the time in UTC to the minute. The same token, minute and class
  twice is one event.
- `class` is the only thing kept about the request:
  - `apple-proxy`: Apple Mail Privacy Protection, which fetches every image of a
    mail through Apple's servers whether or not anyone reads it, sometimes hours
    later. The reference relay tells it by the network (Apple's AS714, which
    Cloudflare passes to the Worker without the address) or by a user agent of
    exactly `Mozilla/5.0`.
  - `google-proxy`: Gmail's image proxy (`GoogleImageProxy` in the user agent).
    Gmail fetches the image when the mail is shown, so it can be a person.
  - `other`: anything else.
- Store no IP address and no user agent, and keep no log of them.
- Delete events after 90 days.
- Any other path, or a token that is not 32 lowercase hex characters: `404`, and
  nothing is stored.

### `GET /events?after=<minute>`

With the header `Authorization: Bearer <secret>`. Without it, or with a wrong
secret: `401`. Compare the secret in constant time.

`after` is empty (the first call) or a minute, `YYYY-MM-DDTHH:MM` in UTC. The answer
is JSON:

```json
{"events": [{"token": "0123456789abcdef0123456789abcdef", "time": "2026-12-14T08:00",
             "class": "other"}],
 "cursor": "2026-12-14T10:25",
 "now": "2026-12-14T10:30"}
```

- `events`: the events with a time after `after`, oldest first, at most 1000, and
  only those at least 5 minutes old (a margin for a store that takes a moment to
  show a write; it rarely loses one). A minute is never split between two answers.
- `cursor`: what Hermit sends as `after` next time.
- `now`: the relay's clock, to the minute in UTC. Hermit warns when it differs
  from your computer's by more than 2 minutes.

Hermit keeps the cursor per relay. Sending an older cursor again only repeats
events; Hermit counts an event for a mail only when it is newer than the last open
it counted, so a repeat is never counted twice.

## What Hermit does with the events

Events for a token that is on no outreach item are dropped. An `apple-proxy`
event never counts, and neither does one less than a full 3 minutes after the
mail was sent (a mail server's scanner): both are minutes, so the event's minute
must be later than the send's minute plus 3. What is left is written on the outreach item:
`opens` (the count), `opened` (the first) and `open_last` (the latest). Opens are
shown, never acted on: they do not stop, branch or release anything in a
sequence. Your own views of the mail in your Sent folder, and a quoted reply that
shows the image, count as opens too: the numbers are a rough sign, not a fact.

## Deploying the reference relay (your own steps, your own account)

Cloudflare hosts the Worker, so Cloudflare sees each request's IP address and
user agent the way any web host does; the Worker reads the user agent only to
pick the class (with the network number, to tell Apple's proxy), never the IP,
and stores neither, and
`wrangler.toml` turns Cloudflare's Worker logs off. The route
`t.<your domain>/*` needs that domain's DNS on Cloudflare.

1. Install Node.js and Cloudflare's `wrangler`, and sign in to your own account
   (`wrangler login`).
2. In this folder: `wrangler kv namespace create EVENTS`, and put the id it prints
   in `wrangler.toml`. Put your domain in the `routes` line.
3. Make a long random secret (`python3 -c "import secrets; print(secrets.token_hex(32))"`)
   and give it to the Worker: `wrangler secret put RELAY_SECRET`.
4. `wrangler deploy`.
5. In Hermit, Settings > Sending > Open tracking: tick that you understand, add
   the relay for your sending domain (`example.com` → `https://t.example.com`),
   paste the same secret, and switch it on. Then set `track_opens = true` on the
   sequences that may track.

To stop: switch it off in Hermit (no request is made from then on) and remove the
Worker (`wrangler delete`).

## Tests

`node --test relay/worker.test.mjs` runs the Worker's tests with Node's own test
runner and a fake store in memory: no network and no account.
