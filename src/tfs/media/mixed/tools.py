"""Mixed format: the only way this package starts HyperFrames, or the browser HyperFrames renders with.

Captures, browser checks and stills all use one exact browser: the one HyperFrames installs for its own renders. Its
file is checked right before each use, and nothing here ever installs, downloads or picks another one. That is a check
beforehand, not a lock: if the file vanished after the check, HyperFrames 0.8.81 itself could still download its pinned
browser. Only a capture step with no network makes that impossible.

HyperFrames gets only the environment variables in KEEP, so a browser setting, a preload script or a secret in the
caller's environment never reaches it, plus the settings in OFF. In 0.8.81, HYPERFRAMES_NO_UPDATE_CHECK makes
updateCheckDisabled() true. checkForUpdate() and checkSkillsForUpdate() then return before they connect, and
scheduleBackgroundInstall() stops at isAutoInstallDisabled(), which HYPERFRAMES_NO_AUTO_INSTALL also makes true.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import tempfile
import threading
from functools import lru_cache
from pathlib import Path

from .. import atlas
from . import job

HYPERFRAMES = "0.8.81"
CHROME = "152.0.7977.30"          # CHROME_VERSION in that version's dist/cli.js; a test compares the two
GPU = "software"                  # --no-browser-gpu for HyperFrames, --disable-gpu for our own checks
KEEP = {"PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "HOME", "USERPROFILE", "HOMEDRIVE",
        "HOMEPATH", "LOCALAPPDATA", "APPDATA", "PROGRAMDATA", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL", "TZ",
        "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE"}
OFF = {"HYPERFRAMES_NO_UPDATE_CHECK": "1", "HYPERFRAMES_NO_AUTO_INSTALL": "1", "HYPERFRAMES_NO_TELEMETRY": "1"}

TEMPORARY = re.compile(r"was stopped after|target closed|session closed|protocol error|navigation timeout|"
                       r"socket hang up|econnreset|disconnected|failed to launch|crashed", re.I)
PERMANENT = re.compile(r"HyperFrames recovered|this is permanent|zero duration|did not load|RenderQualityError", re.I)


class BuildError(RuntimeError):
    """The film cannot be built or drawn as planned. The message says what is missing or wrong. `scene` is the script
    scene to plan again, when planning it again can help: a real drawing may take more room than the plan checks
    allowed for."""

    def __init__(self, message: str, scene: int | None = None):
        super().__init__(message)
        self.scene = scene

    @property
    def temporary(self) -> bool:
        """A browser or connection fault that a second try may clear. Everything else, such as a page with no length
        or a picture that did not load, would only fail again."""
        return bool(TEMPORARY.search(str(self))) and not PERMANENT.search(str(self))


# ---------------------------------------------------------------- one exact HyperFrames and one exact browser
def _json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise BuildError(f"{path.name} of the pinned HyperFrames is missing or broken: {e}") from e


def cli() -> Path:
    """The pinned HyperFrames' own command-line file, as its package names it. Never npx and never a global copy."""
    package = atlas.ENGINE / "node_modules/hyperframes"
    about = _json(package / "package.json")
    locked = _json(atlas.ENGINE / "package-lock.json").get("packages", {}).get("node_modules/hyperframes", {})
    if about.get("version") != HYPERFRAMES or locked.get("version") != HYPERFRAMES:
        raise BuildError(f"HyperFrames must be exactly {HYPERFRAMES}, but the lock file has "
                         f"{locked.get('version')} and {about.get('version')} is installed")
    entry = about.get("bin", {}).get("hyperframes", "")
    path = (package / entry).resolve()
    if not entry or not path.is_relative_to(package.resolve()) or not path.is_file():
        raise BuildError("the pinned HyperFrames has no command-line file")
    return path


def _browser_folder() -> tuple[Path, str]:
    """Where HyperFrames keeps its own browsers, and where this machine's is inside that folder."""
    machine = (platform.system(), platform.machine().lower())
    name, inside = {("Windows", "amd64"): ("win64", "chrome-headless-shell-win64/chrome-headless-shell.exe"),
                    ("Linux", "x86_64"): ("linux", "chrome-headless-shell-linux64/chrome-headless-shell"),
                    }.get(machine, ("", ""))
    if not name:
        raise BuildError(f"there is no HyperFrames browser for {machine[0]} on {machine[1]}")
    return Path.home() / ".cache/hyperframes/chrome/chrome-headless-shell", f"{name}-{CHROME}/{inside}"


def chrome() -> Path:
    """The exact browser HyperFrames renders with, checked now. Never downloads, and never uses another one."""
    folder, inside = _browser_folder()
    path = folder / inside
    if path.is_symlink() or not path.is_file() or not path.stat().st_size:
        raise BuildError(f"HyperFrames' own browser {CHROME} is not installed here; install that exact one first")
    if not path.resolve().is_relative_to(folder.resolve()):
        raise BuildError("HyperFrames' own browser is not in its own folder")
    if os.name != "nt" and not os.access(path, os.X_OK):
        raise BuildError(f"HyperFrames' own browser {CHROME} cannot be run")
    return path


@lru_cache(maxsize=4)
def _identity(path: Path, size: int, changed: int) -> dict:
    with open(path, "rb") as f:
        sha = hashlib.file_digest(f, "sha256").hexdigest()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
        said = run([str(path), "--version", f"--user-data-dir={profile}"], 30)
    if not re.search(rf"(?<![\d.]){re.escape(CHROME)}(?![\d.])", said):
        raise BuildError(f"HyperFrames' own browser says it is {said.strip()[-120:]!r}, not {CHROME}")
    return {"hyperframes": HYPERFRAMES, "browser": CHROME, "browser_sha256": sha, "gpu": GPU,
            "system": f"{platform.system()} {platform.machine()}"}


def browser_record() -> dict:
    """What to save with every check, still and capture. The browser is hashed and asked its version once per job,
    and again if its file changes."""
    path = chrome()
    seen = path.stat()
    return dict(_identity(path, seen.st_size, seen.st_mtime_ns))


def same_browser(records: list[dict]) -> None:
    """Evidence only fits together when one browser made all of it."""
    made = {json.dumps(r, sort_keys=True) for r in records}
    if len(made) != 1 or not all(records) or None in records:
        raise BuildError(f"these were not all made with one browser: {sorted(made)}")


def settings() -> dict[str, str]:
    """The whole environment HyperFrames and our browser get."""
    return {**{k: v for k, v in os.environ.items() if k.upper() in KEEP}, **OFF}


def node() -> str:
    found = shutil.which("node")
    if not found:
        raise BuildError("Node is not installed")
    return found


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _inside(folder: Path) -> dict[str, Path]:
    """Every file in a folder. Links, hidden names and anything that is not a plain file or folder are refused."""
    found = {}
    for path in sorted(folder.rglob("*")):
        name = path.relative_to(folder).as_posix()
        if path.is_symlink() or path.is_junction() or any(part.startswith(".") for part in Path(name).parts):
            raise BuildError(f"{name} is a link or a hidden file, so nothing is started in its folder")
        if path.is_file():
            found[name] = path
        elif not path.is_dir():
            raise BuildError(f"{name} is not a plain file, so nothing is started in its folder")
    return found


def check_folder(folder: Path, files: dict[str, str]) -> None:
    """The folder holds exactly these files, each with exactly this SHA-256. HyperFrames reads a .env file from the
    folder it starts in, so a file that does not belong could change its settings. None is ever opened."""
    found = _inside(folder)
    if odd := sorted(found.keys() ^ files.keys()):
        raise BuildError(f"the capture folder does not hold exactly what was built: {', '.join(odd[:5])}")
    if odd := [name for name, path in found.items() if sha(path.read_bytes()) != files[name]]:
        raise BuildError(f"these files are not the ones that were built: {', '.join(odd[:5])}")


def hyperframes(args: list[str], source: Path, files: dict[str, str], limit: float,
                log_to: Path | None = None) -> list[str]:
    """Runs a pinned HyperFrames render of `source`, in a new folder that holds only checked copies of `files` (names,
    with their SHA-256). Nothing starts unless HyperFrames, its browser and that folder are exactly right. The files
    must be unchanged afterwards. Returns the names of any files HyperFrames added."""
    if not args or args[0] != "render":
        raise BuildError(f"only a HyperFrames render may be started, not {args[:1]}")
    command = [node(), str(cli()), *args]
    browser_record()
    with tempfile.TemporaryDirectory(prefix="tfs-capture-", ignore_cleanup_errors=True) as made:
        folder = Path(made).resolve()
        for name in files:
            target = (folder / name).resolve()
            if not target.is_relative_to(folder) or (source / name).is_symlink() or not (source / name).is_file():
                raise BuildError(f"{name} is missing, or is not a plain file of this build")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / name, target)
        check_folder(folder, files)
        chrome()
        run(command, limit, folder, log_to=log_to)
        after = _inside(folder)
        if odd := [name for name, want in files.items() if name not in after or sha(after[name].read_bytes()) != want]:
            raise BuildError(f"HyperFrames changed or removed files it was only meant to read: {', '.join(odd[:5])}")
        return sorted(after.keys() - files.keys())


# ---------------------------------------------------------------- one tool, and everything it starts
# Set from just before a tool starts until its end is known. If that is never known, this program starts no more.
UNSURE = threading.Event()


def run(args: list[str], limit: float, cwd: Path | None = None, feed: str = "", log_to: Path | None = None) -> str:
    """Runs a tool that starts processes of its own (HyperFrames, then Chrome) and returns what it prints.

    HyperFrames 0.8.81 can print a fatal error and then never exit, so every call has a time limit and runs in its own
    Windows job (job.py), which stops all of it and nothing else. subprocess.run would end only the first process and
    leave a browser holding memory while the retry starts. Output goes to files as it happens (`log_to` keeps it), not
    to pipes: a process left holding a pipe would keep us waiting past the limit, and the error would be lost."""
    if UNSURE.is_set():                                   # before a log is opened, so the earlier tool's log is kept
        raise BuildError("an earlier tool may still be running, so this program cannot start another")
    with tempfile.TemporaryFile() as given, (open(log_to, "w+b") if log_to else tempfile.TemporaryFile()) as out, \
            tempfile.TemporaryFile() as err:
        given.write(feed.encode("utf-8"))
        given.seek(0)
        env = settings()
        UNSURE.set()
        try:
            code = job.run(args, limit, cwd, env, (given, out, out if log_to else err))
        except job.JobError as e:
            if type(e) is job.JobError and e.__context__ is None:     # a failed CreateProcess has one
                UNSURE.clear()
            raise BuildError(f"{Path(args[0]).name}: {e}") from None
        UNSURE.clear()
        out.seek(0)
        err.seek(0)
        said, wrong = (f.read().decode("utf-8", "replace") for f in (out, err))
    name = " ".join(Path(a).name for a in args[:4])
    if code is None:
        raise BuildError(f"{name} was stopped after {limit:.0f} s. It last said: {(wrong or said)[-800:]}")
    if code:
        raise BuildError(f"{name} failed: {(wrong or said)[-1500:]}")
    return said
