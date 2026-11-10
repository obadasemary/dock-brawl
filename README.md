# Dock Brawl

**Play it:** https://dock-brawl.obadasemary.workers.dev

The Claude and ChatGPT dock icons come alive and fight as stick figures, best of three rounds, in a mock macOS dock.

- 7 moves (jab, cross, uppercut, front kick, roundhouse, sweep, flying kick), a dash, and a special each: Claude's Constitutional Burst and ChatGPT's Token Barrage.
- Block, duck and jump defence, punishes, combos, juggles and knockdowns.
- The other dock icons are weapons: Folder and Music are swung; Mail, Notes, Gear and Trash are thrown. A knocked-loose weapon can be picked up by either fighter.
- Each match randomly assigns one fighter a Defensive style and the other an Aggressive one, so neither side is favoured.
- Speed control: 1×, 2×, 4×, 8× (keys 1–4).

It is a single static page, `public/index.html`, with no build step.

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

Fan parody, not affiliated with Anthropic or OpenAI. The Claude and OpenAI logos are trademarks of their owners; the logo paths come from [Simple Icons](https://simpleicons.org).
