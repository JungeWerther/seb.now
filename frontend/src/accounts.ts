// Signing in with GitHub (SEB-106): an anonymous reader becomes a real account
// (20261029120000_accounts.sql) on the sites that open accounts, those with no
// owner (brand.ts's `accounts`). A script like the others (see README.md),
// inlined after the prelude.
//
// The first sign-in links GitHub to the reader's own anonymous user, so
// nothing moves. If that GitHub account already has a user (signed in on
// another device), Supabase refuses the link with `identity_already_exists`:
// the page then signs in to that user and folds this browser's anonymous
// session into it with `account-merge`. Each step is a redirect to GitHub and
// back, so what comes next waits in sessionStorage as a `PendingSignIn`.

const SIGN_IN_PROVIDER = "github";
const SIGN_IN_PENDING_KEY = "seb-now-sign-in";
const SIGN_IN_MERGE_FUNCTION = "account-merge";
const SIGN_IN_IDENTITY_TAKEN = "identity_already_exists";
const SIGN_IN_ERROR_CODE = "error_code";
const SIGN_IN_ERROR_DESCRIPTION = "error_description";
const SIGN_IN_NO_ERROR = "";
const SIGN_IN_URL_PART = /^[?#]/;
const SIGN_IN_BAD_PENDING = "sign-in state isn't readable";
const SIGN_IN_NO_SESSION = "no session to sign in from";
const SIGN_IN_REFUSED = "sign-in was refused";
const SIGN_IN_STILL_ANONYMOUS = "back from GitHub, but not signed in";

// GitHub's login, made a handle (profiles_handle_format: ^[a-z0-9_]{1,30}$).
const HANDLE_MAX_LENGTH = 30;
const HANDLE_NOT_ALLOWED = /[^a-z0-9_]+/g;
const HANDLE_EDGES = /^_+|_+$/g;
const HANDLE_JOIN = "_";
const HANDLE_NONE = "";

// What a GitHub user's metadata calls their login, most specific first.
const GITHUB_LOGIN_FIELDS = ["user_name", "preferred_username"] as const;

// The next step, waiting across a redirect: back from linking GitHub to this
// user, or back from signing in to the user GitHub already had, with the
// anonymous session's token to fold into it.
type PendingSignIn = { readonly link: true } | { readonly merge: string };

// What the page shows once back: signed in (with a handle to suggest), on the
// way to GitHub again, or why it failed. `idle`: no sign-in was under way.
// The error code Supabase sent the reader back with; "" for none.
type SignInError = string;

type SignInDone =
  | { readonly idle: true }
  | { readonly signedIn: { readonly handle: string } }
  | { readonly redirecting: true };

interface SignInUser { readonly is_anonymous?: boolean | null; readonly user_metadata?: Readonly<Record<string, unknown>> }
interface SignInSession { readonly access_token: string; readonly user: SignInUser }
interface SignInRedirect { readonly provider: string; readonly options: { readonly redirectTo: string } }

// The parts of supabase-js this uses, so tests can stand in for it.
interface SignInClient {
  readonly auth: {
    getSession(): Promise<{ data: { session: SignInSession | null }; error: Failure | null }>;
    linkIdentity(credentials: SignInRedirect): Promise<{ error: Failure | null }>;
    signInWithOAuth(credentials: SignInRedirect): Promise<{ error: Failure | null }>;
  };
  readonly functions: {
    invoke(name: string, options: { body: object }): Promise<{ error: Failure | null }>;
  };
}

// Where the next step waits: sessionStorage, which a redirect in the same tab keeps.
interface SignInStore {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
  removeItem(key: string): void;
}

interface SignInPlace { readonly hash: string; readonly search: string }

interface SignInDeps {
  readonly client: SignInClient;
  readonly store: SignInStore;
  // Where GitHub sends the reader back: the page they signed in from.
  readonly returnTo: string;
}

const SIGNIN_IDLE: SignInDone = { idle: true };
const SIGNIN_REDIRECTING: SignInDone = { redirecting: true };

// A GitHub login as a handle: lowercased, runs of other characters as one _,
// no _ at either end, at most 30 long. Empty when nothing is left.
const handleSuggestion = (login: string): string =>
  login.toLowerCase().replace(HANDLE_NOT_ALLOWED, HANDLE_JOIN).replace(HANDLE_EDGES, HANDLE_NONE)
    .slice(0, HANDLE_MAX_LENGTH).replace(HANDLE_EDGES, HANDLE_NONE);

// The handle a signed-in user's GitHub login suggests.
const suggestedHandle = (user: SignInUser): string =>
  handleSuggestion(GITHUB_LOGIN_FIELDS.map((field) => user.user_metadata?.[field])
    .find((v): v is string => typeof v === "string") ?? HANDLE_NONE);

// The error code Supabase sent the reader back with (in the fragment or the
// query), or "" when it sent none.
function redirectError(place: SignInPlace): SignInError {
  const params = [place.hash, place.search].map((part) => new URLSearchParams(part.replace(SIGN_IN_URL_PART, SIGN_IN_NO_ERROR)));
  const found = params.find((p) => p.has(SIGN_IN_ERROR_CODE) || p.has(SIGN_IN_ERROR_DESCRIPTION));
  return found?.get(SIGN_IN_ERROR_CODE) ?? found?.get(SIGN_IN_ERROR_DESCRIPTION) ?? SIGN_IN_NO_ERROR;
}

const providerRedirect = (deps: SignInDeps): SignInRedirect =>
  ({ provider: SIGN_IN_PROVIDER, options: { redirectTo: deps.returnTo } });

const remember = (deps: SignInDeps, pending: PendingSignIn): void => {
  deps.store.setItem(SIGN_IN_PENDING_KEY, JSON.stringify(pending));
};

// What waits in the store, taken out of it: one return per step.
function takePending(store: SignInStore): Result<PendingSignIn | null> {
  const raw = store.getItem(SIGN_IN_PENDING_KEY);
  store.removeItem(SIGN_IN_PENDING_KEY);
  return raw === null ? Result.ok(null) : pendingFrom(parsedJson(raw));
}

const parsedJson = (text: string): unknown => {
  try { return JSON.parse(text) as unknown; } catch { return null; }
};

// The stored value, if it is one of the steps (a token to merge is a string).
const PENDING_FIELDS = ["link", "merge"] as const;
type PendingStep = (typeof PENDING_FIELDS)[number];
const pendingFrom = (value: unknown): Result<PendingSignIn> =>
  typeof value === "object" && value !== null && PENDING_FIELDS.some((field) => field in value)
    && (!("merge" in value) || typeof value.merge === "string")
    ? Result.ok(value as PendingSignIn)
    : Result.fail(new Error(SIGN_IN_BAD_PENDING));

const currentSession = async (client: SignInClient): Promise<Result<SignInSession>> => {
  const { data, error } = await client.auth.getSession();
  return error ? Result.fail(error) : data.session ? Result.ok(data.session) : Result.fail(new Error(SIGN_IN_NO_SESSION));
};

// Signed in only once the session is a real account's: a load that comes
// back still anonymous (the reader backed out of GitHub) isn't one.
const signedIn = (session: SignInSession): Result<SignInDone> =>
  session.user.is_anonymous === false
    ? Result.ok({ signedIn: { handle: suggestedHandle(session.user) } })
    : Result.fail(new Error(SIGN_IN_STILL_ANONYMOUS));

const failedWith = (code: string): Result<never> => Result.fail(new Error(code || SIGN_IN_REFUSED));

// Leaving for GitHub: the error, if supabase-js couldn't start the redirect.
const redirected = async (call: Promise<{ error: Failure | null }>): Promise<Result<SignInDone>> => {
  const { error } = await call;
  return error ? Result.fail(error) : Result.ok(SIGNIN_REDIRECTING);
};

// The reader's GitHub already has a user: sign in to it, keeping this
// browser's anonymous token to fold in once back.
const switchToAccount = (deps: SignInDeps): Promise<Result<SignInDone>> =>
  Result.chain(currentSession(deps.client), (session) => {
    remember(deps, { merge: session.access_token });
    return redirected(deps.client.auth.signInWithOAuth(providerRedirect(deps)));
  });

// Back from linking: signed in, or switching to the user GitHub already has.
const afterLinkBySignInError: Mapping<SignInError, (deps: SignInDeps) => Promise<Result<SignInDone>>> = {
  [SIGN_IN_NO_ERROR]: (deps) => Result.chain(currentSession(deps.client), signedIn),
  [SIGN_IN_IDENTITY_TAKEN]: switchToAccount,
};

// Back from signing in to the account: fold the anonymous session in, then
// it is signed in. A failed merge still leaves the reader signed in, so it is
// reported but doesn't undo anything.
const mergeInto = (deps: SignInDeps, anonymousToken: string): Promise<Result<SignInDone>> =>
  Result.chain(currentSession(deps.client), async (session) => {
    const { error } = await deps.client.functions.invoke(SIGN_IN_MERGE_FUNCTION, { body: { anonymous_token: anonymousToken } });
    return error ? Result.fail(error) : signedIn(session);
  });

const afterReturnByPendingStep: Cases<PendingStep, PendingSignIn, (deps: SignInDeps, error: SignInError) => Promise<Result<SignInDone>>> = {
  link: () => (deps, error) => (afterLinkBySignInError[error] ?? (() => Promise.resolve(failedWith(error))))(deps),
  merge: ({ merge }) => (deps, error) => (error ? Promise.resolve(failedWith(error)) : mergeInto(deps, merge)),
};

// Start: link GitHub to the reader's own (anonymous) user.
function startSignIn(deps: SignInDeps): Promise<Result<SignInDone>> {
  remember(deps, { link: true });
  return Result.settle(redirected(deps.client.auth.linkIdentity(providerRedirect(deps)))).then((result) => {
    if (!Result.isOk(result)) deps.store.removeItem(SIGN_IN_PENDING_KEY);
    return result;
  });
}

// On every load: the step a sign-in under way has reached, if any.
function finishSignIn(deps: SignInDeps, place: SignInPlace): Promise<Result<SignInDone>> {
  return Result.settle(Result.chain(Promise.resolve(takePending(deps.store)), (pending) =>
    pending === null ? Result.ok(SIGNIN_IDLE) : match(afterReturnByPendingStep, pending)(deps, redirectError(place))));
}

// Whether to offer sign-in: on a site that opens accounts, to an anonymous session.
const offersSignIn = (accounts: boolean, session: SignInSession | null): boolean =>
  accounts && session !== null && session.user.is_anonymous === true;
