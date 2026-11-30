"""The funnel: the ONE door between PostHawk and the internet.

The rule: nothing in PostHawk talks to the internet except through this file,
and only when ALL of these are true:
    1. the funnel is switched OPEN (it starts CLOSED every time PostHawk starts)
    2. a plugin listed that exact destination in its plugin.json ("network")
    3. you approved that destination on the Internet page

Every attempt, allowed or refused, is written in plain words to
logs/network.log and shown on the Internet page.

The guard: when PostHawk starts, a guard is put on Python's own networking.
Any code in this program (a plugin, or a library a plugin uses) that tries to
connect, look up a web address or listen for connections OUTSIDE the funnel is
stopped and reported. Connections to this same computer ("loopback") are
allowed, because they never leave the machine.

Honest limit: the guard works inside Python. A plugin that runs a separate
program (for example a video encoder) or uses a non-Python library with its own
networking is not covered by it. The outer wall (wall.py) covers those: Windows'
own firewall blocks every program PostHawk starts, and the funnel opens only while
that wall is up (the `gate`). docs/NETWORK_FUNNEL.md explains both.
"""
import codecs
import collections
import ipaddress
import json
import os
import select
import socket
import ssl
import threading
import time

from .activity import rotate

# Every connection to a named address makes Python turn the name into bytes with its "idna" encoding. Python
# finds an encoding by importing a module the first time it is asked for, and if that one import fails it
# remembers the encoding as unknown for as long as the program runs: every later connection then fails with
# "LookupError: unknown encoding: idna". The plugin loader (plugins.py, _load) edits the module search path
# while other plugins' threads are already running, and an import made in just that moment can miss a module
# that is there. So the encoding is looked up here once, when the funnel is first imported: in the main
# thread, before any plugin thread exists. (docs/DEV_NOTES.md, section 11; docs/BUILD_LOG.md, step 84.)
try:
    codecs.lookup("idna")
except LookupError:                     # never a reason not to start; a connection would say so itself
    pass


class Blocked(OSError):
    """Raised when something tries to use the internet in a way the funnel does not allow."""


_local = threading.local()
_guard = {"on": False, "report": None}


def _inside_funnel():
    return getattr(_local, "depth", 0) > 0


class _Pass:
    """Marks 'this thread is inside the funnel right now', so the guard lets it through."""

    def __enter__(self):
        _local.depth = getattr(_local, "depth", 0) + 1

    def __exit__(self, *exc):
        _local.depth -= 1


def is_local(host):
    """True for this computer itself (localhost, 127.x.x.x, ::1)."""
    if isinstance(host, (bytes, bytearray)):
        host = host.decode("ascii", "ignore")
    if not isinstance(host, str):
        return False
    h = host.strip().strip("[]").split("%")[0].lower()
    if h in ("localhost", "localhost.localdomain"):
        return True
    try:
        return ipaddress.ip_address(h).is_loopback
    except ValueError:
        return False


def _refuse(what, host):
    report = _guard["report"]
    if report:
        try:
            report(f"BLOCKED outside the funnel: {what} {host} (asked by {threading.current_thread().name})")
        except Exception:
            pass
    raise Blocked(f"PostHawk blocked {what} {host!r}: only the funnel may use the internet.")


def _check(what, address):
    if _inside_funnel():
        return
    if isinstance(address, tuple) and address:
        if not is_local(address[0]):
            _refuse(what, address[0])
    # anything that is not a (host, port) pair is a local-only kind of address


def install_guard(report=None):
    """Put the guard on Python's networking. Safe to call more than once."""
    _guard["report"] = report
    if _guard["on"]:
        return
    _guard["on"] = True
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex
    real_sendto = socket.socket.sendto
    real_bind = socket.socket.bind
    real_getaddrinfo = socket.getaddrinfo
    real_gethostbyname = socket.gethostbyname
    real_gethostbyname_ex = socket.gethostbyname_ex
    real_gethostbyaddr = socket.gethostbyaddr
    real_getnameinfo = socket.getnameinfo

    def connect(self, address):
        _check("a connection to", address)
        return real_connect(self, address)

    def connect_ex(self, address):
        _check("a connection to", address)
        return real_connect_ex(self, address)

    def sendto(self, data, *args):
        if args:
            _check("sending data to", args[-1])
        return real_sendto(self, data, *args)

    def bind(self, address):
        _check("listening for connections on", address)
        return real_bind(self, address)

    def getaddrinfo(host, *args, **kwargs):
        if host is not None and not _inside_funnel() and not is_local(host):
            _refuse("looking up the address of", host)
        return real_getaddrinfo(host, *args, **kwargs)

    def gethostbyname(host):
        if not _inside_funnel() and not is_local(host):
            _refuse("looking up the address of", host)
        return real_gethostbyname(host)

    def gethostbyname_ex(host):
        if not _inside_funnel() and not is_local(host):
            _refuse("looking up the address of", host)
        return real_gethostbyname_ex(host)

    def gethostbyaddr(address):
        if not _inside_funnel() and not is_local(address):
            _refuse("looking up the name of", address)
        return real_gethostbyaddr(address)

    def getnameinfo(sockaddr, flags):
        if not _inside_funnel() and isinstance(sockaddr, tuple) and sockaddr and not is_local(sockaddr[0]):
            _refuse("looking up the name of", sockaddr[0])
        return real_getnameinfo(sockaddr, flags)

    socket.socket.connect = connect
    socket.socket.connect_ex = connect_ex
    socket.socket.sendto = sendto
    socket.socket.bind = bind
    socket.getaddrinfo = getaddrinfo
    socket.gethostbyname = gethostbyname
    socket.gethostbyname_ex = gethostbyname_ex
    socket.gethostbyaddr = gethostbyaddr
    socket.getnameinfo = getnameinfo


def guard_is_on():
    return _guard["on"]


class Connection:
    """An open, approved connection. Counts every byte so the Internet page can show it."""

    def __init__(self, funnel, plugin, host, port, sock):
        self.funnel = funnel
        self.plugin, self.host, self.port = plugin, host, port
        self.opened = time.time()
        self.sent = 0
        self.received = 0
        self.closed = False
        self._sock = sock
        self._buf = b""

    def send(self, data):
        if isinstance(data, str):
            data = data.encode("utf-8")
        self._sock.sendall(data)
        self.sent += len(data)

    def _more(self, size):
        data = self._sock.recv(size)
        self.received += len(data)
        return data

    def recv(self, size=4096):
        """Up to `size` bytes; b'' means the other side closed the connection."""
        if self._buf:                       # left over from readline()
            data, self._buf = self._buf[:size], self._buf[size:]
            return data
        return self._more(size)

    def read(self, size):
        """Exactly `size` bytes, or fewer only when the other side closed the connection first."""
        if len(self._buf) >= size:
            data, self._buf = self._buf[:size], self._buf[size:]
            return data
        data = bytearray(self._buf)
        self._buf = b""
        while len(data) < size:
            chunk = self._more(min(65536, size - len(data)))
            if not chunk:
                break
            data += chunk
        return bytes(data)

    def readline(self, limit=65536):
        """One line of text without its line ending, or None when the connection has closed."""
        while b"\n" not in self._buf and len(self._buf) < limit:
            chunk = self._more(4096)
            if not chunk:
                break
            self._buf += chunk
        if not self._buf:
            return None
        line, sep, rest = self._buf.partition(b"\n")
        self._buf = rest
        return line.rstrip(b"\r").decode("utf-8", "replace")

    def settimeout(self, seconds):
        self._sock.settimeout(seconds)

    def waiting(self, seconds=0.0):
        """True when something has arrived for recv() (checked without reading; waits up to `seconds`)."""
        if self._buf:
            return True
        pending = getattr(self._sock, "pending", None)          # bytes already decrypted (TLS)
        if pending is not None and pending():
            return True
        try:
            ready, _, _ = select.select([self._sock], [], [], seconds)
        except (OSError, ValueError):                           # closed: recv() will say so
            return True
        return bool(ready)

    def close(self, why="closed by the plugin"):
        if self.closed:
            return
        self.closed = True
        try:                                # wakes up a plugin that is waiting to read, at once
            socket.socket.shutdown(self._sock, socket.SHUT_RDWR)
        except (OSError, TypeError, AttributeError):
            pass
        try:
            self._sock.close()
        except OSError:
            pass
        self.funnel._closed(self, why)


class Funnel:
    def __init__(self, data_dir, logs_dir, bus=None, gate=None):
        """gate() -> (yes, why): asked before the funnel opens; the funnel stays closed unless it says yes.
        PostHawk passes the outer wall's ready() (wall.py). None: no gate (the funnel's own tests)."""
        self.bus = bus
        self.gate = gate
        self._file = data_dir / "funnel_approved.json"
        self._log_path = logs_dir / "network.log"
        rotate(self._log_path)
        self._lock = threading.RLock()
        self._open = False
        self._declared = {}                 # (plugin, host, port) -> why
        self._approved = set()              # (plugin, host, port)
        self._conns = []
        self.recent = collections.deque(maxlen=300)
        self._load()

    # ---- the log ---------------------------------------------------------------
    def note(self, text, kind="info"):
        """kind: info | open | refused | blocked | closed"""
        line = {"time": time.strftime("%H:%M:%S"), "text": text, "kind": kind}
        with self._lock:
            self.recent.append(line)
            try:
                with open(self._log_path, "a", encoding="utf-8") as f:
                    f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} | {kind:<7} | {text}\n")
            except OSError:
                pass
        if self.bus:
            self.bus.publish("net", line)

    def start_guard(self):
        install_guard(lambda text: self.note(text, "blocked"))
        self.note("The guard is on. The funnel is closed. PostHawk cannot reach the internet.")

    # ---- approvals (only the window calls approve) -------------------------------
    def _load(self):
        try:
            with open(self._file, "r", encoding="utf-8") as f:
                for item in json.load(f).get("approved", []):
                    self._approved.add((str(item["plugin"]), str(item["host"]).lower(), int(item["port"])))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass

    def _save(self):
        data = {"approved": [{"plugin": p, "host": h, "port": n} for (p, h, n) in sorted(self._approved)]}
        try:
            tmp = self._file.with_name(self._file.name + ".tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            os.replace(tmp, self._file)
        except OSError as e:
            self.note(f"Could not save approvals: {e}")

    def declare_all(self, wants):
        """wants: [(plugin_id, host, port, why)] collected from every plugin.json."""
        with self._lock:
            self._declared = {(p, str(h).strip().lower(), int(n)): str(why) for (p, h, n, why) in wants}

    def approve(self, plugin, host, port, yes=True):
        key = (plugin, str(host).strip().lower(), int(port))
        with self._lock:
            if key not in self._declared:
                return False
            if yes:
                self._approved.add(key)
            else:
                self._approved.discard(key)
                for c in [c for c in self._conns if (c.plugin, c.host, c.port) == key]:
                    c.close("approval was withdrawn")
            self._save()
        self.note(f"You {'approved' if yes else 'withdrew approval for'} {plugin} -> {key[1]}:{key[2]}.")
        return True

    def entries(self):
        with self._lock:
            return [{"plugin": p, "host": h, "port": n, "why": why, "approved": (p, h, n) in self._approved}
                    for (p, h, n), why in sorted(self._declared.items())]

    # ---- the switch --------------------------------------------------------------
    @property
    def is_open(self):
        return self._open

    def set_open(self, yes, why=""):
        """Open or close the funnel. Returns True if it is now as asked: opening is refused (False, and the
        reason goes in the log) while the gate says no, which in PostHawk means the outer wall is not up."""
        if yes and not self._open and self.gate is not None:
            try:
                ok, reason = self.gate()
            except Exception as e:              # a gate that cannot answer counts as "no"
                ok, reason = False, f"the outer wall could not be checked ({type(e).__name__}: {e})"
            if not ok:
                self.note(f"The funnel stays CLOSED: it opens only while the outer wall is up. {reason}", "refused")
                return False
        with self._lock:
            changed = self._open != bool(yes)
            self._open = bool(yes)
        if not yes:
            self.close_all(why or "the funnel was closed")
        if changed:
            self.note("The funnel is OPEN. Only approved destinations can be reached." if yes else
                      "The funnel is CLOSED. PostHawk cannot reach the internet." + (f" ({why})" if why else ""),
                      "open" if yes else "closed")
        return True

    # ---- connecting ----------------------------------------------------------------
    def _dial(self, host, port, timeout):
        return socket.create_connection((host, port), timeout)

    def why_not(self, plugin, host, port):
        """Why a connection would be refused right now ("" if it would be let through). Nothing is logged."""
        key = (plugin, str(host).strip().lower(), int(port))
        with self._lock:
            if not self._open:
                return "the funnel is closed"
            if key not in self._declared:
                return "the plugin did not list this destination in its plugin.json"
            if key not in self._approved:
                return "you have not approved this destination on the Internet page"
        return ""

    def connect(self, plugin, host, port, tls=True, timeout=10):
        """Open an approved connection for a plugin, or raise Blocked with the reason in plain words."""
        host, port = str(host).strip().lower(), int(port)
        key = (plugin, host, port)
        reason = self.why_not(plugin, host, port)
        if reason:
            self.note(f"REFUSED {plugin} -> {host}:{port} because {reason}.", "refused")
            raise Blocked(f"The funnel refused {host}:{port}: {reason}.")
        try:
            with _Pass():
                sock = self._dial(host, port, timeout)
                if tls:
                    sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host)
        except OSError as e:
            self.note(f"Could not reach {host}:{port} for {plugin}: {e}", "refused")
            raise
        conn = Connection(self, plugin, host, port, sock)
        with self._lock:
            still_open = self._open
            if still_open:
                self._conns.append(conn)
        if not still_open:                   # the switch was flipped while we were dialling
            conn.closed = True
            sock.close()
            raise Blocked("The funnel was closed while connecting.")
        self.note(f"OPENED {plugin} -> {host}:{port}{' (encrypted)' if tls else ''}: "
                  f"{self._declared.get(key, '')}", "open")
        return conn

    def _closed(self, conn, why):
        with self._lock:
            if conn in self._conns:
                self._conns.remove(conn)
        self.note(f"CLOSED {conn.plugin} -> {conn.host}:{conn.port} ({why}). "
                  f"Sent {conn.sent:,} bytes, received {conn.received:,} bytes.", "closed")

    def connections(self):
        with self._lock:
            return [{"plugin": c.plugin, "host": c.host, "port": c.port, "seconds": int(time.time() - c.opened),
                     "sent": c.sent, "received": c.received} for c in self._conns]

    def close_all(self, why="closed"):
        with self._lock:
            conns = list(self._conns)
        for c in conns:
            c.close(why)

    # ---- proving it works -----------------------------------------------------------
    def leak_test(self):
        """Try to break out past the guard. Returns (passed, explanation)."""
        if not guard_is_on():
            return False, "The guard is not running, so nothing is being blocked."
        problems = []
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(1.5)
            try:
                s.connect(("192.0.2.1", 9))          # a reserved test address that leads nowhere
                problems.append("a direct connection was not stopped")
            finally:
                s.close()
        except Blocked:
            pass
        except OSError:
            problems.append("a direct connection attempt got past the guard (it then failed on its own)")
        try:
            socket.getaddrinfo("posthawk-leak-test.invalid", 80)
            problems.append("an address lookup was not stopped")
        except Blocked:
            pass
        except OSError:
            problems.append("an address lookup got past the guard")
        if problems:
            text = "LEAK TEST FAILED: " + "; ".join(problems) + "."
            self.note(text, "blocked")
            return False, text
        text = "Leak test passed: a direct connection and an address lookup were both blocked."
        self.note(text)
        return True, text
