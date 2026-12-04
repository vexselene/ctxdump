from __future__ import annotations

from pathlib import Path

import pytest

from ctxdump.api import Api, ApiError

BODY = "".join(f"def f{i}(x):\n    a = x + {i}\n    b = a * 2\n    c = b - 1\n    d = c + a\n    e = d * 3\n    return e\n\n" for i in range(10))


def write(root: Path, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


@pytest.fixture
def projects(tmp_path):
    a, b = tmp_path / "alpha", tmp_path / "beta"
    for root in (a, b):
        write(root, "src/m.py", BODY)
        write(root, "src/n.py", BODY)
        write(root, "README.md", "# hi\n")
    return a, b


@pytest.fixture
def api(tmp_path):
    return Api(state_dir=tmp_path / "state")


def finish(api: Api, job_id: str) -> dict:
    assert api.jobs.get(job_id).wait(10)
    return api.job(job_id)


def opened(api: Api, root: Path) -> Api:
    assert finish(api, api.open_project(str(root)))["status"] == "done"
    return api


def child(tree: dict, path: str) -> dict:
    node = tree["root"]
    for part in path.split("/"):
        node = next(c for c in node["children"] if c["name"] == part)
    return node


def test_a_new_tab_starts_blank_and_stays_independent(api, projects):
    a, b = projects
    opened(api, a)
    tab = api.new_tab()
    assert tab.state()["open"] is False and api.state()["open"] is True
    opened(tab, b)                                           # picking another folder here...
    assert api.state()["name"] == "alpha" and tab.state()["name"] == "beta"   # ...leaves the other tab alone
    tab.set_checked("src", False)
    assert child(api.tree(), "src")["checked"] is True
    assert child(tab.tree(), "src")["checked"] is False


def test_a_duplicated_tab_starts_as_a_copy_and_then_diverges(api, projects):
    a, _ = projects
    opened(api, a)
    api.set_checked("src/n.py", False)
    api.set_level("src/m.py", 2)
    api.set_settings(budget=5000)
    twin = api.new_tab(duplicate=True)
    assert twin.state()["root"] == api.state()["root"]
    assert child(twin.tree(), "src/n.py")["checked"] is False
    assert child(twin.tree(), "src/m.py")["badge"] == "signatures"
    assert twin.state()["settings"]["budget"] == 5000
    twin.set_checked("src/n.py", True)                       # change the copy...
    twin.set_settings(budget=9000, include_docs=True)
    assert child(api.tree(), "src/n.py")["checked"] is False   # ...the original is unchanged
    assert api.state()["settings"]["budget"] == 5000 and api.state()["settings"]["include_docs"] is False
    api.set_hidden("src/m.py", True)                         # and the other way round
    assert child(twin.tree(), "src/m.py")["hidden"] is False


def test_tabs_cannot_see_or_stop_each_others_jobs(api, projects):
    a, _ = projects
    opened(api, a)
    tab = api.new_tab(duplicate=True)
    job = api.analyze()
    with pytest.raises(ApiError, match="unknown job"):
        tab.job(job)
    assert tab.cancel(job) == {"cancelled": False}
    assert finish(api, job)["status"] == "done"


def test_starting_a_job_in_one_tab_does_not_cancel_the_same_kind_in_another(api, projects):
    a, _ = projects
    opened(api, a)
    tab = api.new_tab(duplicate=True)
    j1, j2 = api.analyze(), tab.analyze()
    assert finish(api, j1)["status"] == "done" and finish(tab, j2)["status"] == "done"


def test_preferences_and_recent_folders_are_shared(api, projects):
    a, b = projects
    tab = api.new_tab()
    api.set_prefs(theme="dark")
    assert tab.prefs()["theme"] == "dark"
    opened(tab, b)
    assert str(b.resolve()) in api.recent()


def test_a_tab_keeps_the_allowed_folder_limit(tmp_path, projects):
    a, b = projects
    locked = Api(allow_root=a, state_dir=tmp_path / "s")
    tab = locked.new_tab()
    with pytest.raises(ApiError, match="outside"):
        tab.open_project(str(b))


def test_closing_a_tab_cancels_its_work(api, projects):
    a, _ = projects
    opened(api, a)
    tab = api.new_tab(duplicate=True)

    def spin(job):
        while True:
            job.check()

    job = tab.jobs.start("spin", spin)
    tab.close()
    assert job.wait(5) and job.status == "cancelled"


def test_the_copy_does_not_share_settings_objects(api, projects):
    a, _ = projects
    opened(api, a)
    twin = api.new_tab(duplicate=True)
    assert twin._project.cfg is not api._project.cfg
    assert twin._project.cfg.defaults is not api._project.cfg.defaults
    assert twin._project.user is not api._project.user
    assert twin._project.cache is api._project.cache        # shared on purpose: entries are keyed by signature