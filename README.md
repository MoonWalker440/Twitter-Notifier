# XNotify

<p align="center"><b>Get new X (Twitter) posts on Telegram and on your phone, without an X account.</b></p>

XNotify is an Android app that checks the public feeds of the accounts you follow and forwards every new post to
**Telegram** (a channel, a group, or one topic of a topic group) and/or shows it as a **notification on the phone**.
It runs entirely on your own phone and internet connection: no server, no X login, no API key.

Each Telegram post keeps the **View on X** link and adds an **Instant view** link, so Telegram shows the
fxtwitter preview card (images, video, quotes).

## Features

- **Material 3 design** with a left sidebar, light theme, and a **true AMOLED black** dark theme (pure `#000000`).
  Optional Material You colors.
- **Check interval:** 1 min, 5 min, 15 min, 1 h, 3 h, 6 h, 12 h, 24 h, or any custom value from 1 minute to 7 days.
- **Two modes, chosen by the interval**
  - **15 minutes or longer, battery saver:** Android wakes the app, it checks for a minute or so and stops.
    No notification, nothing runs in between, and it keeps working after a restart.
  - **Under 15 minutes, live mode:** a foreground service stays on with a notification. Faster, uses more battery.
- **Per-account settings** (tap an account on Home): choose which Telegram targets it goes to, skip replies,
  skip retweets, only posts with media, only posts containing certain words, skip posts containing certain words,
  and pick the phone notification sound (default, silent, ringtone, alarm).
- **Replies and quotes:** Telegram messages show "Replying to @name" and the quoted post.
- **Import accounts:** paste a whole list of usernames or links at once.
- **Control from Telegram:** add and remove accounts, change the interval, pause and more by messaging your bot.
- **Quiet hours:** no checks at night (for example 23:00 to 07:00).
- **Alerts when X can't be reached:** one phone notification after 3 failed checks in a row, and another when it works again.
- **Source health page:** when each source last worked or failed, and which are being skipped.
- **History:** the last 50 sent posts, with Resend and Open on X.
- **Backup and restore:** to a file or as copied text. The bot token is never included.
- **Home screen widget and quick settings tile:** start or stop XNotify with one tap and see the last check.
- **Telegram:** channels, groups and topic (forum) groups, several targets at once, test message button.
- **Hidden bot token:** once saved, the token is never shown again. You can only replace or remove it.
  It is also scrubbed from the log. Optional **Block screenshots** setting.
- **Several sources, automatically:** Nitter RSS instances, Teapawt/Teapot profile pages and X's public embed
  timeline. The app remembers the source that worked last and skips failing ones for a while.
- **Activity log** with Copy and Clear, a **Test sources** tool, and **Check all accounts now**.

## Install (build the APK on GitHub, phone only)

1. Create a new repository on github.com.
2. Add the workflow: *Add file > Create new file*, name it `.github/workflows/blank.yml` (the slashes create the
   folders), paste the contents of `blank.yml` from this zip, commit.
3. Upload the project: either the whole `XNotify.zip`, or the unzipped files. The workflow handles both.
4. Open the **Actions** tab. The build starts by itself (or press *Run workflow*) and takes 3 to 6 minutes.
5. Open the finished run, scroll to **Artifacts**, download `XNotify-apk`, unzip it and install the APK
   (allow "install unknown apps" when asked).

If the build fails, the real error is shown in the red **Build errors** box at the top of the run page.

Every build is signed with the same key (`app/keystore.jks`), so a new build installs **over** the old one. The
key is in the repo on purpose: this is a personal sideloaded app, so do not reuse it for anything else.

## Set up

1. In Telegram, create a bot with @BotFather and copy its token.
2. Open **Telegram** in the sidebar, paste the token and press **Save token**. It is hidden from then on.
3. Make the bot an **admin** of your channel (permission: post messages), or add it to your group.
4. Add a target:
   - public channel: `@yourchannel`
   - private channel or group: the numeric id, like `-1001234567890`
   - topic group: also fill **Topic id**. Long-press a message in the topic > Copy link. A link like
     `https://t.me/c/1234567890/7/15` means chat id `-1001234567890` and topic id `7`.
5. Press **Send test message to targets**. You should see ✅ in the Activity log.
6. On **Home**, add the accounts you want, pick an interval, press **Start**.
   Old posts are not sent, only new ones from then on.
7. Optional: tap an account to choose its own targets, filters and sound.
8. Press **Allow background running** and choose *Allow*. On Xiaomi, Oppo, Vivo and similar phones, also turn on
   *Autostart* for the app in system settings.

## Control from Telegram

1. Open **Telegram > Control from Telegram**, switch **Enable control** on.
2. Send `/start` to your bot. It replies with your Telegram id. Type that id into **Allowed Telegram user ids**
   (several ids can be separated by commas). Only these ids are obeyed; everyone else is ignored.
3. XNotify must be running (Start). In **battery-saver mode** commands are answered at each check. Turn on
   **Instant replies** to answer within seconds (this keeps a service running, so it uses more battery).
4. Use a bot that nothing else is reading, for example not your old GitHub bot at the same time, or Telegram
   reports a conflict.

| Command | What it does |
|---|---|
| `/list` | followed accounts and their settings |
| `/add name [name...]` | follow accounts (names or x.com links) |
| `/remove name` | unfollow |
| `/latest [name]` | show the newest post here |
| `/now` | check all accounts now |
| `/status` | what the app is doing |
| `/interval 30m`, `/interval 3h`, `/interval 1d` | change the check interval |
| `/pause` and `/resume` | stop or restart checking |
| `/quiet on` or `/quiet off` | quiet hours |
| `/targets` | Telegram targets |
| `/id` | your Telegram id |

## Widget and quick tile

- **Widget:** long-press the home screen, choose Widgets, find XNotify. It shows the status and last check and has a
  Start/Stop button.
- **Quick settings tile:** pull down the notification shade, edit the tiles, and drag the XNotify tile in.
  Tap it to start or stop.

If Android refuses to start live mode from the widget or tile, open the app and press Start.

## Sidebar pages

| Page | What it has |
|---|---|
| Home | Status card with Start/Stop, interval chips and custom interval, accounts (Edit, Remove, Import) |
| Telegram | Hidden bot token, targets, test message, Instant view preview, control from Telegram |
| Activity log | What the app did, Copy and Clear |
| History | The last 50 sent posts, Resend, Open on X |
| Source health | Each source with when it last worked or failed, auto-update of the source list |
| Statistics | Posts per day (14 days), per account, source success rates |
| Tools | Test sources, send latest post, check now, retry queued posts, send digest now, Setup check |
| Settings | Daily digest time, theme, Material You, privacy, quiet hours, phone notifications, failure alerts, backup and restore |
| Advanced sources | Your own Nitter and Teapawt lists (optional) |
| About | How the modes work, tips |

## New in 4.0

- **Smarter sources:** sources are ranked by their recent success rate; once a day the app reads public Nitter lists,
  tests the addresses and keeps the working ones (Source health > Update source list now).
- **Catch-up limit** per account (newest 1/3/5/10 after a gap) and **check frequency** per account (1 h ... 24 h).
- **Retry queue:** posts that Telegram refused are kept up to 48 h and retried at the next check.
- **Duplicate guard**, **thread merging** (own replies become one message), **message styles** (Full / Compact / Minimal),
  optional **translation** (post text is sent to Google Translate), **urgent words** (alarm sound + 🚨).
- **Groups:** give accounts a group name, then edit a whole group at once. **Mute** one account for 1 h / 24 h / 7 days
  (also `/mute name 3h`, `/unmute name`).
- **Buttons under posts** (Mute 24h, Unfollow) - need Control from Telegram to be on.
- **Daily digest:** accounts marked "daily digest" are sent as one message at a set time (`/digest` sends it now).
- **Get started** checklist on Home, **Setup check** (Tools), **Statistics** page.
- **Share to XNotify:** share an x.com link from any app to follow that account.

## Troubleshooting

- **An account won't load:** open *Tools > Test sources* and read the *Activity log*. ✅ or ❌ is shown per source;
  `HTTP 429` means rate-limited, "bad/blocked response" means the site returned a web page instead of the feed.
- **Checks come late:** Android delays background work when the phone is idle. Allow background running and
  choose *Unrestricted* battery for the app.
- **Telegram commands get no answer:** check the id is in the allowed list, control is enabled, the app is running,
  and read the Activity log for a "Telegram control" error (a conflict means another program reads the same bot).
- **Nothing is sent after Start:** the first check only remembers the newest post of each account. New posts after
  that are sent.

## Notes

- Free, login-free access to X is unreliable. Many Nitter instances are dead or rate-limited, so some accounts may
  fail for a while.
- Automated access to X is against X's terms. XNotify uses no account, so there is nothing to ban, but a source
  can block your connection at any time.
- Package id: `app.xnotifier` (kept so updates install over earlier versions).
