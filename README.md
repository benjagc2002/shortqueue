# shortqueue

Schedule YouTube videos and Shorts from the terminal, on as many channels as you have. It also posts the first comment and shows your numbers.

One Python file with no dependencies. It talks to the official YouTube Data API with your own Google credentials, so there is no third-party service or subscription in between.

```console
$ shortqueue upload cooking video.json "2027-01-03 13:00"
cooking · 2027-01-03 13:00 EST · Can you spot the fake coin? #shorts
  /videos/my-short.mp4 (7.8 MB) · AI label: no
Dry run: nothing was uploaded. Add --yes to do it.
```

- **Dry run by default.** Nothing is uploaded or posted without `--yes`.
- **Checked afterwards.** It reads the video back from YouTube and tells you if the date didn't stick.
- **No duplicates.** It won't upload a title that is among the channel's last 50 videos, or comment twice on the same one.
- **The AI label is required.** Every video must state whether it has realistic altered or synthetic content.

> **Early version.** The tests run against a simulated YouTube. This note goes away after the first real uploads.

## Install

```bash
pipx install git+https://github.com/benjagc2002/shortqueue
```

Needs Python 3.10 or newer. You can also just copy `shortqueue.py`.

## Set up (once)

1. In the [Google Cloud console](https://console.cloud.google.com), create a project and enable the **YouTube Data API v3**. It doesn't need a billing account.
2. Under **Google Auth Platform**, set the audience to **External** and publish the app (**In production**). If you leave it in **Testing**, Google cancels your permission every 7 days.
3. Create a client of type **Desktop app**, download its JSON and save it as `~/.config/shortqueue/client.json`.
4. Connect each channel with any short name you like:

```bash
shortqueue auth cooking
```

Google shows an "unverified app" warning because the app is yours and hasn't been reviewed. Continue through **Advanced**.

## Use

Describe the video in a JSON file ([example](examples/video.json)). `file`, `title` and `ai` are required. `file` is relative to the JSON.

```bash
shortqueue upload cooking video.json "2027-01-03 13:00" --yes
shortqueue queue cooking
shortqueue comment cooking VIDEO_ID "Which round got you?" --yes
shortqueue stats cooking
```

Times are in your computer's time zone. Set `SHORTQUEUE_TZ=America/Santiago` to use another one. Comments only work once the video is public.

## Limits

- Google allows 100 uploads per project per day by default. YouTube also has its own daily limit per channel, which is lower for new or unverified channels.
- The API can't pin a comment. Do that in the app.
- Since [2 November 2026](https://developers.google.com/youtube/v3/revision_history), uploads from projects that Google hasn't audited are no longer forced to private. Older guides say otherwise.

## Privacy

Everything stays on your computer; see [PRIVACY.md](PRIVACY.md). To disconnect, remove the app in your [Google account](https://myaccount.google.com/connections) and delete that folder.

## Tests

```bash
python3 tests/test_shortqueue.py
```

MIT license. Not affiliated with YouTube or Google.
