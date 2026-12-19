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


def check_for_update(repo=None, current=None, timeout=8) -> Tuple[Optional[UpdateInfo], Optional[str]]:
    """Returns (UpdateInfo or None, error message or None). Never raises."""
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
    return UpdateInfo(tag.lstrip("vV"), tag, (d.get("body") or "").strip(), d.get("html_url", ""), assets), None


def find_asset(info, exe_path=None):
    name = os.path.basename(exe_path or sys.executable).lower()
    for a in info.assets:
        if a["name"].lower() == name:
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
            log("  (GitHub published no checksum for this file; verified the size only)")
        with open(part, "rb") as f:
            if sys.platform.startswith("win") and dest.lower().endswith((".exe", ".new")) and f.read(2) != b"MZ":
                raise UpdateError("The downloaded file isn't a Windows program.")
        os.replace(part, dest)
    except requests.RequestException as e:
        raise UpdateError(f"Download failed: {e}")
    finally:
        if os.path.exists(part):
            os.remove(part)


def build_replacer_script(new_path, old_path, relaunch):
    """Batch file: wait until the old .exe is free, swap in the new one, optionally restart it."""
    esc = lambda p: str(p).replace("%", "%%")
    lines = [
        "@echo off", "chcp 65001 >nul", "set /a tries=0", ":retry", "set /a tries+=1",
        "if %tries% gtr 90 goto done", "timeout /t 1 /nobreak >nul",
        f'move /y "{esc(new_path)}" "{esc(old_path)}" >nul 2>&1', "if errorlevel 1 goto retry",
    ]
    if relaunch:
        lines.append(f'start "" "{esc(old_path)}"')
    lines += [":done", 'del "%~f0"']
    return "\r\n".join(lines) + "\r\n"


def start_windows_replacer(new_path, old_path, relaunch):
    bat = Path(tempfile.gettempdir()) / f"wikitotext_update_{os.getpid()}.bat"
    bat.write_text(build_replacer_script(new_path, old_path, relaunch), encoding="utf-8")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
    subprocess.Popen(["cmd.exe", "/c", str(bat)], creationflags=flags, close_fds=True)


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


def perform_update(info, log=lambda m: None, relaunch=True):
    """Do the update the best way available. Returns {"kind": "replaced"|"git"|"browser"|"error", "message": str}.
    kind == "replaced" means: the caller must now close the program so the swap can happen."""
    if is_windows_exe():
        asset = find_asset(info)
        if asset:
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
    elif not is_frozen():
        res = git_pull()
        if res is not None:
            ok, out = res
            return {"kind": "git" if ok else "error",
                    "message": ("Updated with git pull. Please restart the program.\n\n" if ok else
                                "git pull failed:\n") + out}
    if info.page_url:
        webbrowser.open(info.page_url)
    return {"kind": "browser", "message": f"Opened the release page: {info.page_url}\nDownload the new version there."}
