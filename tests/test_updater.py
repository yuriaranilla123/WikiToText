import hashlib
import io
import os
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from wiki_to_text import updater
from wiki_to_text.updater import UpdateError, UpdateInfo, build_replacer_script, check_for_update, parse_version

EXE = b"MZ" + b"\x00" * 1000
RELEASE = {
    "tag_name": "v1.2.0", "draft": False, "prerelease": False, "body": "Faster crawling",
    "html_url": "https://github.com/me/wiki-to-text/releases/tag/v1.2.0",
    "assets": [{"name": "WikiToText.exe", "size": len(EXE), "digest": "sha256:" + hashlib.sha256(EXE).hexdigest(),
                "browser_download_url": "https://github.com/me/wiki-to-text/releases/download/v1.2.0/WikiToText.exe"},
               {"name": "WikiToText-cli.exe", "size": 5, "digest": None,
                "browser_download_url": "https://github.com/me/wiki-to-text/releases/download/v1.2.0/WikiToText-cli.exe"}],
}


ASSETS = [{"name": a["name"], "url": a["browser_download_url"], "size": a["size"], "digest": a["digest"]}
          for a in RELEASE["assets"]]


class FakeResp:
    def __init__(self, status=200, data=None, headers=None, content=b""):
        self.status_code, self._data, self.headers, self._content = status, data, headers or {}, content

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise updater.requests.HTTPError(str(self.status_code))

    def iter_content(self, n):
        for i in range(0, len(self._content), n):
            yield self._content[i:i + n]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Versions(unittest.TestCase):
    def test_compare(self):
        self.assertEqual(parse_version("v1.1"), parse_version("1.1.0"))
        self.assertGreater(parse_version("v1.10.0"), parse_version("1.9.9"))
        self.assertGreater(parse_version("2.0"), parse_version("1.99.99"))


class RepoNames(unittest.TestCase):
    def test_all_forms_become_owner_repo(self):
        for raw in ("yuriaranilla123/WikiToText", "https://github.com/yuriaranilla123/WikiToText",
                    "https://github.com/yuriaranilla123/WikiToText/", "github.com/yuriaranilla123/WikiToText.git",
                    "  https://www.github.com/yuriaranilla123/WikiToText/releases/latest "):
            self.assertEqual(updater.normalize_repo(raw), "yuriaranilla123/WikiToText", raw)

    def test_bad_values(self):
        for raw in ("", "nonsense", "https://github.com/onlyowner", None):
            self.assertEqual(updater.normalize_repo(raw), "")
        self.assertFalse(updater.repo_configured("OWNER/wiki-to-text"))
        self.assertTrue(updater.repo_configured("https://github.com/yuriaranilla123/WikiToText"))

    def test_api_address_is_built_from_the_short_form(self):
        with mock.patch.object(updater.requests, "get", return_value=FakeResp(data=RELEASE)) as g:
            info, _ = check_for_update(repo="https://github.com/yuriaranilla123/WikiToText", current="1.1.0")
        self.assertEqual(g.call_args[0][0],
                         "https://api.github.com/repos/yuriaranilla123/WikiToText/releases/latest")
        self.assertEqual(info.version, "1.2.0")


class Check(unittest.TestCase):
    def check(self, resp, current="1.1.0"):
        with mock.patch.object(updater.requests, "get", return_value=resp):
            return check_for_update(repo="me/wiki-to-text", current=current)

    def test_newer_release_found(self):
        info, err = self.check(FakeResp(data=RELEASE))
        self.assertIsNone(err)
        self.assertEqual((info.version, info.notes), ("1.2.0", "Faster crawling"))
        self.assertEqual(len(info.assets), 2)

    def test_same_or_older_is_not_an_update(self):
        self.assertEqual(self.check(FakeResp(data=RELEASE), current="1.2.0"), (None, None))
        self.assertEqual(self.check(FakeResp(data=RELEASE), current="1.3.0"), (None, None))

    def test_prerelease_and_draft_ignored(self):
        self.assertEqual(self.check(FakeResp(data=dict(RELEASE, prerelease=True))), (None, None))
        self.assertEqual(self.check(FakeResp(data=dict(RELEASE, draft=True))), (None, None))

    def test_errors_never_raise(self):
        self.assertIn("no published release", self.check(FakeResp(404))[1])
        self.assertIn("rate limit", self.check(FakeResp(403, headers={"X-RateLimit-Remaining": "0"}))[1])
        with mock.patch.object(updater.requests, "get", side_effect=updater.requests.ConnectionError()):
            self.assertIn("Couldn't reach", check_for_update(repo="me/x", current="1.0.0")[1])

    def test_exe_user_is_not_offered_a_release_without_the_exe(self):
        no_exe = dict(RELEASE, assets=[])                      # e.g. the build failed or is still running
        with mock.patch.object(updater, "is_windows_exe", return_value=True):
            self.assertEqual(self._check(no_exe, "gui"), (None, None))
            info, _ = self._check(RELEASE, "gui")
            self.assertEqual(info.version, "1.2.0")
            only_gui = dict(RELEASE, assets=[RELEASE["assets"][0]])
            self.assertIsNotNone(self._check(only_gui, "gui")[0])
            self.assertEqual(self._check(only_gui, "cli"), (None, None))   # the cli exe is missing

    def test_source_user_is_still_told_about_a_release_without_exes(self):
        with mock.patch.object(updater, "is_windows_exe", return_value=False):
            self.assertIsNotNone(self._check(dict(RELEASE, assets=[]), "gui")[0])

    def _check(self, release, kind):
        with mock.patch.object(updater.requests, "get", return_value=FakeResp(data=release)):
            return check_for_update(repo="me/wiki-to-text", current="1.1.0", kind=kind)

    def test_placeholder_repo_disabled(self):
        self.assertIsNone(check_for_update(repo="OWNER/wiki-to-text")[0])


class Download(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.dest = os.path.join(self.dir, "WikiToText.exe.new")
        self.asset = ASSETS[0]

    def get(self, content=EXE):
        return mock.patch.object(updater.requests, "get", return_value=FakeResp(content=content))

    def test_good_download(self):
        with self.get():
            updater.download_asset(self.asset, self.dest)
        with open(self.dest, "rb") as f:
            self.assertEqual(f.read(), EXE)
        self.assertEqual(os.listdir(self.dir), ["WikiToText.exe.new"])       # no .part left behind

    def test_bad_checksum_rejected_and_cleaned_up(self):
        tampered = b"MZ" + b"\x01" * 1000
        with self.get(tampered), self.assertRaises(UpdateError):
            updater.download_asset(self.asset, self.dest)
        self.assertEqual(os.listdir(self.dir), [])

    def test_incomplete_download_rejected(self):
        with self.get(EXE[:100]), self.assertRaises(UpdateError):
            updater.download_asset(self.asset, self.dest)
        self.assertEqual(os.listdir(self.dir), [])

    def test_unexpected_host_refused(self):
        with self.assertRaises(UpdateError):
            updater.download_asset(dict(self.asset, url="https://evil.example.com/WikiToText.exe"), self.dest)


class Perform(unittest.TestCase):
    info = UpdateInfo("1.2.0", "v1.2.0", "", "https://github.com/me/x/releases/tag/v1.2.0", ASSETS)

    def test_windows_exe_flow(self):
        d = tempfile.mkdtemp()
        exe = os.path.join(d, "WikiToText.exe")
        started = []
        with mock.patch.object(updater, "is_windows_exe", return_value=True), \
                mock.patch.object(sys, "executable", exe), \
                mock.patch.object(updater, "download_asset", side_effect=lambda a, dest, log: open(dest, "wb").close()), \
                mock.patch.object(updater, "start_windows_replacer", side_effect=lambda *a: started.append(a)):
            res = updater.perform_update(self.info, relaunch=True)
        self.assertEqual(res["kind"], "replaced")
        self.assertEqual(started, [(exe + ".new", exe, True)])

    def test_failure_changes_nothing(self):
        d = tempfile.mkdtemp()
        exe = os.path.join(d, "WikiToText.exe")
        with mock.patch.object(updater, "is_windows_exe", return_value=True), \
                mock.patch.object(sys, "executable", exe), \
                mock.patch.object(updater, "download_asset", side_effect=UpdateError("boom")):
            res = updater.perform_update(self.info)
        self.assertEqual(res["kind"], "error")
        self.assertEqual(os.listdir(d), [])

    def test_renamed_exe_still_updates(self):
        d = tempfile.mkdtemp()
        exe = os.path.join(d, "My WikiToText copy (1).exe")
        started = []
        with mock.patch.object(updater, "is_windows_exe", return_value=True), \
                mock.patch.object(sys, "executable", exe), \
                mock.patch.object(updater, "download_asset", side_effect=lambda a, dest, log: open(dest, "wb").close()) as dl, \
                mock.patch.object(updater, "start_windows_replacer", side_effect=lambda *a: started.append(a)):
            res = updater.perform_update(self.info, kind="gui")
        self.assertEqual(res["kind"], "replaced")
        self.assertEqual(dl.call_args[0][0]["name"], "WikiToText.exe")      # picked by kind, not by file name
        self.assertEqual(started[0][1], exe)                                  # and replaces THIS file

    def test_cli_exe_gets_cli_asset(self):
        self.assertEqual(updater.find_asset(self.info, "cli")["name"], "WikiToText-cli.exe")

    def test_missing_asset_explains_why_and_opens_page(self):
        info = UpdateInfo("1.2.0", "v1.2.0", "", "https://github.com/me/x/releases/tag/v1.2.0", [])
        with mock.patch.object(updater, "is_windows_exe", return_value=True), \
                mock.patch.object(updater.webbrowser, "open") as op:
            res = updater.perform_update(info)
        self.assertEqual(res["kind"], "browser")
        self.assertIn("no WikiToText.exe file", res["message"])
        op.assert_called_once()

    def test_helper_is_started_with_a_hidden_console_not_detached(self):
        with mock.patch.object(updater.subprocess, "Popen") as popen:
            updater.start_windows_replacer("a.exe.new", "a.exe", True)
        flags = popen.call_args.kwargs["creationflags"]
        self.assertTrue(flags & 0x08000000)           # CREATE_NO_WINDOW
        self.assertFalse(flags & 0x00000008)          # never DETACHED_PROCESS (it cancels NO_WINDOW)
        self.assertEqual(popen.call_args.args[0][:2], ["cmd.exe", "/c"])

    def test_helper_script_uses_no_commands_that_need_a_keyboard(self):
        s = build_replacer_script("a.new", "a.exe", True)
        self.assertNotIn("timeout", s)
        self.assertIn("ping -n 2 127.0.0.1", s)

    def test_replacer_script(self):
        s = build_replacer_script(r"C:\Apps\100%\W.exe.new", r"C:\Apps\100%\W.exe", True)
        self.assertIn('move /y "C:\\Apps\\100%%\\W.exe.new" "C:\\Apps\\100%%\\W.exe"', s)
        self.assertIn('start "" "C:\\Apps\\100%%\\W.exe"', s)
        self.assertIn('del "%~f0"', s)
        self.assertNotIn("start ", build_replacer_script("a.new", "a.exe", False))


def make_zip(files, top="WikiToText-1.2.0/"):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name if name.startswith("../") or name.startswith("/") else top + name, data)
    return buf.getvalue()


class SourceUpdate(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        (self.root / "wiki_to_text").mkdir()
        (self.root / "wiki_to_text" / "__init__.py").write_text('__version__ = "1.1.0"\n')
        (self.root / "wiki_to_text" / "same.py").write_text("x = 1\n")      # CRLF on Windows, LF elsewhere
        (self.root / "fandom_to_text.py").write_text("# old launcher\n")
        (self.root / "my_notes.txt").write_text("keep me\n")
        self.info = UpdateInfo("1.2.0", "v1.2.0", "", "https://github.com/me/x/releases/tag/v1.2.0", [],
                               "https://github.com/me/x/archive/refs/tags/v1.2.0.zip")

    def run_update(self, files):
        data = make_zip(files)

        def fake_download(asset, dest, log=lambda m: None):
            with open(dest, "wb") as f:
                f.write(data)
        with mock.patch.object(updater, "download_asset", side_effect=fake_download):
            return updater.apply_source_update(self.info, root=self.root)

    GOOD = {"wiki_to_text/__init__.py": '__version__ = "1.2.0"\n', "wiki_to_text/same.py": "x = 1\n",
            "wiki_to_text/new_module.py": "y = 2\n", "fandom_to_text.py": "# new launcher\n",
            "README.md": "readme\n", "unrelated/evil.txt": "nope"}

    def test_files_updated_backed_up_and_others_untouched(self):
        count, backup = self.run_update(self.GOOD)
        self.assertEqual(count, 4)                                            # init, new_module, launcher, README
        self.assertIn("1.2.0", (self.root / "wiki_to_text" / "__init__.py").read_text())
        self.assertTrue((self.root / "wiki_to_text" / "new_module.py").exists())
        self.assertEqual((self.root / "my_notes.txt").read_text(), "keep me\n")   # user's own file untouched
        self.assertFalse((self.root / "unrelated").exists())                       # not a program file
        self.assertEqual((Path(backup) / "fandom_to_text.py").read_text(), "# old launcher\n")
        self.assertFalse((Path(backup) / "wiki_to_text" / "same.py").exists())     # unchanged files aren't copied

    def test_line_ending_differences_do_not_count_as_changes(self):
        # exactly what a Windows checkout looks like: same text, CRLF on disk, LF in the download
        (self.root / "wiki_to_text" / "same.py").write_bytes(b"x = 1\r\n")
        (self.root / "README.md").write_bytes(b"readme\r\n")
        count, backup = self.run_update(self.GOOD)
        self.assertEqual(count, 3)                                            # init, new_module, launcher only
        self.assertEqual((self.root / "wiki_to_text" / "same.py").read_bytes(), b"x = 1\r\n")   # left untouched
        self.assertFalse((Path(backup) / "README.md").exists())

    def test_broken_new_code_is_rolled_back(self):
        files = dict(self.GOOD, **{"wiki_to_text/new_module.py": "def broken(:\n"})
        with self.assertRaises(UpdateError):
            self.run_update(files)
        self.assertIn("1.1.0", (self.root / "wiki_to_text" / "__init__.py").read_text())
        self.assertEqual((self.root / "fandom_to_text.py").read_text(), "# old launcher\n")
        self.assertFalse((self.root / "wiki_to_text" / "new_module.py").exists())

    def test_zip_that_is_not_this_program_is_rejected(self):
        with self.assertRaises(UpdateError):
            self.run_update({"hello.txt": "hi"})
        self.assertEqual((self.root / "fandom_to_text.py").read_text(), "# old launcher\n")

    def test_path_escape_attempts_are_ignored(self):
        files = dict(self.GOOD, **{"wiki_to_text/../../escaped.py": "boom = 1\n"})
        self.run_update(files)
        self.assertFalse((self.root.parent / "escaped.py").exists())

    def test_perform_update_from_source_uses_the_zip_when_not_a_git_copy(self):
        with mock.patch.object(updater, "is_frozen", return_value=False), \
                mock.patch.object(updater, "git_pull", return_value=None), \
                mock.patch.object(updater, "apply_source_update", return_value=(3, "/b")) as ap:
            res = updater.perform_update(self.info)
        self.assertEqual(res["kind"], "source")
        ap.assert_called_once()

    def test_perform_update_failure_changes_nothing_and_says_so(self):
        with mock.patch.object(updater, "is_frozen", return_value=False), \
                mock.patch.object(updater, "git_pull", return_value=None), \
                mock.patch.object(updater, "apply_source_update", side_effect=UpdateError("boom")):
            res = updater.perform_update(self.info)
        self.assertEqual(res["kind"], "error")
        self.assertIn("Nothing was changed", res["message"])


if __name__ == "__main__":
    unittest.main()
