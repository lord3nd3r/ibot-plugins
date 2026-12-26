# 🎯 Weapons / Fire Everything (fire)

> **Works with [ibot](https://github.com/lord3nd3r/ibot) (recommended) · Sopel-compatible.** Examples use the `$` prefix; ibot's default is `.`. To load these plugins, see the [Quick start](../README.md#-quick-start-with-ibot).

bMotion-style weapons for the channel. Pick a target, pick a weapon (or fire **everything**), and watch them take damage, get critted, get obliterated, dodge it, or watch it blow up in your own face.

---

## Setup

**No config needed.**

```
~/.sopel/scripts/fire.py
```

**No data storage.**

---

## Commands

| Command | Aliases | Description |
|---------|---------|-------------|
| `$fire <target>` | | Fire a random weapon at `<target>`. With no target, the shot goes wild and hits the caller. |
| `$fire <weapon> [at\|on] <target>` | | Fire a chosen weapon, e.g. `$fire lasers at Bob`, `$fire the orbital cannon on Bob`, `$fire photon torpedoes Bob`. |
| `$fire everything [at\|on] <target>` | `$fire all ...` | Fire the whole arsenal at once: lasers, torpedoes, nukes, bees, a flying sofa, the kitchen sink and more. Almost always a crit or fatal overkill. |
| `$fire list` | `$fire help`, `$arsenal` | Show the weapon list. |
| `$fireeverything <target>` | `$everything` | Same as `$fire everything <target>`. |
| `$nuke <target>` | | Tactical nuke. |
| `$laser <target>` | `$lasers` | Lasers. |
| `$torpedo <target>` | `$torpedoes`, `$photons` | Photon torpedoes. |
| `$phaser <target>` | `$phasers` | Phasers. |
| `$railgun <target>` | | Railgun. |
| `$missile <target>` | `$missiles`, `$rocket`, `$rockets` | Missiles. |
| `$orbital <target>` | | Orbital ion cannon / space laser. |
| `$blast <target>` | | Random weapon. |

`$shoot` belongs to the hunting game ([hunt.md](hunt.md)), so this plugin does not register it. Plain-English "glitchy shoot Bob" still works (see below).

**Arsenal:** `everything`, `lasers`, `torpedoes` (photon torpedoes), `phasers`, `nuke`, `missiles`/`rockets`, `railgun`, `orbital` (orbital ion cannon, space laser), `cannon`/`bfg`, `bees`, `sharks` (sharks with laser beams), `pigeons` (tactical pigeons), `ducks` (angry ducks), `trebuchet`, `anvil`, `sink` (kitchen sink), `catapult`, `florida`, `meme`, `tactical` (tactical strike).

### Outcomes

Each attack rolls one of:

| Outcome | Chance (normal weapon) | Chance (`everything`) |
|---------|------------------------|------------------------|
| Hit | ~50% | ~5% |
| **CRITICAL HIT** | ~18% | ~35% |
| **FATAL** / overkill (vaporized, fine mist, Shadow Realm, "Respawning in 3... 2... 1...") | ~12% | ~55% |
| MISS (hits something else) | ~13% | ~3% |
| BACKFIRE (blows up in the shooter's face, self-damage) | ~7% | ~2% |

Damage numbers are often joke values like 69, 420, 1,337 or 9,001; crits and kills hit much harder.

- **Shooting yourself** (`$fire me`, `$fire <yournick>`) gets a self-own.
- **Targeting the bot** (`$fire glitchy`) never kills it: shields up, UNO reverse, or a soup-ladle deflection.
- **No target** fires wildly into the ceiling / into the caller's foot, with a usage hint.
- Replies are one line each, a mix of `/me` actions and normal lines.
- **Cooldown:** 8 seconds per user per channel across all of these commands; requests during the cooldown are silently ignored. `$fire list` / `$arsenal` are not rate-limited.

### Plain-English requests

When the AI plugin (`ai-multi.py`) is loaded, lines addressed to the bot run `$fire` too (same as the plain-English bar orders). Questions and ordinary chat are left to the AI.

| You say | Runs |
|---------|------|
| `glitchy fire everything at Bob` / `glitchy fire everything on Bob` / `glitchy fire all weapons at Bob` | `$fire everything Bob` |
| `glitchy fire lasers at Bob` / `glitchy fire photon torpedoes at Bob` / `glitchy fire the orbital cannon at Bob` / `glitchy fire a nuke at Bob` | `$fire <weapon> Bob` |
| `glitchy fire Bob` / `glitchy fire at Bob` / `glitchy open fire on Bob` | `$fire Bob` |
| `glitchy shoot Bob` / `glitchy shoot at Bob` / `glitchy blast Bob` | `$fire Bob` |
| `glitchy shoot Bob with lasers` | `$fire lasers Bob` |
| `glitchy nuke Bob` | `$fire nuke Bob` |
| `glitchy vaporize Bob` / `glitchy obliterate Bob` | `$fire orbital Bob` |
| `glitchy launch missiles at Bob` / `glitchy launch the bees at Bob` | `$fire missiles Bob` / `$fire bees Bob` |
| `fire everything at Bob glitchy` / `hey glitchy, shoot me` / `glitchy can you shoot Bob?` | works too |

Not treated as attacks: `glitchy shoot me a link`, `glitchy shoot me a message`, `glitchy fire up the grill`, `glitchy how do you shoot a basketball?`, `glitchy what is a nuke?`, `glitchy shoot the shit with Bob`. These go to normal AI chat. Turn all plain-English actions off with `nl_actions = off` in `[ai_multi]`, or block this one with `nl_actions_deny = fire`.

---

## Examples

```
<End3r> $fire Bob
<glitchy> ⚡ End3r fires the railgun at Bob! The slug passes through Bob and three walls behind them. 420 dmg.

<End3r> $fire lasers at Bob
<glitchy> 💥 CRITICAL! End3r's lasers hit Bob right in the taint. 9,001 dmg. They'll be walking funny for a week.

<End3r> $fire everything at Bob
<glitchy> 🔥💥☢️☠️ End3r FIRES EVERYTHING at Bob! Lasers, torpedoes, nukes, missiles, railgun, orbital ion cannon, BFG, bees, laser sharks, tactical pigeons, a trebuchet cow, anvils, Florida and the kitchen sink. Bob is vaporized, atomized and sent to the Shadow Realm. FATAL OVERKILL! 420,420 dmg. Respawning in 3... 2... 1...

<Syndus> glitchy nuke End3r
<glitchy> ☢️💀 Tactical nuke delivered. End3r is now a fine radioactive mist. FATAL! 123,456 dmg. Respawning in 3... 2... 1...

<End3r> $nuke glitchy
<glitchy> 🛡️ Shields up! End3r fires tactical nuke at glitchy, but it bounces right back at End3r. UNO REVERSE! 539 dmg to End3r.
```

---

*Using Sopel instead? This plugin should also work there: put it in `~/.sopel/scripts/` and any config section in `~/.sopel/default.cfg`. See [Using with Sopel](../README.md#-using-with-sopel).*
