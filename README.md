# Dock Brawl

**Play it:** https://dock-brawl.obadasemary.workers.dev

AI model dock icons come alive and fight as stick figures, best of three rounds, in a mock macOS dock.

- Pick two fighters from 52 current models and 106 model + reasoning-effort variants (Anthropic, OpenAI, Google, xAI, DeepSeek, Qwen, Moonshot, Mistral, Z.ai, Meta, MiniMax, Tencent, Xiaomi, Thinking Machines, InclusionAI, StepFun, Sapiens AI, Nanbeige, NVIDIA, LG AI Research, Institute of Foundation Models, Reflection, Apodex, Cohere, IBM), listed strongest first in Artificial Analysis's Intelligence Index order. A search box filters the list by model or lab.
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

## Tests

```bash
npm ci
npx playwright install chromium
npm test
```

`npm run test:roster` checks that `public/roster.json` parses, that every model and effort has the fields the page reads, that each score is a number in a sane range with a source URL and date, and that `aaOrder` only names real entries. `npm run test:smoke` serves `public/` on a random port, opens the page in headless Chromium, checks every fighter's derived stats are in range, then fast-forwards three full matches with `ff()`: a fair fight, a rematch, and a new pick in Benchmark mode made through the character-select screen. It fails on any console or page error, or if a non-fight phase lasts more than 8 simulated seconds. It then cycles every language in the selector: each table in `public/i18n` must have every English key with the same placeholders, shouts and bubble lines must fit their size budgets, a match runs with no string falling back to English, and the select screen and settings must not overflow at 375px. Then it plays a match in mobile emulation at 390×844 portrait and 844×390 landscape, rotating the device halfway through: the page must never scroll sideways, the HUD, speed control and dock must stay inside the viewport, and both fighters' bodies must stay on screen through the fight, the K.O. and the match-over screen. Last, it serves the page under the live hostname and checks that the analytics beacon is added once with the right token; any beacon request on the local host fails the test. GitHub Actions runs both on every pull request and on pushes to `main` (`.github/workflows/ci.yml`).

## Languages

English lives in the `STR.en` table in `public/index.html`; every other language is `public/i18n/<code>.json` with the same keys, loaded when chosen in Settings. To add one, copy a JSON file, translate the values (keep `{placeholders}` and brand names), and add `[code, native name]` to `LANGS`. Arabic, Persian, Hebrew and Urdu switch the page to right-to-left; the HUD and the fight stay left-to-right.

## Automatic roster updates

`.github/workflows/roster-update.yml` runs daily (and on demand from the Actions tab). It calls the [Artificial Analysis](https://artificialanalysis.ai/) API through `scripts/roster_update.py`, compares the result with `public/roster.json`, and, when Artificial Analysis lists a model or effort variant the roster lacks, opens or updates one pull request from the `bot/roster-update` branch. Nothing is merged automatically.

- New entries get only the scores the API publishes, each with its source and fetch date. On the free API tier that is the Intelligence Index (`aai`); with a Pro key (`AA_TIER` repository variable set to `pro`) also AA's GPQA Diamond and HLE runs. Every other score stays `null`.
- An effort variant of a model already in the roster is proposed when its effort label is one the page knows (`EFFORT_SPD`). A new model is proposed only if AA gives a release date on or after `newModelsSince` in `scripts/aa-sync.json`, at most `maxNewModels` per run. Rows with an unknown effort label or no release date are listed in the pull request body instead of added.
- Changed AA scores on existing entries are listed in the pull request body, never rewritten. They don't open a pull request on their own.
- A vendor that has no icon in the page's `VENDOR` table falls back to the generic initials tile; the pull request flags it.
- To stop a model from being proposed, add its Artificial Analysis name or id to `ignore` in `scripts/aa-sync.json`.
- The job needs an `AA_API_KEY` secret and skips without one. It uses 1 to 2 of the free tier's 100 daily requests.
- It also needs "Allow GitHub Actions to create and approve pull requests" (Settings → Actions → General). Pull requests opened by the workflow token don't start `pull_request` workflows, so the job dispatches CI on the branch itself, which is why it has `actions: write`.
- While a proposal is open, the job only pushes when the proposal changes, and refreshes the description every run. If anyone else has committed to `bot/roster-update`, it leaves the branch alone. Closing the pull request without adding to `ignore` means it is proposed again on the next run.

Try it locally without a key against the recorded fixture (it writes nothing):

```bash
python3 scripts/roster_update.py --fixture tests/fixtures/aa-free-models.json
```

`npm run test:updater` runs the fixture-based tests for the diff logic.

## Deploy

Hosted on Cloudflare Workers as static assets (config in `wrangler.jsonc`):

```bash
npx wrangler deploy
```

CI also deploys on every push to `main` once the tests pass, but only when the repository has a `CLOUDFLARE_API_TOKEN` secret (with `CLOUDFLARE_ACCOUNT_ID`). Without the token the deploy job skips.

## Notes

Fan parody, not affiliated with any of the companies shown. Logos are trademarks of their owners; the logo paths come from [Simple Icons](https://simpleicons.org) (the OpenAI path from an older release, since it has been removed). xAI, Tencent, Thinking Machines, InclusionAI, StepFun, Sapiens AI, Nanbeige, Institute of Foundation Models, Reflection, Apodex, Cohere and IBM are shown as text tiles.

On the live site only, `public/analytics.js` loads Cloudflare Web Analytics, which counts page views without cookies or any per-visitor identifier.

## License

The code is under the [MIT License](LICENSE). Logos and model names stay with their owners, and benchmark data belongs to its sources, such as [Artificial Analysis](https://artificialanalysis.ai).
