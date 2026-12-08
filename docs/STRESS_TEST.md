# Stress test, 2026-12-08

Gloria's live MCP tools were called directly (through Claude, against the live CMC API) with 17 probes
chosen to break it: tokenized assets other than Nvidia, hostile or odd input, and chain and contract edge cases.
Every problem found was fixed in code and locked in with a regression test (`tests/test_stress.py`, 12 tests).

**Result: 17 probes, 11 problems found, 11 fixed.** One was a crash, six gave misleading output, four were noise
or unclear wording. Total cost: about 25 credits.

## Probes and outcomes

| # | Probe | What happened live | Verdict | Fix |
|---|---|---|---|---|
| 1 | `compare_wrappers TSLA` | 10 wrappers, 7 live, 0.23% spread. Hyperliquid's TSLA shows **$1,448.76** (3.9x the rest) with zero volume | Stale price shown with no warning | Flags `stale price ... do not use it` |
| 2 | `compare_wrappers gold` | **Spread 3,009%**. Comtech Gold ($121.59) and VNX Gold ($119.50) are about 1/31.1 of XAUt/PAXG ($3,764) | Misleading: per-gram vs per-ounce pricing (D19) | Detects the gram/troy-ounce ratio, excludes those from the spread. Spread becomes 0.81% |
| 3 | `compare_wrappers MSTR` | 8 wrappers, 0.18% spread, `MSTR` ticker shared 3 ways + Monsterra crypto token | Correct | none |
| 4 | `compare_wrappers SPY` | 9 wrappers incl. an ETF; 0.78% spread | Correct | none |
| 5 | `compare_wrappers treasury` | UNKNOWN, but the message passed on CMC's raw "Missing required parameter" | Confusing | Plain message: CMC searches by ticker |
| 6 | `compare_wrappers tesla` | UNKNOWN, although TSLA has 10 wrappers | Name lookup broken (D21) | Maps names to tickers through CMC's own "`<Name> (Derivatives)`" listings. `tesla` gives TSLA |
| 7 | `compare_wrappers silver` | **Tool crashed** ("Error executing tool") | Crash | Null-safe fields + `_safe` now catches every exception and tells the agent not to state figures |
| 8 | `resolve_asset ""` (empty) | UNKNOWN "no token with ticker ''" | Unclear | `input_error`, no API call made |
| 9 | `resolve_asset "  $pepe  "` | UNKNOWN: matched three *literal* `$PEPE` tickers, all inactive | Wrong: a cashtag means PEPE (D22) | Searches both `$PEPE` and `PEPE`; real PEPE wins on verified cap |
| 10 | `resolve_asset bitcoin` | BTC, 111,954x the runner-up, with "HarryPotterObamaSonic10Inu" (ticker `BITCOIN`) listed as a look-alike | Correct | none |
| 11 | `resolve_asset CAT` | Simon's Cat; 36 candidates, 34 inactive, Caterpillar derivatives labelled | Correct, but very long output | Capped (see #16) |
| 12 | Solana USDC mint address | USDC, chain Solana | Correct | none |
| 13 | SQL injection + emoji + 70-char string | UNKNOWN, no crash, but the whole string was echoed back | Harmless but noisy | Echo capped at 60 characters |
| 14 | `0xe3f5...ad7d` (USDC address shared by Wemix and Moonriver) | Answered with `chain: Wemix`, chosen arbitrarily (a warning was present) | Misleading field (D23) | `chain` now reads "Wemix or Moonriver (same address on each; ask which)" |
| 15 | `USDT` on `trc20`, `ETH` on `base` | Tron contract `TR7N...`; ETH on Base flagged as the native gas coin with placeholder address | Correct | none |
| 16 | `USDC` on `ethereum classic` | UNKNOWN, with "did you mean: **USDC**" | Absurd suggestion | Says USDC exists, lists the chains CMC *does* have it on, warns not to trust an "ETC USDC" |
| 17 | `TRUMP` | OFFICIAL TRUMP, 426x the runner-up; **62 inactive entries** returned in full, 3 CMC-labelled `[Fake]` | Correct answer, too much output for an agent | Shows 8 (fakes first), counts the rest by reason |

## Not yet verified live
The fixes are tested offline on fixtures copied from the live responses above. They still need a live re-run after
Claude Desktop restarts: `silver`, `tesla`, `gold`, `$pepe`, `USDC` on `ethereum classic`.

The cause of the silver crash is an **inference**: the live error gave no traceback. The code had two lines that fail on null
`issuer_name` or null `exchange`, and both are now guarded. If silver still fails after the restart, the new error handler
will name the exception.

## Regression check
A replay of the 763-ticker evaluation on the recorded snapshot (0 credits) showed **no change in any field for 760 tickers**.
The other 3 (`$gold`, `$silver`, `$toad`) are affected on purpose by the cashtag rule and need a live check
(see FINDINGS D24 and evaluation run 4). The replay also caught two side effects of the look-alike cap, both fixed.
