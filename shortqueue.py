#!/usr/bin/env python3
"""shortqueue: schedule, comment on and measure YouTube videos from the terminal.

One file, standard library only, official YouTube Data API. Nothing is uploaded
or posted unless you pass --yes, and every upload is read back afterwards.
"""
import argparse
import base64
import datetime as dt
import hashlib
import http.server
import json
import os
import secrets
import sys
import urllib.error
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

__version__ = "0.1.0"
API = "https://youtube.googleapis.com/youtube/v3/"
UPLOAD = "https://youtube.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status"
SCOPE = "https://www.googleapis.com/auth/youtube.force-ssl"
CHUNK = 8 * 2**20


class Stop(Exception):
    """A problem to show to the user, without a traceback."""


def home():
    return os.environ.get("SHORTQUEUE_HOME") or os.path.expanduser("~/.config/shortqueue")


# --- files -----------------------------------------------------------------

def read(name, default=None):
    path = os.path.join(home(), name)
    if not os.path.exists(path):
        return default
    with open(path) as f:
        return json.load(f)


def write(name, data):
    os.makedirs(home(), mode=0o700, exist_ok=True)
    path = os.path.join(home(), name)
    tmp = path + ".tmp"
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)


# --- http ------------------------------------------------------------------

def request(url, data=None, headers=None, method=None):
    """Returns (status, headers, body). 308 is a normal answer for resumable uploads."""
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            return r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        body = e.read()
        if e.code == 308:
            return 308, e.headers, body
        raise Stop(f"Google answered {e.code}: {reason(body)}")
    except urllib.error.URLError as e:
        raise Stop(f"No connection: {e.reason}")


def reason(body):
    try:
        e = json.loads(body)
        return e["error"]["message"] if isinstance(e["error"], dict) else e.get("error_description", e["error"])
    except Exception:
        return body.decode(errors="replace")[:300]


def call(path, headers, body=None, **query):
    url = API + path + "?" + urllib.parse.urlencode(query)
    if body is None:
        return json.loads(request(url, headers=headers)[2])
    return json.loads(request(url, json.dumps(body).encode(), {**headers, "Content-Type": "application/json"})[2])


# --- auth ------------------------------------------------------------------

def client():
    c = read("client.json")
    if not c or "installed" not in c:
        raise Stop(f"Missing {home()}/client.json. Create an OAuth client of type 'Desktop app' (see README) and save its JSON there.")
    return c["installed"]


def token(fields):
    c = client()
    data = urllib.parse.urlencode({"client_id": c["client_id"], "client_secret": c["client_secret"], **fields}).encode()
    return json.loads(request("https://oauth2.googleapis.com/token", data)[2])


def session(alias):
    ch = (read("channels.json") or {}).get(alias)
    if not ch:
        raise Stop(f"Channel '{alias}' is not connected. Run: shortqueue auth {alias}")
    t = token({"grant_type": "refresh_token", "refresh_token": ch["refresh_token"]})
    return {"Authorization": "Bearer " + t["access_token"]}, ch["id"]


def auth(alias, minutes=10):
    c, verifier, state, got = client(), secrets.token_urlsafe(64), secrets.token_urlsafe(16), {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(self.path).query))
            if q.get("state") == state:
                got.update(q)
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"Done. You can close this tab.")

        def log_message(self, *_):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    server.timeout = 5
    redirect = f"http://127.0.0.1:{server.server_port}"
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    print(f"Open this link and pick the channel for '{alias}' ({minutes} min):\n")
    print("https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode({
        "client_id": c["client_id"], "redirect_uri": redirect, "response_type": "code", "scope": SCOPE,
        "state": state, "access_type": "offline", "prompt": "consent select_account",
        "code_challenge": challenge, "code_challenge_method": "S256"}), flush=True)
    end = dt.datetime.now() + dt.timedelta(minutes=minutes)
    while not {"code", "error"} & set(got) and dt.datetime.now() < end:
        server.handle_request()
    server.server_close()
    if "code" not in got:
        raise Stop("No permission: " + got.get("error", "time ran out"))
    t = token({"grant_type": "authorization_code", "code": got["code"], "redirect_uri": redirect, "code_verifier": verifier})
    mine = call("channels", {"Authorization": "Bearer " + t["access_token"]}, part="snippet", mine="true").get("items", [])
    if len(mine) != 1:
        raise Stop("That account has no YouTube channel. Nothing was saved.")
    channels = read("channels.json") or {}
    new = {"id": mine[0]["id"], "title": mine[0]["snippet"]["title"], "refresh_token": t["refresh_token"]}
    old = channels.get(alias)
    if old and old["id"] != new["id"]:
        raise Stop(f"'{alias}' is already {old['title']}, but you picked {new['title']}. Nothing was saved; use another alias.")
    channels[alias] = new
    write("channels.json", channels)
    print(f"\nConnected: {alias} = {new['title']}")


# --- upload ----------------------------------------------------------------

def zone():
    name = os.environ.get("SHORTQUEUE_TZ")
    return ZoneInfo(name) if name else None


def when(text, now=None):
    """'2027-01-03 13:00' in SHORTQUEUE_TZ (or the computer's time zone) -> aware UTC datetime."""
    try:
        t = dt.datetime.strptime(text, "%Y-%m-%d %H:%M")
    except ValueError:
        raise Stop(f"'{text}' is not a date like \"2027-01-03 13:00\"")
    t = (t.replace(tzinfo=zone()) if zone() else t.astimezone()).astimezone(dt.timezone.utc)
    if t < (now or dt.datetime.now(dt.timezone.utc)) + dt.timedelta(minutes=15):
        raise Stop("That time is in the past or less than 15 minutes away.")
    return t


def local(iso):
    return dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(zone())


def load(path, at):
    """Reads and checks the video's JSON. Returns (file, request body)."""
    try:
        with open(path) as f:
            j = json.load(f)
    except (OSError, ValueError) as e:
        raise Stop(f"Can't read {path}: {e}")
    for key in ("file", "title", "ai"):
        if key not in j:
            raise Stop(f"{path}: missing \"{key}\"")
    if not isinstance(j["ai"], bool):
        raise Stop(f"{path}: \"ai\" must be true or false (does it contain realistic altered or synthetic content?)")
    video = os.path.join(os.path.dirname(os.path.abspath(path)), os.path.expanduser(j["file"]))
    if not os.path.isfile(video) or not os.path.getsize(video):
        raise Stop(f"Video not found or empty: {video}")
    title, text, tags = j["title"].strip(), j.get("description", ""), j.get("tags", [])
    if not title or len(title) > 100:
        raise Stop(f"The title has {len(title)} characters; YouTube takes 1 to 100.")
    if len(text.encode()) > 5000:
        raise Stop("The description is over 5000 bytes.")
    if set("<>") & set(title + text):
        raise Stop("YouTube rejects < and > in titles and descriptions.")
    snippet = {"title": title, "description": text, "tags": tags, "categoryId": str(j.get("category", "22"))}
    if j.get("language"):
        snippet["defaultLanguage"] = snippet["defaultAudioLanguage"] = j["language"]
    return video, {"snippet": snippet, "status": {
        "privacyStatus": "private", "publishAt": at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "selfDeclaredMadeForKids": bool(j.get("kids", False)), "containsSyntheticMedia": j["ai"]}}


def recent(headers, channel):
    """The channel's last 50 uploads, private ones included."""
    # The uploads playlist has the channel's id with UU in place of UC.
    rows = call("playlistItems", headers, part="contentDetails", playlistId="UU" + channel[2:], maxResults=50).get("items", [])
    ids = ",".join(r["contentDetails"]["videoId"] for r in rows)
    return call("videos", headers, part="snippet,status,statistics", id=ids).get("items", []) if ids else []


def send(url, video, headers):
    """Sends the file in chunks, so a big video never sits whole in memory."""
    size, start = os.path.getsize(video), 0
    with open(video, "rb") as f:
        while start < size:
            f.seek(start)
            part = f.read(CHUNK)
            code, h, body = request(url, part, {**headers, "Content-Type": "video/*",
                "Content-Range": f"bytes {start}-{start + len(part) - 1}/{size}"}, "PUT")
            if code != 308:
                return json.loads(body)
            start = int(h["Range"].rsplit("-", 1)[1]) + 1 if h.get("Range") else 0
    raise Stop("YouTube took the whole file but didn't confirm the video. Check Studio before trying again.")


def upload(alias, path, at_text, yes):
    at = when(at_text)
    video, body = load(path, at)
    print(f"{alias} · {at.astimezone(zone()):%Y-%m-%d %H:%M %Z} · {body['snippet']['title']}")
    print(f"  {video} ({os.path.getsize(video) / 2**20:.1f} MB) · AI label: {'yes' if body['status']['containsSyntheticMedia'] else 'no'}")
    if not yes:
        print("Dry run: nothing was uploaded. Add --yes to do it.")
        return
    headers, channel = session(alias)
    if any(v["snippet"]["title"] == body["snippet"]["title"] for v in recent(headers, channel)):
        raise Stop("This channel already has a video with that title. Nothing was uploaded.")
    h = request(UPLOAD, json.dumps(body).encode(), {**headers, "Content-Type": "application/json; charset=UTF-8",
        "X-Upload-Content-Type": "video/*", "X-Upload-Content-Length": str(os.path.getsize(video))})[1]
    vid = send(h["Location"], video, headers)["id"]
    found = call("videos", headers, part="status", id=vid).get("items", [])
    status = found[0]["status"] if found else {}
    if status.get("publishAt") != body["status"]["publishAt"] or status.get("uploadStatus") in ("failed", "rejected"):
        raise Stop(f"Uploaded as {vid}, but NOT scheduled as asked: {status}. Check it in Studio.")
    print(f"Scheduled and read back: https://youtu.be/{vid}")


# --- comment, queue, stats --------------------------------------------------

def comment(alias, vid, text, yes):
    headers, channel = session(alias)
    threads = call("commentThreads", headers, part="snippet", videoId=vid, maxResults=100).get("items", [])
    if any(t["snippet"]["topLevelComment"]["snippet"].get("authorChannelId", {}).get("value") == channel for t in threads):
        print("This channel already commented there. Nothing was posted.")
        return
    if not yes:
        print(f"Dry run: would post “{text}”. Add --yes to do it.")
        return
    call("commentThreads", headers, {"snippet": {"videoId": vid, "topLevelComment": {"snippet": {"textOriginal": text}}}}, part="snippet")
    print("Comment posted.")


def queue(alias):
    rows = sorted((v["status"]["publishAt"], v["id"], v["snippet"]["title"]) for v in recent(*session(alias)) if v["status"].get("publishAt"))
    for at, vid, title in rows:
        print(f"{local(at):%Y-%m-%d %H:%M}  {vid}  {title}")
    if not rows:
        print("Nothing scheduled.")


def stats(alias):
    for v in recent(*session(alias)):
        if v["status"]["privacyStatus"] == "public":
            s = v["statistics"]
            print(f"{local(v['snippet']['publishedAt']):%Y-%m-%d}  {v['id']}  {int(s.get('viewCount', 0)):>9,} views  {int(s.get('likeCount', 0)):>6,} likes  {v['snippet']['title'][:60]}")


def main(argv=None):
    p = argparse.ArgumentParser(prog="shortqueue", description="Schedule, comment on and measure YouTube videos from the terminal.")
    p.add_argument("--version", action="version", version=__version__)
    s = p.add_subparsers(dest="cmd", required=True)
    for name, text in (("auth", "connect a channel (once)"), ("queue", "list scheduled videos"), ("stats", "views and likes of recent videos")):
        s.add_parser(name, help=text).add_argument("channel", help="any short name you choose")
    u = s.add_parser("upload", help="upload and schedule a video")
    u.add_argument("channel"); u.add_argument("json"); u.add_argument("at", help='"2027-01-03 13:00"')
    c = s.add_parser("comment", help="post the channel's first comment")
    c.add_argument("channel"); c.add_argument("video"); c.add_argument("text")
    for x in (u, c):
        x.add_argument("--yes", action="store_true", help="really do it (without it, dry run)")
    a = p.parse_args(argv)
    try:
        if a.cmd == "upload": upload(a.channel, a.json, a.at, a.yes)
        elif a.cmd == "comment": comment(a.channel, a.video, a.text, a.yes)
        else: {"auth": auth, "queue": queue, "stats": stats}[a.cmd](a.channel)
    except Stop as e:
        sys.exit(f"shortqueue: {e}")


if __name__ == "__main__":
    main()
