# 🌿 Weed & Trippy Sessions (weed)

> **Works with [ibot](https://github.com/lord3nd3r/ibot) (recommended) · Sopel-compatible.** Examples use the `$` prefix; ibot's default is `.`. To load these plugins, see the [Quick start](../README.md#-quick-start-with-ibot).

A lighthearted party/sesh plugin for ibot with countdown animations (solo mode) and gift actions (with a target user). It supports 16 substance categories (including the hoss), inline triggers, rotation passing, and `$in` so others can join a countdown and the sesh for the rest of the 20-minute cooldown.

---

## Setup

**No config needed.** Just drop the script in place and it works.

**1. Place the script** in the plugin folder your ibot `[core] extra` points to (`~/.sopel/scripts` here):
```
~/.sopel/scripts/weed.py
```

**Data Persistence:** Bot intoxication states and sobering records are stored in SQLite (`grok_channel_effects` table in `grok.sqlite3`) for seamless cross-plugin integration with `ai-multi.py`. Cooldowns are tracked in memory.

---

## Commands

All commands support an optional target `<nick>` argument. If the target is present in the channel, it sends a gift action. Otherwise, it triggers the channel-wide countdown animation. Target nick arguments take the first word only, ignoring trailing text.

### Substance Commands

| Command | Aliases | Description |
|---------|---------|-------------|
| `$weed` | `$w33d` (1337-speak) | Weed session / gift 🌿 |
| `$bong` | — | Bong rip with water bubbling countdown 🫧 |
| `$joint` | — | Roll up and spark a joint 📜 |
| `$jay` | `$doobie` | Joint aliases 📜 |
| `$spliff` | — | Roll and spark a spliff (weed + tobacco) 🚬 |
| `$keef` | `$kief` | Sprinkle some keef ✨ |
| `$trip` | — | DMT breakthrough experience 👽🌀 |
| `$shrooms` | `$mushrooms` | Mushroom trip 🍄 |
| `$acid` | `$lsd` | Acid trip with fractal visuals 🌈 |
| `$peyote` | `$mescaline` | Peyote vision quest 🌵 |
| `$toke` | — | Pack a bowl and take a toke 🌬️ |
| `$edible` | `$edibles` | Eat or gift a THC-infused snack 🍪 |
| `$dab` | `$dabs` | Heat the banger and take a dab 💎🔥 |
| `$blunt` | — | Roll and spark a slow-burning blunt 🍂 |
| `$vape` | — | Discreet vapor hits 🔌☁️ |
| `$hash` | — | Old-world hash crumble 🟤 |
| `$munchies` | — | Raiding the kitchen for snacks 🍕🍿 |
| `$hoss` | `BotNick pack the hoss [for <nick>]` | "I hit the hoss and the hoss hit back" 🐴 (from End3r's song) |

### Rotation & Help Commands

| Command | Arguments | Description | Example |
|---------|-----------|-------------|---------|
| `$in` | — | Join a channel countdown, or the sesh afterwards for as long as the 20-minute channel cooldown is still running. Each nick joins once. Anyone can then `$in` again to snag the item from whoever holds it, even if they're already in the rotation (including the starter), e.g. `End3r snatches the bowl back from DmD and rips it 🔥`. Only the person currently holding it gets a short notice (`It's already in your hands — pass it with $pass <nick>`). Does not use the 20-minute or 30-second cooldowns. When nothing is lit (or the cooldown has ended), you get a short notice (`Nothing's lit right now`). | `$in` |
| `$pass` | `<nick> [item]` | Take a hit and pass the rotation to someone else (requires target in channel). Passes whatever was last rolled/lit in the channel within the past hour (e.g. after `$blunt` it passes the blunt), or name an item: `joint`, `jay`, `doobie`, `spliff`, `blunt`, `bong`, `toke`/`bowl`, `pipe`, `vape`, `dab`/`dabs`/`dab rig` | `$pass Friend`, `$pass Friend bong` |
| `$sober` | `[nick]` | Sober up the bot in this channel, or splash cold water/coffee on another user | `$sober`, `$sober Glitchy` |
| `$unhigh` | `[nick]` | Alias for `$sober` | `$unhigh` |
| `$weedhelp` | — | PM a complete command reference card to the user | `$weedhelp` |

> **Note:** Serving hot coffee or food to sober up the bot is also available via the bartender plugin (`beer.py`) with `$coffee <botnick>` or `$pizza <botnick>`.

---

## Sesh Modes

### Mode 1: Solo Countdown (No Target)
When you trigger a command **without a target** (or if the target user is offline/not in the channel), it starts a **3-step countdown animation** in a background thread.
* Each step prints a themed, colored message.
* There is a **6-second delay** between each step.
* While the countdown is running, other people can type `$in` to join. Glitchy acknowledges with a short line naming who they got it from (e.g. `Golden1 is in 🔥 (got it from Mike-420)`), picked from several variants so back-to-back joins don't repeat the same wording. Each nick joins only once; whoever joins takes hold of the item. Anyone already in, including the starter, can type `$in` again to snag it back from whoever has it (see below).
* The final line names everyone who joined during the countdown (starter plus anyone who `$in`'d in time), for example `Mike-420, Golden1 and End3r — coughing is just your lungs applauding`. The final line ends with a subtle hint, `(type $in to join)`, for every session type, so the channel knows how to jump in.
* After the final line, `$in` stays available until the 20-minute channel cooldown ends. Late joiners get a fun channel line naming them, the item, and whoever currently holds it (the last person to `$in`, not always the starter), e.g. `Golden1 grabs the joint from End3r and joins the session 🔥`. If DmD joined and took it from End3r, the next joiner jsman gets it from DmD, and so on around the circle. Late-join lines are picked from several variants with no-repeat tracking, so back-to-back `$in` joins don't print the same wording twice in a row. When the cooldown expires, the session closes and `$in` notices `Nothing's lit right now`.
* **Snagging it:** the session tracks who currently holds the item. The starter holds it first, and whoever last used `$in` (a first-time joiner or a snagger) becomes the holder. If anyone who is not the holder types `$in` and they're already in the session (the starter or an earlier joiner), glitchy posts a fun channel line where they snag it and hit it, and they become the holder, e.g. `End3r snatches the bowl back from DmD and rips it 🔥`. The line uses the session's item (`bowl`, `joint`, `blunt`, `dab rig`, `hoss`, `tab`, `shrooms`, etc.) and is picked from several random variants, never repeating the previous snag line in that session. This works during the countdown and after the final line, for as long as the session lasts. Only the current holder typing `$in` gets a notice: `It's already in your hands — pass it with $pass <nick>`. To stop spam, if the holder repeats `$in` within 5 seconds it is silently ignored; snagging is never blocked. Snagging does not start, extend, or use the 20-minute or 30-second cooldowns.

### Mode 2: Gift & Pass (With a Target User)
When you specify a target user who is **active in the channel**, the bot posts a single `/me` action message gifting the target a random item from the chosen substance pool or passing the rotation ($pass).
* **Targeting the Bot (AI Intoxication State)**:
  If you pass or gift an item to the bot itself (e.g. `$pass BotNick` or `$weed BotNick`), the bot takes a hit, passes it back, and enters an **altered AI state in that channel for 1 to 2 hours**:
  - **Weed / Bong / Joint / Blunt / Dabs**: The bot becomes **stoned/baked** (`intensity 1 to 5` if passed repeatedly). Responses in that channel become super chill, philosophical, giggly, with occasional typos, slurring, trailing thoughts (`...`), and munchies.
  - **Shrooms / Acid / LSD / Peyote**: The bot starts **tripping**, seeing patterns and fractals, and sharing cosmic revelations.
  - **Stacking**: Passing to the bot again adds +30 minutes (capped at 3 hours).
  - **Sobering Up**: The effect naturally wears off after 1–2 hours, or anyone can hand the bot coffee with `$coffee BotNick` or `$sober` to sober it up instantly.

---

## Cooldowns

* **Channel Cooldown (Countdown mode)**: **20 minutes** (shared by all users and all countdowns in the channel). `$in` stays available for this whole window and does not start, extend, or consume the cooldown.
* **Per-User Cooldown (Gift & Pass mode)**: **30 seconds** (individual cooldown to prevent spamming gifts). `$in` does not use this cooldown either.
* Cooldowns are tracked by NickServ account (when registered) or nickname.

---

## Inline Triggering
Countdown commands can be triggered **mid-sentence**:
```
<User> man I could really use a $bong right now
<Glitchy> 🫧 3... Filling the water...
<Glitchy> 🧊 2... Adding ice...
<Glitchy> 🔥 1... Lighting the bowl...
<Glitchy> Bong rip incoming — lean back and ride the clouds 🌊💨
```
* Mid-sentence triggers respect the same 20-minute channel cooldown.
* To prevent duplicate triggers, messages starting with a command prefix (`$`) do not trigger inline rules.

### "Pack the hoss"
Addressing the bot in plain English runs the hoss without a `$` command:
```
<User> glitchy pack the hoss          -> hoss countdown (20-minute channel cooldown)
<User> glitchy pack the hoss for Bob  -> /me hands Bob the hoss (30-second per-user cooldown)
```
Verbs `pack`/`load`/`fill`/`light`/`spark`/`hit`/`pass` work, `for me` targets yourself, and the target must be in the channel. Channels only; ai-multi stays out of these lines.

---

## Substance Pools Reference

| Substance | Gift Pool Size | Sample Gifts |
|-----------|---------------|-------------|
| Weed | 30 | joint, bong rip, edible, vape hit, moon rock, rosin press |
| Bong | 10 | ice-catch bong, gravity bong, percolator, beaker |
| Joint | 11 | cross joint, spliff, cone, pinner, kief-dusted |
| Spliff | 8 | Euro-style spliff, Dutch tobacco spliff, hash & tobacco spliff, menthol cone |
| Keef | 8 | bowl topped with keef, keef puck, moonrock, pure keef bowl |
| DMT (trip) | 14 | glass vapor genie, breakthrough, changa joint, ayahuasca brew |
| Shrooms | 14 | golden teachers, penis envy chocolate, blue meanies, lemon tek |
| Acid | 14 | white-on-white, gel tab, blotter art, sugar cube, ten-strip |
| Peyote | 10 | dried button, San Pedro cactus tea, mescaline capsule |
| Toke | 5 | fat bowl of OG Kush, Sour Diesel spoon pipe, Purple Haze pipe |
| Edibles | 14 | canna-brownie, space cake, 100mg gummy worms, space cookie |
| Dab | 10 | live rosin, shatter glob, terp pearl, diamond-and-sauce |
| Blunt | 10 | backwoods, grape Swisher, two-gram torpedo, gold-leaf blunt |
| Vape | 10 | live resin cart, disposable pen, volcano bag |
| Hash | 10 | Nepalese temple ball, Moroccan blonde, Afghani black chunk |
| Munchies | 12 | pepperoni pizza, nacho cheese chips, cold leftovers, ice cream |
| Hoss | 5 | the hoss bong, the big ol' hoss, the hoss packed fat |

---

*Using Sopel instead? This plugin should also work there: put it in `~/.sopel/scripts/` and any config section in `~/.sopel/default.cfg`. See [Using with Sopel](../README.md#-using-with-sopel).*
