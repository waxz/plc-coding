# Login server

Knows who may use the PLC Proof extension, and until when. It runs on Cloudflare, as a **Worker**, on **Pages**, or both, has a page for its users and one for the administrator, and knows nothing about bridges or PLCs: the bridge's address, its token and the Cloudflare Access keys stay in the extension.

```
editor  --user, password, this editor-->  login server
editor  <--license: signed, for this editor, until a day--
```

- **One editor at a time.** A user who is logged in in one editor is refused in the second, which says where the first one is. The user logs out there, then logs in here. Nothing is sent to the first editor, and no connection stays open. One Durable Object decides, one request after the other, so of two logins at the same moment one wins, and a logout counts at once.
- **The license is signed** with a key that only this server has. The extension checks it with the public half, so it works without a connection until its last day, and a changed or copied one is worth nothing.
- **What an editor sends:** the user name and password, a hash that stands for this editor on this machine, and a name for people such as "Visual Studio Code on PC-1".

## Set it up

Needs Node.js and a Cloudflare account; the free plan is enough. In this folder:

```bash
npm install
```

```bash
npx wrangler login
```

Then deploy it as a Worker, and on Pages too if you want. Each is the whole server with the home page and the admin page, and both have the same users: the Worker's Durable Object holds them, and Pages, which can't hold one, uses it. So **the Worker comes first**, and Pages doesn't work without it.

| | Address |
|---|---|
| Worker | `https://plc-proof-login.<account>.workers.dev` |
| Pages | `https://plc-proof.pages.dev`, or similar if that is taken |

### 1. The Worker

`secrets` makes the key that licenses are signed with and the administrator's password, once, in `.keys/`, and stores both in Cloudflare. If wrangler offers to create the Worker, say yes.

```bash
npm run secrets workers
```

```bash
npm run deploy:workers
```

### 2. Pages, if you want it

```bash
npm run create:pages
```

```bash
npm run secrets pages
```

```bash
npm run deploy:pages
```

Later, `npm run deploy` brings both up to date.

**Keep a copy of the folder `.keys/`** in a safe place. It is not in git. Who has `license-private.txt` can make licenses; if it is lost, a new key is needed, every extension has to be installed again, and every user needs a new password. For another administrator password, change `admin-password.txt` (at least 16 characters) and run `npm run secrets workers pages`.

## Build the extension with it

From the repository root, on the machine that has `.keys/`:

```bash
PLC_LOGIN_SERVER=https://plc-proof-login.example.workers.dev python3 scripts/install-extension.py
```

The `.vsix` in `vscode/` then needs activation, and is the one to give to users. The address is remembered for the next build. To have every machine build with your server without setting anything, put its address and the text of `.keys/license-public.txt` (no secret) into `vscode/login-server.json`; `python3 vscode/package.py --no-login-server` builds one without activation again.

## Users

Open the address and choose **Log in**.

- **A user** sees until when the license is valid and in which editor the login is, and can change the password: at least 12 characters. A login in an editor goes on. The page logs out by itself after half an hour.
- **The administrator** logs in as `admin`, with the password in `.keys/admin-password.txt`, and gets the page with the users:

| | |
|---|---|
| **Add** | a name and the license's last day. The password is made there and shown once |
| **Edit** | another last day or note |
| **New password** | when it was lost. A login that exists goes on |
| **Release** | frees the user's login, when the first editor's machine is lost or was set up anew |
| **Block** | ends the login and refuses new ones |
| **Delete** | removes the user and the license |

An editor asks once when it starts, and once a day while it is open, whether something changed. **Release**, **Block**, **Delete** and a changed last day count from then on. An editor that has no connection goes on until the last day of the license that it has.

## What to know

- **It protects against sharing a login, not against a programmer.** The license can't be forged, and its file on the user's machine is encrypted and works only there. But the extension is JavaScript that runs on the user's machine: who changes its code can remove the check. The same goes for who has this repository: it can build one without activation. Give users the `.vsix`, not the repository, where that matters.
- **The addresses are public.** Attempts are limited to about 10 a minute from one address and for one user name. The passwords made here are 20 random characters, so nobody finds one by trying; a user can replace it with one of at least 12. Stored passwords are hashed together with a secret that is not in the storage. Somebody who knows a user name can keep that user from logging in with wrong attempts; who is logged in is not affected.

## Tests

```bash
npm test
```

They need Node.js only. `src/app.js` is the server, `src/users.js` what the Durable Object does, `public/` the pages, `pages/` the configuration for Pages. `node vscode/test/license.js` checks the extension's side against this code, and `vscode/test/activation.js` does it in a real editor.
