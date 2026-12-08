# TikTok Archive

A personal web app that takes a public TikTok profile URL or @handle and puts the videos it can retrieve into a ZIP of MP4s. Use it for videos you own or have permission to download.

## Run on your computer

Install Python 3.9 or newer and [yt-dlp](https://github.com/yt-dlp/yt-dlp#installation). On macOS with Homebrew:

```sh
brew install python yt-dlp
python3 server.py
```

Open [TikTok Archive](http://127.0.0.1:8765), enter the account, and select **Build archive**. Keep the terminal running until the ZIP is ready. The local page and download companion are served together.

## Put the source on GitHub

Extract the source ZIP and upload its contents to the root of your repository: `server.py`, `README.md`, `.gitignore` and the entire `docs/` folder, including `docs/.nojekyll`. Keep the generated `archives/` folder, logs and downloaded videos on your computer.

The whole app can run on an always-on server with Python and yt-dlp. GitHub stores the source, and GitHub Pages can publish the interface. For personal remote use, run `python3 server.py` on the server and forward its loopback port with `ssh -L 8765:127.0.0.1:8765 USER@SERVER`. Open the usual local URL while the tunnel is open. Use the server's service manager if you need it to restart automatically.

## Publish the interface on GitHub Pages

1. Push the contents of this folder to your GitHub repository.
2. In the repository's **Settings → Pages**, choose **Deploy from a branch**, then **main** and **/docs**. Save and open the published URL.
3. On the computer where you will use the app, allow your Pages origin when starting the companion. Use the origin of your actual Pages URL, including the scheme and hostname. Omit the repository path.

```sh
PAGES_ORIGIN=https://YOUR-USERNAME.github.io python3 server.py
```

Use port 8765 for the Pages setup. Allow local network access if your browser asks. If your browser blocks requests from GitHub Pages to loopback, use the local interface at [127.0.0.1:8765](http://127.0.0.1:8765).

[GitHub Pages serves static files](https://docs.github.com/en/pages/getting-started-with-github-pages/creating-a-github-pages-site). The companion listens on your own computer and makes the TikTok requests. No TikTok login, third-party download service, or API key is required by the app.

## Quality and coverage

- The default saves the best available matching MP4, including lower-resolution videos. Matching formats are ranked by resolution, then bitrate, then frame rate. Enable HD only to require a short edge of at least 720 pixels. The result shows how many posts were found, how many were saved and how many saved files are below HD.
- The app skips MP4 formats that [yt-dlp identifies as watermarked](https://github.com/yt-dlp/yt-dlp/blob/master/yt_dlp/extractor/tiktok.py). It cannot detect branding already embedded in the video or upscale a lower-resolution source.
- The worker requests the full public profile feed. TikTok can restrict profiles, omit posts, or block the extractor. Photos, private videos, and posts without a matching MP4 may be skipped. A ZIP can contain a partial result.
- A completed job can still be opened from the same browser tab after a server restart. If a download was interrupted, start a new job.
- The worker streams ZIP files from the saved MP4s and offers smaller ZIP parts for large jobs. It stores its MP4s and extractor logs under `archives/` by default. Set `TIKTOK_ARCHIVES_DIR` to an absolute path on a local disk to keep job files out of a cloud-synced checkout. You can delete old job folders to reclaim space. Update yt-dlp if TikTok extraction stops working.
