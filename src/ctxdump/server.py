from __future__ import annotations

import hmac
import ipaddress
import json
import secrets
import socket
import sys
import threading
import time
import traceback
import webbrowser
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, unquote, urlsplit

from . import __version__
from . import picker as picker_mod
from .api import Api, ApiError
from . import logs

MAX_BODY = 64 * 1024
MAX_SESSIONS = 8
CODE_FAILURES_BEFORE_BURN = 10
AUTH_FAILURES_BEFORE_LOCK = 20
LOCK_SECONDS = 30.0

# Our own table: the Windows registry can map .js to text/plain, which browsers then refuse to run.
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".txt": "text/plain; charset=utf-8",
    ".woff2": "font/woff2",
}

SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
        "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'; object-src 'none'"
    ),
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}


class HttpError(Exception):
    def __init__(self, status: int, message: str, headers: dict | None = None, code: str = "") -> None:
        super().__init__(message)
        self.status, self.message, self.headers, self.code = status, message, headers or {}, code


# --- address and host checks ----------------------------------------------------------------

def is_loopback_addr(addr: str) -> bool:
    try:
        ip = ipaddress.ip_address(addr.split("%")[0])
    except ValueError:
        return False
    if ip.version == 6 and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_loopback


def is_loopback_host(host: str) -> bool:
    return host.lower() == "localhost" or is_loopback_addr(host)


def host_ok(header: str | None, port: int, lan: bool, own_names: frozenset[str] = frozenset()) -> bool:
    """Is this Host header one we serve? Anything else may be DNS rebinding."""
    if not header:
        return False
    if header.startswith("["):
        end = header.find("]")
        if end < 0:
            return False
        host, rest = header[1:end], header[end + 1:]
        if rest and not rest.startswith(":"):
            return False
        given = rest[1:]
    else:
        if header.count(":") > 1:
            return False
        host, _, given = header.partition(":")
    if given != str(port) and not (given == "" and port == 80):
        return False
    host = host.lower()
    if is_loopback_host(host):
        return True
    if not lan:
        return False
    if host in own_names:
        return True
    try:
        ipaddress.ip_address(host)       # an address on the network, not a name an attacker controls
        return True
    except ValueError:
        return False


def _lan_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))     # sends nothing; just picks the outbound interface
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


# --- request arguments --------------------------------------------------------------------------

def _str(args: dict, key: str) -> str:
    if key not in args:
        raise ApiError(f"missing field: {key}")
    if not isinstance(args[key], str):
        raise ApiError(f"bad field: {key}")
    return args[key]


def _bool(args: dict, key: str) -> bool:
    if key not in args:
        raise ApiError(f"missing field: {key}")
    if not isinstance(args[key], bool):
        raise ApiError(f"bad field: {key}")
    return args[key]


def _optional_bool(args: dict, key: str):
    v = args.get(key)
    if v is not None and not isinstance(v, bool):
        raise ApiError(f"bad field: {key}")
    return v


def _pick(app: "GuiServer", w: Api, args: dict, client: str):
    if app.picker is None:
        raise HttpError(501, "no folder dialog is available here; type a path or use the folder browser")
    if not is_loopback_addr(client):
        raise HttpError(403, "the folder dialog is only available on the computer running ctxdump")
    initial = args.get("initial")
    if initial is not None and not isinstance(initial, str):
        raise ApiError("bad field: initial")

    def run(job):
        try:
            path = app.picker(initial or None, lambda: job.cancelled)
        except picker_mod.PickerError as exc:
            raise ApiError(str(exc)) from None
        return {"path": path, "cancelled": path is None}

    return {"job": w.jobs.start("pick", run).id}


def _save(app: "GuiServer", w: Api, args: dict, client: str):
    if not is_loopback_addr(client):
        raise HttpError(403, "saving to disk is only available on the computer running ctxdump; use Download instead")
    return {"job": w.save(_str(args, "dir"), _str(args, "name"), bool(_optional_bool(args, "overwrite")))}


def _new_link(app: "GuiServer", w: Api, args: dict, client: str):
    duplicate = args.get("duplicate", False)
    if not isinstance(duplicate, bool):
        raise ApiError("bad field: duplicate")
    return {"code": app.mint_code(fork_from=w if duplicate else None)}


# (method, route) -> function(app, workspace, args, client_ip). Each browser tab has its own workspace.
ROUTES: dict[tuple[str, str], Callable] = {
    ("GET", "state"): lambda a, w, x, c: w.state(),
    ("GET", "capabilities"): lambda a, w, x, c: a.capabilities(c),
    ("GET", "tree"): lambda a, w, x, c: w.tree(),
    ("GET", "roots"): lambda a, w, x, c: w.roots(),
    ("GET", "list_dir"): lambda a, w, x, c: w.list_dir(x.get("path") or None),
    ("GET", "preview"): lambda a, w, x, c: w.preview(_str(x, "path")),
    ("GET", "job"): lambda a, w, x, c: w.job(_str(x, "id")),
    ("GET", "prefs"): lambda a, w, x, c: w.prefs(),
    ("POST", "prefs"): lambda a, w, x, c: w.set_prefs(**x),
    ("POST", "open"): lambda a, w, x, c: {"job": w.open_project(_str(x, "path"))},
    ("POST", "set_checked"): lambda a, w, x, c: w.set_checked(_str(x, "path"), _bool(x, "checked")),
    ("POST", "set_level"): lambda a, w, x, c: w.set_level(_str(x, "path"), x.get("level")),
    ("POST", "set_hidden"): lambda a, w, x, c: w.set_hidden(_str(x, "path"), _optional_bool(x, "hidden")),
    ("POST", "reset"): lambda a, w, x, c: w.reset(),
    ("POST", "clear_fit"): lambda a, w, x, c: w.clear_fit(),
    ("POST", "settings"): lambda a, w, x, c: w.set_settings(**x),
    ("POST", "analyze"): lambda a, w, x, c: {"job": w.analyze()},
    ("POST", "fit"): lambda a, w, x, c: {"job": w.fit(x.get("target"))},
    ("POST", "bundle"): lambda a, w, x, c: {"job": w.bundle(x.get("budget"), x.get("split"), bool(x.get("view")))},
    ("POST", "save"): _save,
    ("POST", "cancel"): lambda a, w, x, c: w.cancel(_str(x, "id")),
    ("POST", "pick_folder"): _pick,
    ("POST", "new_link"): _new_link,
    ("POST", "close_tab"): lambda a, w, x, c: a.close_tab(w),
    ("POST", "close_others"): lambda a, w, x, c: a.close_others(w),
    ("POST", "quit"): lambda a, w, x, c: a.request_quit(),
}

# --- the server ---------------------------------------------------------------------------------

class GuiServer:
    """A local web server for the browser UI.

    Only a page that holds a session token can use /api. The token is obtained by trading a
    one-time code that is delivered in the URL fragment, which browsers never send to servers.
    """

    def __init__(
        self,
        api: Api,
        *,
        host: str = "127.0.0.1",
        port: int = 0,
        web_dir: str | Path | None = None,
        idle_timeout: float = 1800.0,
        code_ttl: float = 120.0,
        picker: Callable | None = None,
        watchdog_interval: float = 5.0,
    ) -> None:
        loopback = is_loopback_host(host)
        if not loopback and api.allow_root is None:
            raise ValueError("serving beyond this computer requires an allowed folder (--allow-root)")
        self.api = api
        self.host = host
        self.lan = not loopback
        self.web_dir = Path(web_dir or Path(__file__).parent / "web").resolve()
        self.idle_timeout = idle_timeout
        self.code_ttl = code_ttl
        self.watchdog_interval = watchdog_interval
        self.picker = picker if picker is not None else (picker_mod.pick_folder if picker_mod.available() else None)
        self.own_names = frozenset({socket.gethostname().lower()}) if self.lan else frozenset()
        self.last_activity = time.monotonic()
        self._sessions: dict[str, Api] = {}        # token -> that tab's workspace
        self._root_taken = False                   # the first tab gets the project opened at launch
        self._codes: dict[str, tuple[float, Api | None]] = {}
        self._code_failures = 0
        self._failures: deque[float] = deque()
        self._locked_until = 0.0
        self._lock = threading.Lock()
        self._stopping = threading.Event()
        self._stopped = threading.Event()
        self._httpd = ThreadingHTTPServer((host, port), _make_handler(self))
        self._httpd.daemon_threads = True
        self.port = self._httpd.server_address[1]

    # -- lifecycle --

    def start(self) -> None:
        threading.Thread(target=self._httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        threading.Thread(target=self._watchdog, daemon=True).start()

    def _watchdog(self) -> None:
        while not self._stopping.wait(self.watchdog_interval):
            if self.idle_timeout and time.monotonic() - self.last_activity > self.idle_timeout:
                self.shutdown()
                return

    def shutdown(self) -> None:
        if self._stopping.is_set():
            return
        self._stopping.set()
        self._httpd.shutdown()
        self._httpd.server_close()
        self._stopped.set()

    def wait(self) -> None:
        while not self._stopped.wait(0.5):
            pass

    def request_quit(self) -> dict:
        threading.Thread(target=lambda: (time.sleep(0.2), self.shutdown()), daemon=True).start()
        return {"ok": True}

    # -- login --

    def mint_code(self, ttl: float | None = None, fork_from: Api | None = None) -> str:
        """A one-time sign-in code. The tab that redeems it gets a new workspace: blank, or a copy of
        `fork_from`'s project."""
        code = secrets.token_urlsafe(16)
        with self._lock:
            now = time.monotonic()
            self._codes = {c: v for c, v in self._codes.items() if v[0] > now}
            self._codes[code] = (now + (self.code_ttl if ttl is None else ttl), fork_from)
        return code

    def exchange(self, code: str) -> str | None:
        """Trade a one-time code for a session token."""
        with self._lock:
            now = time.monotonic()
            self._codes = {c: v for c, v in self._codes.items() if v[0] > now}
            if self._code_failures >= CODE_FAILURES_BEFORE_BURN:
                return None
            match = next((c for c in self._codes if hmac.compare_digest(c, code)), None)
            if match is None:
                self._code_failures += 1
                if self._code_failures >= CODE_FAILURES_BEFORE_BURN:
                    self._codes.clear()          # too many guesses: nothing is valid any more
                return None
            _, source = self._codes.pop(match)
            if source is not None:
                workspace = source.new_tab(duplicate=True)
            elif not self._root_taken:
                workspace, self._root_taken = self.api, True
            else:
                workspace = self.api.new_tab()
            token = secrets.token_urlsafe(32)
            self._sessions[token] = workspace
            while len(self._sessions) > MAX_SESSIONS:
                oldest_token = next(iter(self._sessions))
                oldest = self._sessions.pop(oldest_token)
                if oldest is not self.api:
                    oldest.close()
            self.last_activity = time.monotonic()
            return token

    def workspace_for(self, token: str) -> Api | None:
        """The workspace that belongs to a session token, or None."""
        with self._lock:
            found = None
            for t, workspace in self._sessions.items():   # compare against all, so timing reveals nothing
                if hmac.compare_digest(t, token):
                    found = workspace
            if found is not None:
                self.last_activity = time.monotonic()
            return found

    def _drop_where(self, predicate) -> int:
        """End every session whose workspace matches, and stop what it was doing."""
        with self._lock:
            tokens = [t for t, ws in self._sessions.items() if predicate(ws)]
            gone = [self._sessions.pop(t) for t in tokens]
        for ws in gone:
            ws.close()
        return len(gone)

    def close_tab(self, workspace: Api) -> dict:
        """End one tab's session. When it was the last one, ctxdump has nothing left to serve and stops."""
        closed = self._drop_where(lambda ws: ws is workspace)
        with self._lock:
            stopping = not self._sessions
        if stopping:
            self.request_quit()
        return {"closed": closed, "stopping": stopping}

    def close_others(self, workspace: Api) -> dict:
        return {"closed": self._drop_where(lambda ws: ws is not workspace)}

    def note_failure(self) -> None:
        with self._lock:
            now = time.monotonic()
            self._failures.append(now)
            while self._failures and self._failures[0] < now - 60:
                self._failures.popleft()
            if len(self._failures) >= AUTH_FAILURES_BEFORE_LOCK:
                self._locked_until = now + LOCK_SECONDS
                self._failures.clear()

    def locked_for(self) -> float:
        with self._lock:
            return max(0.0, self._locked_until - time.monotonic())

    # -- misc --

    def host_ok(self, header: str | None) -> bool:
        return host_ok(header, self.port, self.lan, self.own_names)

    def capabilities(self, client: str) -> dict:
        return {
            "version": __version__,
            "native_picker": self.picker is not None and is_loopback_addr(client),
            "server_save": is_loopback_addr(client),
            "lan": self.lan,
        }

    def url(self, code: str | None = None) -> str:
        shown = "127.0.0.1" if not self.lan else (self.host if self.host not in ("0.0.0.0", "") else _lan_ip())
        return f"http://{shown}:{self.port}/" + (f"#code={code}" if code else "")


def _make_handler(app: GuiServer):
    class Handler(BaseHTTPRequestHandler):
        timeout = 30                      # drop connections that stall mid-request
        server_version = "ctxdump"
        sys_version = ""

        def version_string(self) -> str:
            return "ctxdump"

        def log_message(self, format, *args) -> None:   # noqa: A002 - quiet by default
            pass

        def end_headers(self) -> None:
            for key, value in SECURITY_HEADERS.items():
                self.send_header(key, value)
            super().end_headers()

        # -- responses --

        def _send(self, status: int, body: bytes, ctype: str, extra: dict | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, obj, extra: dict | None = None) -> None:
            self._send(status, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                       "application/json; charset=utf-8", extra)

        def _error(self, err: HttpError) -> None:
            body = {"error": err.message}
            if err.code:
                body["code"] = err.code
            self._json(err.status, body, err.headers)

        # -- entry points --

        def do_GET(self) -> None:
            self._handle("GET")

        def do_POST(self) -> None:
            self._handle("POST")

        def _other(self) -> None:
            self._handle("OTHER")

        do_PUT = do_DELETE = do_PATCH = do_OPTIONS = do_HEAD = _other

        def _handle(self, method: str) -> None:
            try:
                if not self.path.startswith("/"):
                    raise HttpError(400, "bad request")
                if not app.host_ok(self.headers.get("Host")):
                    raise HttpError(403, "bad host")
                parts = urlsplit(self.path)
                if method not in ("GET", "POST"):
                    raise HttpError(405, "method not allowed", {"Allow": "GET, POST"})
                if parts.path == "/api" or parts.path.startswith("/api/"):
                    self._api(method, parts)
                elif method == "GET":
                    self._static(parts.path)
                else:
                    raise HttpError(405, "method not allowed", {"Allow": "GET"})
            except HttpError as err:
                self._error(err)
            except (BrokenPipeError, ConnectionResetError, TimeoutError):
                pass
            except Exception:  # noqa: BLE001 - never leak internals to the client
                traceback.print_exc(file=sys.stderr)
                try:
                    self._error(HttpError(500, "internal error"))
                except OSError:
                    pass

        # -- static files --

        def _static(self, path: str) -> None:
            rel = unquote(path)
            if "\x00" in rel or "\\" in rel:
                raise HttpError(400, "bad request")
            parts = [p for p in rel.split("/") if p]
            if any(p.startswith(".") for p in parts):       # no "..", no dotfiles
                raise HttpError(404, "not found")
            target = (app.web_dir / ("/".join(parts) or "index.html")).resolve()
            if not target.is_relative_to(app.web_dir) or not target.is_file():
                raise HttpError(404, "not found")
            ctype = CONTENT_TYPES.get(target.suffix.lower())
            if ctype is None:
                raise HttpError(404, "not found")
            self._send(200, target.read_bytes(), ctype)

        # -- the JSON api --

        def _same_origin(self) -> bool:
            origin = self.headers.get("Origin")
            if origin is not None and origin != f"http://{self.headers.get('Host')}":
                return False
            site = self.headers.get("Sec-Fetch-Site")
            return site is None or site in ("same-origin", "none")

        def _json_body(self) -> dict:
            if self.headers.get("Transfer-Encoding"):
                raise HttpError(411, "Content-Length required")
            ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if ctype != "application/json":
                raise HttpError(415, "send JSON")
            try:
                size = int(self.headers.get("Content-Length", ""))
            except ValueError:
                raise HttpError(411, "Content-Length required") from None
            if size < 0 or size > MAX_BODY:
                raise HttpError(413, "request too large")
            raw = self.rfile.read(size)
            try:
                body = json.loads(raw.decode("utf-8") or "{}")
            except (ValueError, UnicodeDecodeError):
                raise HttpError(400, "invalid JSON") from None
            if not isinstance(body, dict):
                raise HttpError(400, "expected a JSON object")
            return body

        def _workspace(self) -> Api | None:
            header = self.headers.get("Authorization", "")
            return app.workspace_for(header[7:]) if header.startswith("Bearer ") else None

        def _api(self, method: str, parts) -> None:
            route = parts.path[len("/api/"):] if parts.path != "/api" else ""
            if not self._same_origin():
                raise HttpError(403, "cross-origin request refused")
            args: dict = {}
            if method == "POST":
                args = self._json_body()
            else:
                args = {k: v[0] for k, v in parse_qs(parts.query, keep_blank_values=True).items()}

            if route == "session":
                if method != "POST":
                    raise HttpError(405, "method not allowed", {"Allow": "POST"})
                wait = app.locked_for()
                if wait:
                    raise HttpError(429, "too many attempts", {"Retry-After": str(int(wait) + 1)})
                code = args.get("code")
                token = app.exchange(code) if isinstance(code, str) else None
                if token is None:
                    app.note_failure()
                    raise HttpError(401, "invalid or expired link")
                self._json(200, {"token": token})
                return

            wait = app.locked_for()
            if wait:
                raise HttpError(429, "too many attempts", {"Retry-After": str(int(wait) + 1)})
            workspace = self._workspace()
            if workspace is None:
                app.note_failure()
                raise HttpError(401, "not signed in")
            fn = ROUTES.get((method, route))
            if fn is None:
                raise HttpError(404, "unknown endpoint")
            try:
                result = fn(app, workspace, args, self.client_address[0])
            except ApiError as exc:
                raise HttpError(400, str(exc), code=exc.code) from None
            self._json(200, result)

    return Handler


def run_gui(
    path: str | None,
    *,
    host: str = "127.0.0.1",
    port: int = 0,
    allow_root: str | None = None,
    open_browser: bool = True,
    idle_timeout_min: float = 30.0,
) -> int:
    """Start the server, print the sign-in link, and block until it stops."""
    logs.init()
    try:
        api = Api(allow_root=allow_root)
        srv = GuiServer(api, host=host, port=port, idle_timeout=idle_timeout_min * 60)
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if path:
        try:
            job_id = api.open_project(path)
        except ApiError as exc:
            print(f"error: {exc}", file=sys.stderr)
            srv.shutdown()
            return 2
        api.jobs.get(job_id).wait(120)
        job = api.job(job_id)
        if job["status"] == "error":
            print(f"error: {job['error']}", file=sys.stderr)
            srv.shutdown()
            return 2
    srv.start()
    url = srv.url(srv.mint_code(ttl=900))     # single-use; valid for 15 minutes
    print(f"ctxdump is running. Open this link in a browser:\n\n  {url}\n", file=sys.stderr)
    if srv.lan:
        print("Warning: this link is reachable from other devices on your network, over plain HTTP.",
              file=sys.stderr)
    if getattr(sys, "frozen", False) and not logs.had_terminal():
        print("Use Settings > Quit to stop ctxdump.", file=sys.stderr)
    else:
        print("Press Ctrl+C to stop.", file=sys.stderr)
    if open_browser:
        webbrowser.open(url)
    try:
        srv.wait()
    except KeyboardInterrupt:
        pass
    finally:
        srv.shutdown()
    return 0