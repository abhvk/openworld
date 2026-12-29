from pathlib import Path

import pytest

from launcher import find_app_root, is_valid_app, should_skip_update


def write_project_files(folder: Path):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "main.py").write_text("print('OpenWorld')", encoding="utf-8")
    (folder / "app_shell.html").write_text("<html></html>", encoding="utf-8")


def test_valid_app_requires_main_and_application_shell(tmp_path):
    write_project_files(tmp_path)

    assert is_valid_app(tmp_path)
    (tmp_path / "app_shell.html").unlink()
    assert not is_valid_app(tmp_path)


def test_finds_project_root_inside_github_archive_wrapper(tmp_path):
    project = tmp_path / "openworld-commit"
    write_project_files(project)

    assert find_app_root(tmp_path) == project.resolve()


def test_finds_project_at_archive_root(tmp_path):
    write_project_files(tmp_path)

    assert find_app_root(tmp_path) == tmp_path.resolve()


def test_rejects_archive_without_both_entrypoints(tmp_path):
    (tmp_path / "openworld-commit").mkdir()
    (tmp_path / "openworld-commit" / "main.py").write_text(
        "print('incomplete')", encoding="utf-8"
    )

    with pytest.raises(RuntimeError, match="does not contain"):
        find_app_root(tmp_path)


def test_saved_sha_is_not_trusted_when_local_folder_is_broken(tmp_path):
    state = {"repo": "abhvk/openworld", "sha": "a" * 40}

    assert not should_skip_update(
        tmp_path, state, "abhvk/openworld", "a" * 40
    )

    write_project_files(tmp_path)
    assert should_skip_update(
        tmp_path, state, "abhvk/openworld", "a" * 40
    )


def test_launcher_requires_the_named_qt_shell(tmp_path):
    from launcher import REQUIRED_APP_FILES

    write_project_files(tmp_path)
    (tmp_path / "app_shell.html").rename(tmp_path / "legacy.html")
    assert REQUIRED_APP_FILES == ("main.py", "app_shell.html")
    assert not is_valid_app(tmp_path)


def test_backend_layout_recognizes_app_shell_entrypoint(tmp_path):
    from backend import inspect_app_layout

    write_project_files(tmp_path)
    (tmp_path / "main.py").write_text("print('OpenWorld')", encoding="utf-8")
    result = inspect_app_layout(tmp_path)

    assert result["ready"] is True
    assert result["files"]["main.py"] is True
    assert result["files"]["app_shell.html"] is True
    assert "index.html" not in result["files"]


def test_launcher_preserves_legacy_case_database_before_app_replacement(tmp_path):
    import sqlite3
    from launcher import preserve_case_database

    app = tmp_path / "app"
    app.mkdir()
    legacy = app / "cases.sqlite3"
    with sqlite3.connect(legacy) as db:
        db.execute("CREATE TABLE cases(id INTEGER PRIMARY KEY, name TEXT)")
        db.execute("INSERT INTO cases(name) VALUES('Saved case')")

    destination = tmp_path / "OpenWorld" / "cases.sqlite3"
    assert preserve_case_database(app, destination) is True
    assert destination.is_file()
    with sqlite3.connect(destination) as db:
        assert db.execute("SELECT name FROM cases").fetchone()[0] == "Saved case"

    # A previously migrated database is authoritative and must not be overwritten.
    with sqlite3.connect(legacy) as db:
        db.execute("INSERT INTO cases(name) VALUES('Later local change')")
    assert preserve_case_database(app, destination) is False
    with sqlite3.connect(destination) as db:
        assert db.execute("SELECT COUNT(*) FROM cases").fetchone()[0] == 1


def test_launcher_does_not_preserve_corrupt_case_database(tmp_path):
    import pytest
    from launcher import preserve_case_database

    app = tmp_path / "app"
    app.mkdir()
    (app / "cases.sqlite3").write_bytes(b"not a sqlite database")
    destination = tmp_path / "OpenWorld" / "cases.sqlite3"

    with pytest.raises(Exception, match="integrity check"):
        preserve_case_database(app, destination)
    assert not destination.exists()
