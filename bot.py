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
DEFAULT_INSTANCES = [  # from the cmj Nitter gist; instances behind Cloudflare/DogWAF are left out (they block bots)
    "https://nitter.mizuki.st",
    "https://nitter.mie.foundation",
    "https://nitter.tiekoetter.com",
    "https://xnologin.com",
    "https://nitter.meowing.monster",
    "https://nitter.xitter.cc",
    "https://shi.meowing.de",
    # from the Zedeus Nitter wiki (Cloudflare-fronted kareem.one and dead xcancel.com left out)
    "https://nitter.privacyredirect.com",
    "https://nuku.trabun.org",
    "https://nitter.catsarch.com",
    "https://nitter.poast.org",
]
INSTANCES = [
    i.strip().rstrip("/")
    for i in os.environ.get("NITTER_INSTANCES", ",".join(DEFAULT_INSTANCES)).split(",")
    if i.strip()
]
# Teapawt/Teapot frontends listed on d420.net: they have no RSS, so their profile pages are read instead.
DEFAULT_HTML_INSTANCES = [
    "https://teapawt.org",
    "https://teapawt.net",
    "https://teapaw.org",
    "https://nitter.cf",
    "https://xitter.cf",
    "https://nitter.gq",
    "https://xitter.gq",
]
HTML_INSTANCES = [
    i.strip().rstrip("/")
    for i in os.environ.get("TEAPOT_INSTANCES", ",".join(DEFAULT_HTML_INSTANCES)).split(",")
    if i.strip()
]
# 0 = run forever (VPS/Docker). >0 = run that many seconds then exit (GitHub Actions).
RUN_SECONDS = int(os.environ.get("RUN_SECONDS", "0"))
# fxtwitter-style instant view: Telegram builds a rich preview (media, video, quote) from this domain
FX_DOMAIN = os.environ.get("FX_DOMAIN", "fxtwitter.com").strip() or "fxtwitter.com"
FX_PREVIEW = os.environ.get("FX_PREVIEW", "1") != "0"
MAX_PER_CYCLE = 5  # max new tweets sent per account per cycle (anti-flood)
USER_AGENT = "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Mobile Safari/537.36"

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

    def dest(self, chat_id, owner=None, create=True, thread=None):
        key = f"{chat_id}:{thread}" if thread else str(chat_id)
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
    lp = extra.pop("link_preview", None)
    if lp:
        extra["link_preview_options"] = lp
    else:
        extra["disable_web_page_preview"] = extra.pop("preview_off", True)
    return tg("sendMessage", chat_id=chat_id, text=text, parse_mode="HTML", **extra)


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


def _short_err(e):
    if isinstance(e, urllib.error.HTTPError):
        return f"HTTP {e.code}"
    if isinstance(e, urllib.error.URLError):
        return "unreachable"
    if isinstance(e, (ET.ParseError, ValueError)):
        return "bad/blocked response"
    return type(e).__name__


def fetch_syndication(username):
    """X's public embed timeline (no login). Parses the JSON embedded in the page."""
    req = urllib.request.Request(
        f"https://syndication.twitter.com/srv/timeline-profile/screen-name/{username}",
        headers={"User-Agent": USER_AGENT, "Accept-Language": "en"},
    )
    with urllib.request.urlopen(req, timeout=12) as r:
        page = r.read().decode("utf-8", "replace")
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', page, re.S)
    if not m:
        raise ValueError("no timeline data")
    return parse_syndication(json.loads(m.group(1)), username)


def parse_syndication(data, username):
    found = {}

    def walk(o):
        if isinstance(o, dict):
            if "id_str" in o and isinstance(o.get("user"), dict) and ("full_text" in o or "text" in o):
                found[o["id_str"]] = o
                return  # don't descend: avoids picking up quoted tweets as separate posts
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    walk(data)
    out = []
    for tid, o in found.items():
        src = o.get("retweeted_status") if isinstance(o.get("retweeted_status"), dict) else o
        text = src.get("full_text") or src.get("text") or ""
        ent = src.get("entities") or {}
        for u in ent.get("urls", []) or []:
            text = text.replace(u.get("url", "\0"), u.get("expanded_url") or u.get("url", ""))
        media = (src.get("extended_entities") or {}).get("media") or ent.get("media") or []
        for md in media:
            text = text.replace(md.get("url", "\0"), "")
        text = html.unescape(text).strip()
        images = [md["media_url_https"] for md in media if md.get("media_url_https")][:1]
        kind = "tweet"
        if src is not o:
            kind = "retweet"
            text = f"@{src['user'].get('screen_name', '')}: {text}"
        elif o.get("in_reply_to_status_id_str"):
            kind = "reply"
        u = o["user"]
        scr = u.get("screen_name") or username
        out.append(Tweet(tid, scr, u.get("name") or scr, text,
                         f"https://x.com/{scr}/status/{tid}", images, kind, o.get("created_at", "")))
    if not out:
        raise ValueError("empty timeline")
    out.sort(key=lambda t: int(t.id), reverse=True)
    return out


def fetch_nitter(inst, username):
    req = urllib.request.Request(f"{inst}/{username}/rss", headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=10) as r:
        raw = r.read()
    return parse_rss(raw, username, inst)


_ITEM_RE = re.compile(r'<div class="timeline-item\b[^>]*>')
_TWEET_LINK_RE = re.compile(r'href="/([A-Za-z0-9_]+)/status/(\d+)')
_CONTENT_RE = re.compile(r'<div class="tweet-content[^"]*"[^>]*>(.*?)</div>', re.S)
_FULLNAME_RE = re.compile(r'class="fullname"[^>]*>(.*?)</a>', re.S)
_STILL_RE = re.compile(r'class="still-image"[^>]*href="([^"]+)"')


def parse_timeline_html(page, username, instance):
    """Read a Nitter/Teapot-style profile page (no RSS needed). Markup follows Nitter's classes."""
    chunks = _ITEM_RE.split(page)[1:]  # one chunk per tweet, in page order
    out = {}
    for ch in chunks:
        m = _TWEET_LINK_RE.search(ch)
        if not m:
            continue  # "load more" or other non-tweet item
        author, tid = m.group(1), m.group(2)
        c = _CONTENT_RE.search(ch)
        text, _ = html_to_text(c.group(1)) if c else ("", [])
        fn = _FULLNAME_RE.search(ch)
        name = html_to_text(fn.group(1))[0] if fn else author
        img = _STILL_RE.search(ch)
        images = []
        if img:
            u = html.unescape(img.group(1))
            images = [instance + u if u.startswith("/") else u]
        kind = "tweet"
        if 'class="retweet-header"' in ch:
            kind = "retweet"
        elif 'class="replying-to"' in ch:
            kind = "reply"
        out[tid] = Tweet(tid, author, name or author, text, f"https://x.com/{author}/status/{tid}",
                         images, kind, "")
    if not out:
        raise ValueError("no tweets in page")
    return sorted(out.values(), key=lambda t: int(t.id), reverse=True)


def fetch_html(inst, username):
    req = urllib.request.Request(f"{inst}/{username}", headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=12) as r:
        page = r.read(5_000_000).decode("utf-8", "replace")
    return parse_timeline_html(page, username, inst)


COOLDOWN = 600          # seconds to skip a source after it fails
BAD_UNTIL = {}          # label -> unix time until which the source is skipped


def sources(username, all_=False):
    """(label, callable) in the order they are tried: last-known-good first, then the
    RSS instances in random order, then the Teapawt page readers, X's embed last (it rate-limits shared IPs).
    Sources that failed recently are skipped unless all_=True or nothing else is left."""
    inst = INSTANCES[:]
    random.shuffle(inst)
    out = [(urllib.parse.urlparse(i).hostname, (lambda i=i: fetch_nitter(i, username))) for i in inst]
    hinst = HTML_INSTANCES[:]
    random.shuffle(hinst)
    out += [(urllib.parse.urlparse(i).hostname, (lambda i=i: fetch_html(i, username))) for i in hinst]
    out.append(("x-embed", lambda: fetch_syndication(username)))
    best = state.data.get("best")
    out.sort(key=lambda it: 0 if it[0] == best else 1)  # stable: keeps the shuffle for the rest
    if not all_:
        now = time.time()
        usable = [it for it in out if BAD_UNTIL.get(it[0], 0) <= now]
        out = usable or out
    return out


def fetch_feed(username):
    """Try every source until one works. Returns list[Tweet] (newest first)."""
    errors = []
    for label, fn in sources(username):
        try:
            tweets = fn()
            if tweets:
                BAD_UNTIL.pop(label, None)
                if state.data.get("best") != label:
                    state.data["best"] = label  # remembered across runs; changes rarely
                    state.save()
                return tweets
            errors.append(f"{label}: empty")
            BAD_UNTIL[label] = time.time() + COOLDOWN
        except Exception as e:
            errors.append(f"{label}: {_short_err(e)}")
            BAD_UNTIL[label] = time.time() + COOLDOWN
            log.warning("%s failed for @%s: %s", label, username, e)
    raise RuntimeError("; ".join(errors))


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
    links = f'<a href="{t.link}">View on X</a>'
    if FX_PREVIEW:
        links += f' · <a href="{fx_link(t)}">Instant view</a>'
    return (
        f"{icon}<b>{html.escape(t.name)}</b> (@{html.escape(t.user)})\n\n"
        f"{body}\n\n"
        f"{links}"
    )


def fx_link(t):
    return f"https://{FX_DOMAIN}/{t.user}/status/{t.id}"


def post_tweet(chat_id, t, thread=None):
    text = format_tweet(t)
    kw = {"message_thread_id": thread} if thread else {}
    if FX_PREVIEW:
        # one text message; Telegram attaches the fxtwitter preview card (images, video, quotes)
        send(chat_id, text, link_preview={"url": fx_link(t), "prefer_large_media": True,
                                          "show_above_text": False}, **kw)
        return
    if t.images and len(text) <= 1000:  # caption limit is 1024
        try:
            tg("sendPhoto", chat_id=chat_id, photo=t.images[0], caption=text, parse_mode="HTML", **kw)
            return
        except TgError as e:
            if e.code in (403, 404) or any(x in e.desc for x in ("chat not found", "thread not found")):
                raise
            log.info("photo failed (%s); falling back to text", e)
    send(chat_id, text, preview_off=False if t.images else True, **kw)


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
                chat_part, _, thread_part = cid.partition(":")
                post_tweet(int(chat_part), t, int(thread_part) if thread_part else None)
                d["subs"][user] = t.id
                state.save()
            except TgError as e:
                log.warning("send to %s failed: %s", cid, e)
                if e.code == 403 or any(x in e.desc for x in
                                        ("chat not found", "kicked", "not a member", "upgraded to a supergroup")):
                    # bot removed from the whole chat: drop every topic of it
                    dead.extend(k for k in list(state.data["dests"]) if k.split(":")[0] == cid.split(":")[0])
                elif "thread not found" in e.desc:  # that topic was deleted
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
    "<b>Groups &amp; topics</b>\n"
    "Add the bot to a group (admin recommended), then group admins can use /add, /remove, /list, /latest there.\n"
    "In a topic-enabled group, run /add <b>inside the topic</b> you want the posts in; each topic has its own list.\n\n"
    "/test <code>username</code> – check which sources work\n/status – bot info"
)


def parse_username(arg):
    arg = arg.strip()
    m = re.search(r"(?:twitter\.com|x\.com|nitter\.[a-z.]+)/([A-Za-z0-9_]{1,15})", arg)
    if m:
        arg = m.group(1)
    arg = arg.lstrip("@")
    return arg if USERNAME_RE.match(arg) else None


BOT_USERNAME = ""
ANON_ADMIN_ID = 1087968824  # Telegram's "GroupAnonymousBot"


def can_manage_group(chat_id, msg):
    """Who may change subscriptions in a group."""
    sender = msg.get("from") or {}
    uid = sender.get("id")
    if ALLOWED_USERS:  # private-bot mode: only the listed users, anywhere
        return uid in ALLOWED_USERS
    if uid == ANON_ADMIN_ID or (msg.get("sender_chat") or {}).get("id") == chat_id:
        return True  # admin posting anonymously
    try:
        return tg("getChatMember", chat_id=chat_id, user_id=uid)["status"] in ("creator", "administrator")
    except TgError:
        return False


def handle_my_chat_member(upd):
    """Bot was added to / removed from a group."""
    chat = upd["chat"]
    if chat.get("type") not in ("group", "supergroup"):
        return
    new = upd["new_chat_member"]["status"]
    old = upd["old_chat_member"]["status"]
    adder = (upd.get("from") or {}).get("id")
    if new in ("left", "kicked"):
        with state.lock:
            for k in [k for k in state.data["dests"] if k.split(":")[0] == str(chat["id"])]:
                del state.data["dests"][k]
            state.save()
        return
    if old in ("left", "kicked") and new in ("member", "administrator"):
        if ALLOWED_USERS and adder not in ALLOWED_USERS:
            try:
                tg("leaveChat", chat_id=chat["id"])
            except TgError:
                pass
            return
        try:
            send(chat["id"],
                 "👋 <b>Twitter/X Notifier</b> is here.\n"
                 "Group admins: send /add <code>username</code> to follow an account here.\n"
                 "In a topic group, send it <b>inside the topic</b> where you want the posts.\n"
                 "/help for everything.")
        except TgError:
            pass


def handle_message(msg, is_channel_post=False):
    chat = msg["chat"]
    chat_id = chat["id"]
    text = (msg.get("text") or "").strip()
    if not text.startswith("/"):
        return
    user_id = (msg.get("from") or {}).get("id")
    is_group = chat.get("type") in ("group", "supergroup")
    # topic id only counts in real forum topics (plain replies also carry a thread id)
    thread = msg.get("message_thread_id") if (is_group and msg.get("is_topic_message")) else None

    parts = text.split()
    name, _, target = parts[0].partition("@")
    if target and BOT_USERNAME and target.lower() != BOT_USERNAME.lower():
        return  # command meant for another bot in the group
    cmd = name.lower()
    args = parts[1:]
    in_channel = is_channel_post or chat.get("type") == "channel"

    if not is_channel_post and not is_group and ALLOWED_USERS and user_id not in ALLOWED_USERS:
        send(chat_id, "⛔ You're not allowed to use this bot.")
        return

    def reply(t):
        send(chat_id, t, **({"message_thread_id": thread} if thread else {}))

    if cmd in ("/start", "/help"):
        return reply(HELP)

    if is_group and cmd != "/list" and not can_manage_group(chat_id, msg):
        if cmd in ("/add", "/remove", "/latest", "/test", "/status", "/setchannel", "/unsetchannel"):
            return reply("⛔ Only group admins can use this command.")
        return

    # Resolve which destination a subscription command acts on
    wants_channel = bool(args) and args[-1].lower() in ("channel", "ch")
    if wants_channel:
        args = args[:-1]
    dest_thread = None
    if in_channel:
        dest_id, owner = chat_id, None
    elif is_group:
        dest_id, owner, dest_thread = chat_id, user_id, thread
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
            return reply(f"❌ Couldn't load @{html.escape(u)} right now ({html.escape(str(e)[:400])}). "
                         "Check the username or try again later.")
        d = state.dest(dest_id, owner, thread=dest_thread)
        d["subs"][u] = tweets[0].id if tweets else "0"  # start from "now", don't flood
        state.save()
        where = ("this channel" if in_channel else "this topic" if dest_thread else "this group" if is_group
                 else "your channel" if wants_channel else "this chat")
        return reply(f"✅ Following <b>@{html.escape(u)}</b> in {where}. New posts will appear here.")

    if cmd == "/remove":
        if not args:
            return reply("Usage: /remove <code>username</code> [channel]")
        u = parse_username(args[0])
        d = state.dest(dest_id, create=False, thread=dest_thread)
        if u and d and u in d["subs"]:
            del d["subs"][u]
            state.save()
            return reply(f"🗑 Stopped following @{html.escape(u)}.")
        return reply("You aren't following that account there.")

    if cmd == "/list":
        label0 = "this topic" if thread else "this group" if is_group else "this chat"
        mine = [(label0, state.dest(chat_id, create=False, thread=thread))]
        ch = state.data["channels"].get(str(user_id))
        if ch and not in_channel and not is_group:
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
            return reply(f"❌ Couldn't load @{html.escape(u)} ({html.escape(str(e)[:400])})")
        if not tweets:
            return reply("No posts found.")
        for t in reversed(tweets):
            post_tweet(chat_id, t, thread)
        return

    if cmd == "/test":
        u = parse_username(args[0]) if args else None
        if not u:
            return reply("Usage: /test <code>username</code>")
        lines = []
        for label, fn in sources(u, all_=True):
            try:
                n = len(fn())
                lines.append(f"✅ {label}: {n} posts")
            except Exception as e:
                lines.append(f"❌ {label}: {_short_err(e)}")
        return reply("<b>Source check for @%s</b>\n" % html.escape(u) + "\n".join(lines))

    if cmd == "/setchannel":
        if in_channel or is_group:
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
    global BOT_USERNAME
    BOT_USERNAME = me["username"]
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
            params = {"timeout": poll_t, "allowed_updates": ["message", "channel_post", "my_chat_member"]}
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
                elif "my_chat_member" in u:
                    handle_my_chat_member(u["my_chat_member"])
            except Exception:
                log.exception("handler error")
        if updates:
            state.data["offset"] = offset
            state.save()
    log.info("Run window finished, exiting.")


if __name__ == "__main__":
    main()
