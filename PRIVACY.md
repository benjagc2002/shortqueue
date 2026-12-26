# Privacy

shortqueue runs entirely on your computer. It has no server, and its author receives nothing: no accounts, videos, credentials, usage data or crash reports.

- **What it accesses.** With your permission, it uses the YouTube Data API to upload and schedule videos, post comments, and read your channel's name, recent videos and their view and like counts.
- **What it stores.** Your Google client file, and for each channel its name, ID and an access permission (refresh token), in `~/.config/shortqueue`. The files it writes are readable only by your user. Nothing else is kept.
- **Who receives data.** Only Google, when you run a command. It uses YouTube API Services, so the [Google Privacy Policy](https://policies.google.com/privacy) and the [YouTube Terms of Service](https://www.youtube.com/t/terms) apply.
- **How to remove it.** Revoke access in your [Google account](https://myaccount.google.com/connections) and delete `~/.config/shortqueue`.

Questions: [open an issue](https://github.com/benjagc2002/shortqueue/issues).
