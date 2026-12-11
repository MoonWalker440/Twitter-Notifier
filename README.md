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
7. Press **Allow background running** and choose *Allow*. On Xiaomi, Oppo, Vivo and similar phones, also turn on
   *Autostart* for the app in system settings.

## Sidebar pages

| Page | What it has |
|---|---|
| Home | Status card with Start/Stop, interval chips and custom interval, accounts |
| Telegram | Hidden bot token, targets, test message, Instant view preview |
| Activity log | What the app did, Copy and Clear |
| Tools | Test sources, send the latest post now, check all accounts now |
| Settings | Theme (System, Light, Dark AMOLED), Material You, privacy, phone notifications |
| Advanced sources | Your own Nitter and Teapawt lists (optional) |
| About | How the modes work, tips |

## Troubleshooting

- **An account won't load:** open *Tools > Test sources* and read the *Activity log*. ✅ or ❌ is shown per source;
  `HTTP 429` means rate-limited, "bad/blocked response" means the site returned a web page instead of the feed.
- **Checks come late:** Android delays background work when the phone is idle. Allow background running and
  choose *Unrestricted* battery for the app.
- **Nothing is sent after Start:** the first check only remembers the newest post of each account. New posts after
  that are sent.

## Notes

- Free, login-free access to X is unreliable. Many Nitter instances are dead or rate-limited, so some accounts may
  fail for a while.
- Automated access to X is against X's terms. XNotify uses no account, so there is nothing to ban, but a source
  can block your connection at any time.
- Package id: `app.xnotifier` (kept so updates install over earlier versions).
