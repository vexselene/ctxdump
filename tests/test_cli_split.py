from __future__ import annotations

from ctxdump.cli import main


def make_project(root):
    root.mkdir()
    for i in range(8):
        (root / f"m{i}.py").write_text("".join(f"x{j} = {j}\n" for j in range(60)))
    return root


def test_split_writes_one_file_per_part(tmp_path, capsys):
    proj = make_project(tmp_path / "proj")
    out = tmp_path / "bundle.md"
    assert main([str(proj), "--split", "700", "-o", str(out), "--level", "0"]) == 0
    files = sorted(p.name for p in tmp_path.glob("bundle.part-*.md"))
    assert len(files) > 1 and files[0] == f"bundle.part-1-of-{len(files)}.md"
    assert not out.exists()
    assert "# proj · part 1 of" in (tmp_path / files[0]).read_text(encoding="utf-8")
    assert capsys.readouterr().err.count("wrote ") == len(files)


def test_a_bundle_that_fits_is_written_as_usual(tmp_path):
    proj = make_project(tmp_path / "proj")
    out = tmp_path / "bundle.md"
    assert main([str(proj), "--split", "999999", "-o", str(out)]) == 0
    assert out.is_file() and not list(tmp_path.glob("bundle.part-*"))


def test_parts_cannot_go_to_the_clipboard_or_stdout(tmp_path, capsys):
    proj = make_project(tmp_path / "proj")
    assert main([str(proj), "--split", "700", "--clipboard", "--level", "0"]) == 2
    assert main([str(proj), "--split", "700", "-o", "-", "--level", "0"]) == 2
    assert "needs" in capsys.readouterr().err


def test_split_must_be_positive(tmp_path, capsys):
    assert main([str(make_project(tmp_path / "p")), "--split", "0"]) == 2
    assert "positive" in capsys.readouterr().err