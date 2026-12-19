// The content-read handler: the Bend project (a separate, private Supabase
// project) reads seb.now's article text here to find evidence for its claims.
// It never holds seb.now's service_role key; it holds one token that only this
// endpoint accepts, and this endpoint only reads.
//
//   500 guard → only POST → the token → body under the cap → JSON → the request
//
// A request is one of two shapes, told apart by its field:
//
//   {"q": "tariff retaliation", "limit": 10} → the best-matching articles
//   {"link_ids": ["…", …]}                   → those articles
//
// Either way each article comes back as {link_id, url, title, created_at,
// lang, text[, rank]}, its text cut at MAX_TEXT_CHARS. The effects (the token
// and the two reads) are injected, so the whole chain is tested without a
// database (content_read_test.ts).

import { array, integer, InvalidArgs, object, string, uuid } from "./args.ts";
import { CONTENT_READ } from "./constants.ts";
import { type Handler, type Middleware, only, stack } from "./follow_intake.ts";

export interface Article {
  link_id: string;
  url: string;
  title: string | null;
  created_at: string;
  lang: string | null;
  text: string;
  rank?: number;
}

export interface ContentDeps {
  // The token this endpoint accepts (Vault: CONTENT_READ.TOKEN_SECRET).
  token: () => Promise<string>;
  search: (q: string, limit: number) => Promise<Article[]>;
  byIds: (ids: string[]) => Promise<Article[]>;
}

const BEARER = /^Bearer\s+(\S{1,200})$/;

const answer = (status: number, body: Record<string, unknown>): Response =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

// Equal strings, compared in time that doesn't depend on where they differ.
export function sameSecret(a: string, b: string): boolean {
  const [x, y] = [new TextEncoder().encode(a), new TextEncoder().encode(b)];
  let diff = x.length ^ y.length;
  for (let i = 0; i < Math.max(x.length, y.length); i++) diff |= (x[i] ?? 0) ^ (y[i] ?? 0);
  return diff === 0;
}

export const guarded: Middleware = (next) => async (req) => {
  try {
    return await next(req);
  } catch (error) {
    console.error("content-read", error);
    return answer(500, { error: "could not read" });
  }
};

export const authorized = (token: ContentDeps["token"]): Middleware => (next) => async (req) => {
  const given = req.headers.get("authorization")?.match(BEARER)?.[1];
  return given && sameSecret(given, await token()) ? next(req) : answer(401, { error: "unauthorized" });
};

// The body read once and refused past `maxBytes`, then parsed as JSON.
export const json = (maxBytes: number, handle: (body: unknown) => Promise<Response>): Handler => async (req) => {
  const bytes = new Uint8Array(await req.arrayBuffer());
  if (bytes.length > maxBytes) return answer(413, { error: "too large" });
  try {
    return await handle(JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes)));
  } catch (error) {
    if (error instanceof InvalidArgs) return answer(422, { error: error.message });
    if (error instanceof SyntaxError || error instanceof TypeError) return answer(400, { error: "not JSON" });
    throw error;
  }
};

const searchArgs = object({
  q: string({ maxLength: CONTENT_READ.MAX_QUERY_LENGTH }),
  limit: integer({ minimum: 1, maximum: CONTENT_READ.MAX_RESULTS, default: CONTENT_READ.DEFAULT_RESULTS }),
});
const idsArgs = object({
  link_ids: array(uuid(), { minItems: 1, maxItems: CONTENT_READ.MAX_LINK_IDS }),
});

const cut = (a: Article): Article => ({ ...a, text: a.text.slice(0, CONTENT_READ.MAX_TEXT_CHARS) });

type Kind = "q" | "link_ids";

// What each request shape reads.
const readByKind = (deps: ContentDeps): Record<Kind, (body: unknown) => Promise<Article[]>> => ({
  q: (body) => {
    const { q, limit } = searchArgs.parse(body, "");
    return deps.search(q, limit);
  },
  link_ids: (body) => deps.byIds([...new Set(idsArgs.parse(body, "").link_ids)]),
});

// The one field of `kinds` the body gives, which says what it asks for.
const kindOf = (kinds: Kind[], body: unknown): Kind => {
  const record = (typeof body === "object" && body !== null ? body : {}) as Record<string, unknown>;
  const given = kinds.filter((k) => record[k] != null);
  if (given.length !== 1) throw new InvalidArgs("give q (a search) or link_ids, not both");
  return given[0];
};

export function contentRead(deps: ContentDeps): Handler {
  const read = readByKind(deps);
  const kinds = Object.keys(read) as Kind[];
  const handle = async (body: unknown) => {
    const articles = (await read[kindOf(kinds, body)](body)).map(cut);
    return answer(200, { count: articles.length, articles });
  };
  return stack(guarded, only("POST"), authorized(deps.token))(json(CONTENT_READ.MAX_BODY_BYTES, handle));
}
