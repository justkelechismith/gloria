# Gloria

**Gloria makes sure an AI agent knows *which* crypto asset it's talking about before it answers.**

Ask an AI "what's the price of USDS?" and it will answer confidently. But CoinMarketCap lists
several different tokens under that ticker, and the one CMC ranks highest is not the $6.7B
stablecoin people mean. Gloria is an [MCP](https://modelcontextprotocol.io) server that checks the
identity, chain and credibility of every asset on CoinMarketCap data **before** the AI answers. It
gives a clear answer when the evidence supports one, asks a precise question when it doesn't, and
refuses to make up a price for anything CMC doesn't track.

Built for the **Build with CMC API Hackathon (Round 2)**. Track: **AI Agents and Automation**.

---

## The problem, measured on CoinMarketCap's own data

| Finding (CMC data, December 2026) | Number |
|---|---|
| Active tokens that share their ticker with another token | **23.4%** (1,816 of 7,757) |
| Top-100 tokens with look-alikes | **34** |
| Tokens using the ticker `BTC` / `DOGE` / `PEPE` | 9 / 11 / 15 |
| Top-1,000 tokens deployed on more than one chain | **51.4%** (USDC: 96 chains) |
| Shared tickers where an **unverified** market-cap claim beats the real token's verified cap | **56 of 763** |
| Largest such claim: a second "EURC" | **$57.4B claimed** vs Circle's EURC **$440M verified**, on **$458** of daily volume |
| Shared tickers where *every* "active" token has no live market | **158 of 763** |
| Listed tokens with no market data at all (inactive + untracked) | **31,663 of 39,420** |

Details, methods and dates for each finding are in [docs/FINDINGS.md](docs/FINDINGS.md) (18 confirmed discrepancies).

## What it looks like

> **User:** What's the price of USDS?
>
> **Plain lookup:** five tokens come back. The best-ranked one is Sperax USD (rank #2,164, about $0.46M).
>
> **With Gloria:** USDS (Sky) is $0.9997. Market cap $6.7B, 135 trading venues. It's the right token because
> its verified market cap is about 14,000x the next candidate's and it leads on volume and venues. Note: CMC's
> rank points to Sperax USD (#2,164) instead, and Gloria ignored that because it contradicts live data. Look-alikes:
> Sperax USD (ticker `USDs`), TheStandard USD; Stronghold USD and SpiceUSD are **inactive** (no live price).
> *Source: CoinMarketCap, checked 14:15 UTC.*

## What Gloria does

For any **ticker, name or contract address** (optionally on a named chain), Gloria returns one of three decisions:

| Decision | When | What the agent does |
|---|---|---|
| **ANSWER** | One live token clearly dominates on **verified** market cap and is backed by trading activity | Answers, says *why* this token, lists look-alikes and warnings, and gives the data's age |
| **ASK** | Several plausible tokens, none clearly dominant | Asks the user one precise question, with each option's chain, market cap and volume |
| **UNKNOWN** | CMC doesn't track it, or every match is dead | Says so and **never invents a price**. Similar names are shown only as *"not the same asset"* |

It also always shows:
- **Inactive look-alikes:** listed, never hidden, with plain-language reasons ("no price on CMC: no market is reporting trades").
- **Credibility warnings:** unverified (self-reported) market caps, `SUSPICIOUS MARKET CAP` for extreme claims, tokens CMC itself labels `[Fake]`.
- **Chain facts:** the right contract on the asked chain, native gas coins ("ETH on Arbitrum has no token contract"), testnet deployments, and one address reused by different tokens on different chains.
- **Related copies:** bridged and wrapped versions such as USDC.e on Arbitrum, listed as *separate assets*, with ones on the asked chain first.
- **Evidence:** the CMC endpoints called, credits used, and when the data was checked.

## How it decides

1. **Find candidates** in CMC's full token list (active, inactive and untracked: 39,420 tokens) by ticker, exact name or contract address.
2. **Filter by chain** using CMC's per-chain contract lists (the token list records only one "home" chain), with an alias table (`bsc`, `arb`, `op`, `matic`, `avax`...). Ambiguous chain names get a question.
3. **Label** each candidate LIVE or INACTIVE using live quotes: price, 24h volume, listing status.
4. **Rank on verified market cap only.** Self-reported caps are shown but can never decide: the data shows they can be inflated by 130x.
5. **Dominance test:** the leader needs at least 10x the runner-up's verified cap **and** must lead on volume or venues. If nobody has a verified cap, a token can still win, but only with at least 10x the volume **and** at least 2x the venues.
6. Otherwise **ASK**. If nothing is live, **UNKNOWN**.

Every threshold was tuned against **all 763 tickers that CMC shares between tokens**, then re-tested on one recorded snapshot, so rule changes are compared on identical data (see Evaluation).

## Tools exposed to the agent (MCP)

| Tool | Purpose | CMC cost |
|---|---|---|
| `resolve_asset(query, chain?)` | Which asset is meant: ANSWER / ASK / UNKNOWN with evidence | 1 credit (plus 1 on first use of a chain) |
| `compare_wrappers(asset)` | Every token wrapping one tokenized stock: issuer, price, cap, volume, gap vs median, flags | 1 credit |
| `ticker_lookalikes(ticker?)` | How many tokens share a ticker, plus overall collision statistics | 0 credits |

The server also gives the agent instructions: check identity before stating any price, ask on ASK, never invent a price on UNKNOWN, mention look-alikes, and cite CoinMarketCap with the time checked.

**Tokenized stocks:** for Nvidia, CMC lists **9 wrappers**. Two share the ticker `NVDA`, one has no price at all, and the derivatives entry has zero market cap and volume. Prices spread up to 1.05% across wrappers on a weekend. `compare_wrappers` makes this visible. (CMC doesn't return the real stock's price, so wrappers are compared with each other, never with a price Gloria doesn't have.)

## Quick start

**Requirements:** Python 3.10+, a CoinMarketCap API key. The core uses only the standard library; the MCP server needs the `mcp` package.

```bash
pip install -r requirements.txt
```

**Command line (no AI needed):**
```powershell
$env:CMC_API_KEY = "your-key"        # PowerShell. On macOS/Linux: export CMC_API_KEY=your-key
python resolver.py USDS
python resolver.py EURC
python resolver.py USDC --chain arb
python resolver.py 0xFF970A61A04b1cA14834A43f5dE4533eBDDB5CC8
python resolver.py PEPE --json
```

**Claude Desktop:** run the installer in a terminal where `CMC_API_KEY` is set. It backs up your config, adds only the
`gloria` entry, validates the JSON and never prints the key:
```powershell
python scripts/install_claude_config.py
```
Then fully quit Claude Desktop (system tray, Quit) and reopen it.

**Any other MCP client:** add an entry like this to its MCP config:
```json
{
  "mcpServers": {
    "gloria": {
      "command": "python",
      "args": ["/path/to/gloria/mcp_server.py"],
      "env": { "CMC_API_KEY": "your-key" }
    }
  }
}
```

### Remote access over HTTP (no install for the user)

The same three tools can be served at a URL using MCP's streamable-HTTP transport. Any MCP client that supports
remote servers can then connect without installing Python or holding a CMC key.

```powershell
$env:CMC_API_KEY = "<your CMC key>"
$env:GLORIA_ACCESS_TOKEN = "<a long random string you choose>"
python mcp_server.py --http                     # http://127.0.0.1:8000/mcp
```
On a hosting service, use the start command `python mcp_server.py --http --host 0.0.0.0` (the port is read from
`$PORT`) and set the variables in the host's secret settings. Clients connect to `https://<host>/mcp` and send the
token as `Authorization: Bearer <token>`, or as `https://<host>/mcp?token=<token>` if they can't set headers.

A public URL spends the server's CMC credits on every call, so HTTP mode is protected by default:

| Protection | Default | Setting |
|---|---|---|
| Access token required; the server refuses to start without one | on | `GLORIA_ACCESS_TOKEN` (or `--public` to open it deliberately) |
| Requests per minute per client address | 60 | `GLORIA_RATE_PER_MIN` |
| CMC credits all clients may spend per UTC day; after that tools return `ERROR` and the agent is told to state no figures | 10,000 | `GLORIA_DAILY_CREDITS` |
| Request size cap / input length cap | 64 KB / 256 characters | fixed |
| Unauthenticated `GET /health` showing status and credits spent today (never the key or token) | on | n/a |

Stateless mode: no sessions to lose when the host restarts. The daily budget lives in memory and resets on restart.
Claude Desktop's local (stdio) setup is unchanged; `--http` is opt-in.

## Evaluation

`scripts/evaluate.py` runs the resolver on **every ticker shared by 2+ active CMC tokens** (763), records every API response,
and `--replay` re-runs any rule set on that exact snapshot for 0 credits.

| Decision on 763 shared tickers | Market cap incl. self-reported | **Verified market cap only (final)** |
|---|---|---|
| ANSWER: clear winner | 491 (64.4%) | **537 (70.4%)** |
| ASK: genuinely ambiguous | 114 (14.9%) | **68 (8.9%)** |
| UNKNOWN: no live token | 158 (20.7%) | 158 (20.7%) |
| CMC rank disagrees with the chosen token | 47 | **4** |

Both columns use the **same snapshot**. Every one of the 48 tickers that changed from ASK to ANSWER was checked by hand.
For example, EURC now resolves to Circle's EURC instead of being blocked by a $57.4B unverified claim; USD1 to World
Liberty Financial USD; SBET to Sportbet.one, not "[Fake] Sharplink Gaming". The remaining 4 rank disagreements are all
wrapped, staked or bridged tokens that CMC ranks around 7,550 and later (USDS, Lido Staked ETH, BTCB, OKX Wrapped BTC).

Results: [`results/`](results/). Run it yourself:
```powershell
python scripts/evaluate.py            # live, about 763 credits, about 8 minutes
python scripts/evaluate.py --replay   # same rules on the recorded snapshot, 0 credits
```

## Findings at a glance

Every discrepancy below was confirmed with live CMC calls or a full-dataset scan while building Gloria, and each one shaped a rule.
Full methods, numbers and dates are in [docs/FINDINGS.md](docs/FINDINGS.md).

| # | Finding | What Gloria does about it |
|---|---|---|
| D1 | 23.4% of active tokens share a ticker; 34 of the top 100 have look-alikes | Never takes the first match; ranks every candidate |
| D2 | Collisions cross asset classes: `META`, `GME`, `ANT` are crypto tokens *and* tokenized stocks | Labels tokenized real-world assets as such |
| D3 | CMC rank puts wrapped, staked and bridged tokens around #7,550+ (USDS, Lido stETH, BTCB) | Ignores rank, decides on verified live data, flags the disagreement |
| D4 | `USDs` (Sperax) and `USDS` (Sky) differ only by capitalisation | Flags spelling differences people won't notice |
| D5 | The token list records one "home" chain per token | Checks every chain via per-chain contract lists |
| D6 | 31,663 of 39,420 listed tokens are inactive or untracked | Loads them all and labels them, never hides them |
| D7 | In 158 of 763 shared tickers, no "active" token actually trades | Treats "no price / zero volume" as inactive, with reasons |
| D8 | Self-reported market caps are common among look-alikes | Shows them as unverified; they never decide |
| D9 | Nvidia has 9 tokenized wrappers; two share the ticker `NVDA`; one has no price | `compare_wrappers` lays them side by side with flags |
| D10 | An unknown contract returns a misleading `slug` error | Treats address-lookup failures as "not tracked" |
| D11 | 51.4% of the top 1,000 tokens are multi-chain (USDC: 96 chains) | Returns the contract for the chain asked about |
| D12 | 219 chain names, several easy to confuse ("arbitrum" vs Arbitrum Nova) | Alias table with exact matching; asks when a chain name is ambiguous |
| D13 | Native gas coins use the placeholder `0xEeee...EEeE` | Says "native gas coin, no token contract" |
| D14 | 9 contract addresses belong to *different* tokens on different chains | Reports which chain an address is on; asks when it's unclear |
| D15 | A testnet deployment appears in production data | Labels it "no real-money value" |
| D16 | Bridged, wrapped and legacy copies share or mimic tickers (USDC.e, Wrapped SOL, Legacy ICHI) | Lists them as separate assets, same-chain copies first |
| D17 | Bridged USDC.e on many chains is one CMC entry with "home" chain Polygon | Address lookups report the actual chain (e.g. Arbitrum) |
| D18 | An unverified "EURC" claims $57.4B vs the real EURC's verified $440M; 56 of 763 tickers have such claims | Ranks on verified caps only; flags `SUSPICIOUS MARKET CAP` |
| D19 | Gold wrappers mix units: Comtech Gold $121.59 (per gram) vs PAXG $3,764 (per ounce), a fake 3,009% spread | Detects the gram/ounce ratio and excludes it: real spread 0.81% |
| D20 | A zero-volume "TSLA" wrapper shows $1,448.76 while live ones trade at $369 | Flags stale prices: "do not use it" |
| D21 | The RWA endpoint rejects names (`tesla`) and accepts tickers only | Maps names to tickers through CMC's own "(Derivatives)" listings |
| D22 | 65 tokens answer to TRUMP (3 labelled [Fake]); `$PEPE` is a dead token's literal ticker | Reads `$X` as a cashtag; shows 8 dead look-alikes and counts the rest |
| D23 | USDC's contract address is the same on Wemix and Moonriver | Names both chains instead of picking one |
| D24 | 43 active tokens use "$" tickers; 11 clash with plain ones (`$TOAD` vs `TOAD`, `$REI` vs `REI`) | Searches both; asks when neither clearly wins |
| D25 | A silver wrapper has no name, ticker or price; "Silver (Grams)" shows its unit only in its name | Null-safe; reads the unit from the name |

## CMC endpoints used

| Endpoint | Used for |
|---|---|
| `GET /v1/cryptocurrency/map` | Full token list incl. inactive and untracked (0 credits, cached daily) |
| `GET /v2/cryptocurrency/quotes/latest` | Live price, verified and self-reported market cap, volume and venues for all candidates in one call |
| `GET /v2/cryptocurrency/info` | Contract-address lookup and every chain a token is deployed on |
| `GET /v5/real-world-assets/quotes/latest` | Tokenized-stock wrappers, issuers and trading venues |

**Evidence of a real API call:** [`results/api_call_evidence.json`](results/api_call_evidence.json) holds a recorded request
(key redacted) and CMC's full response for `quotes/latest?symbol=USDS`, which returns several different tokens for one ticker.
Regenerate it with `python scripts/api_call_evidence.py`.

**API feedback:** [docs/API_FEEDBACK.md](docs/API_FEEDBACK.md) lists 18 issues, each confirmed with a real call (e.g. a
misleading error for unknown contract addresses, market pairs blocked on the hackathon tier, unguarded self-reported caps),
plus what the API made possible.

## Tests

```powershell
python -m unittest discover -s tests -v
```
50 offline tests built from real cases (USDS look-alikes, the $57.4B unverified EURC, native gas coins, bridged USDC.e on
Arbitrum, Nvidia wrappers, rate-limit retries, and HTTP mode end to end: token, rate limit, credit budget). They use a fake CMC client and spend no credits.

**Stress test:** [docs/STRESS_TEST.md](docs/STRESS_TEST.md) records 17 adversarial live probes (gold, Tesla, SPY, silver, cashtags,
SQL-injection strings, shared addresses, wrong chains, 65-way ticker collisions). It found 11 problems, including one crash.
All 11 are fixed, with a regression test each in `tests/test_stress.py`.

## Project structure

```
gloria/
├── mcp_server.py        MCP server: the three tools and the agent instructions
├── resolver.py          decision engine (ANSWER / ASK / UNKNOWN) and CLI
├── chains.py            chain aliases, native coins, testnets, bridged and wrapped copies
├── rwa.py               tokenized-stock wrapper comparison
├── http_app.py          HTTP mode: access token, rate limit, daily credit budget, /health
├── cmc_client.py        CMC API client (key from env, retries, credit counting)
├── scripts/             evaluate, chain scan, smoke test, API-call evidence, Claude Desktop installer
├── tests/               offline automated tests
├── docs/                FINDINGS.md (data discrepancies), API_FEEDBACK.md, STRESS_TEST.md
└── results/             evaluation reports, chain report, API-call evidence
```

## Limitations

- **Exact matching.** Tickers, exact names and contracts are matched; nicknames ("Sky Dollar") rely on the agent passing the ticker. Gloria says so instead of guessing.
- **CMC is the source of truth.** If CMC's data is wrong or missing (e.g. an unlisted deployment), Gloria reports what CMC has and says when something may simply be unlisted.
- **"Suspicious market cap" is a heuristic** (a claim at least 10x the verified leader's on under 1% of its volume). Dormant but legitimate projects can trigger it, so Gloria never calls anything an impostor. Only CMC's own `[Fake]` label is reported as fake.
- **Tokenized stocks are compared with each other**, because CMC's RWA data doesn't include the underlying stock's price.
- **Local server.** It runs alongside the AI client (stdio). Remote access over HTTP is possible with the same code but not set up here.

## License

MIT. See [LICENSE](LICENSE).
