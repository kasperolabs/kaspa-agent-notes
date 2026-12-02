# 15. Supporting several wallets

How to let users connect with whichever Kaspa wallet they have:
- browser extensions (Kasware, Kaspire, Kastle);
- hosted web wallets you send the user to (Kasla and similar);
- web wallets that run in an iframe on your page (KaspaCom);
- phone wallets (Kasanova, Kurncy and others).

Every call below is taken from wallet-connect and payment code running in production on mainnet (Nov to Dec 2026) unless marked **practice**. Wallets update often: when one stops behaving as described, check its current docs and say so in an issue here.

Read with `01-wallet-safety.md` (what can go wrong) and `02-sending-and-signing-kas.md` section 5 (the send and sign call shapes).

## 1. The shape: one adapter per wallet

Write one small object per wallet with the same methods, and never branch on wallet names in the rest of the app.

```js
// Every adapter answers the same questions. `can` decides what the UI offers.
// { id, label, detect(), connect() -> address, activeAddress(), onAccountChange(fn),
//   signMessage(msg) -> signature, sendKas(to, sompi) -> txid, signPskt(txJsonString, indexes),
//   can: { send, signMessage, signCovenant, payUsdCoin } }
```

| Wallet | Kind | Send KAS | Sign a message (login) | Sign a covenant input |
|---|---|---|---|---|
| Kasware | extension | yes | yes | yes (`signPskt`) |
| Kaspire | extension, request-style | yes | yes (returns an object) | yes (`signPskt` with `sender`) |
| Kastle | extension | yes | yes | **no** at the last test (Nov 2026): it returns the transaction with the covenant input unsigned, and no error |
| Hosted web wallet (Kasla) | no extension; login by redirect | yes, through an approval page on the wallet's site | no; login is an OAuth-style redirect | yes, through a signing-request approval page; the wallet never broadcasts |
| Iframe web wallet (KaspaCom) | a page from the wallet's site in an iframe; postMessage | yes (`kas-transfer`) | listed in its protocol (`sign-message`), not tested here | listed in its protocol (`sign-pskt-transaction`, `spend-covenant`), not tested here |
| Phone wallets (Kasanova, Kurncy) | separate app | the user sends by scanning an address | no page connection | no |

Offer only what a wallet can do on this page. A page that must sign covenant spends hides Kastle (or explains it) instead of letting the user reach the last step and fail.

**USD-priced payments.**
- Kasla pays a USD-priced request in a USD coin.
- KaspaCom did not support KCC20 coins at the Dec 2026 test, so for KaspaCom pay the KAS equivalent of a USD price.
- Decide the currency on your server when the payment is created, not from what the page asks for.

## 2. Detection

```js
const hasKasware = () => typeof window.kasware !== 'undefined';
const hasKastle  = () => typeof window.kastle !== 'undefined';
const hasKaspire = () => typeof window.kaspire !== 'undefined' && window.kaspire !== null && window.kaspire.isKaspire === true;
const isMobile   = () => /Android|iPhone|iPad|iPod/i.test(navigator.userAgent);
```

- Check when the user clicks Connect, not only at page load: extensions inject their object at their own pace.
- Desktop extensions do not exist in phone browsers. On a phone, offer the hosted wallet, an iframe wallet and the QR flow (section 9), not extension buttons that cannot work.
- Hosted and iframe web wallets need no detection: they work in any browser, so they can always be offered.
- Kaspire is a request-style provider: one `request({ method, params })` instead of named methods.

```js
function kaspireRequest(method, params) {
  const req = { method };
  if (params !== undefined) req.params = params;
  return window.kaspire.request(req);
}
```

## 3. Connecting (getting the address)

Ask silently first, prompt only if needed.

```js
async function connectKasware() {
  let accounts = await window.kasware.getAccounts().catch(() => []);
  if (!accounts.length) accounts = await window.kasware.requestAccounts();   // shows the wallet's prompt
  let address = accounts[0];
  if (address && !address.startsWith('kaspa:')) address = 'kaspa:' + address; // normalize
  return address;
}

async function connectKastle() {
  await window.kastle.connect('mainnet');            // the network is part of the connect call
  const account = await window.kastle.getAccount();
  return account.address;
}

async function connectKaspire() {
  let accounts = await kaspireRequest('getAccounts').catch(() => []);
  if (!accounts || !accounts.length) accounts = await kaspireRequest('requestAccounts');
  const address = accounts && accounts[0];
  if (typeof address !== 'string' || !address.startsWith('kaspa:')) {
    throw new Error('Switch Kaspire to Kaspa Mainnet and try again');   // a testnet address starts kaspatest:
  }
  return address;
}
```

- **Kaspire rejects at once when it is locked**; it does not open an unlock window. Tell the user to unlock it.
- **The network.**
  - Kastle takes it in `connect`.
  - For Kaspire, the address prefix tells mainnet (`kaspa:`) from testnet (`kaspatest:`).
  - Kasware can be switched to the IGRA L2, and the address alone does not show that. The production code does not call a network API for Kasware; it tells the user to check the network name in the wallet before signing (`01-wallet-safety.md` section 3).
  - KaspaCom picks the chain in its URL: `?view=l1` for Kaspa L1.
- **KaspaCom** has no connect call. The wallet sends a `wallet-info` message with the address once the user has unlocked it (section 7).

## 4. Login: sign a challenge, verify on the server

A connected address proves nothing. Login is a signature over a one-time challenge your server issued.

```js
// 1. server: issue a nonce for this address and this site
const { nonce } = await (await fetch('/api/auth/nonce', { method: 'POST', headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ address, site: location.origin }) })).json();

// 2. the wallet signs it
let signature;
if (walletId === 'kasware') signature = await window.kasware.signMessage(nonce);
if (walletId === 'kastle')  signature = await window.kastle.signMessage(nonce);
if (walletId === 'kaspire') {
  const r = await kaspireRequest('signMessage', { address, message: nonce });
  signature = r && r.signature ? r.signature : r;            // Kaspire returns { address, signature }
}

// 3. server: verify, then issue a session
await fetch('/api/auth/connect', { method: 'POST', headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ address, message: nonce, signature, walletType: walletId, site: location.origin }) });
```

Server side:

- Verify with the SDK's `verifyMessage` against the 32-byte key carried in the `kaspa:q…` address. Accept every signature shape seen:
  - Kasware 0.11.0 returns 128 hex characters;
  - older Kasware returns 88 characters of base64;
  - Kaspire returns an object (unwrap `.signature`).

  This was proven on mainnet after a Kasware update broke a login that accepted only one shape.
- **Practice:** a nonce is single-use, expires in minutes, and is bound to the site it was issued for. Put the site's origin in the signed text so a signature from one site cannot log into another.
- Issue a session token (a signed JWT, for example) and verify it on every request that touches money. The address in the verified token is the user; never an address the browser sends later (`02-sending-and-signing-kas.md` section 7).
- A payment does not need a login. The KaspaCom flow in section 7 pays without one: the server already knows the amount and the payee, and checks the transaction on chain.

## 5. Keep the session on the wallet's account

```js
async function activeAddress(walletId) {
  if (walletId === 'kasware') { const a = await window.kasware.getAccounts(); return (a && a[0]) || null; }
  if (walletId === 'kastle')  { const i = await window.kastle.getAccount();   return (i && i.address) || null; }
  if (walletId === 'kaspire') { const a = await kaspireRequest('getAccounts'); return (a && a[0]) || null; }
  return null;
}

function watchAccountSwitch(onSwitch) {
  const h = accounts => onSwitch(Array.isArray(accounts) ? accounts[0] : (accounts && accounts.address) || null);
  try { if (window.kasware && typeof window.kasware.on === 'function') window.kasware.on('accountsChanged', h); } catch (_) {}
  try { if (window.kastle && typeof window.kastle.on === 'function') window.kastle.on('accountsChanged', h); } catch (_) {}
  try { if (hasKaspire() && typeof window.kaspire.on === 'function') window.kaspire.on('accountsChanged', h); } catch (_) {}
}
```

- On an account switch, end the session and reconnect.
- Before every signature, compare `activeAddress()` with the session's address and refuse on a mismatch. A real payout once went to the wrong party because the extension had switched accounts after login (`08-failures-log.md`, Wallets).
- KaspaCom reports a switch as a new `wallet-info` message with a different `walletAddress`, or without one when the user locks it.

## 6. Hosted web wallets you send the user to (Kasla)

A hosted wallet (Kasla is one) holds the user's key on its own servers, so there is nothing in the page to call. Two flows:

**Login by redirect.** Your page sends the user to the wallet's connect URL with a return address; the wallet sends them back with a token.

- Before redirecting, store a random `state` value in `sessionStorage` and send it along; on return, refuse a token that does not come back with the same `state`. Otherwise anyone can send a user a link that logs them into the attacker's account. In production: 32 random bytes, kept for 15 minutes, the same lifetime as the server's record of it.
- Take the token from the URL fragment (`#`) and refuse one that arrives in the query string, which ends up in server logs and `Referer` headers.
- Verify the token on your server (or with the wallet's verify endpoint) **before** saving anything or treating the user as logged in.
- Remove the token from the address bar at once (`history.replaceState`).

**Payments and signatures by approval page.** Your server creates the request with the wallet (payee, amount, memo, or a transaction to sign with the input indexes), gets back an approval URL, and the page opens it.

- Open the popup inside the click handler, before any `await`, as `about:blank` with a short "Opening…" note, then point it at the approval URL once your server returns it. Otherwise the browser blocks it.
- The approval page lives on the wallet's site and shows the amount and payee from the wallet's own records. Your page cannot read it, script it or approve it.
- A message from the wallet's window is only a hint (check its origin). Your server's status endpoint, which asks the wallet, is the truth: poll it.
- For a signing request the wallet returns the signed transaction and never broadcasts; your code assembles any covenant signature script and broadcasts it.
- **Webhooks:** if the wallet calls your server when a payment changes, check its HMAC signature over the exact bytes received. Keep the raw body before any JSON parser re-serializes it.
- **Sent but not confirmed is not failed.** The wallet can report a payment as sent but still being checked (partial, unverified, or slow). Show it as held or confirming, stop asking the user to pay, and never offer a retry that could pay twice.

## 7. Web wallets in an iframe (KaspaCom)

KaspaCom's wallet is a page on `https://wallet.kaspa.com`. You embed it, and talk to it with `postMessage` (the `kaspacom-wallet-messages` protocol). The key stays in the wallet's page; your page never sees it. Proven on mainnet in Dec 2026 for `kas-transfer`: unlocking, approving, sending, and the transaction checked on chain by the server.

**Where to put the iframe.**
- Browsers give a third-party iframe separate storage on every top-level site (Chrome storage partitioning, Firefox Total Cookie Protection, Safari ITP).
- Embedded on each shop's page, the user meets an empty wallet at every shop and has to import their key again.
- Put the iframe on a page of **your own** site, opened as a popup: `yoursite/checkout/kaspacom?payment=<id>`. The top-level site is then always yours, so the user's wallet is still there at every shop that uses you.
- A shop's page cannot give the wallet a session or cookies, and must never try (by passing a key or session through `postMessage`, for example). Any script on that page could then take it.

**The embed** (their recommended sandbox):

```js
const WALLET_ORIGIN = 'https://wallet.kaspa.com';
const iframe = document.createElement('iframe');
iframe.src = WALLET_ORIGIN + '/?view=l1';
iframe.allow = 'camera; clipboard-write';
iframe.setAttribute('sandbox', 'allow-storage-access-by-user-activation allow-scripts allow-same-origin allow-forms allow-popups allow-popups-to-escape-sandbox');
```

Your page's CSP needs `frame-src https://wallet.kaspa.com`.

**The messages.** Every message is `{ type, uuid?, payload }`.

```js
window.addEventListener('message', ev => {
  if (ev.origin !== WALLET_ORIGIN || ev.source !== iframe.contentWindow) return;   // both checks
  const d = ev.data;
  if (d.type === 'wallet-info') {
    // { walletAddress, balance } once the user has unlocked; without an address when locked
    if (d.payload && d.payload.walletAddress && !pending) requestTransfer();
  }
  if (d.type === 'wallet-action-approved' && d.uuid === pending) { /* the user approved; sending */ }
  if (d.type === 'wallet-action-response' && d.uuid === pending) {
    pending = null;
    const r = d.payload;   // { action, success: true, data: { transactionId } } or { action, success: false, errorCode }
  }
});

function requestTransfer() {
  pending = crypto.randomUUID();
  iframe.contentWindow.postMessage({
    type: 'wallet-action-request', uuid: pending,
    payload: { action: 'kas-transfer', data: { amount: Number(Number(amountKas).toFixed(8)), to: payeeAddress } }
  }, WALLET_ORIGIN);
}

// Closing before approval: withdraw the request
window.addEventListener('pagehide', () => {
  if (pending) iframe.contentWindow.postMessage({ type: 'reject-wallet-action-request', payload: { actionUuid: pending } }, WALLET_ORIGIN);
});
```

- **The amount** is a number in KAS, not sompi, rounded to 8 decimals.
- **Take the amount and the payee from your server** (look them up by payment id), never from the URL or from the page that opened the window.
- **Error codes seen:** 1001 no wallet selected, 1005 not enough KAS, 4001 user rejected, 4100 locked, 4900 disconnected.
- **1005 right after unlock.** At the live test, the wallet answered "not enough KAS" while it still had plenty. It had not loaded its coins yet. Ask once more after about 3 seconds before showing the error.
- **The user's first visit** shows the wallet's own cookie-consent banner inside the frame, then unlock or import. Give the frame at least about 520px of height so these screens fit.
- **The transaction id is a hint.** Record it on your server at once (section 8), then check it on chain before marking anything paid.

## 8. Waiting on a wallet window

Hosted approval pages (section 6) and iframe-wallet popups (section 7) both mean your page waits on another window. Both failures below happened in production in Dec 2026; in each one, the user paid and was then told the payment failed.

**`popup.closed` can lie.**
- If the page that opened the window is sent with `Cross-Origin-Opener-Policy: same-origin` (helmet's default), the browser cuts the link when the popup loads a page with a different policy.
- The opener then sees `popup.closed === true` while the window is still open, and `window.opener` is `null` inside it, so its messages never arrive.
- Never treat `popup.closed` as a cancellation on its own. Two patterns that work:
  - **Ask the user (Kasla flow).** When the window looks closed, show "The window was closed" with Reopen and Cancel buttons. Cancel only when the user says so, and only after one last status check.
  - **Ask your server (KaspaCom flow).** The window reports itself to your server every few seconds (`POST /presence/<id>/open`), and sends `closed` with `navigator.sendBeacon` on `pagehide`. When the popup looks closed, the opener asks the server.
    - If the window has never reported, wait about 20 seconds.
    - If the server can't be reached, wait minutes, not seconds.
    - Allow a stale report a minute or more: browsers slow the timers of covered windows.
- **Practice:** keep presence somewhere every copy of your app can see (a file, Redis, the database), not in one process's memory. Under pm2 cluster mode, a report and a question can reach different copies.

**Sent must never look like cancelled.**
- Checking a fresh transaction on chain can take 20 seconds or more. If your status endpoint says "pending" until that check ends, a waiting page that gives up in that gap reports a sent payment as cancelled.
- Record the transaction id the moment the wallet returns it (status "confirming"), then verify it on chain. Any status check from then on sees it.
- Once anything was sent, closing or timing out shows "held" or "confirming", never "cancelled", and never a retry button.

**Practice:**
- Make your completion call idempotent: the window and the page that opened it may both report the same transaction.
- Give the window's script a version in its URL (`?v=3`) so that browsers and a CDN pick up a fix at once.

## 9. Phone wallets and "any wallet"

A phone wallet cannot be called from a desktop page, and most cannot tell a page which address they control.

- Show the receiving address as a QR code and as text with a copy button, and show the exact amount in KAS beside it. **Practice:** encode the plain address in the QR. No Kaspa payment-link format with an amount was found that wallets agree on, so do not count on an amount inside the QR.
- Learn that the payment arrived by watching the address (`16-accepting-payments.md`). To tell orders apart, give each order its own address, or a slightly different amount. In production: each open payment adds 1 to 9999 sompi to its amount, so no two open payments to the same shop ask for the same amount.
- If you must route such payments into a per-user covenant, one working pattern is a one-time intake address that your server forwards from within seconds. That makes your server briefly custodial (it holds the intake key): say so to users, and treat it under the third row of the tiers in `00-agent-rules.md`.

## 10. If you would rather not build this

- **KasperoConnect,** a hosted connect widget served by kasperopay.com, already does detection, login and the hosted-wallet flow for Kasware, Kastle, Kaspire and Kasla. You need a merchant id from its operator.
- **The KasperoPay pay widget** adds KaspaCom payments through the window described in section 7. It's opt-in: list `kaspacom` in the embed's `data-wallets`.
- **Using either is a trust decision:** the widget's operator issues your users' sessions and records their payments.

## 11. Test each wallet before you list it

- A fresh browser profile with only that wallet installed.
- The wallet locked; the user rejecting the prompt; the user closing the popup.
- The wrong network (testnet, IGRA).
- Switching accounts after login, then trying to pay.
- A phone, and a popup blocker.
- For window flows (sections 6 to 8):
  - the opening page served with `Cross-Origin-Opener-Policy: same-origin`;
  - a user who takes a minute to unlock and approve;
  - a slow on-chain check;
  - a first-time user who meets the wallet's cookie banner.
- One real send and, if the page needs it, one real covenant signature on mainnet with a tiny amount.
