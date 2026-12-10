#!/usr/bin/env python3
"""
Twitter/X Notifier Telegram Bot
-------------------------------
Watches public Twitter/X accounts through Nitter RSS feeds (the same no-account
approach used by Nitterium) and posts new tweets to:
  * your private chat with the bot, and/or
  * a Telegram channel where the bot is an admin.

Pure standard library: no pip install needed. Python 3.9+.
"""
import html
import json
import logging
import os
import random
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

# --------------------------------------------------------------------------- #
# Config
# --------------------------------------------------------------------------- #
BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
POLL_INTERVAL = max(30, int(os.environ.get("POLL_INTERVAL", "120")))  # seconds
DATA_FILE = os.environ.get("DATA_FILE", "data.json")
# Comma separated Telegram user IDs allowed to use the bot. Empty = everyone.
ALLOWED_USERS = {
    int(x) for x in os.environ.get("ALLOWED_USER_IDS", "").replace(" ", "").split(",") if x.isdigit()
}
DEFAULT_INSTANCES = [
    "https://nitter.net",
    "https://nitter.poast.org",
    "https://nitter.privacydev.net",
    "https://nitter.tiekoetter.com",
    "https://xcancel.com",
]
INSTANCES = [
    i.strip().rstrip("/")
    for i in os.environ.get("NITTER_INSTANCES", ",".join(DEFAULT_INSTANCES)).split(",")
    if i.strip()
]
# 0 = run forever (VPS/Docker). >0 = run that many seconds then exit (GitHub Actions).
RUN_SECONDS = int(os.environ.get("RUN_SECONDS", "0"))
MAX_PER_CYCLE = 5  # max new tweets sent per account per cycle (anti-flood)
USER_AGENT = "Mozilla/5.0 (compatible; TwitterNotifierBot/1.0)"

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout
)
log = logging.getLogger("twnotify")

USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{1,15}$")
STATUS_RE = re.compile(r"/status/(\d+)")


# --------------------------------------------------------------------------- #
# Persistent state
# --------------------------------------------------------------------------- #
class State:
    """
    data = {
      "dests":   { "<chat_id>": {"owner": <user_id|null>, "subs": {"user": "<last_tweet_id>"}} },
      "channels": { "<user_id>": <channel_chat_id> }
    }
    A "destination" is any chat the bot posts into (a private chat or a channel).
    """

    def __init__(self, path):
        self.path = path
        self.lock = threading.RLock()
        self.data = {"dests": {}, "channels": {}}
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    self.data.update(json.load(f))
            except Exception as e:  # corrupted file: keep a copy, start fresh
                log.error("Could not read %s (%s); starting fresh", path, e)
                os.replace(path, path + ".bak")

    def save(self):
        with self.lock:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=2)
            os.replace(tmp, self.path)

    def dest(self, chat_id, owner=None, create=True):
        key = str(chat_id)
        with self.lock:
            d = self.data["dests"].get(key)
            if d is None and create:
                d = {"owner": owner, "subs": {}}
                self.data["dests"][key] = d
            return d


state = State(DATA_FILE)


# --------------------------------------------------------------------------- #
# Telegram API (tiny wrapper)
# --------------------------------------------------------------------------- #
class TgError(Exception):
    def __init__(self, code, desc):
        super().__init__(f"{code}: {desc}")
        self.code, self.desc = code, desc


def tg(method, _timeout=40, **params):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/{method}"
    req = urllib.request.Request(
        url,
        data=json.dumps(params).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=_timeout) as r:
            return json.load(r)["result"]
    except urllib.error.HTTPError as e:
        try:
            body = json.load(e)
            raise TgError(body.get("error_code", e.code), body.get("description", ""))
        except (ValueError, KeyError):
            raise TgError(e.code, str(e))


def send(chat_id, text, **extra):
    return tg("sendMessage", chat_id=chat_id, text=text, parse_mode="HTML",
              disable_web_page_preview=extra.pop("preview_off", True), **extra)


# --------------------------------------------------------------------------- #
# Nitter RSS fetching / parsing
# --------------------------------------------------------------------------- #
class _Text(HTMLParser):
    """Nitter's <description> HTML -> plain text + image URLs."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.images = [], []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("br", "p", "div", "blockquote", "hr"):
            self.parts.append("\n")
        if tag == "img" and a.get("src"):
            self.images.append(a["src"])

    def handle_endtag(self, tag):
        if tag in ("p", "div", "blockquote"):
            self.parts.append("\n")

    def handle_data(self, data):
        self.parts.append(data)


def html_to_text(raw):
    p = _Text()
    p.feed(raw or "")
    text = re.sub(r"\n{3,}", "\n\n", "".join(p.parts)).strip()
    return text, p.images


def _instance_host_rewrite(url, instance):
    """Turn nitter media/proxy links into something Telegram can fetch."""
    if url.startswith("/"):
        return instance + url
    return url


class Tweet:
    def __init__(self, id_, user, name, text, link, images, kind, ts):
        self.id, self.user, self.name = id_, user, name
        self.text, self.link, self.images = text, link, images
        self.kind, self.ts = kind, ts  # kind: tweet | retweet | reply


def fetch_feed(username):
    """Try each Nitter instance until one returns a valid feed. Returns list[Tweet]."""
    order = INSTANCES[:]
    random.shuffle(order)
    last_err = None
    for inst in order:
        try:
            req = urllib.request.Request(
                f"{inst}/{username}/rss", headers={"User-Agent": USER_AGENT}
            )
            with urllib.request.urlopen(req, timeout=15) as r:
                raw = r.read()
            tweets = parse_rss(raw, username, inst)
            return tweets
        except Exception as e:
            last_err = e
            log.warning("instance %s failed for @%s: %s", inst, username, e)
    raise RuntimeError(f"all instances failed ({last_err})")


def parse_rss(raw, username, instance):
    root = ET.fromstring(raw)
    channel = root.find("channel")
    if channel is None:
        raise ValueError("not an RSS feed")
    title = (channel.findtext("title") or "").strip()
    name = title.split(" / ")[0] if " / " in title else username
    out = []
    for item in channel.findall("item"):
        link = item.findtext("link") or ""
        m = STATUS_RE.search(link) or STATUS_RE.search(item.findtext("guid") or "")
        if not m:
            continue
        t_title = (item.findtext("title") or "").strip()
        desc = item.findtext("description") or ""
        text, images = html_to_text(desc)
        if not text:
            text = t_title
        kind = "tweet"
        if t_title.startswith("RT by"):
            kind = "retweet"
        elif t_title.startswith("R to"):
            kind = "reply"
        author = (item.findtext("{http://purl.org/dc/elements/1.1/}creator") or "").lstrip("@")
        # keep only the first image, make it absolute
        images = [_instance_host_rewrite(i, instance) for i in images][:1]
        out.append(Tweet(
            m.group(1), author or username, name, text,
            f"https://x.com/{author or username}/status/{m.group(1)}",
            images, kind, item.findtext("pubDate") or "",
        ))
    out.sort(key=lambda t: int(t.id), reverse=True)  # newest first
    return out


# --------------------------------------------------------------------------- #
# Sending tweets
# --------------------------------------------------------------------------- #
def format_tweet(t):
    icon = {"retweet": "🔁 ", "reply": "↩️ "}.get(t.kind, "")
    body = html.escape(t.text)
    if len(body) > 3300:
        body = body[:3300] + "…"
    return (
        f"{icon}<b>{html.escape(t.name)}</b> (@{html.escape(t.user)})\n\n"
        f"{body}\n\n"
        f'<a href="{t.link}">View on X</a>'
    )


def post_tweet(chat_id, t):
    text = format_tweet(t)
    if t.images and len(text) <= 1000:  # caption limit is 1024
        try:
            tg("sendPhoto", chat_id=chat_id, photo=t.images[0], caption=text, parse_mode="HTML")
            return
        except TgError as e:
            if e.code in (403, 404) or "chat not found" in e.desc:
                raise
            log.info("photo failed (%s); falling back to text", e)
    send(chat_id, text, preview_off=False if t.images else True)


# --------------------------------------------------------------------------- #
# Background monitor
# --------------------------------------------------------------------------- #
def monitor_loop():
    log.info("Monitor started: every %ss, instances=%s", POLL_INTERVAL, INSTANCES)
    while True:
        try:
            run_cycle()
        except Exception:
            log.exception("cycle error")
        time.sleep(POLL_INTERVAL)


def run_cycle():
    with state.lock:
        users = sorted({u for d in state.data["dests"].values() for u in d["subs"]})
    for user in users:
        try:
            tweets = fetch_feed(user)
        except Exception as e:
            log.warning("skip @%s this cycle: %s", user, e)
            continue
        deliver(user, tweets)
        time.sleep(1.5)  # be gentle with public instances


def deliver(user, tweets):
    dead = []
    with state.lock:
        targets = [(cid, d) for cid, d in state.data["dests"].items() if user in d["subs"]]
    for cid, d in targets:
        last = int(d["subs"].get(user) or 0)
        new = [t for t in tweets if int(t.id) > last][:MAX_PER_CYCLE]
        for t in reversed(new):  # oldest first
            try:
                post_tweet(int(cid), t)
                d["subs"][user] = t.id
                state.save()
            except TgError as e:
                log.warning("send to %s failed: %s", cid, e)
                if e.code in (403, 400) and ("chat not found" in e.desc or "kicked" in e.desc
                                             or "not a member" in e.desc or e.code == 403):
                    dead.append(cid)
                break
            time.sleep(0.4)
    if dead:
        with state.lock:
            for cid in dead:
                state.data["dests"].pop(cid, None)
                log.info("removed dead destination %s", cid)
            state.save()


# --------------------------------------------------------------------------- #
# Commands
# --------------------------------------------------------------------------- #
HELP = (
    "<b>🐦 Twitter/X Notifier</b>\n"
    "Get new posts from Twitter/X accounts right here in Telegram.\n\n"
    "<b>Follow accounts</b>\n"
    "/add <code>username</code> – follow in this chat\n"
    "/add <code>username</code> channel – follow in your linked channel\n"
    "/remove <code>username</code> [channel]\n"
    "/list – what you follow\n"
    "/latest <code>username</code> [n] – show recent posts now (max 3)\n\n"
    "<b>Channel setup</b>\n"
    "1. Add this bot to your channel as an <b>admin</b> (permission: post messages)\n"
    "2. Send here: /setchannel <code>@yourchannel</code>\n"
    "3. Use /add <code>username</code> channel\n"
    "/unsetchannel – unlink the channel\n"
    "You can also post <code>/add username</code> directly inside the channel.\n\n"
    "/status – bot info"
)


def parse_username(arg):
    arg = arg.strip()
    m = re.search(r"(?:twitter\.com|x\.com|nitter\.[a-z.]+)/([A-Za-z0-9_]{1,15})", arg)
    if m:
        arg = m.group(1)
    arg = arg.lstrip("@")
    return arg if USERNAME_RE.match(arg) else None


def handle_message(msg, is_channel_post=False):
    chat = msg["chat"]
    chat_id = chat["id"]
    text = (msg.get("text") or "").strip()
    if not text.startswith("/"):
        return
    user_id = (msg.get("from") or {}).get("id")
    if not is_channel_post and ALLOWED_USERS and user_id not in ALLOWED_USERS:
        send(chat_id, "⛔ You're not allowed to use this bot.")
        return

    parts = text.split()
    cmd = parts[0].split("@")[0].lower()
    args = parts[1:]
    in_channel = is_channel_post or chat.get("type") == "channel"

    def reply(t):
        send(chat_id, t)

    if cmd in ("/start", "/help"):
        return reply(HELP)

    # Resolve which destination a subscription command acts on
    wants_channel = bool(args) and args[-1].lower() in ("channel", "ch")
    if wants_channel:
        args = args[:-1]
    if in_channel:
        dest_id, owner = chat_id, None
    elif wants_channel:
        dest_id = state.data["channels"].get(str(user_id))
        owner = user_id
        if not dest_id:
            return reply("No channel linked yet. Use /setchannel <code>@yourchannel</code> first.")
    else:
        dest_id, owner = chat_id, user_id

    if cmd == "/add":
        if not args:
            return reply("Usage: /add <code>username</code>")
        u = parse_username(args[0])
        if not u:
            return reply("❌ That doesn't look like a valid Twitter/X username.")
        try:
            tweets = fetch_feed(u)
        except Exception as e:
            return reply(f"❌ Couldn't load @{html.escape(u)} right now ({html.escape(str(e)[:120])}). "
                         "Check the username or try again later.")
        d = state.dest(dest_id, owner)
        d["subs"][u] = tweets[0].id if tweets else "0"  # start from "now", don't flood
        state.save()
        where = "this channel" if in_channel else ("your channel" if wants_channel else "this chat")
        return reply(f"✅ Following <b>@{html.escape(u)}</b> in {where}. New posts will appear here.")

    if cmd == "/remove":
        if not args:
            return reply("Usage: /remove <code>username</code> [channel]")
        u = parse_username(args[0])
        d = state.dest(dest_id, create=False)
        if u and d and u in d["subs"]:
            del d["subs"][u]
            state.save()
            return reply(f"🗑 Stopped following @{html.escape(u)}.")
        return reply("You aren't following that account there.")

    if cmd == "/list":
        mine = [("this chat", state.dest(chat_id, create=False))]
        ch = state.data["channels"].get(str(user_id))
        if ch and not in_channel:
            mine.append(("your channel", state.dest(ch, create=False)))
        lines = []
        for label, d in mine:
            subs = sorted(d["subs"]) if d else []
            lines.append(f"<b>{label}</b>: " + (", ".join("@" + s for s in subs) if subs else "nothing yet"))
        return reply("\n".join(lines))

    if cmd == "/latest":
        if not args:
            return reply("Usage: /latest <code>username</code> [1-3]")
        u = parse_username(args[0])
        if not u:
            return reply("❌ Invalid username.")
        n = min(3, int(args[1])) if len(args) > 1 and args[1].isdigit() else 1
        try:
            tweets = fetch_feed(u)[:max(1, n)]
        except Exception as e:
            return reply(f"❌ Couldn't load @{html.escape(u)} ({html.escape(str(e)[:120])})")
        if not tweets:
            return reply("No posts found.")
        for t in reversed(tweets):
            post_tweet(chat_id, t)
        return

    if cmd == "/setchannel":
        if in_channel:
            return reply("Run /setchannel in a private chat with the bot.")
        if not args:
            return reply("Usage: /setchannel <code>@yourchannel</code> (or the numeric id)")
        ref = args[0]
        try:
            ch = tg("getChat", chat_id=ref)
            if ch.get("type") != "channel":
                return reply("❌ That isn't a channel.")
            me = tg("getMe")
            bot_m = tg("getChatMember", chat_id=ch["id"], user_id=me["id"])
            if bot_m["status"] != "administrator" or not bot_m.get("can_post_messages", False):
                return reply("❌ Make the bot an <b>admin</b> of that channel with permission to post messages, then retry.")
            usr_m = tg("getChatMember", chat_id=ch["id"], user_id=user_id)
            if usr_m["status"] not in ("creator", "administrator"):
                return reply("❌ You must be an admin of that channel.")
            send(ch["id"], "✅ Twitter Notifier connected to this channel.")
        except TgError as e:
            return reply(f"❌ Couldn't access that channel: {html.escape(e.desc)}\n"
                         "Add the bot as admin first.")
        state.data["channels"][str(user_id)] = ch["id"]
        state.dest(ch["id"], owner=user_id)
        state.save()
        return reply(f"✅ Linked <b>{html.escape(ch.get('title', ref))}</b>.\n"
                     "Now use /add <code>username</code> channel")

    if cmd == "/unsetchannel":
        if state.data["channels"].pop(str(user_id), None) is not None:
            state.save()
            return reply("Channel unlinked (its subscriptions are kept; remove with /remove … channel first if needed).")
        return reply("No channel linked.")

    if cmd == "/status":
        n_dest = len(state.data["dests"])
        n_subs = len({u for d in state.data["dests"].values() for u in d["subs"]})
        return reply(f"Running ✅\nChats/channels: {n_dest}\nAccounts watched: {n_subs}\n"
                     f"Interval: {POLL_INTERVAL}s\nInstances: {len(INSTANCES)}")

    reply("Unknown command. Try /help")


# --------------------------------------------------------------------------- #
# Main loop (long polling)
# --------------------------------------------------------------------------- #
def main():
    if not BOT_TOKEN:
        sys.exit("Set the BOT_TOKEN environment variable (get one from @BotFather).")
    me = tg("getMe")
    log.info("Logged in as @%s", me["username"])
    try:
        tg("deleteWebhook")  # getUpdates doesn't work while a webhook is set
    except TgError:
        pass
    threading.Thread(target=monitor_loop, daemon=True).start()

    deadline = time.time() + RUN_SECONDS if RUN_SECONDS else None
    offset = state.data.get("offset")
    while True:
        poll_t = 30
        if deadline:
            remaining = deadline - time.time()
            if remaining <= 3:
                break
            poll_t = int(min(30, remaining - 2))
        try:
            params = {"timeout": poll_t, "allowed_updates": ["message", "channel_post"]}
            if offset:
                params["offset"] = offset
            updates = tg("getUpdates", _timeout=poll_t + 15, **params)
        except Exception as e:
            log.warning("getUpdates failed: %s", e)
            time.sleep(5)
            continue
        for u in updates:
            offset = u["update_id"] + 1
            try:
                if "message" in u:
                    handle_message(u["message"])
                elif "channel_post" in u:
                    handle_message(u["channel_post"], is_channel_post=True)
            except Exception:
                log.exception("handler error")
        if updates:
            state.data["offset"] = offset
            state.save()
    log.info("Run window finished, exiting.")


if __name__ == "__main__":
    main()
