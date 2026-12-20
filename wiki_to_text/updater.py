"""Update check + self-update from GitHub Releases.

* Windows .exe  : downloads the new .exe, verifies it, then a tiny helper script swaps it in after
                  this program has closed (a running .exe can't overwrite itself) and restarts it.
* Run from git  : offers `git pull`.
* Anything else : opens the release page so the user can download it.
Nothing is ever downloaded or installed without the user saying yes.
"""

import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import webbrowser
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple
from urllib.parse import urlparse

import requests

from . import __version__
from .config import GITHUB_REPO, user_agent


class UpdateError(Exception):
    pass


@dataclass
class UpdateInfo:
    version: str
    tag: str
    notes: str
    page_url: str
    assets: List[dict] = field(default_factory=list)
    source_url: str = ""            # zip of the release's source code (for people running the .py files)

# The files the release workflow attaches; the running .exe is matched by KIND, not by its file name,
# so a renamed copy ("WikiToText (1).exe") still updates correctly.
ASSET_NAMES = {"gui": "WikiToText.exe", "cli": "WikiToText-cli.exe"}

# Only these parts of a source download are ever copied over the program folder.
SOURCE_PARTS = ("wiki_to_text/", "docs/", "tests/", ".github/", "fandom_to_text.py", "requirements.txt",
                "requirements-build.txt", "README.md", "LICENSE", "build_exe.bat", ".gitignore")


def normalize_repo(value):
    """Accepts 'owner/repo', 'github.com/owner/repo', 'https://github.com/owner/repo(.git)(/)' ... -> 'owner/repo'."""
    v = (value or "").strip()
    v = re.sub(r"^(https?://)?(www\.)?github\.com/", "", v, flags=re.I)
    parts = [p for p in v.split("/") if p]
    if len(parts) < 2:
        return ""
    owner, name = parts[0], re.sub(r"\.git$", "", parts[1], flags=re.I)
    if not re.fullmatch(r"[\w.-]+", owner) or not re.fullmatch(r"[\w.-]+", name):
        return ""
    return f"{owner}/{name}"


def repo_configured(repo=None):
    repo = normalize_repo(repo if repo is not None else GITHUB_REPO)
    return bool(repo) and repo.split("/")[0].upper() != "OWNER"


def parse_version(text):
    nums = [int(n) for n in re.findall(r"\d+", (text or "").split("-")[0])][:4]
    return tuple(nums + [0] * (4 - len(nums)))          # 1.1 == 1.1.0


def is_frozen():
    return bool(getattr(sys, "frozen", False))


def is_windows_exe():
    return is_frozen() and sys.platform.startswith("win")


def check_for_update(repo=None, current=None, timeout=8, kind=None) -> Tuple[Optional[UpdateInfo], Optional[str]]:
    """Returns (UpdateInfo or None, error message or None). Never raises.
    kind="gui"/"cli": when running as the Windows .exe, a release that doesn't (yet) carry the matching
    .exe is NOT offered - it would only send the user to a download page, and the build may still be
    running or may have failed."""
    repo = normalize_repo(repo if repo is not None else GITHUB_REPO)
    current = current or __version__
    if not repo_configured(repo):
        return None, "Update checking isn't set up yet (set GITHUB_REPO in config.py)."
    try:
        r = requests.get(f"https://api.github.com/repos/{repo}/releases/latest", timeout=timeout,
                         headers={"Accept": "application/vnd.github+json", "User-Agent": user_agent("")})
    except requests.RequestException:
        return None, "Couldn't reach GitHub (no internet?)."
    if r.status_code == 404:
        return None, ("GitHub found no published release for this repository. Check that GITHUB_REPO is "
                      "right, that the repository is public, and that a Release (not just a tag) exists.")
    if r.status_code in (403, 429) and r.headers.get("X-RateLimit-Remaining") == "0":
        return None, "GitHub's rate limit was reached - try again in a little while."
    if r.status_code != 200:
        return None, f"GitHub answered with status {r.status_code}."
    try:
        d = r.json()
    except ValueError:
        return None, "GitHub sent an unreadable answer."
    tag = d.get("tag_name") or ""
    if d.get("draft") or d.get("prerelease") or parse_version(tag) <= parse_version(current):
        return None, None
    assets = [{"name": a.get("name", ""), "url": a.get("browser_download_url", ""),
               "size": a.get("size"), "digest": a.get("digest")} for a in d.get("assets", [])]
    info = UpdateInfo(tag.lstrip("vV"), tag, (d.get("body") or "").strip(), d.get("html_url", ""), assets,
                      f"https://github.com/{repo}/archive/refs/tags/{tag}.zip")
    if kind and is_windows_exe() and not find_asset(info, kind):
        return None, None
    return info, None


def find_asset(info, kind="gui"):
    """The release file for this kind of program ('gui' = the window, 'cli' = command line)."""
    want = ASSET_NAMES.get(kind, ASSET_NAMES["gui"]).lower()
    for a in info.assets:
        if a["name"].lower() == want:
            return a
    return None


def download_asset(asset, dest, log=lambda m: None):
    url = asset["url"]
    if urlparse(url).hostname != "github.com":
        raise UpdateError("Refusing to download from an unexpected address.")
    part = dest + ".part"
    sha = hashlib.sha256()
    done, next_mark = 0, 25
    try:
        with requests.get(url, stream=True, timeout=30, headers={"User-Agent": user_agent("")}) as r:
            r.raise_for_status()
            total = int(r.headers.get("Content-Length") or asset.get("size") or 0)
            with open(part, "wb") as f:
                for chunk in r.iter_content(65536):
                    f.write(chunk)
                    sha.update(chunk)
                    done += len(chunk)
                    if total and done * 100 // total >= next_mark:
                        log(f"  downloading update... {done * 100 // total}%")
                        next_mark += 25
        if asset.get("size") and done != asset["size"]:
            raise UpdateError("The download was incomplete.")
        digest = (asset.get("digest") or "")
        if digest.startswith("sha256:"):
            if sha.hexdigest() != digest.split(":", 1)[1].lower():
                raise UpdateError("The download failed its checksum check, so it was discarded.")
        else:
            log("  (no checksum published for this file; relying on the secure github.com download)")
        with open(part, "rb") as f:
            if sys.platform.startswith("win") and dest.lower().endswith((".exe", ".new")) and f.read(2) != b"MZ":
                raise UpdateError("The downloaded file isn't a Windows program.")
        os.replace(part, dest)
    except requests.RequestException as e:
        raise UpdateError(f"Download failed: {e}")
    finally:
        if os.path.exists(part):
            os.remove(part)


# Windows process-creation flags (written as numbers so this module also imports on macOS / Linux).
# CREATE_NO_WINDOW must NOT be combined with DETACHED_PROCESS: Windows then ignores it, the script has no
# console, and every command it runs (timeout, chcp ...) pops up its own visible console window.
_CREATE_NO_WINDOW = 0x08000000
_CREATE_NEW_PROCESS_GROUP = 0x00000200


def build_replacer_script(new_path, old_path, relaunch):
    """Batch file: wait until the old .exe is free, swap in the new one, optionally restart it."""
    esc = lambda p: str(p).replace("%", "%%")
    lines = [
        "@echo off", "chcp 65001 >nul", "set /a tries=0", ":retry", "set /a tries+=1",
        "if %tries% gtr 90 goto done", "ping -n 2 127.0.0.1 >nul",       # ~1 second pause, needs no keyboard
        f'move /y "{esc(new_path)}" "{esc(old_path)}" >nul 2>&1', "if errorlevel 1 goto retry",
    ]
    if relaunch:
        lines.append(f'start "" "{esc(old_path)}"')
    lines += [":done", 'del "%~f0"']
    return "\r\n".join(lines) + "\r\n"


def start_windows_replacer(new_path, old_path, relaunch):
    bat = Path(tempfile.gettempdir()) / f"wikitotext_update_{os.getpid()}.bat"
    bat.write_text(build_replacer_script(new_path, old_path, relaunch), encoding="utf-8")
    subprocess.Popen(["cmd.exe", "/c", str(bat)], creationflags=_CREATE_NO_WINDOW | _CREATE_NEW_PROCESS_GROUP,
                     close_fds=True)


def project_root():
    return Path(__file__).resolve().parent.parent


def git_pull():
    git = shutil.which("git")
    root = project_root()
    if not git or not (root / ".git").exists():
        return None
    try:
        r = subprocess.run([git, "-C", str(root), "pull", "--ff-only"], capture_output=True, text=True,
                           timeout=120)
    except (OSError, subprocess.SubprocessError) as e:
        return False, str(e)
    return r.returncode == 0, (r.stdout + r.stderr).strip()


def apply_source_update(info, log=lambda m: None, root=None):
    """For people running the .py files without git: download the release's source zip and copy the
    program files over the current ones. Old versions of every changed file are kept in
    .update_backup/, and everything is rolled back if the new code doesn't even compile."""
    root = Path(root or project_root()).resolve()
    if not info.source_url:
        raise UpdateError("This release has no source download.")
    tmp = Path(tempfile.mkdtemp(prefix="wikitotext_update_"))
    zpath = str(tmp / "source.zip")
    try:
        log(f"Downloading {info.tag} source ...")
        download_asset({"url": info.source_url, "size": None, "digest": None}, zpath, log)
        changed = []                                   # (target, backup or None)
        with zipfile.ZipFile(zpath) as z:
            names = [n for n in z.namelist() if not n.endswith("/")]
            top = names[0].split("/")[0] + "/" if names else ""
            rel = {n: n[len(top):] for n in names if n.startswith(top)}
            if "wiki_to_text/__init__.py" not in rel.values() or "fandom_to_text.py" not in rel.values():
                raise UpdateError("The download doesn't look like this program, so nothing was changed.")
            backup = root / ".update_backup" / f"v{__version__}"
            try:
                for name, r in rel.items():
                    if not any(r == p or (p.endswith("/") and r.startswith(p)) for p in SOURCE_PARTS):
                        continue
                    target = (root / r).resolve()
                    if root not in target.parents:     # never write outside the program folder
                        continue
                    data = z.read(name)
                    bp = None
                    if target.exists():
                        # same content, ignoring Windows/Unix line endings (git often converts them)
                        if target.read_bytes().replace(b"\r\n", b"\n") == data.replace(b"\r\n", b"\n"):
                            continue
                        bp = backup / r
                        bp.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(target, bp)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(data)
                    changed.append((target, bp))
                for target, _ in changed:              # the new code must at least compile
                    if target.suffix == ".py":
                        compile(target.read_text(encoding="utf-8"), str(target), "exec")
            except (OSError, SyntaxError, UnicodeError) as e:
                for target, bp in changed:             # roll everything back
                    try:
                        if bp:
                            shutil.copy2(bp, target)
                        elif target.exists():
                            target.unlink()
                    except OSError:
                        pass
                raise UpdateError(f"{e}")
        return len(changed), str(backup)
    except zipfile.BadZipFile:
        raise UpdateError("The download was not a valid zip file.")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _open_release_page(info, reason):
    if info.page_url:
        webbrowser.open(info.page_url)
    return {"kind": "browser",
            "message": f"{reason}\n\nI opened the release page so you can download it:\n{info.page_url}"}


def perform_update(info, log=lambda m: None, relaunch=True, kind="gui"):
    """Do the update the best way available. Returns {"kind": ..., "message": str} where kind is
    "replaced" (the caller must now close the program so the swap can happen), "source", "git",
    "browser" (nothing automatic was possible, the release page was opened) or "error"."""
    if is_windows_exe():
        asset = find_asset(info, kind)
        if not asset:
            return _open_release_page(info, f"This release has no {ASSET_NAMES.get(kind, 'program')} file "
                                            f"to download automatically.")
        exe = sys.executable
        new = exe + ".new"
        try:
            log(f"Downloading {info.tag} ...")
            download_asset(asset, new, log)
            start_windows_replacer(new, exe, relaunch)
        except (UpdateError, OSError) as e:
            if os.path.exists(new):
                os.remove(new)
            return {"kind": "error", "message": f"Update failed: {e}\nNothing was changed."}
        return {"kind": "replaced",
                "message": "Update downloaded. The program will close and "
                           + ("restart on the new version." if relaunch else "be replaced - run it again.")}

    if is_frozen():                                    # a packaged program on macOS / Linux (we don't build these)
        return _open_release_page(info, "Automatic updating of packaged programs is only available on Windows.")

    # running the .py files
    res = git_pull()
    if res is not None:
        ok, out = res
        return {"kind": "git" if ok else "error",
                "message": ("Updated with git pull. Please restart the program.\n\n" if ok else
                            "git pull failed:\n") + out}
    try:
        count, backup = apply_source_update(info, log)
    except (UpdateError, OSError) as e:
        return {"kind": "error", "message": f"Update failed: {e}\nNothing was changed.\n\n"
                                            f"You can download it manually: {info.page_url}"}
    return {"kind": "source",
            "message": f"Updated {count} file(s) to version {info.version}. Please restart the program.\n\n"
                       f"Your previous files were saved in:\n{backup}"}
