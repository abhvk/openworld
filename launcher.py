import ctypes
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOCAL_APP_DATA = Path(
    os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")
)
ROOT = LOCAL_APP_DATA / "OpenWorldData"
APP = ROOT / "app"
NEW = ROOT / "new"
OLD = ROOT / "old"
CASE_DATABASE = LOCAL_APP_DATA / "OpenWorld" / "cases.sqlite3"
STATE = ROOT / "state.json"
FLAG = ROOT / "update.flag"

UV = [str(HERE / "uv.exe"), "run", "--no-project", "--python", "3.12"]
REQUIRED_APP_FILES = ("main.py", "app_shell.html")


def message(text, ask=False):
    flags = (0x24 if ask else 0x30) | 0x40000
    return ctypes.windll.user32.MessageBoxW(0, text, "OpenWorld", flags) == 6


def get(url):
    request = urllib.request.Request(url, headers={"User-Agent": "OpenWorld"})
    with urllib.request.urlopen(request, timeout=45) as response:
        return response.read()


def ask_repo():
    import tkinter
    from tkinter import simpledialog

    window = tkinter.Tk()
    window.withdraw()
    text = simpledialog.askstring(
        "OpenWorld", "GitHub repo (owner/name or full link):", parent=window
    )
    window.destroy()
    return text


def clean_repo(text):
    text = str(text or "").strip().rstrip("/").removesuffix(".git")
    text = re.sub(r"^https?://github\.com/", "", text)
    return text if re.fullmatch(r"[\w.-]+/[\w.-]+", text) else None


def missing_app_files(folder):
    folder = Path(folder)
    if not folder.is_dir():
        return list(REQUIRED_APP_FILES)
    return [name for name in REQUIRED_APP_FILES if not (folder / name).is_file()]


def is_valid_app(folder):
    return not missing_app_files(folder)


def preserve_case_database(app_folder, destination=CASE_DATABASE):
    """Move the legacy in-install case DB to durable user data before replacing the app."""
    source = Path(app_folder) / "cases.sqlite3"
    destination = Path(destination)
    if destination.exists():
        try:
            with sqlite3.connect(destination, timeout=15) as check:
                result = check.execute("PRAGMA quick_check").fetchone()
        except sqlite3.DatabaseError as error:
            raise RuntimeError("The persistent case database failed its integrity check.") from error
        if not result or result[0] != "ok":
            raise RuntimeError("The persistent case database failed its integrity check.")
        return False
    if not source.is_file():
        return False

    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".migrating")
    try:
        shutil.copy2(source, temporary)
        try:
            with sqlite3.connect(temporary, timeout=15) as check:
                result = check.execute("PRAGMA quick_check").fetchone()
        except sqlite3.DatabaseError as error:
            raise RuntimeError("The existing case database failed its integrity check.") from error
        if not result or result[0] != "ok":
            raise RuntimeError("The existing case database failed its integrity check.")
        temporary.replace(destination)
        return True
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def should_skip_update(folder, state, repo, sha):
    """Only trust the saved revision when the local project is structurally valid."""
    return (
        is_valid_app(folder)
        and state.get("repo") == repo
        and state.get("sha") == sha
    )


def find_app_root(extraction_root):
    """Find the repository directory, not merely the first extracted directory."""
    extraction_root = Path(extraction_root).resolve()
    candidates = {
        main_file.parent.resolve()
        for main_file in extraction_root.rglob("main.py")
        if (main_file.parent / "app_shell.html").is_file()
    }
    if not candidates:
        raise RuntimeError(
            "The downloaded ZIP does not contain a folder with both "
            "main.py and app_shell.html."
        )

    # GitHub archives normally have one wrapper directory. Choosing the shallowest
    # matching folder also supports archives that contain the project at ZIP root.
    shallowest = min(
        len(path.relative_to(extraction_root).parts) for path in candidates
    )
    roots = [
        path
        for path in candidates
        if len(path.relative_to(extraction_root).parts) == shallowest
    ]
    if len(roots) != 1:
        raise RuntimeError(
            "The downloaded ZIP contains more than one possible OpenWorld root."
        )
    return roots[0]


def load_state():
    try:
        value = json.loads(STATE.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_state(repo, sha):
    ROOT.mkdir(parents=True, exist_ok=True)
    temporary = STATE.with_suffix(".tmp")
    temporary.write_text(
        json.dumps({"repo": repo, "sha": sha}, indent=2),
        encoding="utf-8",
    )
    temporary.replace(STATE)


def install(repo, sha):
    """Download, validate, and swap the app while retaining rollback on failure."""
    archive = get(f"https://github.com/{repo}/archive/{sha}.zip")
    shutil.rmtree(NEW, ignore_errors=True)
    NEW.mkdir(parents=True, exist_ok=True)

    moved_old = False
    try:
        with zipfile.ZipFile(io.BytesIO(archive)) as zipped:
            damaged_member = zipped.testzip()
            if damaged_member:
                raise RuntimeError(
                    f"The downloaded ZIP is damaged at {damaged_member}."
                )
            zipped.extractall(NEW)

        project_root = find_app_root(NEW)

        # The old release kept cases.sqlite3 inside APP. Preserve it before APP
        # is moved to OLD and deleted after the new release is installed.
        preserve_case_database(APP)

        if OLD.exists():
            shutil.rmtree(OLD)
        if APP.exists():
            APP.rename(OLD)
            moved_old = True

        try:
            project_root.rename(APP)
            missing = missing_app_files(APP)
            if missing:
                raise RuntimeError(
                    "The extracted app is incomplete. Missing: "
                    + ", ".join(missing)
                )
        except Exception:
            if APP.exists():
                shutil.rmtree(APP, ignore_errors=True)
            if moved_old and OLD.exists():
                OLD.rename(APP)
                moved_old = False
            raise

        if OLD.exists():
            shutil.rmtree(OLD, ignore_errors=True)
    finally:
        shutil.rmtree(NEW, ignore_errors=True)


def update(approved=False):
    state = load_state()
    config = HERE / "repo.txt"
    try:
        configured_repo = (
            clean_repo(config.read_text(encoding="utf-8"))
            if config.exists()
            else None
        )
    except OSError:
        configured_repo = None

    repo = configured_repo or clean_repo(state.get("repo")) or clean_repo(ask_repo())
    if not repo:
        message("No valid GitHub repo was entered.")
        return

    try:
        feed = get(f"https://github.com/{repo}/commits.atom").decode("utf-8")
        match = re.search(r"Grit::Commit/([0-9a-f]{40})", feed)
        if not match:
            raise RuntimeError("GitHub did not return a readable latest commit.")
        sha = match.group(1)

        app_valid = is_valid_app(APP)
        if should_skip_update(APP, state, repo, sha):
            return

        if not app_valid:
            missing = ", ".join(missing_app_files(APP))
            question = (
                "The local OpenWorld app folder is incomplete.\n\n"
                f"Folder: {APP}\n"
                f"Missing: {missing}\n\n"
                f"Download a clean copy from {repo} and repair it now?"
            )
        elif state.get("repo") == repo:
            question = "A new version is available. Update now?"
        else:
            question = f"Download the app from {repo}?"

        if not approved and not message(question, ask=True):
            return

        install(repo, sha)
        if not is_valid_app(APP):
            raise RuntimeError("The app folder is still incomplete after repair.")
        save_state(repo, sha)
    except Exception as error:
        if is_valid_app(APP):
            message(
                "OpenWorld could not complete the update.\n"
                "The existing app copy will be started.\n\n"
                f"{error}"
            )
        else:
            message(
                "OpenWorld could not download or repair its app files.\n"
                "Check the internet connection and that the GitHub repository "
                "is public.\n\n"
                f"{error}"
            )


def run():
    missing = missing_app_files(APP)
    if missing:
        message(
            "OpenWorld cannot start because its local app folder is incomplete.\n\n"
            f"Folder: {APP}\n"
            f"Missing: {', '.join(missing)}\n\n"
            "Run OpenWorld again with an internet connection to repair it."
        )
        return

    if not (HERE / "uv.exe").is_file():
        message(f"OpenWorld's Python runner is missing:\n{HERE / 'uv.exe'}")
        return

    env = os.environ.copy()
    env["PATH"] = f"{HERE};{env.get('PATH', '')}"
    command = list(UV)
    if (APP / "requirements.txt").is_file():
        command += ["--with-requirements", "requirements.txt"]
    command.append("main.py")

    ROOT.mkdir(parents=True, exist_ok=True)
    with (ROOT / "app.log").open("w", encoding="utf-8") as log:
        try:
            result = subprocess.run(
                command,
                cwd=APP,
                env=env,
                stdout=log,
                stderr=log,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                check=False,
            )
        except OSError as error:
            message(
                "OpenWorld could not start its Python runtime.\n\n"
                f"{error}\n\nSee: {ROOT / 'app.log'}"
            )
            return
    if result.returncode:
        message(
            "OpenWorld stopped with an error. See the diagnostic log:\n"
            f"{ROOT / 'app.log'}"
        )


def main():
    ROOT.mkdir(parents=True, exist_ok=True)
    FLAG.unlink(missing_ok=True)
    update()
    run()

    while FLAG.exists():
        FLAG.unlink()
        update(approved=True)
        run()


if __name__ == "__main__":
    main()
