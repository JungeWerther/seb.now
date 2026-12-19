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
// How many loads try to fold the anonymous session in before giving up (its
// access token expires, so retrying forever would never succeed).
const SIGN_IN_MERGE_ATTEMPTS = 3;
// GitHub's login, made a handle (profiles_handle_format: ^[a-z0-9_]{1,30}$).
const HANDLE_MAX_LENGTH = 30;
const HANDLE_NOT_ALLOWED = /[^a-z0-9_]+/g;
const HANDLE_EDGES = /^_+|_+$/g;
const HANDLE_JOIN = "_";
const HANDLE_NONE = "";
// What a GitHub user's metadata calls their login, most specific first.
const GITHUB_LOGIN_FIELDS = ["user_name", "preferred_username"];
const SIGNIN_IDLE = { idle: true };
const SIGNIN_REDIRECTING = { redirecting: true };
// A GitHub login as a handle: lowercased, runs of other characters as one _,
// no _ at either end, at most 30 long. Empty when nothing is left.
const handleSuggestion = (login) => login.toLowerCase().replace(HANDLE_NOT_ALLOWED, HANDLE_JOIN).replace(HANDLE_EDGES, HANDLE_NONE)
    .slice(0, HANDLE_MAX_LENGTH).replace(HANDLE_EDGES, HANDLE_NONE);
// The handle a signed-in user's GitHub login suggests.
const suggestedHandle = (user) => handleSuggestion(GITHUB_LOGIN_FIELDS.map((field) => user.user_metadata?.[field])
    .find((v) => typeof v === "string") ?? HANDLE_NONE);
// The error code Supabase sent the reader back with (in the fragment or the
// query), or "" when it sent none.
function redirectError(place) {
    const params = [place.hash, place.search].map((part) => new URLSearchParams(part.replace(SIGN_IN_URL_PART, SIGN_IN_NO_ERROR)));
    const found = params.find((p) => p.has(SIGN_IN_ERROR_CODE) || p.has(SIGN_IN_ERROR_DESCRIPTION));
    return found?.get(SIGN_IN_ERROR_CODE) ?? found?.get(SIGN_IN_ERROR_DESCRIPTION) ?? SIGN_IN_NO_ERROR;
}
const providerRedirect = (deps) => ({ provider: SIGN_IN_PROVIDER, options: { redirectTo: deps.returnTo } });
// Storage can be there and still throw (a quota, a private mode), so every
// use of it is a Result.
const stored = (use) => {
    try {
        return Result.ok(use());
    }
    catch (error) {
        return Result.fail(typeof error === "object" && error !== null ? error : new Error(String(error)));
    }
};
const remember = (deps, pending) => stored(() => { deps.store.setItem(SIGN_IN_PENDING_KEY, JSON.stringify(pending)); return null; });
const forget = (deps) => stored(() => { deps.store.removeItem(SIGN_IN_PENDING_KEY); return null; });
// What waits in the store, if anything. It stays there until its step is done.
function readPending(deps) {
    const raw = stored(() => deps.store.getItem(SIGN_IN_PENDING_KEY));
    return Result.isOk(raw) ? (raw.data === null ? Result.ok(null) : pendingFrom(parsedJson(raw.data))) : raw;
}
const parsedJson = (text) => {
    try {
        return JSON.parse(text);
    }
    catch {
        return null;
    }
};
const isTokens = (value) => typeof value === "object" && value !== null && "access_token" in value && "refresh_token" in value
    && typeof value.access_token === "string" && typeof value.refresh_token === "string";
// The stored value, if it is one of the steps with the anonymous session's tokens.
const PENDING_FIELDS = ["link", "merge"];
const pendingFrom = (value) => typeof value === "object" && value !== null
    && (("link" in value && isTokens(value.link))
        || ("merge" in value && isTokens(value.merge) && "attempts" in value && typeof value.attempts === "number"))
    ? Result.ok(value)
    : Result.fail(new Error(SIGN_IN_BAD_PENDING));
const currentSession = async (client) => {
    const { data, error } = await client.auth.getSession();
    return error ? Result.fail(error) : data.session ? Result.ok(data.session) : Result.fail(new Error(SIGN_IN_NO_SESSION));
};
const tokensOf = (session) => ({ access_token: session.access_token, refresh_token: session.refresh_token });
// Signed in only once the session is a real account's: a load that comes
// back still anonymous (the reader backed out of GitHub) isn't one.
const signedIn = (session) => session.user.is_anonymous === false
    ? Result.ok({ signedIn: { handle: suggestedHandle(session.user) } })
    : Result.fail(new Error(SIGN_IN_STILL_ANONYMOUS));
// supabase-js drops the session it had when Supabase sends the reader back
// with an error (other than identity_already_exists). Without this the page
// would start a new anonymous user, and the reader's votes would be out of
// reach: so the anonymous session comes back from the tokens kept for it.
async function failedWith(deps, code, anonymous) {
    const { data } = await deps.client.auth.getSession();
    if (data.session === null)
        await deps.client.auth.setSession(anonymous);
    return Result.fail(new Error(code || SIGN_IN_REFUSED));
}
// Leaving for GitHub: the error, if supabase-js couldn't start the redirect.
const redirected = async (call) => {
    const { error } = await call;
    return error ? Result.fail(error) : Result.ok(SIGNIN_REDIRECTING);
};
// The reader's GitHub already has a user: sign in to it, keeping this
// browser's anonymous tokens to fold in once back.
const switchToAccount = (deps, anonymous) => Result.chain(Promise.resolve(remember(deps, { merge: anonymous, attempts: 0 })), () => redirected(deps.client.auth.signInWithOAuth(providerRedirect(deps))));
// Back from linking: signed in, or switching to the user GitHub already has.
// Either way the link step is over.
const afterLinkBySignInError = {
    [SIGN_IN_NO_ERROR]: (deps) => Result.chain(currentSession(deps.client), signedIn),
    [SIGN_IN_IDENTITY_TAKEN]: switchToAccount,
};
// Back from signing in to the account: fold the anonymous session in, then
// it is signed in. The step stays stored until the merge has gone through, so
// a load that fails tries again on the next one, up to SIGN_IN_MERGE_ATTEMPTS.
// A failed merge still leaves the reader signed in, so nothing is undone.
const mergeInto = (deps, anonymous, attempts) => Result.chain(currentSession(deps.client), async (session) => {
    const { error } = await deps.client.functions.invoke(SIGN_IN_MERGE_FUNCTION, { body: { anonymous_token: anonymous.access_token } });
    if (!error) {
        forget(deps);
        return signedIn(session);
    }
    const tried = attempts + 1;
    if (tried < SIGN_IN_MERGE_ATTEMPTS)
        remember(deps, { merge: anonymous, attempts: tried });
    else
        forget(deps);
    return Result.fail(error);
});
const afterReturnByPendingStep = {
    link: ({ link }) => (deps, error) => {
        forget(deps);
        return (afterLinkBySignInError[error] ?? ((d) => failedWith(d, error, link)))(deps, link);
    },
    merge: ({ merge, attempts }) => (deps, error) => {
        if (!error)
            return mergeInto(deps, merge, attempts);
        forget(deps);
        return failedWith(deps, error, merge);
    },
};
// Start: link GitHub to the reader's own (anonymous) user, keeping its tokens
// in case Supabase sends the reader back without a session.
function startSignIn(deps) {
    return Result.settle(Result.chain(currentSession(deps.client), (session) => Result.chain(Promise.resolve(remember(deps, { link: tokensOf(session) })), async () => {
        const result = await redirected(deps.client.auth.linkIdentity(providerRedirect(deps)));
        if (!Result.isOk(result))
            forget(deps);
        return result;
    })));
}
// On every load: the step a sign-in under way has reached, if any.
function finishSignIn(deps, place) {
    return Result.settle(Result.chain(Promise.resolve(readPending(deps)), (pending) => {
        if (pending === null)
            return Result.ok(SIGNIN_IDLE);
        return match(afterReturnByPendingStep, pending)(deps, redirectError(place));
    })).then((result) => {
        if (!Result.isOk(result) && result.error instanceof Error && result.error.message === SIGN_IN_BAD_PENDING)
            forget(deps);
        return result;
    });
}
// Whether to offer sign-in: on a site that opens accounts, to an anonymous session.
const offersSignIn = (accounts, session) => accounts && session !== null && session.user.is_anonymous === true;
