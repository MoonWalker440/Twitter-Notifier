# Twitter/X Notifier – Telegram Bot

Posts new tweets from the accounts you follow into Telegram, in your **bot chat** and/or a **channel**.
No Twitter/X account or API key needed: it reads public **Nitter** RSS feeds (same approach as
[Nitterium](https://github.com/kaleedtc/Nitterium)) and rotates across several instances if one is down.

Pure Python standard library: nothing to `pip install`.

## Host it free on GitHub (no PC needed)

GitHub Actions starts the bot every 5 minutes; each run listens for ~4.5 minutes, so it is almost always on.
Subscriptions are saved to `data.json` in the repo between runs.

1. Create a bot with [@BotFather](https://t.me/BotFather), copy the token.
2. On github.com create a **new public repository** (public = unlimited free Actions minutes).
3. Add two files (Add file → Create new file, paste the contents):
   - `bot.py`
   - `.github/workflows/notifier.yml` (type the whole path as the file name; the slashes create the folders)
4. Repo → Settings → Secrets and variables → Actions → **New repository secret**:
   - `BOT_TOKEN` = your token
   - `ALLOWED_USER_IDS` = your Telegram user ID (get it from @userinfobot). Strongly recommended.
5. Actions tab → *Twitter Notifier* → **Run workflow** once. After that it runs by itself.

Notes: bot replies can take a few seconds up to ~5 minutes right at a run boundary. Because the repo is public,
`data.json` (chat IDs and usernames you follow) is visible to anyone; a private repo hides it but gets only
2,000 free minutes/month, only about 400 five-minute runs a month, so not enough for always-on. If GitHub ever pauses the
schedule after long inactivity, press *Run workflow* again.

## Run on your own machine/server instead

1. Create a bot with [@BotFather](https://t.me/BotFather) and copy the token.
2. Run it:
   ```bash
   export BOT_TOKEN="123456:ABC..."
   export ALLOWED_USER_IDS="your_telegram_id"   # optional but recommended
   python3 bot.py
   ```
   Or with Docker: `docker build -t twnotify . && docker run -d -e BOT_TOKEN=... -v twdata:/data twnotify`

## Using it

In the bot chat:

| Command | What it does |
|---|---|
| `/add username` | follow an account in this chat (also accepts `@name` or an x.com link) |
| `/remove username` | unfollow |
| `/list` | show followed accounts |
| `/latest username [n]` | show the latest 1–3 posts now |
| `/status` | bot info |

### Posting to a channel

1. Add the bot to your channel as an **admin** with *Post messages* permission.
2. In the bot chat: `/setchannel @yourchannel` (you must be an admin of that channel).
3. `/add username channel` — new posts now go to the channel.
   `/remove username channel` and `/unsetchannel` manage it.

You can also just post `/add username` inside the channel itself (as admin) and then delete the message.

### Groups and topics

1. Add the bot to your group (making it an admin is recommended so it can always post).
2. A group admin sends `/add username` in the group. In a **topic-enabled group**, send it *inside the topic*
   where you want the posts. Every topic keeps its own list, and the General topic works too.
3. `/remove username`, `/list`, `/latest username` work the same way, per group or topic.

Only group admins can change things (or only the users in `ALLOWED_USER_IDS`, if you set it; in that mode the bot
also leaves any group that someone else adds it to). If a topic is deleted or the bot is removed, its
subscriptions are cleaned up automatically. Commands addressed to another bot (`/add@OtherBot`) are ignored.

## Notes

- Following an account starts from *now*: only posts made after you add it are sent (no flood of old tweets).
- Retweets are marked 🔁, replies ↩️. The first image of a post is attached.
- Public Nitter instances come and go and sometimes rate-limit. Put instances you trust in
  `NITTER_INSTANCES` (or self-host one) for best reliability.
- Hosting: any always-on host works (VPS, Raspberry Pi, Railway, Fly.io, Oracle free tier).
  Keep `DATA_FILE` on a persistent volume so subscriptions survive restarts.
