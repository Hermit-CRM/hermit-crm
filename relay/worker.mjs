// Copyright 2026 Gijs Bos
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

// The reference open-tracking relay of Hermit CRM: a Cloudflare Worker (module
// syntax) that you deploy on your own account, on a subdomain of your sending
// domain (t.example.com). Hermit itself listens on localhost only, so it cannot
// see a mail being opened; this relay records it and Hermit asks for the events.
// See PROTOCOL.md: the two endpoints, what is stored and what is not.
//
// Bindings: a KV namespace `EVENTS` and a secret `RELAY_SECRET`.
//
//   GET /o/<token>.gif         a 1x1 GIF; stores {token, time, class}
//   GET /events?after=<minute> Authorization: Bearer <RELAY_SECRET>
//
// Stored per open, and nothing else: the token (random, it names no person),
// the minute in UTC and a class worked out from the request. The IP address is
// never read, and the user agent is read only to pick the class; neither is
// stored or logged.

const TOKEN = /^\/o\/([0-9a-f]{32})\.gif$/;
const MINUTE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/;
const TTL_SECONDS = 90 * 24 * 60 * 60;    // events are deleted after 90 days
const KEEP_DAYS = 90;
const SETTLE_MINUTES = 5;    // KV takes a while to show a write everywhere
const MAX_EVENTS = 1000;
const CLASSES = ["apple-proxy", "google-proxy", "other"];
// Apple's network (AS714): Mail Privacy Protection fetches every image of a mail
// through Apple's proxies, whether or not a person ever reads it. Cloudflare
// tells the Worker the network (`request.cf.asn`), so the IP address itself is
// never read. Those proxies also send a user agent of exactly "Mozilla/5.0".
const APPLE_ASN = 714;
const APPLE_AGENT = "Mozilla/5.0";

// The smallest transparent GIF (43 bytes).
const GIF = new Uint8Array([
  0x47, 0x49, 0x46, 0x38, 0x39, 0x61, 0x01, 0x00, 0x01, 0x00, 0x80, 0x00, 0x00, 0x00,
  0x00, 0x00, 0xff, 0xff, 0xff, 0x21, 0xf9, 0x04, 0x01, 0x00, 0x00, 0x00, 0x00, 0x2c,
  0x00, 0x00, 0x00, 0x00, 0x01, 0x00, 0x01, 0x00, 0x00, 0x02, 0x02, 0x44, 0x01, 0x00,
  0x3b,
]);

export function minuteOf(date) {
  return date.toISOString().slice(0, 16);
}

// Mail Privacy Protection can fetch the image hours after the mail arrived, so a
// rule on minutes cannot catch it: the class does. Hermit never counts an
// `apple-proxy` open as a person reading the mail.
export function classify(request) {
  const asn = request.cf ? request.cf.asn : undefined;
  const agent = request.headers.get("User-Agent") || "";
  if (asn === APPLE_ASN || agent === APPLE_AGENT) return "apple-proxy";
  if (agent.includes("GoogleImageProxy")) return "google-proxy";
  return "other";
}

// Compares every byte whatever the first difference, so the time an answer takes
// says nothing about how much of a guessed secret was right.
export function sameSecret(given, secret) {
  if (!secret) return false;
  const a = new TextEncoder().encode(given || "");
  const b = new TextEncoder().encode(secret);
  const n = Math.max(a.length, b.length);
  let diff = a.length ^ b.length;
  for (let i = 0; i < n; i++) diff |= (a[i] ?? 0) ^ (b[i] ?? 0);
  return diff === 0;
}

function notFound() {
  return new Response("not found", {
    status: 404, headers: { "Content-Type": "text/plain", "Cache-Control": "no-store" },
  });
}

function json(status, body) {
  return new Response(JSON.stringify(body), {
    status, headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
  });
}

async function pixel(token, request, env, now) {
  const kind = classify(request);
  const time = minuteOf(now);
  // A second open in the same minute of the same class writes the same key: it
  // overwrites itself, so it is one event. A write the store refuses (a daily
  // limit, two writes to one key within a second) loses that event, never the
  // image: the GIF is always answered.
  try {
    await env.EVENTS.put(`e:${time}:${token}:${kind}`,
                         JSON.stringify({ token, time, class: kind }),
                         { expirationTtl: TTL_SECONDS });
  } catch {
    // nothing to do: the event is lost, the open still shows the image
  }
  return new Response(GIF, {
    status: 200,
    headers: { "Content-Type": "image/gif", "Cache-Control": "no-store",
               "Content-Length": String(GIF.length) },
  });
}

function eventOf(name) {
  // e:<YYYY-MM-DDTHH:MM>:<token>:<class>; the minute holds one ":" itself.
  const m = /^e:(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}):([0-9a-f]{32}):([a-z-]+)$/.exec(name);
  if (!m || !CLASSES.includes(m[3])) return null;
  return { token: m[2], time: m[1], class: m[3] };
}

function days(from, to) {
  const out = [];
  const day = new Date(`${from.slice(0, 10)}T00:00:00Z`);
  const last = to.slice(0, 10);
  while (day.toISOString().slice(0, 10) <= last) {
    out.push(day.toISOString().slice(0, 10));
    day.setUTCDate(day.getUTCDate() + 1);
  }
  return out;
}

async function events(url, request, env, now) {
  const auth = request.headers.get("Authorization") || "";
  const given = auth.startsWith("Bearer ") ? auth.slice(7) : "";
  if (!sameSecret(given, env.RELAY_SECRET)) return json(401, { error: "unauthorized" });
  const after = url.searchParams.get("after") || "";
  if (after && !MINUTE.test(after)) return json(400, { error: "after is a UTC minute, YYYY-MM-DDTHH:MM" });
  const limit = minuteOf(new Date(now.getTime() - SETTLE_MINUTES * 60 * 1000));
  const oldest = minuteOf(new Date(now.getTime() - KEEP_DAYS * 24 * 60 * 60 * 1000));
  const start = after && after > oldest ? after : oldest;
  const found = [];
  for (const day of days(start, limit)) {
    let cursor;
    do {
      const page = await env.EVENTS.list({ prefix: `e:${day}`, cursor });
      for (const key of page.keys) {
        const event = eventOf(key.name);
        if (event && event.time > after && event.time <= limit) found.push(event);
      }
      cursor = page.list_complete ? undefined : page.cursor;
    } while (cursor);
    if (found.length > MAX_EVENTS) break;     // enough for one answer
  }
  found.sort((a, b) => (a.time < b.time ? -1 : a.time > b.time ? 1 : 0));
  let out = found;
  let next = limit > after ? limit : after;
  if (found.length > MAX_EVENTS) {
    // Never split a minute between two answers: the cursor is a minute.
    out = found.slice(0, MAX_EVENTS);
    const lastMinute = out[out.length - 1].time;
    if (found[MAX_EVENTS].time === lastMinute) {
      const whole = out.filter((e) => e.time < lastMinute);
      out = whole.length ? whole : found.filter((e) => e.time <= lastMinute);
    }
    next = out[out.length - 1].time;
  }
  return json(200, { events: out, cursor: next, now: minuteOf(now) });
}

export async function handle(request, env, now = new Date()) {
  if (request.method !== "GET") return notFound();
  const url = new URL(request.url);
  const m = TOKEN.exec(url.pathname);
  if (m) return pixel(m[1], request, env, now);
  if (url.pathname === "/events") return events(url, request, env, now);
  return notFound();
}

export default {
  async fetch(request, env) {
    return handle(request, env);
  },
};
