from __future__ import annotations

from pathlib import Path

import pytest

from ctxdump import __version__
from ctxdump.api import Api, ApiError
from ctxdump.render import render
from ctxdump.tokens import estimate_tokens

BODY = "".join(f"def f{i}(x):\n    a = x + {i}\n    b = a * 2\n    c = b - 1\n    d = c + a\n    e = d * 3\n    return e\n\n" for i in range(20))


def write(root: Path, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "proj"
    for rel in ("src/a.py", "src/b.py", "src/deep/c.py"):
        write(root, rel, BODY)
    write(root, "README.md", "# Title\n" * 10)
    write(root, "docs/guide.md", "guide\n" * 10)
    write(root, "data.json", '{"k": 1}\n' * 10)
    write(root, "pyproject.toml", '[project]\nname = "x"\n')
    return root


@pytest.fixture
def api(tmp_path):
    return Api(state_dir=tmp_path / "state")


def finish(api: Api, job_id: str) -> dict:
    assert api.jobs.get(job_id).wait(10), "job did not finish"
    return api.job(job_id)


def opened(api: Api, root: Path) -> Api:
    assert finish(api, api.open_project(str(root)))["status"] == "done"
    return api


def analyzed(api: Api) -> dict:
    d = finish(api, api.analyze())
    assert d["status"] == "done"
    return d["result"]


def find(node: dict, path: str) -> dict:
    if node["path"] == path:
        return node
    for c in node.get("children", []):
        if path == c["path"] or path.startswith(c["path"] + "/"):
            return find(c, path)
    raise KeyError(path)


# --- opening ---------------------------------------------------------------------------------

def test_tree_requires_an_open_project(api):
    with pytest.raises(ApiError, match="no project"):
        api.tree()


def test_open_rejects_non_folders_and_outside_locations(api, project, tmp_path):
    with pytest.raises(ApiError, match="not a folder"):
        api.open_project(str(project / "README.md"))
    locked = Api(allow_root=project, state_dir=tmp_path / "s2")
    with pytest.raises(ApiError, match="outside"):
        locked.open_project(str(tmp_path))
    assert finish(locked, locked.open_project(str(project / "src")))["status"] == "done"


def test_bad_config_is_reported_to_the_user(api, project):
    write(project, ".ctxdump.toml", "[default\nlevel = 1")
    d = finish(api, api.open_project(str(project)))
    assert d["status"] == "error" and d["error"].startswith(".ctxdump.toml:")


def test_state_and_recent_folders_persist(api, project, tmp_path):
    assert api.state()["open"] is False
    opened(api, project)
    st = api.state()
    assert st["open"] and st["name"] == "proj" and st["settings"]["default_level"] == 1
    assert Api(state_dir=tmp_path / "state").recent() == [str(project.resolve())]


# --- the tree ----------------------------------------------------------------------------------

def test_initial_tree_shape_and_states(api, project):
    opened(api, project)
    root = api.tree()["root"]
    assert [c["name"] for c in root["children"]] == ["docs", "src", "data.json", "pyproject.toml", "README.md"]
    src = find(root, "src")
    assert [c["name"] for c in src["children"]] == ["deep", "a.py", "b.py"]    # folders first
    assert src["checked"] is True and src["level"] == 1
    assert find(root, "docs")["checked"] is False
    assert root["checked"] == "partial"
    readme = find(root, "README.md")
    assert readme["checked"] is False and readme["badge"] == "omitted"
    assert find(root, "data.json")["badge"] == "omitted"
    assert find(root, "pyproject.toml")["checked"] and find(root, "pyproject.toml")["badge"] == "full"
    assert find(root, "src/a.py")["badge"] == "light"


def test_token_numbers_are_estimates_until_analyzed(api, project):
    opened(api, project)
    before = api.tree()
    assert before["totals"]["exact"] is False and find(before["root"], "src/a.py")["exact"] is False
    result = analyzed(api)
    after = api.tree()
    assert after["totals"]["exact"] is True and find(after["root"], "src/a.py")["exact"] is True
    assert after["totals"]["tokens"] == result["tokens"]


def test_editing_a_file_makes_its_number_an_estimate_again(api, project):
    opened(api, project)
    analyzed(api)
    write(project, "src/a.py", BODY + "def more():\n    return 1\n")
    t = api.tree()
    assert find(t["root"], "src/a.py")["exact"] is False
    assert find(t["root"], "src/b.py")["exact"] is True
    assert t["totals"]["exact"] is False


def test_checking_and_unchecking_folders(api, project):
    opened(api, project)
    api.set_checked("docs", True)
    t = api.tree()["root"]
    assert find(t, "docs/guide.md")["checked"] and find(t, "docs/guide.md")["badge"] == "full"
    api.set_checked("src", False)
    t = api.tree()["root"]
    assert find(t, "src")["checked"] is False
    assert find(t, "src/a.py")["badge"] == "tree only"
    api.set_checked("src/a.py", True)
    t = api.tree()["root"]
    assert find(t, "src")["checked"] == "partial" and find(t, "src/a.py")["checked"] is True


def test_checking_a_tree_only_file_gives_it_a_real_level(api, project):
    opened(api, project)
    api.set_level("src/a.py", 4)
    assert find(api.tree()["root"], "src/a.py")["checked"] is False
    api.set_checked("src/a.py", True)
    node = find(api.tree()["root"], "src/a.py")
    assert node["checked"] is True and node["level"] == 1


def test_picking_a_level_includes_the_file_and_marks_mixed_levels(api, project):
    opened(api, project)
    api.set_checked("src/b.py", False)
    api.set_level("src/b.py", 2)
    t = api.tree()["root"]
    assert find(t, "src/b.py")["checked"] and find(t, "src/b.py")["badge"] == "signatures"
    assert find(t, "src/b.py")["pinned"] is True
    assert find(t, "src")["level"] == "mixed"
    api.set_level("src/b.py", None)
    assert find(api.tree()["root"], "src")["level"] == 1


def test_hidden_files_drop_out_of_the_counts(api, project):
    opened(api, project)
    before = api.tree()["totals"]
    api.set_hidden("src/deep", True)
    t = api.tree()
    assert find(t["root"], "src/deep/c.py")["hidden"] and find(t["root"], "src/deep/c.py")["badge"] == "hidden"
    assert t["totals"]["hidden"] == 1 and t["totals"]["included"] == before["included"] - 1
    api.set_hidden("src/deep", None)
    assert api.tree()["totals"]["hidden"] == 0


def test_reset_clears_every_choice(api, project):
    opened(api, project)
    api.set_checked("src", False)
    api.set_level("src/a.py", 3)
    api.reset()
    t = api.tree()["root"]
    assert find(t, "src")["checked"] is True and find(t, "src/a.py")["badge"] == "light"


def test_settings_change_the_tree_and_are_validated(api, project):
    opened(api, project)
    api.set_settings(default_level=2)
    assert find(api.tree()["root"], "src/a.py")["badge"] == "signatures"
    api.set_settings(include_docs=True, budget=500)
    t = api.tree()
    assert find(t["root"], "README.md")["checked"] and t["totals"]["budget"] == 500
    api.set_settings(budget=None)
    for bad in ({"default_level": 9}, {"budget": -1}, {"max_body_lines": "x"}, {"nope": 1}):
        with pytest.raises(ApiError):
            api.set_settings(**bad)


def test_client_paths_are_validated(api, project):
    opened(api, project)
    for bad in ("../x", "/etc/passwd", "C:/x", "nope.py", "src/../../x"):
        with pytest.raises(ApiError):
            api.set_checked(bad, True)
    with pytest.raises(ApiError):
        api.preview("src")                       # a folder, not a file
    api.set_checked("src/", False)                # trailing slash and normalization are fine
    api.set_checked("", True)                     # the project root


# --- preview ------------------------------------------------------------------------------------

def test_preview_shows_what_an_excluded_file_would_contribute(api, project):
    opened(api, project)
    p = api.preview("README.md")
    assert p["included"] is False and p["text"].startswith("# Title") and p["lines"] == 10
    api.set_level("src/a.py", 4)
    p = api.preview("src/a.py")
    assert p["included"] is False and p["text"] and p["level"] == 1


def test_preview_notes_when_a_file_is_too_large_to_show(api, project):
    write(project, ".ctxdump.toml", "[default]\nmax_plain_bytes = 10\n")
    opened(api, project)
    p = api.preview("README.md")
    assert p["text"] is None and "too large" in p["note"]


# --- fit, bundle ----------------------------------------------------------------------------------

def test_fit_applies_levels_that_the_tree_shows_and_can_be_cleared(api, project):
    opened(api, project)
    full = analyzed(api)["tokens"]
    d = finish(api, api.fit(full // 2))
    assert d["status"] == "done" and d["result"]["met"] and d["result"]["lowered"] > 0
    t = api.tree()["root"]
    badges = {find(t, p)["badge"] for p in ("src/a.py", "src/b.py", "src/deep/c.py")}
    assert badges != {"light"}
    analyzed(api)
    assert api.tree()["totals"]["tokens"] <= full // 2
    api.clear_fit()
    assert {find(api.tree()["root"], p)["badge"] for p in ("src/a.py", "src/b.py")} == {"light"}


def test_your_own_choice_beats_the_automatic_fit(api, project):
    opened(api, project)
    full = analyzed(api)["tokens"]
    finish(api, api.fit(full // 2))
    api.set_level("src/a.py", 0)
    node = find(api.tree()["root"], "src/a.py")
    assert node["badge"] == "full" and node["pinned"]


def test_fit_needs_a_budget(api, project):
    opened(api, project)
    with pytest.raises(ApiError, match="budget"):
        api.fit()


def test_bundle_text_and_transient_budget(api, project):
    opened(api, project)
    d = finish(api, api.bundle())
    assert d["status"] == "done"
    res = d["result"]
    text = res["parts"][0]["text"]
    assert "## Directory tree" in text and 'path="src/a.py"' in text
    assert res["tokens"] == estimate_tokens(text) and res["budget"] is None and not res["split"]
    small = finish(api, api.bundle(budget=res["tokens"] // 2))["result"]
    assert small["budget"]["met"] and small["tokens"] < res["tokens"]
    assert find(api.tree()["root"], "src/a.py")["badge"] == "light"     # selection unchanged


def test_bundle_matches_the_cli_rendering(api, project):
    from ctxdump.config import Config
    from ctxdump.core import build
    opened(api, project)
    text = finish(api, api.bundle())["result"]["parts"][0]["text"]
    assert text == render("proj", build(project.resolve(), Config()), __version__)


# --- folder browser ----------------------------------------------------------------------------------

def test_list_dir_is_confined_to_the_allowed_root(tmp_path, project):
    (project / ".hidden").mkdir()
    api = Api(allow_root=project, state_dir=tmp_path / "s")
    top = api.list_dir()
    assert top["path"] == str(project.resolve()) and top["parent"] is None
    assert top["dirs"] == ["docs", "src"]                         # dot folders are not listed
    assert api.list_dir(str(project / "src"))["parent"] == str(project.resolve())
    with pytest.raises(ApiError, match="outside"):
        api.list_dir(str(tmp_path))
    with pytest.raises(ApiError, match="not a folder"):
        api.list_dir(str(project / "README.md"))


def test_roots(tmp_path, project):
    locked = Api(allow_root=project, state_dir=tmp_path / "s")
    assert locked.roots() == [{"name": "proj", "path": str(project.resolve())}]
    free = Api(state_dir=tmp_path / "s")
    assert free.roots()[0]["name"] == "Home" and len(free.roots()) >= 2

# --- split into parts ---------------------------------------------------------------------------------

def test_split_needs_a_budget_and_cuts_into_parts_that_fit(api, project):
    opened(api, project)
    api.set_settings(split=True)
    with pytest.raises(ApiError, match="budget"):
        api.bundle()
    full = analyzed(api)["tokens"]
    budget = max(400, full // 3)
    api.set_settings(budget=budget)
    res = finish(api, api.bundle())["result"]
    assert res["split"] and len(res["parts"]) > 1
    assert all(p["tokens"] <= budget for p in res["parts"])
    assert [p["index"] for p in res["parts"]] == list(range(1, len(res["parts"]) + 1))
    assert res["tokens"] == sum(p["tokens"] for p in res["parts"])
    api.set_settings(budget=full * 2)                               # everything fits: one ordinary bundle
    res = finish(api, api.bundle())["result"]
    assert not res["split"] and len(res["parts"]) == 1
    with pytest.raises(ApiError):
        api.set_settings(split="yes")


def test_tree_reports_how_many_parts_split_mode_would_make(api, project):
    opened(api, project)
    full = analyzed(api)["tokens"]
    assert api.tree()["totals"]["parts"] is None and api.tree()["totals"]["split"] is False
    api.set_settings(split=True, budget=max(400, full // 3))
    t = api.tree()["totals"]
    assert t["split"] and t["parts"] > 1


def test_a_split_leaves_your_selection_alone(api, project):
    opened(api, project)
    full = analyzed(api)["tokens"]
    api.set_settings(split=True, budget=max(400, full // 3))
    finish(api, api.bundle())
    assert find(api.tree()["root"], "src/a.py")["badge"] == "light"      # nothing was trimmed


# --- saving -------------------------------------------------------------------------------------------------

@pytest.fixture
def out_dir(tmp_path):
    d = tmp_path / "saved"
    d.mkdir()
    return d


def test_save_writes_the_bundle_and_remembers_the_folder(api, project, out_dir, tmp_path):
    opened(api, project)
    job = finish(api, api.save(str(out_dir), "proj.ctxdump.md"))
    assert job["status"] == "done"
    files = job["result"]["files"]
    assert [f["path"] for f in files] == [str(out_dir.resolve() / "proj.ctxdump.md")]
    text = (out_dir / "proj.ctxdump.md").read_text(encoding="utf-8")
    assert text == finish(api, api.bundle())["result"]["parts"][0]["text"]
    assert Api(state_dir=tmp_path / "state").prefs()["save_dir"] == str(out_dir.resolve())


def test_save_will_not_overwrite_unless_asked(api, project, out_dir):
    opened(api, project)
    finish(api, api.save(str(out_dir), "b.md"))
    (out_dir / "b.md").write_text("precious")
    d = finish(api, api.save(str(out_dir), "b.md"))
    assert d["status"] == "error" and d["error_code"] == "exists" and "b.md" in d["error"]
    assert (out_dir / "b.md").read_text() == "precious"
    d = finish(api, api.save(str(out_dir), "b.md", overwrite=True))
    assert d["status"] == "done" and "## Directory tree" in (out_dir / "b.md").read_text(encoding="utf-8")
    assert not list(out_dir.glob("*.tmp"))


def test_save_writes_one_file_per_part(api, project, out_dir):
    opened(api, project)
    full = analyzed(api)["tokens"]
    api.set_settings(split=True, budget=max(400, full // 3))
    d = finish(api, api.save(str(out_dir), "p.ctxdump.md"))
    names = sorted(Path(f["path"]).name for f in d["result"]["files"])
    n = len(names)
    assert n > 1 and names == sorted(f"p.ctxdump.part-{i}-of-{n}.md" for i in range(1, n + 1))
    assert sorted(p.name for p in out_dir.iterdir()) == names


@pytest.mark.parametrize("bad", ["", "   ", "a/b.md", "..\\x.md", "con", "NUL.txt", "a:b.md", "x?.md", "dots..", "tab\there.md", "x" * 200])
def test_save_rejects_unsafe_file_names(api, project, out_dir, bad):
    opened(api, project)
    with pytest.raises(ApiError):
        api.save(str(out_dir), bad)
    assert not list(out_dir.iterdir())


def test_save_needs_a_real_writable_folder_inside_the_allowed_root(tmp_path, project):
    locked = Api(allow_root=project, state_dir=tmp_path / "s")
    opened(locked, project)
    with pytest.raises(ApiError, match="outside"):
        locked.save(str(tmp_path), "x.md")
    with pytest.raises(ApiError, match="does not exist"):
        locked.save(str(project / "nope"), "x.md")
    with pytest.raises(ApiError, match="choose a folder"):
        locked.save("", "x.md")
    assert finish(locked, locked.save(str(project), "inside.md"))["status"] == "done"


def test_saving_needs_a_budget_when_splitting(api, project, out_dir):
    opened(api, project)
    api.set_settings(split=True)
    with pytest.raises(ApiError, match="budget"):
        api.save(str(out_dir), "x.md")


# --- preferences ------------------------------------------------------------------------------------------------

def test_preferences_persist_and_are_validated(api, tmp_path):
    assert api.prefs()["theme"] == "system"
    assert api.set_prefs(theme="dark")["theme"] == "dark"
    assert Api(state_dir=tmp_path / "state").prefs()["theme"] == "dark"
    for bad in ({"theme": "pink"}, {"save_dir": 5}, {"nope": 1}):
        with pytest.raises(ApiError):
            api.set_prefs(**bad)
    assert api.prefs()["theme"] == "dark"


def test_the_default_save_folder_is_a_real_folder(api):
    assert Path(api.prefs()["save_dir"]).is_dir()
    api.set_prefs(save_dir="/definitely/not/a/folder")
    assert Path(api.prefs()["save_dir"]).is_dir()              # falls back instead of returning a dead path