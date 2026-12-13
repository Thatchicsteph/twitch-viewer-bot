#!/usr/bin/env python3
"""
twitch-viewer-bot — appears as a normal viewer in thatchicsteph's chat.
- Greets when it joins
- Reacts to configurable keywords
- Answers questions ending in '?'
- Responds to !uptime and !hug commands
- Drops occasional ambient comments so it looks alive
"""

import random
import time
import logging
import ssl
import socket
import threading

import yaml

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger("viewer-bot")

# ---------- config ----------
with open("config.yaml") as f:
    cfg = yaml.safe_load(f)

OAUTH_TOKEN  = cfg["oauth_token"]
BOT_NICK     = cfg["bot_username"].lower()
CHANNEL      = "#" + cfg["target_channel"].lower()

GREETINGS = cfg.get("greetings", [
    "hello!", "hi hi", "welcome back", "here we gooo"
])
KEYWORD_REACTIONS = cfg.get("keyword_reactions", {
    "lol":  ["lol", "lmaooo", "died"],
    "new":  ["ooh new!", "interesting"],
    "gift": ["thank youuu", "you're the best"],
})
AMBIENT = cfg.get("ambient", [
    "still here watching", "this is a good stream",
    "vibes are immaculate", "no notes", "the energy is real",
])
AMBIENT_MIN_S = cfg.get("ambient_min_s", 180)
AMBIENT_MAX_S = cfg.get("ambient_max_s", 480)

QUESTION_REPLIES = cfg.get("question_replies", [
    "good question, honestly not sure",
    "ooh tough one",
    "great question — let me think",
    "hmm, wish I had an answer for that",
    "good q! the streamer will know",
    "asking the right questions, chat",
    "that's what's for dinner",
    "philosophical! love it",
])

HUG_REPLIES = cfg.get("hug_replies", [
    "there, all better 💛",
    "big virtual hug for you 🤗",
    "sending good vibes your way ✨",
])

# ---------- state ----------
seen_users: set = set()
ambient_due_at = time.time() + random.uniform(30, 90)
connected = threading.Event()
start_time = time.time()

# ---------- raw IRC over TLS ----------
class TwitchIRC:
    def __init__(self, nick, token, channel):
        self.nick = nick
        self.token = token
        self.channel = channel
        self.sock = None
        self.buf = ""

    def connect(self):
        ctx = ssl.create_default_context()
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock = ctx.wrap_socket(self.sock, server_hostname="irc.chat.twitch.tv")
        self.sock.connect(("irc.chat.twitch.tv", 6697))
        self.send("CAP REQ :twitch.tv/tags twitch.tv/commands")
        self.send(f"PASS {self.token}")
        self.send(f"NICK {self.nick}")
        self.send(f"JOIN {self.channel}")
        log.info("Connected to IRC, joined %s", self.channel)
        connected.set()

    def send(self, line):
        self.sock.sendall((line + "\r\n").encode())

    def privmsg(self, message):
        self.send(f"PRIVMSG {self.channel} :{message}")

    def readline(self):
        while "\r\n" not in self.buf:
            data = self.sock.recv(4096).decode()
            if not data:
                raise ConnectionError("Disconnected")
            self.buf += data
        line, self.buf = self.buf.split("\r\n", 1)
        return line

    def parse(self, line):
        tags = {}
        rest = line
        if rest.startswith("@"):
            tagpart, rest = rest[1:].split(" ", 1)
            for pair in tagpart.split(";"):
                if "=" in pair:
                    k, v = pair.split("=", 1)
                    tags[k] = v
        if rest.startswith(":"):
            source, rest = rest[1:].split(" ", 1)
        else:
            source = ""
        parts = rest.split(" ", 1)
        command = parts[0]
        channel = parts[1].split(" ", 1)[0] if len(parts) > 1 else ""
        message = ""
        if len(parts) > 1:
            p1 = parts[1]
            if p1.startswith(":"):
                message = p1[1:]
            elif " :" in p1:
                message = p1.split(" :", 1)[1]
        return command, tags, source, channel, message

    def mainloop(self, on_privmsg, on_names, on_other):
        while True:
            try:
                line = self.readline()
            except ConnectionError:
                log.warning("Connection lost, reconnecting in 5s...")
                time.sleep(5)
                self.connect()
                continue

            cmd, tags, source, channel, msg = self.parse(line)

            if cmd == "PRIVMSG" and channel == self.channel:
                on_privmsg(source.split("!")[0], msg, tags)
            elif cmd == "NAMES":
                on_names(channel, msg)
            elif cmd == "366":
                log.info("End of names — room is mapped")
            elif cmd == "PING":
                self.send("PONG :tmi.twitch.tv")
            else:
                on_other(cmd, tags, source, channel, msg)


irc = TwitchIRC(BOT_NICK, OAUTH_TOKEN, CHANNEL)

# ---------- helpers ----------
def format_uptime():
    elapsed = int(time.time() - start_time)
    days, remainder = divmod(elapsed, 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes, seconds = divmod(remainder, 60)
    parts = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if minutes:
        parts.append(f"{minutes}m")
    parts.append(f"{seconds}s")
    return " ".join(parts)

# ---------- handlers ----------
def on_privmsg(nick, text, tags):
    nick = nick.lower()
    seen_users.add(nick)
    low = text.lower().strip()

    # --- !uptime command ---
    if low == "!uptime":
        time.sleep(random.uniform(0.5, 1.5))
        uptime = format_uptime()
        irc.privmsg(f"been watching for {uptime} ⏱️")
        log.info("!uptime from %s → %s", nick, uptime)
        return

    # --- !hug command ---
    if low == "!hug":
        time.sleep(random.uniform(0.5, 1.5))
        irc.privmsg(random.choice(HUG_REPLIES))
        log.info("!hug from %s", nick)
        return

    # --- question detection (ends with ?) ---
    if low.endswith("?") and random.random() < 0.4:
        time.sleep(random.uniform(1.0, 3.0))
        irc.privmsg(random.choice(QUESTION_REPLIES))
        log.info("Question from %s: %s", nick, text)
        return

    # --- keyword reactions ---
    for kw, replies in KEYWORD_REACTIONS.items():
        if kw in low and random.random() < 0.35:
            time.sleep(random.uniform(1.0, 3.5))
            irc.privmsg(random.choice(replies))
            log.info("Reacted to '%s': %s", kw, text)
            return

def on_names(channel, users_str):
    for u in users_str.split():
        seen_users.add(u.lstrip("@&+~").lower())

def on_other(cmd, tags, source, channel, msg):
    if cmd == "JOIN" and source.split("!")[0].lower() == BOT_NICK:
        log.info("Joined %s — we're in as a viewer", channel)
        irc.privmsg(random.choice(GREETINGS))

# ---------- ambient chatter ----------
def ambient_loop():
    global ambient_due_at
    while True:
        time.sleep(5)
        if not connected.is_set():
            continue
        if time.time() < ambient_due_at:
            continue
        if len(seen_users) < 3:
            continue
        msg = random.choice(AMBIENT)
        irc.privmsg(msg)
        log.info("Ambient: %s", msg)
        ambient_due_at = time.time() + random.uniform(AMBIENT_MIN_S, AMBIENT_MAX_S)

# ---------- main ----------
def main():
    t = threading.Thread(target=ambient_loop, daemon=True)
    t.start()
    log.info("Starting bot as %s...", BOT_NICK)
    irc.connect()
    irc.mainloop(on_privmsg, on_names, on_other)

if __name__ == "__main__":
    main()
