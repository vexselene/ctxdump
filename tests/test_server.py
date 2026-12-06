from __future__ import annotations

import http.client
import json
import os
import socket
import sys
import time
from pathlib import Path

import pytest

from ctxdump import server as srvmod
from ctxdump.api import Api
from ctxdump.server import GuiServer, HttpError, host_ok, is_loopback_addr

BODY = "".join(f"def f{i}(x):\n    a = x + {i}\n    b = a * 2\n    c = b - 1\n    d = c + a\n    e = d * 3\n    return e\n\n" for i in range(10))


@pytest.fixture
def web(tmp_path):
    d = tmp_path / "web"
    d.mkdir()
    (d / "index.html").write_text("<!doctype html><title>t</title><script src=app.js></script>")
    (d / "app.js").write_text("console.log(1)")
    (d / "app.css").write_text("body{}")
    (d / "notes.py").write_text("secret = 1")
    (d / ".hidden.js").write_text("x")
    (tmp_path / "secret.txt").write_text("TOP SECRET")
    return d


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "proj"
    (root / "src").mkdir(parents=True)
    (root / "src" / "a.py").write_text(BODY)
    (root / "README.md").write_text("# hi\n")
    return root


def make_server(tmp_path, web, **kw):
    api = Api(state_dir=tmp_path / "state")
    kw.setdefault("idle_timeout", 0)
    srv = GuiServer(api, web_dir=web, **kw)
    srv.start()
    return srv


@pytest.fixture
def srv(tmp_path, web):
    s = make_server(tmp_path, web)
    yield s
    s.shutdown()


def call(srv, method, path, *, body=None, headers=None, token=None, raw=None):
    h = {"Host": f"127.0.0.1:{srv.port}"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    if body is not None:
        raw = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    h.update(headers or {})
    conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=10)
    conn.request(method, path, body=raw, headers=h)
    r = conn.getresponse()
    data = r.read()
    conn.close()
    try:
        parsed = json.loads(data)
    except ValueError:
        parsed = data
    return r.status, r, parsed


def login(srv) -> str:
    status, _, body = call(srv, "POST", "/api/session", body={"code": srv.mint_code()})
    assert status == 200
    return body["token"]


def raw_request(srv, text: str) -> bytes:
    with socket.create_connection(("127.0.0.1", srv.port), timeout=10) as s:
        s.sendall(text.encode())
        chunks = []
        while True:
            c = s.recv(65536)
            if not c:
                break
            chunks.append(c)
    return b"".join(chunks)


def wait_job(srv, token, job_id):
    for _ in range(200):
        status, _, job = call(srv, "GET", f"/api/job?id={job_id}", token=token)
        assert status == 200
        if job["status"] != "running":
            return job
        time.sleep(0.02)
    raise AssertionError("job did not finish")


# --- static files and headers ------------------------------------------------------------------

def test_static_page_has_security_headers_and_no_cors(srv):
    status, r, body = call(srv, "GET", "/")
    assert status == 200 and b"<title>t</title>" in body
    assert r.getheader("Content-Type").startswith("text/html")
    assert "default-src 'self'" in r.getheader("Content-Security-Policy")
    assert "frame-ancestors 'none'" in r.getheader("Content-Security-Policy")
    assert r.getheader("X-Frame-Options") == "DENY"
    assert r.getheader("X-Content-Type-Options") == "nosniff"
    assert r.getheader("Referrer-Policy") == "no-referrer"
    assert r.getheader("Cache-Control") == "no-store"
    assert r.getheader("Server") == "ctxdump"
    assert r.getheader("Access-Control-Allow-Origin") is None
    assert call(srv, "GET", "/app.js")[1].getheader("Content-Type").startswith("text/javascript")


@pytest.mark.parametrize("path", [
    "/notes.py", "/.hidden.js", "/../secret.txt", "/%2e%2e/secret.txt", "/..%2fsecret.txt",
    "/%2e%2e%2fsecret.txt", "/..\\secret.txt", "/app.js%00.html", "/nope.html", "//etc/passwd",
])
def test_static_never_serves_unknown_or_outside_files(srv, path):
    status, _, body = call(srv, "GET", path)
    assert status in (400, 404)
    assert b"TOP SECRET" not in (body if isinstance(body, bytes) else json.dumps(body).encode())


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
def test_static_does_not_follow_a_symlink_out_of_the_folder(srv, web, tmp_path):
    os.symlink(tmp_path / "secret.txt", web / "leak.txt")
    assert call(srv, "GET", "/leak.txt")[0] == 404


def test_packaged_web_files_use_no_inline_code():
    import re
    web = Path(srvmod.__file__).parent / "web"
    assert (web / "index.html").is_file()
    for page in web.glob("*.html"):
        html = page.read_text(encoding="utf-8")
        for tag, content in re.findall(r"(<script\b[^>]*>)(.*?)</script>", html, flags=re.I | re.S):
            assert "src=" in tag and not content.strip(), f"inline script in {page.name}"
        assert not re.search(r"\sstyle\s*=", html, flags=re.I), f"inline style in {page.name}"
        assert not re.search(r"\son[a-z]+\s*=", html, flags=re.I), f"inline handler in {page.name}"
        assert not re.search(r"<style\b", html, flags=re.I), f"<style> block in {page.name}"


# --- host and origin ---------------------------------------------------------------------------

def test_wrong_host_headers_are_refused(srv):
    for host in ("evil.com", f"evil.com:{srv.port}", f"127.0.0.1:{srv.port + 1}",
                 f"127.0.0.1:{srv.port}.evil.com", "127.0.0.1"):
        assert call(srv, "GET", "/", headers={"Host": host})[0] == 403, host
    assert call(srv, "GET", "/", headers={"Host": f"localhost:{srv.port}"})[0] == 200
    assert b"403" in raw_request(srv, "GET / HTTP/1.0\r\n\r\n").split(b"\r\n")[0]    # no Host at all


def test_host_ok_rules():
    assert host_ok("127.0.0.1:8000", 8000, False)
    assert host_ok("LOCALHOST:8000", 8000, False)
    assert host_ok("[::1]:8000", 8000, False)
    assert not host_ok("192.168.1.5:8000", 8000, False)               # LAN address, loopback-only server
    assert host_ok("192.168.1.5:8000", 8000, True)                    # LAN address, LAN server
    assert host_ok("mybox:8000", 8000, True, frozenset({"mybox"}))
    assert not host_ok("attacker.example:8000", 8000, True)           # names are how rebinding works
    assert not host_ok("192.168.1.5:9", 8000, True)
    assert not host_ok("a:b:c", 8000, True)
    assert not host_ok(None, 8000, True) and not host_ok("", 8000, True)
    assert host_ok("127.0.0.1", 80, False)                            # port omitted means 80


def test_cross_origin_requests_are_refused_even_with_a_valid_token(srv):
    token = login(srv)
    own = f"http://127.0.0.1:{srv.port}"
    assert call(srv, "GET", "/api/state", token=token, headers={"Origin": "http://evil.com"})[0] == 403
    assert call(srv, "GET", "/api/state", token=token, headers={"Origin": "null"})[0] == 403
    assert call(srv, "GET", "/api/state", token=token, headers={"Sec-Fetch-Site": "cross-site"})[0] == 403
    assert call(srv, "POST", "/api/reset", body={}, token=token, headers={"Origin": "http://evil.com"})[0] == 403
    assert call(srv, "GET", "/api/state", token=token, headers={"Origin": own})[0] == 200
    assert call(srv, "GET", "/api/state", token=token, headers={"Sec-Fetch-Site": "same-origin"})[0] == 200


def test_other_methods_and_preflights_are_refused(srv):
    for method in ("OPTIONS", "PUT", "DELETE", "PATCH", "HEAD"):
        status, r, _ = call(srv, method, "/api/state")
        assert status == 405 and r.getheader("Access-Control-Allow-Origin") is None
    assert call(srv, "POST", "/index.html", body={})[0] == 405


# --- login --------------------------------------------------------------------------------------

def test_api_needs_a_valid_bearer_token(srv):
    token = login(srv)
    assert call(srv, "GET", "/api/state")[0] == 401
    assert call(srv, "GET", "/api/state", token="wrong")[0] == 401
    assert call(srv, "GET", "/api/state", headers={"Authorization": f"Basic {token}"})[0] == 401
    assert call(srv, "GET", f"/api/state?token={token}")[0] == 401      # never accepted in a URL
    assert call(srv, "GET", "/api/state", token=token)[0] == 200


def test_a_code_works_once(srv):
    code = srv.mint_code()
    assert call(srv, "POST", "/api/session", body={"code": code})[0] == 200
    assert call(srv, "POST", "/api/session", body={"code": code})[0] == 401


def test_codes_expire(srv):
    code = srv.mint_code(ttl=0.05)
    time.sleep(0.15)
    assert call(srv, "POST", "/api/session", body={"code": code})[0] == 401


def test_bad_code_shapes_are_rejected(srv):
    for bad in ({}, {"code": 5}, {"code": None}, {"code": ["x"]}, {"code": ""}):
        assert call(srv, "POST", "/api/session", body=bad)[0] == 401


def test_guessing_burns_every_code(srv):
    good = srv.mint_code()
    for i in range(srvmod.CODE_FAILURES_BEFORE_BURN):
        assert call(srv, "POST", "/api/session", body={"code": f"guess{i}"})[0] == 401
    assert call(srv, "POST", "/api/session", body={"code": good})[0] == 401
    assert call(srv, "POST", "/api/session", body={"code": srv.mint_code()})[0] == 401   # even new ones


def test_repeated_auth_failures_lock_the_api_for_a_while(srv):
    token = login(srv)
    for _ in range(srvmod.AUTH_FAILURES_BEFORE_LOCK):
        call(srv, "GET", "/api/state", token="wrong")
    status, r, _ = call(srv, "GET", "/api/state", token=token)
    assert status == 429 and int(r.getheader("Retry-After")) >= 1


def test_sessions_are_capped_and_new_links_work(srv):
    first = login(srv)
    status, _, body = call(srv, "POST", "/api/new_link", body={}, token=first)
    assert status == 200
    status, _, second = call(srv, "POST", "/api/session", body={"code": body["code"]})
    assert status == 200 and call(srv, "GET", "/api/state", token=second["token"])[0] == 200
    assert call(srv, "GET", "/api/state", token=first)[0] == 200
    for _ in range(srvmod.MAX_SESSIONS):
        login(srv)
    assert call(srv, "GET", "/api/state", token=first)[0] == 401         # oldest dropped


# --- request shape --------------------------------------------------------------------------------

def test_posts_must_be_small_json_objects(srv):
    token = login(srv)
    h = {"Content-Type": "text/plain"}
    assert call(srv, "POST", "/api/reset", raw=b"{}", token=token, headers=h)[0] == 415
    assert call(srv, "POST", "/api/reset", raw=b"{nope", token=token, headers={"Content-Type": "application/json"})[0] == 400
    assert call(srv, "POST", "/api/reset", raw=b"[1]", token=token, headers={"Content-Type": "application/json"})[0] == 400
    big = b'{"x": "' + b"a" * (srvmod.MAX_BODY + 10) + b'"}'
    assert call(srv, "POST", "/api/reset", raw=big, token=token, headers={"Content-Type": "application/json"})[0] == 413
    reply = raw_request(srv, f"POST /api/reset HTTP/1.0\r\nHost: 127.0.0.1:{srv.port}\r\n"
                             f"Authorization: Bearer {token}\r\nContent-Type: application/json\r\n"
                             f"Transfer-Encoding: chunked\r\n\r\n2\r\n{{}}\r\n0\r\n\r\n")
    assert b" 411 " in reply.split(b"\r\n")[0]


# --- the api over http ------------------------------------------------------------------------------

def test_end_to_end_session(srv, project):
    token = login(srv)
    status, _, body = call(srv, "POST", "/api/open", body={"path": str(project)}, token=token)
    assert status == 200 and wait_job(srv, token, body["job"])["status"] == "done"
    status, _, tree = call(srv, "GET", "/api/tree", token=token)
    assert status == 200 and tree["project"]["name"] == "proj"
    assert call(srv, "POST", "/api/set_checked", body={"path": "src", "checked": False}, token=token)[0] == 200
    tree = call(srv, "GET", "/api/tree", token=token)[2]
    src = next(c for c in tree["root"]["children"] if c["name"] == "src")
    assert src["checked"] is False
    status, _, prev = call(srv, "GET", "/api/preview?path=src%2Fa.py", token=token)
    assert status == 200 and prev["text"]
    status, _, b = call(srv, "POST", "/api/bundle", body={}, token=token)
    job = wait_job(srv, token, b["job"])
    assert job["status"] == "done" and "## Directory tree" in job["result"]["parts"][0]["text"]
    assert call(srv, "POST", "/api/settings", body={"default_level": 2}, token=token)[0] == 200


def test_user_errors_are_400_with_a_message_and_unknown_routes_404(srv, project):
    token = login(srv)
    assert call(srv, "GET", "/api/tree", token=token)[2]["error"] == "no project is open"
    job = call(srv, "POST", "/api/open", body={"path": str(project)}, token=token)[2]["job"]
    wait_job(srv, token, job)
    status, _, body = call(srv, "POST", "/api/set_checked", body={"path": "../x", "checked": True}, token=token)
    assert status == 400 and body["error"] == "bad path"
    assert call(srv, "POST", "/api/set_checked", body={"path": "src"}, token=token)[2]["error"] == "missing field: checked"
    assert call(srv, "POST", "/api/set_checked", body={"path": "src", "checked": "yes"}, token=token)[0] == 400
    assert call(srv, "POST", "/api/settings", body={"nope": 1}, token=token)[0] == 400
    assert call(srv, "GET", "/api/nothing", token=token)[0] == 404
    assert call(srv, "GET", "/api/job?id=zzz", token=token)[0] == 400
    assert call(srv, "POST", "/api/open", body={"path": "/definitely/not/here"}, token=token)[0] == 400


def test_internal_errors_do_not_leak_details(srv, monkeypatch, capsys):
    token = login(srv)

    def boom(app, workspace, args, client):
        raise RuntimeError("secret detail /home/me/key")

    monkeypatch.setitem(srvmod.ROUTES, ("GET", "state"), boom)
    status, _, body = call(srv, "GET", "/api/state", token=token)
    assert status == 500 and body == {"error": "internal error"}
    assert "secret detail" not in json.dumps(body)


# --- folder dialog ---------------------------------------------------------------------------------------

def test_folder_dialog_runs_as_a_cancellable_job(tmp_path, web):
    def fake(initial, should_stop):
        if initial == "block":
            while not should_stop():
                time.sleep(0.01)
            return None
        return "/chosen/place"

    s = make_server(tmp_path, web, picker=fake)
    try:
        token = login(s)
        assert call(s, "GET", "/api/capabilities", token=token)[2]["native_picker"] is True
        job = call(s, "POST", "/api/pick_folder", body={}, token=token)[2]["job"]
        assert wait_job(s, token, job)["result"] == {"path": "/chosen/place", "cancelled": False}
        job = call(s, "POST", "/api/pick_folder", body={"initial": "block"}, token=token)[2]["job"]
        assert call(s, "POST", "/api/cancel", body={"id": job}, token=token)[2] == {"cancelled": True}
        assert wait_job(s, token, job)["status"] == "cancelled"
        assert call(s, "POST", "/api/pick_folder", body={"initial": 5}, token=token)[0] == 400
    finally:
        s.shutdown()


def test_folder_dialog_is_unavailable_without_a_picker_or_for_remote_clients(tmp_path, web):
    s = make_server(tmp_path, web, picker=None)
    s.picker = None
    try:
        token = login(s)
        assert call(s, "GET", "/api/capabilities", token=token)[2]["native_picker"] is False
        assert call(s, "POST", "/api/pick_folder", body={}, token=token)[0] == 501
    finally:
        s.shutdown()
    s2 = make_server(tmp_path, web, picker=lambda i, stop: "/x")
    try:
        with pytest.raises(HttpError) as exc:
            srvmod._pick(s2, s2.api, {}, "192.168.1.50")
        assert exc.value.status == 403
        assert s2.capabilities("192.168.1.50")["native_picker"] is False
        assert s2.capabilities("127.0.0.1")["native_picker"] is True
    finally:
        s2.shutdown()


def test_loopback_detection():
    assert is_loopback_addr("127.0.0.1") and is_loopback_addr("::1") and is_loopback_addr("::ffff:127.0.0.1")
    assert not is_loopback_addr("192.168.1.2") and not is_loopback_addr("evil.com")


# --- lan mode and lifecycle --------------------------------------------------------------------------------

def test_serving_beyond_this_computer_requires_an_allowed_folder(tmp_path, web, project):
    with pytest.raises(ValueError, match="allow-root"):
        GuiServer(Api(state_dir=tmp_path / "s"), host="0.0.0.0", web_dir=web)
    s = GuiServer(Api(allow_root=project, state_dir=tmp_path / "s"), host="0.0.0.0", web_dir=web, idle_timeout=0)
    try:
        assert s.lan and s.url().startswith("http://") and f":{s.port}/" in s.url()
    finally:
        s._httpd.server_close()


def test_the_server_stops_itself_when_idle(tmp_path, web):
    s = make_server(tmp_path, web, idle_timeout=0.3, watchdog_interval=0.05)
    assert s._stopped.wait(5)
    with pytest.raises(OSError):
        call(s, "GET", "/")


def test_quit_endpoint_stops_the_server(srv):
    token = login(srv)
    assert call(srv, "POST", "/api/quit", body={}, token=token)[0] == 200
    assert srv._stopped.wait(5)


def test_url_carries_the_code_in_the_fragment_only(srv):
    url = srv.url("abc")
    assert url == f"http://127.0.0.1:{srv.port}/#code=abc" and "?" not in url

def test_packaged_scripts_never_build_html_from_strings():
    import re
    web = Path(srvmod.__file__).parent / "web"
    scripts = list(web.glob("*.js"))
    assert scripts
    for js in scripts:
        code = js.read_text(encoding="utf-8")
        for pattern in (r"innerHTML", r"outerHTML", r"insertAdjacentHTML", r"document\.write", r"\beval\(", r"new Function"):
            assert not re.search(pattern, code), f"{js.name} uses {pattern}"

# --- prefs, split and save over http -----------------------------------------------------------------

def test_preferences_over_http(srv):
    token = login(srv)
    assert call(srv, "GET", "/api/prefs", token=token)[2]["theme"] == "system"
    assert call(srv, "POST", "/api/prefs", body={"theme": "dark"}, token=token)[2]["theme"] == "dark"
    assert call(srv, "GET", "/api/prefs", token=token)[2]["theme"] == "dark"
    status, _, body = call(srv, "POST", "/api/prefs", body={"theme": "pink"}, token=token)
    assert status == 400 and "theme" in body["error"]


def test_save_over_http_refuses_to_overwrite_and_reports_why(srv, project, tmp_path):
    token = login(srv)
    out = tmp_path / "out"
    out.mkdir()
    job = call(srv, "POST", "/api/open", body={"path": str(project)}, token=token)[2]["job"]
    wait_job(srv, token, job)
    assert call(srv, "GET", "/api/capabilities", token=token)[2]["server_save"] is True
    first = call(srv, "POST", "/api/save", body={"dir": str(out), "name": "a.md"}, token=token)[2]["job"]
    assert wait_job(srv, token, first)["status"] == "done" and (out / "a.md").is_file()
    again = call(srv, "POST", "/api/save", body={"dir": str(out), "name": "a.md"}, token=token)[2]["job"]
    res = wait_job(srv, token, again)
    assert res["status"] == "error" and res["error_code"] == "exists"
    redo = call(srv, "POST", "/api/save", body={"dir": str(out), "name": "a.md", "overwrite": True}, token=token)[2]["job"]
    assert wait_job(srv, token, redo)["status"] == "done"
    status, _, body = call(srv, "POST", "/api/save", body={"dir": str(out), "name": "../evil.md"}, token=token)
    assert status == 400 and not (tmp_path / "evil.md").exists()
    assert call(srv, "POST", "/api/save", body={"dir": str(out), "name": "x.md", "overwrite": "yes"}, token=token)[0] == 400


def test_saving_to_disk_is_refused_for_remote_clients(tmp_path, web):
    s = make_server(tmp_path, web)
    try:
        with pytest.raises(HttpError) as exc:
            srvmod._save(s, s.api, {"dir": str(tmp_path), "name": "x.md"}, "192.168.1.9")
        assert exc.value.status == 403
        assert s.capabilities("192.168.1.9")["server_save"] is False
    finally:
        s.shutdown()


def test_split_bundle_over_http(srv, project):
    token = login(srv)
    wait_job(srv, token, call(srv, "POST", "/api/open", body={"path": str(project)}, token=token)[2]["job"])
    assert call(srv, "POST", "/api/settings", body={"split": True}, token=token)[0] == 200
    assert call(srv, "POST", "/api/bundle", body={}, token=token)[0] == 400            # no budget yet
    assert call(srv, "POST", "/api/settings", body={"budget": 100}, token=token)[0] == 200
    res = wait_job(srv, token, call(srv, "POST", "/api/bundle", body={}, token=token)[2]["job"])["result"]
    assert res["split"] and len(res["parts"]) > 1

# --- independent tabs --------------------------------------------------------------------------------------

def tab_login(srv, token_for_fork=None):
    """Sign a new 'tab' in: a blank one, or a copy of the tab that owns token_for_fork."""
    if token_for_fork:
        code = call(srv, "POST", "/api/new_link", body={"duplicate": True}, token=token_for_fork)[2]["code"]
    else:
        code = srv.mint_code()
    status, _, body = call(srv, "POST", "/api/session", body={"code": code})
    assert status == 200
    return body["token"]


def test_each_tab_has_its_own_project(srv, project, tmp_path):
    other = tmp_path / "other"
    (other / "pkg").mkdir(parents=True)
    (other / "pkg" / "z.py").write_text("x = 1\n")
    one = login(srv)
    two = tab_login(srv)
    wait_job(srv, one, call(srv, "POST", "/api/open", body={"path": str(project)}, token=one)[2]["job"])
    assert call(srv, "GET", "/api/state", token=one)[2]["open"] is True
    assert call(srv, "GET", "/api/state", token=two)[2]["open"] is False       # the second tab is untouched
    wait_job(srv, two, call(srv, "POST", "/api/open", body={"path": str(other)}, token=two)[2]["job"])
    assert call(srv, "GET", "/api/state", token=one)[2]["name"] == "proj"
    assert call(srv, "GET", "/api/state", token=two)[2]["name"] == "other"


def test_the_tab_opened_at_launch_gets_the_launch_project_and_later_ones_do_not(tmp_path, web, project):
    api = Api(state_dir=tmp_path / "state")
    assert api.jobs.get(api.open_project(str(project))).wait(10)
    s = GuiServer(api, web_dir=web, idle_timeout=0)
    s.start()
    try:
        first, second = login(s), login(s)
        assert call(s, "GET", "/api/state", token=first)[2]["open"] is True
        assert call(s, "GET", "/api/state", token=second)[2]["open"] is False
    finally:
        s.shutdown()


def test_a_duplicated_tab_is_a_copy_that_then_diverges(srv, project):
    one = login(srv)
    wait_job(srv, one, call(srv, "POST", "/api/open", body={"path": str(project)}, token=one)[2]["job"])
    call(srv, "POST", "/api/set_checked", body={"path": "src", "checked": False}, token=one)
    two = tab_login(srv, token_for_fork=one)
    src = lambda tok: next(c for c in call(srv, "GET", "/api/tree", token=tok)[2]["root"]["children"] if c["name"] == "src")
    assert src(two)["checked"] is False                                       # copied the choice
    call(srv, "POST", "/api/set_checked", body={"path": "src", "checked": True}, token=two)
    assert src(one)["checked"] is False and src(two)["checked"] is True        # then diverged
    assert call(srv, "POST", "/api/new_link", body={"duplicate": "yes"}, token=one)[0] == 400


def test_jobs_belong_to_the_tab_that_started_them(srv, project):
    one, two = login(srv), tab_login(srv)
    wait_job(srv, one, call(srv, "POST", "/api/open", body={"path": str(project)}, token=one)[2]["job"])
    job = call(srv, "POST", "/api/analyze", body={}, token=one)[2]["job"]
    assert call(srv, "GET", f"/api/job?id={job}", token=two)[0] == 400         # unknown to the other tab
    assert call(srv, "POST", "/api/cancel", body={"id": job}, token=two)[2] == {"cancelled": False}
    assert wait_job(srv, one, job)["status"] == "done"


def test_preferences_are_shared_between_tabs_but_nothing_else(srv):
    one, two = login(srv), tab_login(srv)
    call(srv, "POST", "/api/prefs", body={"theme": "dark"}, token=one)
    assert call(srv, "GET", "/api/prefs", token=two)[2]["theme"] == "dark"


def test_dropping_the_oldest_session_stops_its_work(srv):
    first = login(srv)
    for _ in range(srvmod.MAX_SESSIONS):
        login(srv)
    assert call(srv, "GET", "/api/state", token=first)[0] == 401

# --- closing tabs --------------------------------------------------------------------------------------------

def test_closing_a_tab_ends_only_that_session(srv):
    one, two = login(srv), tab_login(srv)
    assert call(srv, "POST", "/api/close_tab", body={}, token=two)[2] == {"closed": 1, "stopping": False}
    assert call(srv, "GET", "/api/state", token=two)[0] == 401
    assert call(srv, "GET", "/api/state", token=one)[0] == 200


def test_closing_the_last_tab_stops_the_server(srv):
    token = login(srv)
    assert call(srv, "POST", "/api/close_tab", body={}, token=token)[2]["stopping"] is True
    assert srv._stopped.wait(5)


def test_closing_other_tabs_keeps_this_one(srv):
    one, two, three = login(srv), tab_login(srv), tab_login(srv)
    assert call(srv, "POST", "/api/close_others", body={}, token=two)[2] == {"closed": 2}
    assert call(srv, "GET", "/api/state", token=two)[0] == 200
    assert call(srv, "GET", "/api/state", token=one)[0] == 401
    assert call(srv, "GET", "/api/state", token=three)[0] == 401
    assert call(srv, "POST", "/api/close_others", body={}, token=two)[2] == {"closed": 0}


def test_closing_a_tab_stops_its_background_work(srv, project):
    one, two = login(srv), tab_login(srv)
    wait_job(srv, two, call(srv, "POST", "/api/open", body={"path": str(project)}, token=two)[2]["job"])
    workspace = srv.workspace_for(two)
    call(srv, "POST", "/api/close_tab", body={}, token=two)
    assert workspace.jobs._jobs and all(j.status != "running" for j in workspace.jobs._jobs.values())