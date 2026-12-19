import { assert, assertEquals } from "jsr:@std/assert@1";
import { CONTENT_READ } from "./constants.ts";
import { type Article, contentRead, type ContentDeps, sameSecret } from "./content_read.ts";

const TOKEN = `scr_${"ab".repeat(32)}`;
const ENDPOINT = "https://example.supabase.co/functions/v1/content-read";
const ID = "11111111-1111-4111-8111-111111111111";

const article = (overrides: Partial<Article> = {}): Article => ({
  link_id: ID, url: "https://example.com/a", title: "A", created_at: "2026-12-01T00:00:00Z", lang: "en", text: "Body.",
  ...overrides,
});

function reader(overrides: Partial<ContentDeps> = {}) {
  const calls: unknown[][] = [];
  const handler = contentRead({
    token: () => Promise.resolve(TOKEN),
    search: (q, limit) => (calls.push(["search", q, limit]), Promise.resolve([{ ...article(), rank: 0.5 }])),
    byIds: (ids) => (calls.push(["byIds", ids]), Promise.resolve(ids.map((link_id) => article({ link_id })))),
    ...overrides,
  });
  return { handler, calls };
}

const post = (body: unknown, token: string | null = TOKEN, method = "POST") =>
  new Request(ENDPOINT, {
    method,
    headers: { ...(token ? { authorization: `Bearer ${token}` } : {}), "content-type": "application/json" },
    body: method === "POST" ? (typeof body === "string" ? body : JSON.stringify(body)) : undefined,
  });

Deno.test("a search returns the best-matching articles", async () => {
  const { handler, calls } = reader();
  const res = await handler(post({ q: "tariff retaliation", limit: 3 }));
  assertEquals(res.status, 200);
  const body = await res.json();
  assertEquals(body.count, 1);
  assertEquals(body.articles[0].rank, 0.5);
  assertEquals(calls, [["search", "tariff retaliation", 3]]);
});

Deno.test("a search without a limit takes the default", async () => {
  const { handler, calls } = reader();
  await handler(post({ q: "tariffs" }));
  assertEquals(calls, [["search", "tariffs", CONTENT_READ.DEFAULT_RESULTS]]);
});

Deno.test("link ids return those articles, each asked once", async () => {
  const { handler, calls } = reader();
  const res = await handler(post({ link_ids: [ID, ID] }));
  assertEquals(res.status, 200);
  assertEquals(calls, [["byIds", [ID]]]);
});

Deno.test("text is cut at the cap", async () => {
  const { handler } = reader({ byIds: () => Promise.resolve([article({ text: "x".repeat(CONTENT_READ.MAX_TEXT_CHARS + 10) })]) });
  const body = await (await handler(post({ link_ids: [ID] }))).json();
  assertEquals(body.articles[0].text.length, CONTENT_READ.MAX_TEXT_CHARS);
});

Deno.test("no token, a wrong one or a different shape is refused before any read", async () => {
  for (const token of [null, `scr_${"cd".repeat(32)}`, `${TOKEN}x`, "a b"]) {
    const { handler, calls } = reader();
    assertEquals((await handler(post({ q: "x" }, token))).status, 401);
    assertEquals(calls, []);
  }
});

Deno.test("only POST", async () => {
  const { handler } = reader();
  assertEquals((await handler(post(null, TOKEN, "GET"))).status, 405);
});

Deno.test("bad requests are refused with why", async () => {
  const cases: [unknown, number][] = [
    ["{not json", 400],
    [{}, 422],
    [{ q: "x", link_ids: [ID] }, 422],
    [{ q: "   " }, 422],
    [{ q: "x".repeat(CONTENT_READ.MAX_QUERY_LENGTH + 1) }, 422],
    [{ q: "x", limit: CONTENT_READ.MAX_RESULTS + 1 }, 422],
    [{ link_ids: [] }, 422],
    [{ link_ids: ["not-a-uuid"] }, 422],
    [{ link_ids: Array(CONTENT_READ.MAX_LINK_IDS + 1).fill(ID) }, 422],
  ];
  for (const [body, status] of cases) {
    const { handler, calls } = reader();
    assertEquals((await handler(post(body))).status, status, JSON.stringify(body).slice(0, 60));
    assertEquals(calls, []);
  }
});

Deno.test("a body over the cap is refused", async () => {
  const { handler } = reader();
  assertEquals((await handler(post({ q: "x", pad: "y".repeat(CONTENT_READ.MAX_BODY_BYTES) }))).status, 413);
});

Deno.test("a failing read answers 500 without its detail", async () => {
  const { handler } = reader({ search: () => Promise.reject(new Error("relation secret_table does not exist")) });
  const res = await handler(post({ q: "x" }));
  assertEquals(res.status, 500);
  assert(!(await res.text()).includes("secret_table"));
});

Deno.test("sameSecret compares whole strings", () => {
  assert(sameSecret("abc", "abc"));
  assert(!sameSecret("abc", "abd"));
  assert(!sameSecret("abc", "abcd"));
  assert(!sameSecret("", "a"));
});
