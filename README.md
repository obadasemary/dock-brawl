# Dock Brawl

**Play it:** https://dock-brawl.obadasemary.workers.dev

AI model dock icons come alive and fight as stick figures, best of three rounds, in a mock macOS dock.

- Pick two fighters from 23 current models and 70 model + reasoning-effort variants (Anthropic, OpenAI, Google, xAI, DeepSeek, Qwen, Moonshot, Mistral, Z.ai, Meta, MiniMax, Tencent), listed strongest first in Artificial Analysis's Intelligence Index order.
- Two modes. **Fair fight** gives both sides the same HP and damage. **Benchmark mode** derives each fighter's stats from published benchmark scores, so stronger models really are stronger, though upsets still happen.
- 7 moves (jab, cross, uppercut, front kick, roundhouse, sweep, flying kick), a dash, and a special each (a burst or a barrage, depending on the vendor).
- Block, duck and jump defence, punishes, combos, juggles and knockdowns.
- The other dock icons are weapons: Folder and Music are swung; Mail, Notes, Gear and Trash are thrown. A knocked-loose weapon can be picked up by either fighter.
- In Fair fight mode, each match randomly assigns one fighter a Defensive style and the other an Aggressive one, so neither side is favoured.
- Speed control: 1×, 2×, 4×, 8× (keys 1–4).

It is a single static page, `public/index.html`, plus its data file `public/roster.json`, with no build step.

## Benchmark data

`public/roster.json` lists every score with its source URL, access date and the quoted figure. A score that isn't published is `null` and shows as "not published" in the game. Sources are the Artificial Analysis leaderboard (Intelligence Index `aai`, its own GPQA and HLE runs, and all per-effort variants), LMArena (text leaderboard), and the vendors' model cards and launch pages. Artificial Analysis figures and figures taken from a competitor's comparison table are marked `thirdParty`. HLE comes in three kinds, kept separate because they aren't comparable: the vendor's without tools (`hle`), the vendor's with tools (`hleT`), and Artificial Analysis's run (`aaHle`). `aaOrder` is the Artificial Analysis ranking.

`statsFor()` in `index.html` maps scores to stats. Overall power is mostly the Artificial Analysis Intelligence Index, which counts three times. HP comes from overall power, damage from SWE-bench Verified, defence from GPQA Diamond, aggression from LMArena, special-meter gain from HLE. Wherever a benchmark is missing, overall power is used instead. The `BENCH` table holds each benchmark's scaling range and weight.

For headless simulations, open the page and run `duel('gemini-4-carbon@high', 'mistral-large-4@default', 'bench', 200)` in the console.

## Run locally

```bash
python3 -m http.server 8765 -d public
```

Then open http://localhost:8765.

## Deploy

Hosted on Cloudflare Workers as static assets (config in `wrangler.jsonc`):

```bash
npx wrangler deploy
```

## Notes

Fan parody, not affiliated with any of the companies shown. Logos are trademarks of their owners; the logo paths come from [Simple Icons](https://simpleicons.org) (the OpenAI path from an older release, since it has been removed). xAI has no Simple Icons mark, so it gets a text tile.
