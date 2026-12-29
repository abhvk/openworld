import json

from backend import inspect_app_layout, read_local_revision


def test_inspects_required_entry_files_in_project_root(tmp_path):
    (tmp_path / "app_shell.html").write_text("<html></html>", encoding="utf-8")
    (tmp_path / "main.py").write_text("print(1)", encoding="utf-8")

    result = inspect_app_layout(tmp_path)

    assert result["ready"] is True
    assert result["files"] == {"app_shell.html": True, "main.py": True}
    assert result["root"] == str(tmp_path.resolve())


def test_does_not_search_child_folders_for_entry_files(tmp_path):
    nested = tmp_path / "openworld-main"
    nested.mkdir()
    (nested / "app_shell.html").write_text("<html></html>", encoding="utf-8")
    (nested / "main.py").write_text("print(1)", encoding="utf-8")

    result = inspect_app_layout(tmp_path)

    assert result["ready"] is False
    assert result["files"] == {"app_shell.html": False, "main.py": False}


def test_reads_loose_git_branch_revision(tmp_path):
    git = tmp_path / ".git"
    (git / "refs" / "heads").mkdir(parents=True)
    revision = "e193702adad82bb0921932cf4589f66ee0067d5a"
    (git / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (git / "refs" / "heads" / "main").write_text(revision + "\n", encoding="utf-8")

    assert read_local_revision(tmp_path) == revision


def test_reads_packed_git_revision(tmp_path):
    git = tmp_path / ".git"
    git.mkdir()
    revision = "e193702adad82bb0921932cf4589f66ee0067d5a"
    (git / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (git / "packed-refs").write_text(
        "# pack-refs with: peeled fully-peeled\n" + revision + " refs/heads/main\n",
        encoding="utf-8",
    )

    assert read_local_revision(tmp_path) == revision


def test_uses_state_marker_when_git_metadata_is_unavailable(tmp_path):
    marker = tmp_path / "state.json"
    marker.write_text(json.dumps({"sha": "e193702"}), encoding="utf-8")

    assert read_local_revision(tmp_path, (marker,)) == "e193702"


def test_missing_or_invalid_revision_is_unknown(tmp_path):
    marker = tmp_path / "state.json"
    marker.write_text(json.dumps({"sha": "not-a-commit"}), encoding="utf-8")

    assert read_local_revision(tmp_path, (marker,)) == ""
