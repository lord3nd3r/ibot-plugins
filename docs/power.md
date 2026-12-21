# ⚡ Powers (power)

> **Works with [ibot](https://github.com/lord3nd3r/ibot) (recommended) · Sopel-compatible.** Examples use the `$` prefix; ibot's default is `.`. To load these plugins, see the [Quick start](../README.md#-quick-start-with-ibot).

Each chatter can save up to two canon superpowers. glitchy remembers them and, when someone claims to use an ability or attack (including in a `/me`), checks the claim against that person's saved powers. A match is treated as canon; anything else is called out playfully. Plain chat is not affected. **In a channel you must address glitchy** (see [Using a power in chat](#using-a-power-in-chat)); lines that never name the bot are ignored.

Powers are keyed by NickServ account when the speaker is identified, otherwise by nick. `$power help` replies with a link to this page (in the channel, or in the PM if you asked in a PM).

---

## Setup

**No config needed.**

```
~/.sopel/scripts/power.py
```

Runtime data is stored in `powers.json` in the bot homedir (falling back to the scripts directory). That file is gitignored and should not be committed.

ai-multi includes the relevant powers in its prompt (the speaker, plus any nicks named in the message) only when powers are on in that channel. After you install or edit this plugin, `$reload power` and `$reload ai-multi`.

---

## Commands

| Command | Description |
|---------|-------------|
| `$power` | Show your saved powers |
| `$power add <description>` | Add a power (max 2, 60 characters; control codes are stripped) |
| `$power add <1\|2> <description>` | Set or replace that slot, even if you already have two powers |
| `$power <nick>` | Show someone else's powers |
| `$power show <nick>` | Same as `$power <nick>` |
| `$power list` | List who has powers (people in the channel first; 1–2 IRC lines) |
| `$power remove <n\|description>` | Remove one of yours, by number (`1` or `2`) or by description |
| `$power clear` | Remove all of yours |
| `$power help` | Reply with a link to this guide (aliases: `$power ?`, `$power commands`). Notes if powers are off in the channel. |
| `$power on` / `$power off` | Enable or disable powers in this channel (channel ops and bot admins). Off by default. |
| `$power addfor <nick> <description>` | **Admin:** add a power for someone else (also `$power addfor <nick> <1\|2> <description>`) |
| `$power removefor <nick> <n\|description>` | **Admin:** remove one of theirs |
| `$power clear <nick>` | **Admin:** remove all of theirs |

A single word after `$power` is a nick lookup, not a set — unless it is a reserved word. Reserved: `add`, `remove`, `clear`, `show`, `list`, `help`, `?`, `commands`, `on`, `off`, and the admin forms. To add a power, use `$power add`. If you type `$power fart` and no one named fart is in the channel or the power list, glitchy will say so and suggest `$power add fart`. Adding a third power is refused, with a reminder of how to `$power remove` one first. To overwrite a slot instead, use `$power add 1 <description>` or `$power add 2 <description>` (this works even when both slots are full). A bare `$power add 1` or `$power add 2` is usage help — it does not save `1` or `2` as a power.

Powers are **off by default** in every channel. While a channel is off, `$power add` / `remove` / `show` / `list` and the other management commands reply that powers are off (you can still manage them in PM). `$power help` still replies with this guide and notes if the channel is off. glitchy only treats powers as canon in channels that are on. State is stored in `powers.json` and survives `$reload` / `$rehash`.

---

## Make up a power

Describe it in your own words — anything that fits in 60 characters. Some ideas:

- `$power add fire breath`
- `$power add ice shield`
- `$power add teleport`
- `$power add cast fireball`
- `$power add super fart`
- `$power add 1 Kamehameha` — set or replace slot 1
- `$power add 2 Kikoho` — set or replace slot 2

You can have two. After that, `$power remove 1` (or `$power remove fire breath`) frees a slot.

---

## Using a power in chat

**You have to address glitchy.** Casts only work when the line is clearly aimed at the bot. Plain lines that do not name glitchy are ignored. A `/me` is also ignored unless the action text itself names glitchy. (In a PM to the bot you do not need to tag the nick — the message is already to glitchy.)

The channel must also be `$power on`, and you need a saved power.

These work:

- Start with the nick: `glitchy I cast fire at Golden1`, `glitchy: fireball Pomni`
- Ping the nick: `@glitchy I use ice shield`
- A greeting plus the nick: `hey glitchy I teleport behind Golden1`
- A `/me` that names glitchy in the action text: `* Golden1 casts fart at Pomni, glitchy` or `* SoulCareer casts fireball at glitchy`

These are ignored (glitchy never answers them):

- `i cast fireball at Golden1` — no glitchy
- `* SoulCareer casts fireball at Golden1` — the `/me` does not name glitchy
- Talking *about* the bot rather than *to* it, for example "does glitchy have a fireball?"

Once the line is addressed, glitchy checks the claim against your saved powers. Multi-word names match as a phrase, so `glitchy I attack Phoenix with anal sex` counts if you saved `anal sex`. You can also call a slot by number or ordinal — resolved in code, not guessed — for example `glitchy use my first ability on Pomni`, `glitchy use my 2nd ability on Pomni`, `glitchy use slot 1`, `glitchy use power 2`, `glitchy use my 1st`, or `glitchy use number one`. first/1st/1/one/#1 and second/2nd/2/two/#2 work with ability, power, move, skill, slot, or attack. If that slot is empty, glitchy says slot N is empty. If it matches either of your two powers, it is canon. If it doesn't, glitchy calls it out and plays along. Ordinary chat that isn't claiming a power is left alone even when you tagged the bot. A power cast is narrated from the cast line and the saved powers only: older channel chat, earlier turns with glitchy, and saved profile facts are left out of that prompt, so unrelated earlier topics don't bleed into the result. Ordinary chat still gets the usual context. If you have no power saved, you'll be told to `$power add` one.

- Aimed at another nick (`glitchy I attack Phoenix with anal sex`): glitchy narrates and credits **you** as the caster, as a normal line (`End3r's anal sex slams into Phoenix...`) or a `/me` that starts with a verb (`* glitchy watches End3r's anal sex slam into Phoenix...`). It does not perform your cast itself, and it will not `/me End3r's ...` (that would read as `* glitchy End3r's ...`).
- Aimed at glitchy (`glitchy I hit you with a kamehameha`, or a `/me` that targets the bot): glitchy reacts in first person — takes the hit or retaliates. `you` means the bot, not you.

```
<SoulCareer> $power add cast fireball
<glitchy> Added canon power 1/2: cast fireball
<End3r> $power add super fart
<glitchy> Added canon power 1/2: super fart
<SoulCareer> glitchy I cast fireball at Golden1
<glitchy> SoulCareer's fireball turns Golden1's eyebrows into a memory; Golden1 stop-drop-and-rolls into the snack table
* SoulCareer casts fireball at Golden1 and glitchy
<glitchy> * staggers from SoulCareer's fireball, then flings a spark back
<End3r> glitchy I hit you with super fart
<glitchy> End3r's super fart knocks me clean off my chair and I scramble up grinning
<End3r> glitchy i cast fireball at Golden1
<glitchy> you do not have the fireball spell. pick one of yours, or $power add it
```

---

## `$power list`

In a channel with powers on, `$power list` shows who has powers, preferring nicks currently in the channel, in one or two IRC lines. A long list is cut off with `…and N more`. If nobody has one yet, it says so and points at `$power add`. In a PM it lists everyone who has powers. If the channel is off, it says powers are off.

---

## `$power on` / `$power off`

Only channel operators (op or higher in that channel) and bot admins can toggle this. It is off in every channel until someone turns it on. The setting survives `$reload` and `$rehash`.

```
<End3r> $power on
<glitchy> Powers are ON for #Cyberspace.
<End3r> $power off
<glitchy> Powers are OFF for #Cyberspace.
```

Anyone else gets a polite refusal.

---

## Admin commands

Bot admins can set or clear someone else's powers (in a channel that is on, or in PM):

- `$power addfor Golden1 laser eyes`
- `$power removefor Golden1 1` (or `$power removefor Golden1 laser eyes`)
- `$power clear Golden1`

---

*Using Sopel instead? This plugin should also work there: put it in `~/.sopel/scripts/` and any config section in `~/.sopel/default.cfg`. See [Using with Sopel](../README.md#-using-with-sopel).*
