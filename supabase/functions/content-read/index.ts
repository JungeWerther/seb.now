import "jsr:@supabase/functions-js@2/edge-runtime.d.ts";
import { serviceClient, vaultSecret } from "../_shared/clients.ts";
import { CONTENT_READ } from "../_shared/constants.ts";
import { type Article, contentRead } from "../_shared/content_read.ts";

// Article text for the Bend project (the chain is _shared/content_read.ts).
// Deployed with verify_jwt off: the caller holds no Supabase session but the
// one token in Vault as CONTENT_READ.TOKEN_SECRET, which nothing else accepts.
// The reads are two fixed functions, content_search and content_by_ids,
// whose execute only service_role has; nothing here writes.
//
// POST {"q": "…", "limit": 10} | {"link_ids": ["…"]} → 200 {"count", "articles"}

const rpc = async (name: string, args: Record<string, unknown>): Promise<Article[]> => {
  const { data, error } = await serviceClient().rpc(name, args);
  if (error) throw error;
  return data as Article[];
};

Deno.serve(contentRead({
  token: () => vaultSecret(CONTENT_READ.TOKEN_SECRET),
  search: (q, limit) => rpc("content_search", { q, max_results: limit }),
  byIds: (ids) => rpc("content_by_ids", { ids }),
}));
