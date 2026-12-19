# -*- coding: utf-8 -*-
"""
quote.py — Quote system for Sopel
Commands (all triggered with !quote):
  !quote                     — random quote (current channel)
  !quote <id>                — get quote by ID
  !quote add <nick> <text>   — add a quote attributed to <nick>
  !quote search <term>       — search quotes by text or nick
  !quote by <nick>           — random quote attributed to <nick>
  !quote del <id>            — delete a quote (admins/owner only)
  !quote count               — total quotes in this channel
  !quote last                — most recently added quote
  !quote info <id>           — who added it and when
  !quote top                 — top 5 most-quoted nicks
  !quote up <id>             — upvote a quote (+1), one vote per nick (aliases: upvote, +)
  !quote down <id>           — downvote a quote (-1), one vote per nick (aliases: downvote, -)
  !quote best                — top 5 highest-rated quotes (aliases: top-rated, rated)

Database: ~/.sopel/quotes.db  (SQLite, one DB shared across all channels)
"""

import os
import re
import sqlite3
import threading
import time
import datetime
import random
import logging

from sopel import plugin

log = logging.getLogger('sopel.modules.quote')

# ──────────────────────────────────────────────────────────────
# DB setup
# ──────────────────────────────────────────────────────────────
DB_PATH = os.path.expanduser('~/.sopel/quotes.db')
_db_lock = threading.Lock()


def _get_conn():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def _init_db():
    with _db_lock, _get_conn() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS quotes (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                channel   TEXT    NOT NULL COLLATE NOCASE,
                nick      TEXT    NOT NULL COLLATE NOCASE,
                text      TEXT    NOT NULL,
                added_by  TEXT    NOT NULL COLLATE NOCASE,
                added_at  TEXT    NOT NULL,
                deleted   INTEGER NOT NULL DEFAULT 0
            )
        """)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_quotes_channel ON quotes(channel)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_quotes_nick ON quotes(channel, nick)"
        )
        # Quote voting (added later): CREATE TABLE IF NOT EXISTS migrates existing DBs with no data loss.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS quote_votes (
                quote_id  INTEGER NOT NULL,
                channel   TEXT    NOT NULL COLLATE NOCASE,
                voter     TEXT    NOT NULL COLLATE NOCASE,
                vote      INTEGER NOT NULL,
                PRIMARY KEY (quote_id, channel, voter)
            )
        """)
        conn.commit()


# ──────────────────────────────────────────────────────────────
# Sopel lifecycle
# ──────────────────────────────────────────────────────────────
def setup(bot):
    _init_db()


# ──────────────────────────────────────────────────────────────
# IRC formatting helpers
# ──────────────────────────────────────────────────────────────
BOLD  = '\x02'
RESET = '\x0f'
CYAN  = '\x0312'
GREEN = '\x0303'
GREY  = '\x0314'


def _clean_nick(nick):
    """Strip brackets and IRC status prefixes (~, &, @, %, +, !) from a nick."""
    if not nick:
        return ''
    nick = nick.strip()
    if nick.startswith('<') and nick.endswith('>'):
        nick = nick[1:-1]
    return re.sub(r'^[~&@%+!:]+', '', nick).strip()


def _parse_quote_add(rest):
    """Parse 'quote add' arguments, supporting single-user quotes and multi-line dialogues."""
    rest = rest.strip()
    if rest.lower().startswith(('dialogue ', 'dialog ', 'multi ')):
        rest = rest.split(None, 1)[1].strip()

    # Find all <nick> or <@nick> or <+nick> patterns
    speaker_tags = re.findall(r'<[~&@%+!:]?([A-Za-z0-9_\[\]\`^{}|-]+)>', rest)

    # Check for IRC action patterns like "* nick ..."
    action_tags = re.findall(r'(?:^|\|\s*)\*\s+([A-Za-z0-9_\[\]\`^{}|-]+)', rest)
    all_speakers = []
    for s in speaker_tags + action_tags:
        clean = _clean_nick(s)
        if clean and clean not in all_speakers:
            all_speakers.append(clean)

    # Check if this is a dialogue / multi-line quote:
    # 1. More than one speaker tag found, OR
    # 2. Text starts with '<' and contains '|' or newlines, OR
    # 3. Explicit dialogue separator with speaker tags
    is_dialogue = (
        len(all_speakers) > 1
        or (rest.startswith('<') and ('|' in rest or '\n' in rest))
        or (' | <' in rest or ' | *' in rest)
    )

    if is_dialogue:
        quote_text = rest
        quoted_nick = ', '.join(all_speakers) if all_speakers else 'dialogue'
        return quoted_nick, quote_text

    # Single-line quote copied with '<nick> text'
    if rest.startswith('<') and '>' in rest:
        first_word, _, text = rest.partition('>')
        quoted_nick = _clean_nick(first_word + '>')
        quote_text = text.strip()
        if quote_text:
            return quoted_nick, quote_text

    # Standard syntax: '<nick> <text>'
    parts = rest.split(None, 1)
    if len(parts) >= 2:
        quoted_nick = _clean_nick(parts[0])
        quote_text = parts[1].strip()
        return quoted_nick, quote_text

    return None, None


def _fmt_quote(row):
    """Format a quote row for IRC output."""
    if row['text'].startswith('<') or ' | <' in row['text']:
        return f"{BOLD}#{row['id']}{RESET} \"{row['text']}\""
    nick_part = f" {GREY}— {BOLD}{row['nick']}{RESET}" if row['nick'] else ""
    return (
        f"{BOLD}#{row['id']}{RESET} "
        f"\"{row['text']}\"{nick_part}"
    )


# ──────────────────────────────────────────────────────────────
# DB helpers
# ──────────────────────────────────────────────────────────────
def _add_quote(channel, nick, text, added_by):
    ts = datetime.datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S')
    with _db_lock, _get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO quotes (channel, nick, text, added_by, added_at) VALUES (?,?,?,?,?)",
            (channel, nick, text, added_by, ts)
        )
        conn.commit()
        return cur.lastrowid


def _get_by_id(channel, qid):
    with _db_lock, _get_conn() as conn:
        return conn.execute(
            "SELECT * FROM quotes WHERE id=? AND channel=? AND deleted=0",
            (qid, channel)
        ).fetchone()


def _random_quote(channel, nick=None):
    with _db_lock, _get_conn() as conn:
        if nick:
            clean = _clean_nick(nick)
            pattern = f"%{clean}%"
            rows = conn.execute(
                "SELECT * FROM quotes WHERE channel=? AND deleted=0 "
                "AND (nick = ? COLLATE NOCASE OR nick LIKE ? COLLATE NOCASE)",
                (channel, clean, pattern)
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM quotes WHERE channel=? AND deleted=0",
                (channel,)
            ).fetchall()
    return random.choice(rows) if rows else None


def _search_quotes(channel, term, limit=5):
    pattern = f"%{term}%"
    with _db_lock, _get_conn() as conn:
        return conn.execute(
            "SELECT * FROM quotes WHERE channel=? AND deleted=0 "
            "AND (text LIKE ? OR nick LIKE ?) "
            "ORDER BY id DESC LIMIT ?",
            (channel, pattern, pattern, limit)
        ).fetchall()


def _delete_quote(channel, qid):
    with _db_lock, _get_conn() as conn:
        cur = conn.execute(
            "UPDATE quotes SET deleted=1 WHERE id=? AND channel=? AND deleted=0",
            (qid, channel)
        )
        conn.commit()
        return cur.rowcount > 0


def _count_quotes(channel):
    with _db_lock, _get_conn() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS c FROM quotes WHERE channel=? AND deleted=0",
            (channel,)
        ).fetchone()
    return row['c'] if row else 0


def _last_quote(channel):
    with _db_lock, _get_conn() as conn:
        return conn.execute(
            "SELECT * FROM quotes WHERE channel=? AND deleted=0 ORDER BY id DESC LIMIT 1",
            (channel,)
        ).fetchone()


def _top_nicks(channel, limit=5):
    with _db_lock, _get_conn() as conn:
        rows = conn.execute(
            "SELECT nick FROM quotes WHERE channel=? AND deleted=0",
            (channel,)
        ).fetchall()
    counts = {}
    for r in rows:
        raw_nick = r['nick'] or ''
        for n in raw_nick.split(','):
            clean = _clean_nick(n)
            if clean:
                counts[clean] = counts.get(clean, 0) + 1
    sorted_nicks = sorted(counts.items(), key=lambda x: x[1], reverse=True)[:limit]
    return [{'nick': n, 'c': c} for n, c in sorted_nicks]


# ──────────────────────────────────────────────────────────────
# Quote voting
# ──────────────────────────────────────────────────────────────
_UP_WORDS = ('up', 'upvote', '+', '+1')
_DOWN_WORDS = ('down', 'downvote', '-', '-1')
_BEST_WORDS = ('best', 'top-rated', 'toprated', 'rated')


def _score(channel, qid):
    """Net vote score for a quote."""
    with _db_lock, _get_conn() as conn:
        row = conn.execute(
            "SELECT COALESCE(SUM(vote), 0) AS s FROM quote_votes WHERE quote_id=? AND channel=?",
            (qid, channel)
        ).fetchone()
    return int(row['s']) if row else 0


def _score_tag(channel, qid):
    s = _score(channel, qid)
    if s == 0:
        return ""
    color = GREEN if s > 0 else '\x0304'
    return f" {color}[{s:+d}]{RESET}"


def _fmt_scored(channel, row):
    return _fmt_quote(row) + _score_tag(channel, row['id'])


def _cast_vote(channel, qid, voter, value):
    """Record a vote. Returns (status, score) where status is
    'new', 'changed', 'same'."""
    voter = _clean_nick(voter).lower()
    with _db_lock, _get_conn() as conn:
        row = conn.execute(
            "SELECT vote FROM quote_votes WHERE quote_id=? AND channel=? AND voter=?",
            (qid, channel, voter)
        ).fetchone()
        if row is None:
            conn.execute(
                "INSERT INTO quote_votes (quote_id, channel, voter, vote) VALUES (?,?,?,?)",
                (qid, channel, voter, value)
            )
            status = 'new'
        elif int(row['vote']) == value:
            status = 'same'
        else:
            conn.execute(
                "UPDATE quote_votes SET vote=? WHERE quote_id=? AND channel=? AND voter=?",
                (value, qid, channel, voter)
            )
            status = 'changed'
        conn.commit()
        s = conn.execute(
            "SELECT COALESCE(SUM(vote), 0) AS s FROM quote_votes WHERE quote_id=? AND channel=?",
            (qid, channel)
        ).fetchone()
    return status, int(s['s'])


def _best_quotes(channel, limit=5):
    with _db_lock, _get_conn() as conn:
        return conn.execute(
            "SELECT q.*, COALESCE(SUM(v.vote), 0) AS score FROM quotes q "
            "JOIN quote_votes v ON v.quote_id = q.id AND v.channel = q.channel "
            "WHERE q.channel=? AND q.deleted=0 "
            "GROUP BY q.id HAVING score > 0 "
            "ORDER BY score DESC, q.id ASC LIMIT ?",
            (channel, limit)
        ).fetchall()


def _clip(text, n=70):
    text = ' '.join(str(text).split())
    return text if len(text) <= n else text[:n - 1].rstrip() + '…'


# ──────────────────────────────────────────────────────────────
# Permission helper
# ──────────────────────────────────────────────────────────────
def _is_admin(bot, trigger):
    return (
        trigger.admin
        or trigger.owner
        or bot.db.get_nick_value(trigger.nick, 'admin')
    )


# ──────────────────────────────────────────────────────────────
# Main command dispatcher
# ──────────────────────────────────────────────────────────────
@plugin.command('quote', 'q')
@plugin.example('!quote', 'Returns a random quote.')
@plugin.example('!quote 42', 'Returns quote #42.')
@plugin.example('!quote add Nick Said something funny', 'Adds a quote.')
@plugin.example('!quote search funny', 'Searches quotes for "funny".')
@plugin.example('!quote by Nick', 'Random quote attributed to Nick.')
@plugin.example('!quote del 42', 'Deletes quote #42 (admins only).')
@plugin.example('!quote count', 'Shows number of quotes.')
@plugin.example('!quote last', 'Shows the last added quote.')
@plugin.example('!quote info 42', 'Shows metadata for quote #42.')
@plugin.example('!quote top', 'Shows top 5 most-quoted nicks.')
def cmd_quote(bot, trigger):
    """Quote database. Subcommands: add, search, by, del, count, last, info, top.
    Use !quote <id> for a specific quote or !quote for a random one."""

    if not trigger.is_privmsg and not trigger.sender:
        bot.reply("Quotes only work in channels.")
        return

    channel = trigger.sender if not trigger.is_privmsg else None
    if channel is None:
        bot.reply("Quotes are channel-based; use me in a channel.")
        return

    args = (trigger.group(2) or '').strip()

    # ── !quote (no args) ─────────────────────────────────────
    if not args:
        q = _random_quote(channel)
        if q:
            bot.say(_fmt_scored(channel, q))
        else:
            bot.reply("No quotes yet. Add one with: !quote add <nick> <text>")
        return

    parts = args.split(None, 1)
    sub   = parts[0].lower()
    rest  = parts[1].strip() if len(parts) > 1 else ''

    # ── !quote <number> ──────────────────────────────────────
    if sub.isdigit():
        q = _get_by_id(channel, int(sub))
        if q:
            bot.say(_fmt_scored(channel, q))
        else:
            bot.reply(f"No quote #{sub} found in {channel}.")
        return

    # ── !quote up/down <id> ──────────────────────────────────
    if sub in _UP_WORDS or sub in _DOWN_WORDS:
        value = 1 if sub in _UP_WORDS else -1
        word = 'upvote' if value > 0 else 'downvote'
        rid = rest.split()[0].lstrip('#') if rest else ''
        if not rid.isdigit():
            bot.reply(f"Usage: !quote {sub} <id>")
            return
        qid = int(rid)
        if not _get_by_id(channel, qid):
            bot.reply(f"No quote #{qid} in {channel}.")
            return
        status, score = _cast_vote(channel, qid, str(trigger.nick), value)
        tag = f"{GREEN if score > 0 else ('\x0304' if score < 0 else GREY)}[{score:+d}]{RESET}"
        if status == 'same':
            bot.reply(f"You already {word}d quote #{qid}. Score: {tag}")
        elif status == 'changed':
            bot.say(f"{'👍' if value > 0 else '👎'} {trigger.nick} switched to {word} on quote #{qid}. Score: {tag}")
        else:
            bot.say(f"{'👍' if value > 0 else '👎'} {trigger.nick} {word}d quote #{qid}. Score: {tag}")
        return

    # ── !quote best ──────────────────────────────────────────
    if sub in _BEST_WORDS:
        rows = _best_quotes(channel)
        if not rows:
            bot.reply("No rated quotes yet. Upvote one with: !quote up <id>")
            return
        medals = ['🥇', '🥈', '🥉', '4.', '5.']
        parts_out = [
            f"{medals[i]} {BOLD}#{r['id']}{RESET} \"{_clip(r['text'])}\" {GREEN}[{r['score']:+d}]{RESET}"
            for i, r in enumerate(rows)
        ]
        bot.say(f"Best quotes in {channel}: " + ' | '.join(parts_out))
        return

    # ── !quote add <nick> <text> ─────────────────────────────
    if sub == 'add':
        if not rest:
            bot.reply("Usage: !quote add <nick> <text> (or paste IRC dialogue)")
            return
        quoted_nick, quote_text = _parse_quote_add(rest)
        if not quoted_nick or not quote_text:
            bot.reply("Usage: !quote add <nick> <text> (or paste IRC dialogue)")
            return
        qid = _add_quote(channel, quoted_nick, quote_text, str(trigger.nick))
        nick_str = f" — {quoted_nick}" if quoted_nick else ""
        bot.say(f"{GREEN}Quote #{qid} added{RESET} \"{quote_text}\"{nick_str}")
        return

    # ── !quote search <term> ─────────────────────────────────
    if sub == 'search':
        if not rest:
            bot.reply("Usage: !quote search <term>")
            return
        results = _search_quotes(channel, rest)
        if not results:
            bot.reply(f"No quotes matching \"{rest}\".")
            return
        bot.say(f"Found {len(results)} result(s) for \"{rest}\":")
        for row in results:
            bot.say(_fmt_scored(channel, row))
        return

    # ── !quote by <nick> ─────────────────────────────────────
    if sub == 'by':
        if not rest:
            bot.reply("Usage: !quote by <nick>")
            return
        nick_arg = _clean_nick(rest.split()[0])
        q = _random_quote(channel, nick=nick_arg)
        if q:
            bot.say(_fmt_scored(channel, q))
        else:
            bot.reply(f"No quotes attributed to {nick_arg}.")
        return

    # ── !quote del <id> ──────────────────────────────────────
    if sub in ('del', 'delete', 'remove'):
        if not rest or not rest.split()[0].isdigit():
            bot.reply("Usage: !quote del <id>")
            return
        if not _is_admin(bot, trigger):
            bot.reply("Only admins can delete quotes.")
            return
        qid = int(rest.split()[0])
        if _delete_quote(channel, qid):
            bot.say(f"Quote #{qid} deleted.")
        else:
            bot.reply(f"No quote #{qid} in {channel} (or already deleted).")
        return

    # ── !quote count ─────────────────────────────────────────
    if sub == 'count':
        n = _count_quotes(channel)
        bot.say(f"{channel} has {BOLD}{n}{RESET} quote(s).")
        return

    # ── !quote last ──────────────────────────────────────────
    if sub == 'last':
        q = _last_quote(channel)
        if q:
            bot.say(_fmt_scored(channel, q))
        else:
            bot.reply("No quotes yet.")
        return

    # ── !quote info <id> ─────────────────────────────────────
    if sub == 'info':
        if not rest or not rest.split()[0].isdigit():
            bot.reply("Usage: !quote info <id>")
            return
        qid = int(rest.split()[0])
        q = _get_by_id(channel, qid)
        if not q:
            bot.reply(f"No quote #{qid} in {channel}.")
            return
        bot.say(
            f"{BOLD}#{q['id']}{RESET} — "
            f"added by {BOLD}{q['added_by']}{RESET} "
            f"on {q['added_at']} UTC"
            f"{_score_tag(channel, qid)}"
        )
        return

    # ── !quote top ───────────────────────────────────────────
    if sub == 'top':
        rows = _top_nicks(channel)
        if not rows:
            bot.reply("No quotes yet.")
            return
        medals = ['🥇', '🥈', '🥉', '4.', '5.']
        parts_out = [
            f"{medals[i]} {row['nick']} ({row['c']})"
            for i, row in enumerate(rows)
        ]
        bot.say(f"Top quoted in {channel}: {' | '.join(parts_out)}")
        return

    # ── !quote random ────────────────────────────────────────
    if sub == 'random':
        q = _random_quote(channel)
        if q:
            bot.say(_fmt_quote(q))
        else:
            bot.reply("No quotes yet.")
        return

    # ── fallback: treat whole arg string as a search ─────────
    results = _search_quotes(channel, args, limit=3)
    if results:
        bot.say(f"Search results for \"{args}\":")
        for row in results:
            bot.say(_fmt_scored(channel, row))
    else:
        bot.reply(
            "Unknown subcommand. Try: add, search, by, del, count, last, info, top, random, up, down, best — or !quote <id>"
        )
