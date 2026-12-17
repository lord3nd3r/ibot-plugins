"""CTCP PING latency meter for ibot / Sopel ($ping [nick]).

Sends a real CTCP PING probe to the caller (or a specified nick), waits for
the client's CTCP PING NOTICE reply, and reports the round-trip latency with
mIRC color codes, a 10-segment Unicode meter bar, and a speed tier badge.
"""

from __future__ import annotations

import re
import threading
import time
import uuid

from sopel import plugin

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

PING_TIMEOUT = 8.0      # seconds before declaring a CTCP PING timed out
PING_COOLDOWN = 5.0     # per-user cooldown in seconds
BAR_WIDTH = 10          # number of segments in the latency meter

# mIRC formatting codes (dark-theme friendly for The Lounge and modern clients)
_B = "\x02"  # bold
_C = "\x03"  # color
_R = "\x0f"  # reset

_WHITE = "00"
_GREEN = "03"
_RED = "04"
_ORANGE = "07"
_YELLOW = "08"
_LGREEN = "09"
_CYAN = "11"
_PINK = "13"
_DGRAY = "14"
_LGRAY = "15"

# Strict IRC nick check: no spaces, channels (#/&), dots, or control chars
_VALID_NICK_RE = re.compile(
    r"^[A-Za-z_\-\[\]\\^{}|\x60][A-Za-z0-9_\-\[\]\\^{}|\x60]{0,31}$"
)

# Fallback parser in case a raw CTCP string reaches the NOTICE handler
_RAW_CTCP_PING_RE = re.compile(r"^\x01PING(?:\s+([^\x01]+))?\x01$", re.IGNORECASE)

# Latency tiers: (upper_bound_seconds, filled_segments, color_code, label, emoji)
_TIERS = (
    (0.100, 10, _CYAN,   "GODSPEED", "\u26a1"),        # < 100ms
    (0.250,  9, _LGREEN, "CRISPY",   "\U0001f680"),    # 100-250ms
    (0.500,  7, _GREEN,  "SOLID",    "\U0001f4a8"),    # 250-500ms
    (1.000,  5, _YELLOW, "WARM",     "\U0001f4e1"),    # 500ms-1s
    (2.000,  3, _ORANGE, "SLUDGE",   "\U0001f422"),    # 1s-2s
    (None,   1, _RED,    "DIAL-UP",  "\U0001f525"),    # >= 2s
)

# ---------------------------------------------------------------------------
# Runtime state (protected by _LOCK)
# ---------------------------------------------------------------------------

_LOCK = threading.Lock()
_PENDING = {}     # (target_lower, token) -> dict
_COOLDOWNS = {}   # requester_lower -> monotonic timestamp


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------

def _pick_tier(elapsed: float):
    """Return (filled, color, label, emoji) for a given latency in seconds."""
    for limit, filled, color, label, emoji in _TIERS:
        if limit is None or elapsed < limit:
            return filled, color, label, emoji
    _, filled, color, label, emoji = _TIERS[-1]
    return filled, color, label, emoji


def _render_bar(filled: int, color: str) -> str:
    """Render a 10-segment color-coded Unicode meter bar."""
    filled = max(0, min(BAR_WIDTH, int(filled)))
    empty = BAR_WIDTH - filled
    parts = []
    if filled:
        if filled == BAR_WIDTH and color == _CYAN:
            # Subtle cyan -> bright-green gradient for top-tier GODSPEED / LOOPBACK
            half = BAR_WIDTH // 2
            parts.append(f"{_C}{_CYAN}" + "\u25b0" * half)
            parts.append(f"{_C}{_LGREEN}" + "\u25b0" * (filled - half))
        else:
            parts.append(f"{_C}{color}" + "\u25b0" * filled)
    if empty:
        parts.append(f"{_C}{_DGRAY}" + "\u25b1" * empty)
    parts.append(_R)
    return "".join(parts)


def format_ping_reply(nick: str, elapsed: float) -> str:
    """Format a badass single-line colored CTCP PING latency report."""
    elapsed = max(0.0, float(elapsed))
    ms = int(round(elapsed * 1000))
    filled, color, label, emoji = _pick_tier(elapsed)
    bar = _render_bar(filled, color)
    return (
        f"\U0001f3d3 {_B}{_C}{_PINK}PING{_R} "
        f"{_C}{_LGRAY}[{_B}{_C}{_WHITE}{nick}{_R}{_C}{_LGRAY}]{_R} "
        f"{bar} "
        f"{_B}{_C}{color}{elapsed:.3f}s{_R} "
        f"{_C}{_LGRAY}({ms}ms){_R} "
        f"{_B}{_C}{color}{label} {emoji}{_R}"
    )


def format_self_ping(bot_nick: str) -> str:
    """Format the instant loopback reply when someone pings the bot itself."""
    bar = _render_bar(BAR_WIDTH, _CYAN)
    return (
        f"\U0001f3d3 {_B}{_C}{_PINK}PING{_R} "
        f"{_C}{_LGRAY}[{_B}{_C}{_WHITE}{bot_nick}{_R}{_C}{_LGRAY}]{_R} "
        f"{bar} "
        f"{_B}{_C}{_CYAN}0.000s{_R} "
        f"{_C}{_LGRAY}(0ms){_R} "
        f"{_B}{_C}{_CYAN}LOOPBACK \u26a1{_R} "
        f"{_C}{_LGRAY}\u2014 I'm already right here \U0001f60e{_R}"
    )


def format_ping_timeout(nick: str, timeout: float = PING_TIMEOUT) -> str:
    """Format the timeout reply when a client does not answer CTCP PING."""
    bar = _render_bar(0, _RED)
    secs = int(timeout) if float(timeout).is_integer() else timeout
    return (
        f"\u23f1\ufe0f {_B}{_C}{_RED}PING{_R} "
        f"{_C}{_LGRAY}[{_B}{_C}{_WHITE}{nick}{_R}{_C}{_LGRAY}]{_R} "
        f"{bar} "
        f"{_B}{_C}{_RED}timed out{_R} "
        f"{_C}{_LGRAY}(>{secs}s){_R} "
        f"{_B}{_C}{_RED}GHOSTED \U0001f480{_R}"
    )


def _is_valid_nick(nick: str) -> bool:
    return bool(nick and _VALID_NICK_RE.match(nick))


def _prune_cooldowns(now: float) -> None:
    """Remove expired cooldown entries (caller holds _LOCK)."""
    cutoff = now - PING_COOLDOWN * 2
    stale = [k for k, ts in _COOLDOWNS.items() if ts < cutoff]
    for k in stale:
        _COOLDOWNS.pop(k, None)


def _on_timeout(key) -> None:
    with _LOCK:
        entry = _PENDING.pop(key, None)
    if entry is None:
        return
    try:
        msg = format_ping_timeout(entry["target"], PING_TIMEOUT)
        entry["bot"].say(msg, destination=entry["dest"])
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Plugin entry points
# ---------------------------------------------------------------------------

@plugin.commands("ping")
@plugin.example("$ping")
@plugin.example("$ping End3r")
def ping_command(bot, trigger):
    """Measure CTCP PING round-trip latency to yourself or another nick."""
    requester = str(trigger.nick)
    requester_lower = requester.lower()
    raw_arg = (trigger.group(2) or "").strip()

    if raw_arg:
        parts = raw_arg.split()
        if len(parts) != 1 or not _is_valid_nick(parts[0]):
            bot.say("Usage: $ping [nick]")
            return
        target = parts[0]
    else:
        target = requester

    # Cooldown check (per requester)
    now = time.monotonic()
    with _LOCK:
        _prune_cooldowns(now)
        last = _COOLDOWNS.get(requester_lower)
        if last is not None and (now - last) < PING_COOLDOWN:
            remaining = PING_COOLDOWN - (now - last)
            bot.notice(
                f"Easy there \u2014 wait {remaining:.1f}s before pinging again.",
                destination=requester,
            )
            return
        _COOLDOWNS[requester_lower] = now

    # Instant loopback if targeting the bot itself
    bot_nick = str(getattr(bot, "nick", "") or "")
    if bot_nick and target.lower() == bot_nick.lower():
        bot.say(format_self_ping(bot_nick))
        return

    token = f"gping-{uuid.uuid4().hex[:10]}"
    key = (target.lower(), token)
    dest = str(trigger.sender)

    timer = threading.Timer(PING_TIMEOUT, _on_timeout, args=(key,))
    timer.daemon = True

    with _LOCK:
        _PENDING[key] = {
            "sent_at": time.monotonic(),
            "dest": dest,
            "target": target,
            "requester": requester,
            "bot": bot,
            "timer": timer,
        }

    timer.start()
    bot.write(["PRIVMSG", target], f"\x01PING {token}\x01")


@plugin.event("NOTICE")
@plugin.allow_bots
@plugin.thread(False)
def handle_ctcp_ping_reply(bot, trigger):
    """Catch incoming CTCP PING NOTICE replies and post the latency meter."""
    now = time.monotonic()

    ctcp_cmd = getattr(trigger, "ctcp", None)
    payload = ""
    if ctcp_cmd is not None:
        if str(ctcp_cmd).upper() != "PING":
            return
        payload = str(trigger).strip()
    else:
        m = _RAW_CTCP_PING_RE.match(str(trigger))
        if not m:
            return
        payload = (m.group(1) or "").strip()

    if not payload:
        return

    token = payload.split()[0]
    sender_nick = str(trigger.nick)
    key = (sender_nick.lower(), token)

    with _LOCK:
        entry = _PENDING.pop(key, None)

    if entry is None:
        return

    timer = entry.get("timer")
    if timer is not None:
        timer.cancel()

    elapsed = max(0.0, now - entry["sent_at"])
    msg = format_ping_reply(sender_nick, elapsed)
    entry["bot"].say(msg, destination=entry["dest"])


def shutdown(bot):
    """Cancel any in-flight CTCP PING timers on plugin unload / reload."""
    with _LOCK:
        entries = list(_PENDING.values())
        _PENDING.clear()
        _COOLDOWNS.clear()
    for entry in entries:
        timer = entry.get("timer")
        if timer is not None:
            timer.cancel()
