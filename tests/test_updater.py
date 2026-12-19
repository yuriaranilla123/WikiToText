import hashlib
import os
import sys
import tempfile
import unittest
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

    def test_replacer_script(self):
        s = build_replacer_script(r"C:\Apps\100%\W.exe.new", r"C:\Apps\100%\W.exe", True)
        self.assertIn('move /y "C:\\Apps\\100%%\\W.exe.new" "C:\\Apps\\100%%\\W.exe"', s)
        self.assertIn('start "" "C:\\Apps\\100%%\\W.exe"', s)
        self.assertIn('del "%~f0"', s)
        self.assertNotIn("start ", build_replacer_script("a.new", "a.exe", False))


if __name__ == "__main__":
    unittest.main()
