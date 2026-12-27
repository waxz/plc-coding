# Siemens adapter: design of the Windows side

How plc-coding reaches TIA Portal V21: tia-cli (`tia.exe`) on the Windows PC, the HTTP bridge in front of it, the session clients that talk to either, and the adapter that maps the workflow to tia-cli commands. The system around it is in [architecture.md](architecture.md), and setting it up in [deploy.md](deploy.md).

```
 plcc.siemens.SiemensAdapter                 any machine
   │  run(words) · _send(file) · _receive(folder) · _there(path)
   ├─ tia.Tia ─────────────── stdin/stdout ──► tia.exe serve                      (on the PC itself)
   ├─ tia.remote.RemoteTia ── ssh ───────────► tia.exe serve --remote --root …     (SSH alternative)
   └─ bridge.client.HttpTia ─ HTTPS ─► cloudflared ─► bridge.server ─► tia.exe serve --remote --root …
                                                       (Windows PC)       │ Openness
                                                                          ▼
                                                                     TIA Portal V21
```

## 1. tia-cli (`tia.exe`)

A .NET Framework 4.8 program over the TIA Portal V21 Openness API (`Siemens.Engineering`). It is built from `OpennessCli.csproj` and `launcher/`.

### Launcher and core
TIA Portal asks a person to approve each program that uses Openness. It then remembers that approval by path, last-write time and hash.
- **`tia.exe`** is only a launcher that loads `tia.core.dll`, where all the code is. It is built deterministically and never changes, so one approval lasts across updates of the code.
- **`install.ps1`** copies a build to a fixed folder and leaves an identical `tia.exe` untouched.
- **The cost:** the approval covers whatever `tia.core.dll` lies beside the approved exe. Install it to a folder only you, or only administrators, can write to.

### Siemens assemblies
They are not copied next to the program. `Program.Resolve` loads them from the TIA installation, found through the registry `HKLM\SOFTWARE\Siemens\Automation\_InstalledSW\TIAP21\Global\Path`, or `TIA_OPENNESS_API`.

### Commands
`tia help` has the full list.

| Group | Commands | Changes |
|---|---|---|
| Session | `info`, `shell`, `serve` | — |
| Project | `project info\|new\|archive\|retrieve\|save\|close\|use\|simulation` | the project |
| Hardware | `devices`, `catalog`, `device add\|plug\|ip\|attribute` | the project |
| Software | `blocks\|types\|tags list\|export\|import\|delete`, `blocks number`, `units list`, `source import\|export`, `compile` | the project |
| Target | `interfaces`, `compare-online`, `upload`, `download` | **download changes a PLC** |
| Remote only | `file put\|get\|list\|delete` | files inside the roots |

### The serve protocol
`tia.exe serve [--project p] [--no-save] [--remote --root r1;r2]` keeps TIA Portal and the project open between requests.

```
request  (one line):  ["blocks", "export", "out/blocks", "--format", "xml"]
reply    (one line):  \x1e{"code": 0, "out": "<what it printed>", "err": "<notes>", "data": <result or null>}
```

- **Exit codes:** 0 done, 1 failed, 2 wrong usage. A failed command can still return data, such as compile messages or a partly failed import.
- **The marker:** `\x1e` starts every reply, so stray output from TIA Portal cannot be taken for one.
- **Order:** requests run one at a time, in order. TIA Portal opens a project only once.

### Remote mode (`src/Remote.cs`)
`serve --remote --root "C:\tia-remote;C:\Projects"` is the session a remote client gets. It differs from a local `serve` in these ways:

| Rule | Why |
|---|---|
| `download` is refused (`download --list-answers` stays allowed; it connects to nothing) | changing a PLC is for a person at the PC |
| every word of a request that is a rooted path must lie inside a root | the remote side cannot read or write elsewhere on the PC |
| any `..` segment is refused | no climbing out of a root |
| relative paths are inside the first root, which becomes the working directory | the client uses short relative job paths |
| `--attach` is refused, and `--project` or `TIA_PROJECT` must be inside a root | it cannot take over a TIA Portal a person has open |
| `file put\|get\|list\|delete`, 64 MB per file, base64 | files travel in the session; no shared folder, no scp |

**Download guard outside remote mode** (`src/TargetCommands.cs`): `download` is also refused when `CLAUDECODE` is set, that is, when an AI agent started the process.

## 2. The HTTP bridge (`python/bridge/server.py`)

The bridge is a small server on the PC, using only Python's standard library. It turns HTTPS requests into serve requests.

### Threads
- HTTP requests are handled in threads (`ThreadingHTTPServer`).
- **One worker** passes jobs to the single `tia.exe serve --remote` process, in order.
- A **watcher** ends idle leases.

### State
- **The TIA session** starts with the first job. It is dropped when it fails, and the next job starts it again.
- **The lease** is one at a time, so two clients never interleave `project use` and imports in one project. A lease idle for `--idle` seconds (600 by default) ends; the bridge then queues `project close`, so the next client starts on no project.
- **Jobs** are kept for an hour after they finish.

### Requests

| Request | Answer |
|---|---|
| `GET /v1/health` | `{"ok", "tia": "running"\|"stopped", "lease"}` |
| `POST /v1/lease` | `{"lease", "idle"}`; 409 when another client holds it |
| `DELETE /v1/lease` (`X-Lease`) | queues `project close`, frees the lease |
| `POST /v1/commands` `{"words": [...]}` (`X-Lease`) | 202 `{"id"}`; 403 for `download`; 400 for anything that is not a list of strings |
| `GET /v1/commands/<id>?wait=<s>` | `{"state": "queued"\|"running"\|"done", "reply"}`; it waits at most 25 s |

Every request needs `Authorization: Bearer <token>`. Without it, the answer is 401 and nothing else is said.

### Design choices

| Choice | Reason |
|---|---|
| Commands as jobs, polled | Cloudflare ends a proxied request after about 100 s; starting TIA Portal takes about 30 s and a compile can take longer |
| Listens on 127.0.0.1 only | only `cloudflared`, on the same PC, reaches it |
| Its own token, besides Cloudflare Access | a mistake in the Access setup alone does not open the PC; the token is compared in constant time |
| Python, not a listener in `tia.exe` | testable on any machine; no Windows URL reservation (`netsh http`) for HttpListener; Python is on the PC already for the extension and the web monitor |
| Download refused here and in `tia.exe` | either check alone holds |
| The file channel only under `plc-coding/` of the first root | `tia.exe` allows any path inside the roots; the bridge allows only the clients' own session folders, so projects, backups and anything else in the roots cannot be read, replaced or deleted through it |
| Token and settings in `%LOCALAPPDATA%\plc-coding`, outside the roots | found on the first deployment: in the work folder, a client could replace `bridge.json`, which names the program `start-bridge.ps1` runs |

### Limits
- Requests are at most 100 MB, which fits a 64 MB file in base64.
- The bridge does no TLS itself: `cloudflared` carries HTTPS, and between `cloudflared` and the bridge traffic stays on 127.0.0.1.

## 3. Session clients

There are three classes with one command API (`run(*words)`, `plc()`, `blocks.export(...)` and the rest):

| Class | Transport | Lock |
|---|---|---|
| `tia.Tia` | starts `tia.exe serve` locally | `ProjectLock`, a file lock per project path |
| `tia.remote.RemoteTia` | `ssh host tia.exe serve --remote ...` | none here; one serve per SSH session |
| `bridge.client.HttpTia` | HTTPS to the bridge; polls jobs | the bridge's lease |

Paths go through four hooks, which a remote session overrides:

| Hook | Local | Remote |
|---|---|---|
| `_send(path)`: a file or folder the command reads | made absolute | uploaded to `plc-coding/<session>/in/<n>/`; the remote path is passed on |
| `_receive(path)`: where the command writes | made absolute | `plc-coding/<session>/out/<n>/` there; noted for fetching |
| `_received(result)`: after the command | unchanged | fetches what was written into `path`, maps remote paths in the result to local ones, deletes the remote copy |
| `_there(path)`: a path that lives on the PC, such as a project | made absolute | passed as written |

Closing a remote session deletes its `plc-coding/<session>/` folder on the PC.

**Behind Cloudflare Access**, `HttpTia` sends `CF-Access-Client-Id` and `CF-Access-Client-Secret` from the environment.

## 4. The adapter (`python/plcc/siemens.py`)

| Step | tia-cli commands |
|---|---|
| pull | `project use`; `project info`; `devices`; for each PLC: `device attribute "" --device`, then `types\|tags\|blocks list` and `export`, then `source export` for each SCL block, DB and data type |
| verify | none: `sclang.audit` on `software/`, plus a schema check of `hardware/changes.json` |
| push | (verify offline first); `project use`; `project archive backups <name>-before-push-<time>`; hardware ops (`device add\|plug\|ip\|attribute`); `types import`; `tags import`; `source import` (`.udt`, then `.scl`, then `.db`); `blocks import` (LAD/FBD XML); `compile --device` for each PLC; `project save` only without compile errors |
| compile | `project use`; `compile --device` for each PLC |

### Push rules
- **What is sent:** only files whose hash changed since the pull.
- **SCL, DBs and data types** go back as text sources from `src/`, and their XML is ignored. LAD, FBD and other blocks go back as XML.
- **Order:** types first, so the blocks that use them compile.
- **Before anything is sent:** `verify` must find no errors; `--force` overrides it, and its findings then become warnings.
- **After the imports, a compile:** TIA imports SCL that does not compile without complaint (seen on the first deployment, where a broken block was saved). So push compiles before it saves.
- **On any failure** (an import, or a compile error): the push stops, `project close` drops what was imported, nothing is saved, and the files stay marked as changed.
- **Hardware:** the change list is applied once, then moved to `logs/`.
- **Nothing is deleted** in the project.

### Text sources
- **Exported** for blocks whose language is SCL, for every DB and for every data type, unless the block is know-how protected.
- **LAD and FBD** have no text source; their XML is what is edited, through tools, and what `sclang` checks.

## 5. Constraints that come from TIA Portal

| Constraint | Effect here |
|---|---|
| Openness approval of each program, at the desktop | approve `tia.exe` once interactively; the launcher keeps that approval |
| The user must be in the "Siemens TIA Openness" group | `build-windows.ps1` checks it |
| A project is open in one TIA Portal only | the lease (remote) and `ProjectLock` (local) |
| Starting TIA Portal takes about 30 s; a warm compile 0.4 to 1.5 s | one long-lived serve per bridge; jobs and polling |
| Import order matters (data types before users) | the push order above |
| Compile messages come as a tree (PLC > Program blocks > block > message), each level marked with the worst state below it; an SCL message starts with its line counted from `BEGIN` (BEGIN is 1) | folded into one entry per real message with the path as its object; the line is mapped to `src/<block>.scl` (on the real PC it matched verify's line) |
| TIA Portal may need a desktop session (licence and dialogs) | run the bridge at the desktop of the approving user; as a service, not yet tried |
| The Openness API changes between major versions (V21 broke V20 code) | build per TIA version (`-TiaVersion` in `build-windows.ps1`) |

## 6. Tests

| Test | Covers | Runs on |
|---|---|---|
| `tests/Tests.cs` | argument parsing, the remote path rule, and more | Windows with TIA installed (no TIA Portal started) |
| `python/test_tia.py` | the local client against a fake serve | anywhere |
| `python/test_remote.py` | `RemoteTia`'s sending, fetching and clean-up | anywhere |
| `python/test_bridge.py` | token, lease, jobs, download refused, idle lease | anywhere |
| `python/test_plcc.py` | pull, verify, status, push, compile, directly and through the bridge | anywhere |
| `python/fake_serve.py` | the stand-in for `tia.exe serve --remote` used by the last three | — |

**Not yet tested:** the C# remote mode built and run, and a real TIA Portal behind the bridge. That is the first job of a deployment ([deploy.md](deploy.md), *Acceptance*).
