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

// The reference relay's tests: `node --test relay/`. No network, no account: the
// KV namespace is a fake in memory that records every write.

import assert from "node:assert/strict";
import { test } from "node:test";

import worker, { classify, handle, sameSecret } from "./worker.mjs";

const TOKEN = "0123456789abcdef0123456789abcdef";
const OTHER = "fedcba9876543210fedcba9876543210";
const SECRET = "a-fictional-relay-secret";
const NOW = new Date("2026-12-14T10:30:00Z");
const BASE = "https://t.example.com";

class FakeKV {
  constructor() {
    this.data = new Map();
    this.puts = [];
    this.pageSize = 1000;
  }

  async put(key, value, options) {
    this.puts.push({ key, value, options });
    this.data.set(key, value);
  }

  async get(key) {
    return this.data.has(key) ? this.data.get(key) : null;
  }

  async list({ prefix = "", cursor } = {}) {
    const names = [...this.data.keys()].filter((k) => k.startsWith(prefix)).sort();
    const from = cursor ? Number(cursor) : 0;
    const page = names.slice(from, from + this.pageSize);
    const done = from + this.pageSize >= names.length;
    return { keys: page.map((name) => ({ name })), list_complete: done,
             cursor: done ? undefined : String(from + this.pageSize) };
  }
}

// Headers that record which names were read, to prove the IP is never looked at.
function headers(values) {
  const real = new Headers(values);
  const read = [];
  return {
    read,
    get(name) {
      read.push(name.toLowerCase());
      return real.get(name);
    },
  };
}

function request(path, { agent = "Mozilla/5.0 (Macintosh) AppleWebKit/605.1.15", asn = 3320,
                         auth = "", method = "GET", ip = "203.0.113.7" } = {}) {
  const values = { "User-Agent": agent, "CF-Connecting-IP": ip, "X-Forwarded-For": ip };
  if (auth) values.Authorization = auth;
  return { method, url: BASE + path, headers: headers(values), cf: { asn, country: "US" } };
}

function env(kv = new FakeKV()) {
  return { EVENTS: kv, RELAY_SECRET: SECRET };
}

async function open(e, token = TOKEN, options = {}, now = NOW) {
  return handle(request(`/o/${token}.gif`, options), e, now);
}

async function pull(e, after = "", now = NOW, auth = `Bearer ${SECRET}`) {
  const response = await handle(request(`/events?after=${after}`, { auth }), e, now);
  return { status: response.status, body: response.status === 200 ? await response.json() : null };
}

test("the pixel is a 1x1 GIF, never cached, with no cookie", async () => {
  const response = await open(env());
  assert.equal(response.status, 200);
  assert.equal(response.headers.get("Content-Type"), "image/gif");
  assert.equal(response.headers.get("Cache-Control"), "no-store");
  assert.equal(response.headers.get("Set-Cookie"), null);
  const bytes = new Uint8Array(await response.arrayBuffer());
  assert.equal(bytes.length, 43);
  assert.equal(new TextDecoder().decode(bytes.slice(0, 6)), "GIF89a");
  assert.deepEqual([...bytes.slice(6, 10)], [1, 0, 1, 0]);      // width 1, height 1
});

test("a store that refuses the write still answers the GIF", async () => {
  const kv = new FakeKV();
  kv.put = async () => { throw new Error("KV PUT failed: 429 Too Many Requests"); };
  const response = await open(env(kv));
  assert.equal(response.status, 200);
  assert.equal(response.headers.get("Content-Type"), "image/gif");
  assert.equal(new Uint8Array(await response.arrayBuffer()).length, 43);
});

test("test_the_relay_stores_no_ip_and_no_user_agent", async () => {
  const kv = new FakeKV();
  const req = request(`/o/${TOKEN}.gif`, { agent: "Mozilla/5.0 (Windows NT 10.0) Thunderbird/128",
                                           ip: "198.51.100.23" });
  await handle(req, env(kv), NOW);
  assert.equal(kv.puts.length, 1);
  const [{ key, value, options }] = kv.puts;
  const stored = JSON.parse(value);
  assert.deepEqual(Object.keys(stored).sort(), ["class", "time", "token"]);
  assert.deepEqual(stored, { token: TOKEN, time: "2026-12-14T10:30", class: "other" });
  assert.equal(key, `e:2026-12-14T10:30:${TOKEN}:other`);
  assert.equal(options.expirationTtl, 90 * 24 * 60 * 60);
  for (const text of [key, value, JSON.stringify(options)]) {
    assert.ok(!text.includes("198.51.100.23"));
    assert.ok(!text.includes("Thunderbird"));
    assert.ok(!text.includes("Mozilla"));
  }
  assert.ok(!req.headers.read.includes("cf-connecting-ip"));
  assert.ok(!req.headers.read.includes("x-forwarded-for"));
});

test("Apple's proxy is told by its network or its bare user agent, Google's by name", async () => {
  const of = (agent, asn) => classify(request("/", { agent, asn }));
  assert.equal(of("Mozilla/5.0 (Macintosh) AppleWebKit/605.1.15", 714), "apple-proxy");
  assert.equal(of("Mozilla/5.0", 15169), "apple-proxy");
  assert.equal(of("Mozilla/5.0 (Windows NT 5.1; rv:11.0) Gecko Firefox/11.0 (via ggpht.com GoogleImageProxy)", 15169),
               "google-proxy");
  assert.equal(of("Mozilla/5.0 (iPhone) Mobile/15E148", 3320), "other");
  const kv = new FakeKV();
  await open(env(kv), TOKEN, { agent: "Mozilla/5.0", asn: 714 });
  assert.equal(JSON.parse(kv.puts[0].value).class, "apple-proxy");
});

test("an unknown path, a bad token or another method stores nothing", async () => {
  const kv = new FakeKV();
  const e = env(kv);
  for (const path of ["/", "/o/", `/o/${TOKEN}.png`, `/o/${TOKEN.toUpperCase()}.gif`,
                      `/o/${TOKEN}0.gif`, "/o/not-a-token.gif", `/x/${TOKEN}.gif`,
                      `/o/${TOKEN}.gif/more`]) {
    const response = await handle(request(path), e, NOW);
    assert.equal(response.status, 404, path);
  }
  const posted = await handle(request(`/o/${TOKEN}.gif`, { method: "POST" }), e, NOW);
  assert.equal(posted.status, 404);
  assert.equal(kv.puts.length, 0);
});

test("the same open twice in one minute is one event", async () => {
  const kv = new FakeKV();
  await open(env(kv));
  await open(env(kv));
  assert.equal(kv.data.size, 1);
});

test("/events needs the secret", async () => {
  const e = env();
  await open(e, TOKEN, {}, new Date("2026-12-14T10:00:00Z"));
  assert.equal((await pull(e, "", NOW, "")).status, 401);
  assert.equal((await pull(e, "", NOW, "Bearer wrong")).status, 401);
  assert.equal((await pull(e, "", NOW, SECRET)).status, 401);          // no "Bearer "
  assert.equal((await pull(e, "", NOW, `Bearer ${SECRET}x`)).status, 401);
  assert.equal((await pull({ EVENTS: e.EVENTS }, "", NOW)).status, 401);   // no secret set
  const ok = await pull(e);
  assert.equal(ok.status, 200);
  assert.deepEqual(ok.body.events, [{ token: TOKEN, time: "2026-12-14T10:00", class: "other" }]);
});

test("the secret compare is exact", () => {
  assert.ok(sameSecret(SECRET, SECRET));
  assert.ok(!sameSecret("", SECRET));
  assert.ok(!sameSecret(SECRET.slice(0, -1), SECRET));
  assert.ok(!sameSecret(SECRET + "x", SECRET));
  assert.ok(!sameSecret("", ""));
});

test("events come oldest first, only once settled, with the cursor and the relay's clock", async () => {
  const e = env();
  await open(e, OTHER, {}, new Date("2026-12-13T23:59:00Z"));
  await open(e, TOKEN, {}, new Date("2026-12-14T08:00:00Z"));
  await open(e, TOKEN, { agent: "Mozilla/5.0" }, new Date("2026-12-14T08:00:00Z"));
  await open(e, TOKEN, {}, new Date("2026-12-14T10:28:00Z"));          // 2 minutes old
  const first = await pull(e);
  assert.deepEqual(first.body.events.map((x) => [x.time, x.token, x.class]), [
    ["2026-12-13T23:59", OTHER, "other"],
    ["2026-12-14T08:00", TOKEN, "apple-proxy"],
    ["2026-12-14T08:00", TOKEN, "other"],
  ]);
  assert.equal(first.body.cursor, "2026-12-14T10:25");
  assert.equal(first.body.now, "2026-12-14T10:30");
  const later = await pull(e, first.body.cursor, new Date("2026-12-14T10:40:00Z"));
  assert.deepEqual(later.body.events.map((x) => x.time), ["2026-12-14T10:28"]);
  const again = await pull(e, later.body.cursor, new Date("2026-12-14T10:41:00Z"));
  assert.deepEqual(again.body.events, []);
  assert.equal(again.body.cursor, "2026-12-14T10:36");
});

test("a bad cursor is refused", async () => {
  const response = await pull(env(), "yesterday");
  assert.equal(response.status, 400);
});

test("paging: at most 1000 events, and never half a minute", async () => {
  const kv = new FakeKV();
  kv.pageSize = 250;                                   // the list pages too
  const e = env(kv);
  const hex = (n) => n.toString(16).padStart(32, "0");
  for (let n = 0; n < 1200; n++) {
    const minute = new Date(Date.UTC(2026, 11, 14, 6, 0) + Math.floor(n / 7) * 60000);
    await open(e, hex(n), {}, minute);
  }
  const first = await pull(e);
  assert.ok(first.body.events.length <= 1000 && first.body.events.length > 990);
  const last = first.body.cursor;
  assert.equal(first.body.events.at(-1).time, last);
  const second = await pull(e, last);
  assert.ok(second.body.events.every((x) => x.time > last));
  assert.equal(first.body.events.length + second.body.events.length, 1200);
  const tokens = new Set([...first.body.events, ...second.body.events].map((x) => x.token));
  assert.equal(tokens.size, 1200);
});

test("the default export answers through handle", async () => {
  const kv = new FakeKV();
  const response = await worker.fetch(request(`/o/${TOKEN}.gif`), env(kv));
  assert.equal(response.status, 200);
  assert.equal(kv.puts.length, 1);
});
