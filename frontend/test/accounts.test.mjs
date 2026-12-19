// Runs the compiled accounts.js after prelude.js, as the page does, with a
// stand-in for supabase-js and sessionStorage.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const read = (name) => readFileSync(new URL(`../../src/seb_now/templates/${name}`, import.meta.url), "utf8");
const { handleSuggestion, startSignIn, finishSignIn, offersSignIn } = vm.runInNewContext(
  `${read("prelude.js")}\n${read("accounts.js")}\n;({ handleSuggestion, startSignIn, finishSignIn, offersSignIn })`,
  { URLSearchParams: globalThis.URLSearchParams },
);

const plain = (x) => JSON.parse(JSON.stringify(x));
const RETURN_TO = "https://openfeed.dev/";
const ANON = { access_token: "anon-token", user: { is_anonymous: true, user_metadata: {} } };
const ACCOUNT = { access_token: "account-token", user: { is_anonymous: false, user_metadata: { user_name: "Seb-Wiechers" } } };
const HERE = { hash: "", search: "" };

function storeOf(entries = {}) {
  const map = new Map(Object.entries(entries));
  return { getItem: (k) => map.get(k) ?? null, setItem: (k, v) => map.set(k, v), removeItem: (k) => map.delete(k), map };
}

// Records every call; answers with the session and errors given.
function clientOf({ session = ANON, linkError = null, oauthError = null, mergeError = null } = {}) {
  const calls = [];
  return {
    calls,
    auth: {
      getSession: async () => ({ data: { session }, error: null }),
      linkIdentity: async (c) => { calls.push(["link", c]); return { error: linkError }; },
      signInWithOAuth: async (c) => { calls.push(["oauth", c]); return { error: oauthError }; },
    },
    functions: { invoke: async (name, o) => { calls.push(["invoke", name, o]); return { error: mergeError }; } },
  };
}

const deps = (client, store) => ({ client, store, returnTo: RETURN_TO });
const pendingIn = (store) => JSON.parse(store.map.get("seb-now-sign-in") ?? "null");

test("a GitHub login becomes a handle the database accepts", () => {
  assert.equal(handleSuggestion("Seb-Wiechers"), "seb_wiechers");
  assert.equal(handleSuggestion("--a..b--"), "a_b");
  assert.equal(handleSuggestion("___"), "");
  assert.equal(handleSuggestion("x".repeat(29) + "-yz"), "x".repeat(29));
  for (const login of ["Seb-Wiechers", "a".repeat(40), "Ünïcode-ÄÖ", "9lives"]) {
    const handle = handleSuggestion(login);
    assert.ok(handle === "" || /^[a-z0-9_]{1,30}$/.test(handle), login);
  }
});

test("sign-in is offered to an anonymous session on a site that opens accounts", () => {
  assert.equal(offersSignIn(true, ANON), true);
  assert.equal(offersSignIn(false, ANON), false);
  assert.equal(offersSignIn(true, ACCOUNT), false);
  assert.equal(offersSignIn(true, null), false);
});

test("starting links GitHub to this user and remembers the step", async () => {
  const client = clientOf();
  const store = storeOf();
  assert.deepEqual(plain(await startSignIn(deps(client, store))), { data: { redirecting: true }, error: null });
  assert.deepEqual(plain(client.calls), [["link", { provider: "github", options: { redirectTo: RETURN_TO } }]]);
  assert.deepEqual(pendingIn(store), { link: true });
});

test("a load with no sign-in under way does nothing", async () => {
  const client = clientOf();
  assert.deepEqual(plain(await finishSignIn(deps(client, storeOf()), HERE)), { data: { idle: true }, error: null });
  assert.deepEqual(client.calls, []);
});

test("back from a link: signed in, with the GitHub login as handle", async () => {
  const store = storeOf({ "seb-now-sign-in": JSON.stringify({ link: true }) });
  const result = await finishSignIn(deps(clientOf({ session: ACCOUNT }), store), HERE);
  assert.deepEqual(plain(result), { data: { signedIn: { handle: "seb_wiechers" } }, error: null });
  assert.equal(pendingIn(store), null);
});

test("GitHub already has a user: sign in to it, keeping the anonymous token to merge", async () => {
  for (const place of [
    { hash: "#error=server_error&error_code=identity_already_exists&error_description=x", search: "" },
    { hash: "", search: "?error_code=identity_already_exists" },
  ]) {
    const client = clientOf({ session: ANON });
    const store = storeOf({ "seb-now-sign-in": JSON.stringify({ link: true }) });
    const result = await finishSignIn(deps(client, store), place);
    assert.deepEqual(plain(result), { data: { redirecting: true }, error: null });
    assert.deepEqual(plain(client.calls), [["oauth", { provider: "github", options: { redirectTo: RETURN_TO } }]]);
    assert.deepEqual(pendingIn(store), { merge: "anon-token" });
  }
});

test("back from signing in to the account: the anonymous session is merged into it", async () => {
  const client = clientOf({ session: ACCOUNT });
  const store = storeOf({ "seb-now-sign-in": JSON.stringify({ merge: "anon-token" }) });
  const result = await finishSignIn(deps(client, store), HERE);
  assert.deepEqual(plain(result), { data: { signedIn: { handle: "seb_wiechers" } }, error: null });
  assert.deepEqual(plain(client.calls), [["invoke", "account-merge", { body: { anonymous_token: "anon-token" } }]]);
  assert.equal(pendingIn(store), null);
});

test("failures are reported, and nothing waits for the next load", async () => {
  const cases = {
    "GitHub refused": [{ link: true }, { hash: "#error_code=access_denied", search: "" }, {}],
    "refused while signing in to the account": [{ merge: "t" }, { hash: "#error_description=denied", search: "" }, {}],
    "the merge failed": [{ merge: "t" }, HERE, { session: ACCOUNT, mergeError: { message: "409" } }],
    "an unreadable step": ["not json", HERE, {}],
    "a merge step without a token": [{ merge: 1 }, HERE, {}],
    "back from a link still anonymous": [{ link: true }, HERE, { session: ANON }],
  };
  for (const [why, [pending, place, answers]] of Object.entries(cases)) {
    const store = storeOf({ "seb-now-sign-in": typeof pending === "string" ? pending : JSON.stringify(pending) });
    const result = await finishSignIn(deps(clientOf(answers), store), place);
    assert.equal(result.data, null, why);
    assert.ok(result.error, why);
    assert.equal(pendingIn(store), null, why);
  }
});

test("a redirect supabase-js can't start is an error, not a hang", async () => {
  const store = storeOf();
  const result = await startSignIn(deps(clientOf({ linkError: { message: "manual linking disabled" } }), store));
  assert.deepEqual(plain(result), { data: null, error: { message: "manual linking disabled" } });
  assert.equal(pendingIn(store), null);
});
