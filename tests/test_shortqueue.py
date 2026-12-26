import contextlib, datetime as dt, io, json, os, stat, sys, tempfile, threading, unittest, urllib.parse, urllib.request
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import shortqueue as sq

FUTURE = "2099-01-03 13:00"


class Google:
    """A fake YouTube that keeps the uploaded bytes and answers like the real one."""
    def __init__(self, videos=(), comments=(), drift=False):
        self.videos, self.comments, self.drift, self.log, self.got, self.meta = list(videos), list(comments), drift, [], b"", None

    def __call__(self, url, data=None, headers=None, method=None):
        self.log.append((method or ("POST" if data else "GET"), url))
        j = lambda x: (200, {}, json.dumps(x).encode())
        if "oauth2" in url:
            self.form = urllib.parse.parse_qs(data.decode()); return j({"access_token": "a", "refresh_token": "r"})
        if "/upload/" in url:
            self.meta = json.loads(data); return 200, {"Location": "https://up"}, b""
        if url == "https://up":
            self.got += data
            first, total = headers["Content-Range"].split("/")
            end = int(first.rsplit("-", 1)[1])
            if end + 1 < int(total): return 308, {"Range": f"bytes=0-{end}"}, b""
            s = dict(self.meta["status"], uploadStatus="uploaded")
            if self.drift: s.pop("publishAt")
            self.videos.append({"id": "NEW", "snippet": self.meta["snippet"], "status": s, "statistics": {}})
            return j({"id": "NEW"})
        if "/channels" in url: return j({"items": [{"id": "UCx", "snippet": {"title": "Mine"}}]})
        if "/playlistItems" in url: return j({"items": [{"contentDetails": {"videoId": v["id"]}} for v in self.videos]})
        if "/videos" in url:
            ids = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["id"][0].split(",")
            return j({"items": [v for v in self.videos if v["id"] in ids]})
        if "/commentThreads" in url:
            if data: self.comments.append("UCx"); return j({"id": "c"})
            return j({"items": [{"snippet": {"topLevelComment": {"snippet": {"authorChannelId": {"value": c}}}}} for c in self.comments]})
        raise AssertionError(url)


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); self.dir = t.name
        e = mock.patch.dict(os.environ, SHORTQUEUE_HOME=os.path.join(t.name, "home"), SHORTQUEUE_TZ="America/Santiago"); e.start(); self.addCleanup(e.stop)
        sq.write("client.json", {"installed": {"client_id": "i", "client_secret": "s"}})
        sq.write("channels.json", {"me": {"id": "UCx", "title": "Mine", "refresh_token": "r"}})
        with open(os.path.join(t.name, "v.mp4"), "wb") as f: f.write(bytes(range(256)) * 10)

    def spec(self, **k):
        p = os.path.join(self.dir, "v.json")
        with open(p, "w") as f: json.dump({k: v for k, v in {"file": "v.mp4", "title": "T", "ai": False, **k}.items() if v is not None}, f)
        return p

    def run_(self, google, *args):
        out = io.StringIO()
        with mock.patch.object(sq, "request", google), contextlib.redirect_stdout(out): sq.main(list(args))
        return out.getvalue()


class Upload(Base):
    def test_dry_run_never_touches_the_network(self):
        g = Google(); self.assertIn("Dry run", self.run_(g, "upload", "me", self.spec(), FUTURE)); self.assertEqual(g.log, [])

    def test_sends_every_byte_in_chunks_and_schedules_in_utc(self):
        g = Google()
        with mock.patch.object(sq, "CHUNK", 1000): out = self.run_(g, "upload", "me", self.spec(ai=True), FUTURE, "--yes")
        self.assertEqual(g.got, bytes(range(256)) * 10)
        self.assertEqual(g.meta["status"], {"privacyStatus": "private", "publishAt": "2099-01-03T16:00:00Z", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True})
        self.assertIn("read back", out)

    def test_same_title_is_not_uploaded_twice(self):
        g = Google(); self.run_(g, "upload", "me", self.spec(), FUTURE, "--yes"); n = len(g.videos)
        with self.assertRaisesRegex(SystemExit, "already has"): self.run_(g, "upload", "me", self.spec(), FUTURE, "--yes")
        self.assertEqual(len(g.videos), n)

    def test_says_so_when_youtube_did_not_keep_the_date(self):
        with self.assertRaisesRegex(SystemExit, "NOT scheduled"): self.run_(Google(drift=True), "upload", "me", self.spec(), FUTURE, "--yes")

    def test_bad_specs(self):
        for k, msg in (({"ai": None}, "ai"), ({"ai": "no"}, "true or false"), ({"title": "x" * 101}, "101"), ({"title": "a<b"}, "<"), ({"file": "no.mp4"}, "not found")):
            with self.subTest(k), self.assertRaisesRegex(SystemExit, msg): self.run_(Google(), "upload", "me", self.spec(**k), FUTURE)

    def test_dates(self):
        now = dt.datetime(2027, 1, 3, 15, 50, tzinfo=dt.timezone.utc)
        with self.assertRaisesRegex(sq.Stop, "past"): sq.when("2027-01-03 13:00", now)
        self.assertEqual(sq.when("2027-01-03 13:10", now).hour, 16)
        self.assertEqual(sq.when("2027-07-03 13:00", now).hour, 17)  # winter time in Chile
        with self.assertRaises(sq.Stop): sq.when("tomorrow", now)


class Rest(Base):
    def test_comment_once(self):
        g = Google()
        self.assertIn("Dry run", self.run_(g, "comment", "me", "V", "hi")); self.assertEqual(g.comments, [])
        self.run_(g, "comment", "me", "V", "hi", "--yes")
        self.assertIn("already", self.run_(g, "comment", "me", "V", "hi", "--yes")); self.assertEqual(g.comments, ["UCx"])

    def test_queue_and_stats(self):
        g = Google([{"id": "A", "snippet": {"title": "Later"}, "status": {"privacyStatus": "private", "publishAt": "2099-01-03T16:00:00Z"}, "statistics": {}},
                    {"id": "B", "snippet": {"title": "Out", "publishedAt": "2026-01-01T00:00:00Z"}, "status": {"privacyStatus": "public"}, "statistics": {"viewCount": "1234"}}])
        q, s = self.run_(g, "queue", "me"), self.run_(g, "stats", "me")
        self.assertIn("2099-01-03 13:00", q); self.assertNotIn("Out", q)
        self.assertIn("1,234", s); self.assertNotIn("Later", s)

    def test_unknown_channel(self):
        with self.assertRaisesRegex(SystemExit, "shortqueue auth other"): self.run_(Google(), "queue", "other")

    def test_auth_saves_a_private_file_and_ignores_a_wrong_state(self):
        sq.write("channels.json", {}); buf = io.StringIO()
        def visit():
            while "code_challenge_method" not in buf.getvalue(): pass
            q = urllib.parse.parse_qs(urllib.parse.urlparse(buf.getvalue().split()[-1]).query)
            for st in ("evil", q["state"][0]): urllib.request.urlopen(q["redirect_uri"][0] + f"/?code={st}&state={st}").read()
        t = threading.Thread(target=visit); t.start()
        g = Google()
        with mock.patch.object(sq, "request", g), contextlib.redirect_stdout(buf): sq.main(["auth", "me"])
        t.join()
        self.assertNotEqual(g.form["code"], ["evil"])
        self.assertEqual(sq.read("channels.json")["me"]["id"], "UCx")
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(sq.home(), "channels.json")).st_mode), 0o600)

    def test_308_is_not_an_error(self):
        e = urllib.error.HTTPError("u", 308, "", {"Range": "bytes=0-9"}, io.BytesIO(b""))
        with mock.patch("urllib.request.urlopen", side_effect=e): self.assertEqual(sq.request("https://x")[0], 308)


if __name__ == "__main__":
    unittest.main()
