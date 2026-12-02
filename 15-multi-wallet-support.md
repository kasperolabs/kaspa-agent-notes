# 15. Supporting several wallets

How to let users connect with whichever Kaspa wallet they have:
- browser extensions (Kasware, Kaspire, Kastle, Trestly's kUSDT Wallet);
- hosted web wallets you send the user to (Kasla and similar);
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

| Wallet | Kind | Send KAS | Send KCC20 (kUSDT) | Sign a message (login) | Sign a covenant input |
|---|---|---|---|---|---|
| Kasware | extension | yes | yes | yes | yes (`signPskt`) |
| Kaspire | extension, request-style | yes | yes | yes (returns an object) | yes (`signPskt` with `sender`) |
| Kastle | extension | yes | yes, rolling out Dec 2026 | yes | yes since the Dec 2026 update (see below) |
| Hosted web wallet (Kasla) | no extension; login by redirect | yes, through an approval page on the wallet's site | yes, the same way | no; login is an OAuth-style redirect | yes, through a signing-request approval page; the wallet never broadcasts |
| Trestly kUSDT Wallet | extension, request-style (`window.kusdt`) | yes | yes (`kusdt_send`) | **no**, so no login | no; it builds and signs its own transactions (no `signPskt`) |
| Phone wallets (Kasanova, Kurncy) | separate app | the user sends by scanning an address | not tested here | no page connection | no |

Offer only what a wallet can do on this page. A page that must sign covenant spends hides any wallet that can't (or explains it), instead of letting the user reach the last step and fail.

**Check the wallet's version, not just its name.** Until its Dec 2026 update, Kastle returned covenant spends with the covenant input unsigned and raised no error. The update fixed this, and Kastle now signs like the other extensions. A user on an old version can still hit the old behaviour. So check the signed transaction before broadcasting: every input you asked the wallet to sign must actually carry a signature.

**USD-priced payments.**
- Kasware, Kaspire, Kastle, Kasla and Trestly's kUSDT Wallet can all pay a USD-priced request in a USD coin (kUSDT, a KCC20 coin).
- A customer whose wallet holds KAS but no kUSDT pays the KAS equivalent of the USD price.
- Decide the currency on your server when the payment is created, not from what the page asks for.
- Verify a KCC20 payment on chain like a KAS one: the right coin, the right amount, to the right address, used for one order only.

## 2. Detection

```js
const hasKasware = () => typeof window.kasware !== 'undefined';
const hasKastle  = () => typeof window.kastle !== 'undefined';
const hasKaspire = () => typeof window.kaspire !== 'undefined' && window.kaspire !== null && window.kaspire.isKaspire === true;
const hasKusdt   = () => typeof window.kusdt !== 'undefined' && window.kusdt !== null && typeof window.kusdt.request === 'function';   // Trestly's kUSDT Wallet
const isMobile   = () => /Android|iPhone|iPad|iPod/i.test(navigator.userAgent);
```

- Check when the user clicks Connect, not only at page load: extensions inject their object at their own pace.
- Desktop extensions do not exist in phone browsers. On a phone, offer the hosted wallet and the QR flow (section 8), not extension buttons that cannot work.
- Hosted web wallets need no detection: they work in any browser, so they can always be offered.
- Kaspire and Trestly's kUSDT Wallet are request-style providers: one `request({ method, params })` instead of named methods.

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
- **Trestly's kUSDT Wallet:** call `kaspa_getNetwork` first, `kaspa_switchNetwork` with `{ network: 'mainnet' }` if needed, then `kaspa_requestAccounts`. It can't sign a message, so there is no login. Treat its address as a hint, and prove the payment on chain: your node checks that the merchant's kUSDT arrived in that transaction.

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
- A payment does not need a login. When the server already knows the amount and the payee, it can check the transaction on chain without knowing who sent it (Trestly's kUSDT Wallet pays this way).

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

## 7. Waiting on a wallet window

Hosted approval pages (section 6), and any wallet you open in a popup on your own site, mean your page waits on another window. Both failures below happened in production in Dec 2026; in each one, the user paid and was then told the payment failed.

**`popup.closed` can lie.**
- If the page that opened the window is sent with `Cross-Origin-Opener-Policy: same-origin` (helmet's default), the browser cuts the link when the popup loads a page with a different policy.
- The opener then sees `popup.closed === true` while the window is still open, and `window.opener` is `null` inside it, so its messages never arrive.
- Never treat `popup.closed` as a cancellation on its own. Two patterns that work:
  - **Ask the user (Kasla flow).** When the window looks closed, show "The window was closed" with Reopen and Cancel buttons. Cancel only when the user says so, and only after one last status check.
  - **Ask your server.** When the window is a page of your own site, it reports itself to your server every few seconds (`POST /presence/<id>/open`), and sends `closed` with `navigator.sendBeacon` on `pagehide`. When the popup looks closed, the opener asks the server.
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

## 8. Phone wallets and "any wallet"

A phone wallet cannot be called from a desktop page, and most cannot tell a page which address they control.

- Show the receiving address as a QR code and as text with a copy button, and show the exact amount in KAS beside it. **Practice:** encode the plain address in the QR. No Kaspa payment-link format with an amount was found that wallets agree on, so do not count on an amount inside the QR.
- Learn that the payment arrived by watching the address (`16-accepting-payments.md`). To tell orders apart, give each order its own address, or a slightly different amount. In production: each open payment adds 1 to 9999 sompi to its amount, so no two open payments to the same shop ask for the same amount.
- If you must route such payments into a per-user covenant, one working pattern is a one-time intake address that your server forwards from within seconds. That makes your server briefly custodial (it holds the intake key): say so to users, and treat it under the third row of the tiers in `00-agent-rules.md`.

## 9. Test each wallet before you list it

- A fresh browser profile with only that wallet installed.
- The wallet locked; the user rejecting the prompt; the user closing the popup.
- The wrong network (testnet, IGRA).
- Switching accounts after login, then trying to pay.
- A phone, and a popup blocker.
- For window flows (sections 6 and 7):
  - the opening page served with `Cross-Origin-Opener-Policy: same-origin`;
  - a user who takes a minute to unlock and approve;
  - a slow on-chain check.
- One real send and, if the page needs it, one real covenant signature on mainnet with a tiny amount.
