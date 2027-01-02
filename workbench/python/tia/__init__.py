"""Python API for TIA Portal Openness, over ``tia.exe serve``.

One ``Tia`` object is one TIA Portal session::

    with Tia(project=r"C:\\Projects\\Line1\\Line1.ap21", no_save=True) as tia:
        for block in tia.plc().blocks.list():
            print(block["folder"], block["name"])

Only the standard library is used. The executable is taken from ``exe``, else the
``TIA_CLI`` environment variable, else this repository's Release build.
"""
import contextlib
import threading
import uuid
import hashlib
import tempfile
import time
import json
import os
import subprocess
import sys
from pathlib import Path

__all__ = ["Tia", "Plc", "TiaError"]

_MARKER = "\x1e"  # starts every reply line of 'tia serve'
_BUILT = Path(__file__).resolve().parents[2] / "bin" / "Release" / "net48" / "tia.exe"


class TiaError(Exception):
    """A command failed. ``code`` is the exit code (1 failed, 2 wrong usage)."""

    def __init__(self, message, code=1, output="", data=None):
        super().__init__(message)
        self.code = code
        self.output = output
        self.data = data


class Stopped(BaseException):
    """A person stopped the job. Not an Exception: what goes on after one object failed must not go on after this."""


class Stop:
    """A person's wish that a job ends. It ends before its next request to TIA Portal; what is not saved is dropped.
    Once it saves the project or loads a PLC it goes on to its end: stopped there, the files would not know what TIA has."""

    TEXT = "stopped at your request, before this step changed the TIA project or a PLC"

    def __init__(self):
        self._lock = threading.Lock()
        self.wanted = self.final = self._told = False

    def ask(self):
        """Whether the job will stop."""
        with self._lock:
            self.wanted = self.wanted or not self.final
            return self.wanted

    def before(self, words):
        with self._lock:
            if self.wanted and not self._told:  # once: closing the project takes requests too
                self._told = True
                raise Stopped(self.TEXT)
            if not self._told and (tuple(words[:2]) == ("project", "save") or words[:1] == ["download"]):
                self.final = True


_job = threading.local()


@contextlib.contextmanager
def stoppable(stop):
    """What this thread does in here ends when stop.ask() was called."""
    _job.stop = stop
    try:
        yield
    finally:
        _job.stop = None


def next_step(words=()):
    """Called before every request to TIA Portal, and while waiting for a turn."""
    stop = getattr(_job, "stop", None)
    if stop is not None:
        stop.before([str(word) for word in words])


class OldTool(TiaError):
    """tia.exe or the bridge is older than these tools and lacks the command."""


def _path(value):
    # tia.exe runs in its own working directory, so relative paths are resolved here.
    return os.path.abspath(os.fspath(value))


def _options(**values):
    """--name value for each value that is set; --name alone for True."""
    words = []
    for name, value in values.items():
        if value is None or value is False:
            continue
        words.append("--" + name.replace("_", "-"))
        if value is not True:
            words.append(str(value))
    return words


def _lock_file(file, take):
    """Takes (without waiting: OSError when another holds it) or gives back a lock on the file's first byte."""
    try:
        import msvcrt
    except ImportError:  # not Windows: the tests and a remote session's client
        import fcntl
        fcntl.flock(file.fileno(), (fcntl.LOCK_EX | fcntl.LOCK_NB) if take else fcntl.LOCK_UN)
        return
    msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK if take else msvcrt.LK_UNLCK, 1)


class ProjectLock:
    """Held while a session has a project open, across processes: TIA opens a project only once."""

    def __init__(self, project, seconds=600):
        key = hashlib.sha1(os.path.normcase(_path(project)).encode()).hexdigest()[:16]
        self._file = open(os.path.join(tempfile.gettempdir(), f"tia-project-{key}.lock"), "a+b")
        deadline = time.monotonic() + seconds
        said = False
        while True:
            try:
                self._file.seek(0)
                _lock_file(self._file, True)
                return
            except OSError:
                if time.monotonic() > deadline:
                    self._file.close()
                    raise TiaError(f"another job has had {project} open for {seconds} seconds") from None
                if not said:
                    print("Waiting for another TIA Portal job on this project…", file=sys.stderr, flush=True)
                    said = True
                time.sleep(1)

    def release(self):
        if not self._file.closed:
            self._file.seek(0)
            _lock_file(self._file, False)
            self._file.close()


def _reads_only(words):
    words = [str(word) for word in words]
    if words[0] in ("info", "devices", "catalog", "interfaces", "compare-online", "file") or words[1:2] in (["list"], ["export"], ["info"], ["archive"]):
        return True
    if words[:2] == ["station", "addresses"] or (words[:2] == ["station", "io"] and len(words) == 3):
        return True
    return words[:2] == ["device", "attribute"] and not (len(words) > 2 and not words[2].startswith("--"))


class SharedSession:
    """One TIA Portal kept running for job after job, released after a while without any.

    Only one job runs at a time. A project stays open between jobs that left it as saved;
    anything imported or compiled but not saved is discarded by closing the project.
    """

    def __init__(self, idle=180, factory=None, lock=None, remote=False):
        self.idle = idle
        self._spell = (lambda project: os.fspath(project)) if remote else _path  # a remote path stays as written
        self._factory = factory or (lambda: Tia(no_save=True))
        self._make_lock = lock or ProjectLock
        self._remote, self._owner = remote, uuid.uuid4().hex
        self._mutex = threading.RLock()
        self._tia = self._project = self._lock = self._timer = self._turn = None

    @property
    def held(self):
        """The project that is locked for this session, or None."""
        return self._project

    @contextlib.contextmanager
    def open(self, project):
        """A session on the project (None: on no project yet, to create one)."""
        while not self._mutex.acquire(timeout=0.5):  # another job of ours: this one can be stopped while it waits
            next_step()
        try:
            if self._timer:
                self._timer.cancel()
            turn = self._turn = BridgeTurn(self._owner) if self._remote else None  # for this job only, not while idle
            try:
                if turn and turn.moved:
                    self._project = None  # another process may have opened its own: ours is opened again
                wanted = None if project is None else os.path.normcase(self._spell(project))
                if wanted is None or wanted != self._project:
                    self._leave()
                    if project is not None:
                        self._lock = self._make_lock(project)
                if self._tia is None:
                    self._tia = self._factory()
                if turn and turn.moved and wanted is None:
                    self._tia.run("project", "close", check=False)
                if wanted != self._project:
                    self._tia.run("project", "use", self._spell(project))
                    self._project = wanted
                yield self._tia
                if wanted is None:
                    self._tia.run("project", "close")  # the one just created
                elif self._tia.dirty:
                    self._tia.run("project", "close")  # opened again by the next command that needs it
            except BaseException:
                self.release()  # its state is unknown: start afresh next time
                raise
            finally:
                self._turn = None
                if turn:
                    turn.release()
            self._timer = threading.Timer(self.idle, self._expire)
            self._timer.daemon = True
            self._timer.start()
        finally:
            self._mutex.release()

    def _leave(self):
        if self._tia is not None and self._project is not None:
            self._tia.run("project", "close")
        self._project = None
        if self._lock:
            self._lock.release()
            self._lock = None

    def _expire(self):
        if self._mutex.acquire(blocking=False):  # a job that just started keeps it
            try:
                self.release()
            finally:
                self._mutex.release()

    def release(self):
        """Closes TIA Portal and gives the project free, and the bridge to others."""
        with self._mutex:
            if self._timer:
                self._timer.cancel()
            tia, self._tia, self._project = self._tia, None, None
            try:
                if tia is not None and self._remote:
                    self._close_remote(tia)
                elif tia is not None:
                    tia.close()
            finally:
                if self._lock:
                    self._lock.release()
                    self._lock = None

    def _close_remote(self, tia):
        if self._turn:  # in a job that failed
            return tia.close(turn=True)
        try:
            turn = BridgeTurn(self._owner, seconds=0, look=True)
        except TiaError:
            return tia.close()  # another process is in a job with the lease we share: it gives it back itself
        try:
            tia.close(turn=not turn.moved)  # moved: the one that was last has it, perhaps with its project open
        finally:
            turn.release()


#: Set by a long-running program (the VS Code extension's server) to share one TIA Portal.
shared = None


def bridge_url():
    """The plc-coding bridge to use instead of a local TIA Portal (PLC_BRIDGE_URL), or ""."""
    return os.environ.get("PLC_BRIDGE_URL", "").strip()


def bridge_session(lease=True):
    """A session through the bridge; the editor's processes share its lease. lease=False: only take it when something
    needs it, for who reads and writes a PLC."""
    from bridge.client import HttpTia
    return HttpTia(bridge_url(), keep_lease=True, lease=lease)


class BridgeTurn:
    """Held for one job, across processes. The bridge has one TIA Portal with one project open, and this user's
    processes share its lease: without taking turns, one job's "project use" switches the project under another
    job, which then compiles and saves the wrong one.

    ``moved``: another process had a turn since this owner's last one, so the bridge may hold another project.
    ``look``: only find that out, without becoming the last one."""

    _here = threading.local()

    def __init__(self, owner, seconds=600, url=None, look=False):
        from bridge import credentials
        if getattr(self._here, "held", False):  # waiting for ourselves would never end
            raise TiaError("a bridge job started inside another one: it would switch the project under it")
        url = credentials.key(url or bridge_url())
        folder = credentials.path().parent  # where the shared lease is kept: the same processes share both
        folder.mkdir(parents=True, exist_ok=True)
        file = folder / f"turn-{hashlib.sha1(url.encode()).hexdigest()[:12]}.lock"
        self._file = open(os.open(file, os.O_RDWR | os.O_CREAT, 0o600), "r+b", buffering=0)
        deadline, said = time.monotonic() + seconds, False
        while True:
            try:
                self._file.seek(0)
                _lock_file(self._file, True)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    self._file.close()
                    raise TiaError(f"another job has been using TIA Portal on the bridge for {seconds} seconds: "
                                   "try again when it is done") from None
                if not said:
                    print("Waiting for another job on the bridge…", file=sys.stderr, flush=True)
                    said = True
                try:
                    next_step()
                except Stopped:
                    self._file.close()
                    raise
                time.sleep(0.2)
        self._file.seek(1)  # the first byte is the lock
        self.moved = self._file.read() != owner.encode()
        if not look:
            self._file.seek(0)
            self._file.write(b" " + owner.encode())
            self._file.truncate()
        self._here.held = True

    def release(self):
        if not self._file.closed:
            self._here.held = False
            self._file.seek(0)
            _lock_file(self._file, False)
            self._file.close()

    def __enter__(self):
        return self

    def __exit__(self, *exception):
        self.release()


class _NoLock:
    """The lock on a project: over the bridge the turn does it, and the project is not on this machine."""

    def __init__(self, project=None):
        pass

    def release(self):
        pass


def shared_session(idle=180):
    """The SharedSession for a long-running program: local TIA, or the bridge when PLC_BRIDGE_URL is set."""
    if bridge_url():
        return SharedSession(idle=idle, factory=bridge_session, lock=_NoLock, remote=True)
    return SharedSession(idle=idle)


@contextlib.contextmanager
def session(project):
    """A session for one job on a saved project, or on none; nothing is saved unless the job does.
    With PLC_BRIDGE_URL set, TIA Portal runs on the bridge's PC and the project is a path there."""
    if shared is not None:
        with shared.open(project) as tia:
            yield tia
    elif bridge_url():
        with BridgeTurn(uuid.uuid4().hex):
            tia = bridge_session()
            try:
                if project is not None:
                    tia.run("project", "use", os.fspath(project))
                else:  # as a TIA Portal of its own would: the bridge's may still hold the last job's project
                    tia.run("project", "close", check=False)
                yield tia
            finally:
                tia.close(turn=True)  # others need not wait until it ends by itself
    else:
        with Tia(project=project, no_save=True) as tia:
            yield tia


class Tia:
    """A running ``tia serve`` process: TIA Portal starts with the first command that needs it."""

    def __init__(self, project=None, *, attach=None, ui=False, upgrade=False,
                 save=False, no_save=False, exe=None, command=None):
        """``attach`` is a process id or "auto". ``command`` replaces the executable (for tests)."""
        if command is None:
            exe = exe or os.environ.get("TIA_CLI") or _BUILT
            if not os.path.isfile(exe):
                raise TiaError(f"tia.exe not found: {exe} (build it, or set TIA_CLI)")
            command = [os.fspath(exe)]
        arguments = [*command, "serve", *_options(
            project=None if project is None else _path(project),
            attach=attach, ui=ui, upgrade=upgrade, save=save, no_save=no_save)]
        self._lock = None if project is None else ProjectLock(project)
        try:
            self._process = subprocess.Popen(
                arguments, stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf-8")
        except OSError:
            self._unlock()
            raise
        self.dirty = False
        #: What the last command printed.
        self.output = ""
        #: Its notes and warnings, such as "Project saved." or unanswered download questions.
        self.notes = ""

    def __enter__(self):
        return self

    def __exit__(self, *exception):
        self.close()

    def close(self):
        """Ends the session; TIA Portal closes if this session started it."""
        try:
            self._process.stdin.close()  # also when tia has already exited
        except OSError:
            pass
        self._process.wait()
        self._process.stdout.close()
        self._unlock()  # tia has ended, so the project is closed

    def _unlock(self):
        if self._lock:
            self._lock.release()

    def _request(self, words):
        next_step(words)
        process = self._process
        try:
            process.stdin.write(json.dumps([str(word) for word in words]) + "\n")
            process.stdin.flush()
        except (OSError, ValueError):
            raise TiaError("the tia session has ended") from None
        for line in process.stdout:
            if line.startswith(_MARKER):
                return json.loads(line[len(_MARKER):])
            sys.stderr.write(line)  # anything TIA itself wrote
        raise TiaError(f"tia ended without a reply (exit code {process.wait()})")

    # Paths. A local session passes them on, made absolute; tia.remote.RemoteTia sends files to the
    # Windows machine and fetches what a command wrote.
    def _send(self, path):
        """A file or folder the command reads."""
        return _path(path)

    def _receive(self, path):
        """A folder or file the command writes, to be had here afterwards."""
        return _path(path)

    def _there(self, path):
        """A path on the machine that runs TIA Portal, such as a project folder."""
        return _path(path)

    def _received(self, data):
        """The command's result, with what it wrote fetched and its paths made local."""
        return data

    def run(self, *words, check=True):
        """Runs any command of ``tia help`` and returns its structured result, if it has one.

        With ``check=False`` a failed command that still has a result (compile errors,
        a partly failed import or export) returns it instead of raising.
        """
        return self._took(words, self._request(words), check)

    def run_many(self, commands, check=True):
        """Several commands, one after the other; the results, or with check=False a TiaError in place of each
        that failed. Through the bridge they travel together."""
        found = []
        for words, reply in zip(commands, self._requests(commands)):
            try:
                found.append(self._took(tuple(words), reply, True))
            except TiaError as error:
                if check:
                    raise
                found.append(error)
        return found

    def _requests(self, commands):
        return [self._request(words) for words in commands]

    def _took(self, words, reply, check):
        #: Whether the open project may differ from what is saved on disk.
        if words[:1] == ("project",) and words[1:2] in (("save",), ("close",), ("use",)):
            self.dirty = False
        elif not _reads_only(words):
            self.dirty = True
        self.output, self.notes = reply["out"], reply["err"]
        code, data = reply["code"], reply["data"]
        if code != 0 and (check or data is None or code == 2):
            raise TiaError((self.notes or self.output).strip(), code, self.output, data)
        return data

    def set_setting(self, name, value, item=None, device=None):
        """Sets one setting of one item (the CPU, a module, an interface) of the PLC's station.

        Modules share setting names (Name, Author, PotentialGroup): without the item, a name that several
        have is refused, because it would have to be set on all of them."""
        where = _options(device=device)
        if item is None:
            items = [s["item"] for s in self.run("device", "attribute", name, *where)
                     if s["name"].lower() == name.lower() and s.get("writable", True)]
            if len(items) != 1:
                raise TiaError(f"{name}: " + (f"{len(items)} items have it ({', '.join(items[:6])}…): say which one"
                                              if items else "no writable setting has this name"), 2)
            item = items[0]
        try:
            return self.run("device", "setting", item, name, value, *where)
        except TiaError as error:
            if "device add|plug|ip|attribute" in str(error):
                raise OldTool("the tia.exe in use cannot set one item's setting: update it (scripts/update.ps1 on the "
                              "TIA PC, then restart the bridge)", 2) from None
            raise

    # Session and project

    def info(self):
        return self.run("info")

    def create_project(self, directory, name):
        """Returns the path of the new project file."""
        return self.run("project", "new", self._there(directory), name)

    def retrieve_project(self, archive, directory):
        return self.run("project", "retrieve", self._send(archive), self._there(directory))

    def archive_project(self, directory, name):
        return self.run("project", "archive", self._there(directory), name)

    def project_info(self):
        return self.run("project", "info")

    def save_project(self):
        """For a session opened with ``no_save``."""
        self.run("project", "save")

    def set_simulation(self, enabled=True):
        """Blocks must be compiled with this on before PLCSIM accepts them."""
        self.run("project", "simulation", "on" if enabled else "off")

    def devices(self):
        return self.run("devices")

    def catalog(self, text):
        return self.run("catalog", text)

    def add_device(self, type_identifier, name, station=None):
        self.run("device", "add", type_identifier, name, *([station] if station else []))
        return self.plc(name)

    def upload(self, address, interface, *, number=None, trust_plc=False):
        """Reads the station at an address into the open project. The PLC is only read."""
        return self.run("upload", *_options(address=address, interface=interface, number=number,
                                             trust_plc=trust_plc), check=False)

    def plc(self, name=None):
        """The PLC of that name, or the only one. The name is checked by the first command."""
        return Plc(self, name)


class _Objects:
    """Blocks, data types or tag tables of a PLC or software unit."""

    def __init__(self, plc, kind):
        self._plc = plc
        self._kind = kind

    def list(self, name=None):
        """Dictionaries with name, folder and, by kind, type, number, language, consistent or tags."""
        return self._plc._run(self._kind, "list", *_options(name=name))

    def export(self, directory, name=None, format="xml", check=True, with_offsets=False):
        """Returns the files written. ``format`` is "xml" or "sd" (blocks and types)."""
        tia = self._plc.tia
        return tia._received(self._plc._run(self._kind, "export", tia._receive(directory),
                                            *_options(name=name, format=format, with_offsets=with_offsets), check=check))

    def renumber_all(self, pairs):
        """[(name, number)] in one command; blocks may swap numbers."""
        self._plc._run(self._kind, "renumber", *(str(word) for pair in pairs for word in pair))

    def renumber(self, name, number):
        self._plc._run(self._kind, "number", name, str(number))

    def delete(self, name):
        self._plc._run(self._kind, "delete", name)

    def import_files(self, *paths, folder=None, check=True):
        """Returns {"imported": [...], "failed": [{"file", "error"}]}."""
        return self._plc._run(self._kind, "import", *map(self._plc.tia._send, paths),
                              *_options(folder=folder), check=check)


class Plc:
    def __init__(self, tia, name=None, unit=None):
        self.tia = tia
        self.name = name
        self.unit_name = unit
        self.blocks = _Objects(self, "blocks")
        self.types = _Objects(self, "types")
        self.tags = _Objects(self, "tags")
        self.watch = _Objects(self, "watch")  # TIA's watch tables

    def _run(self, *words, check=True):
        return self.tia.run(*words, *_options(device=self.name, unit=self.unit_name), check=check)

    def plug_module(self, type_identifier, name, slot):
        self._run("device", "plug", type_identifier, name, slot)

    def set_ip(self, address, mask=None):
        self._run("device", "ip", address, *_options(mask=mask))

    def units(self):
        return self._run("units", "list")

    def unit(self, name):
        """The same operations inside a software unit."""
        return Plc(self.tia, self.name, name)

    def import_sources(self, *paths, keep=False):
        """Generates blocks from text sources, in the order given."""
        self._run("source", "import", *map(self.tia._send, paths), *_options(keep=keep))

    def export_source(self, file, *names, with_dependencies=False):
        self.tia._received(self._run("source", "export", self.tia._receive(file), *names,
                                     *_options(with_deps=with_dependencies)))
        return _path(file)

    def compile(self, hardware=False):
        """Returns state, errors, warnings and messages; compile errors do not raise."""
        return self._run("compile", *_options(hardware=hardware), check=False)

    def interfaces(self):
        return self._run("interfaces")

    def download(self, mode, interface, *, confirm=False, number=None, target=None, allow_stop=False,
                 start=True, hardware=False, changes=False, trust_plc=False, answers=None):
        """Changes a PLC or PLCSIM instance, so it needs ``confirm=True``.

        ``answers`` maps questions of ``tia download --list-answers`` to choices. Passwords
        come from the environment (TIA_PLC_PASSWORD) as it was when the session started.
        Questions left open are in ``tia.notes``.
        """
        from human_only import require_person
        require_person("download")
        if not confirm:
            raise TiaError("download changes a PLC: check the target, then pass confirm=True", 2)
        words = _options(mode=mode, interface=interface, number=number, target=target,
                         allow_stop=allow_stop, no_start=not start, hardware=hardware,
                         changes=changes, trust_plc=trust_plc, yes=True)
        for question, choice in (answers or {}).items():
            if isinstance(choice, bool):
                choice = "true" if choice else "false"
            words += ["--answer", f"{question}={choice}"]
        return self._run("download", *words, check=False)
