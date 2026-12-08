"""
Chain intelligence: turns what a person types ("bsc", "arb", "matic") into CMC's exact
chain names, and labels chain-level oddities found in CMC's data.

Built from measurements (chain_scan.py, top 1,000 tokens, 2026-12-06):
  - CMC uses 219 distinct chain names, several of which a substring match confuses:
    "arbitrum" -> Arbitrum / Arbitrum Nova, "bnb" -> 3 chains, "polygon" -> 3, "avalanche" -> 3.
  - Native gas coins are listed with the placeholder address 0xEeee...EEeE (48 entries:
    ETH, BNB, CRO, DOGE, ...). That isn't a token contract.
  - A testnet deployment ("Robinhood Chain Testnet") appears in production data.
  - 9 contract addresses belong to DIFFERENT tokens on different chains
    (e.g. 0xe3f5...7d is USDC on Moonriver but USDT on Dogechain).
"""

import difflib
import re

NATIVE_PLACEHOLDER = "0x" + "e" * 40

# What people commonly type -> CMC's exact chain name. Curated, and declared as such.
ALIASES = {
    "eth": "Ethereum", "ethereum": "Ethereum", "mainnet": "Ethereum", "erc20": "Ethereum",
    "arb": "Arbitrum", "arbitrum": "Arbitrum", "arbitrum one": "Arbitrum", "arbone": "Arbitrum",
    "arbitrum nova": "Arbitrum Nova", "nova": "Arbitrum Nova",
    "op": "Optimism", "optimism": "Optimism", "op mainnet": "Optimism",
    "base": "Base",
    "bsc": "BNB Smart Chain (BEP20)", "bnb": "BNB Smart Chain (BEP20)",
    "bnb chain": "BNB Smart Chain (BEP20)", "bnb smart chain": "BNB Smart Chain (BEP20)",
    "bep20": "BNB Smart Chain (BEP20)", "binance smart chain": "BNB Smart Chain (BEP20)",
    "bep2": "BNB Beacon Chain (BEP2)", "opbnb": "opBNB",
    "matic": "Polygon", "polygon": "Polygon", "polygon pos": "Polygon", "pos": "Polygon",
    "polygon zkevm": "Polygon zkEVM",
    "avax": "Avalanche C-Chain", "avalanche": "Avalanche C-Chain", "c-chain": "Avalanche C-Chain",
    "sol": "Solana", "solana": "Solana",
    "trx": "Tron20", "tron": "Tron20", "trc20": "Tron20", "trc10": "Tron10",
    "sui": "Sui Network", "apt": "Aptos", "aptos": "Aptos",
    "zksync": "zkSync Era", "zksync era": "zkSync Era",
    "linea": "Linea", "scroll": "Scroll", "blast": "Blast", "mantle": "Mantle",
    "gnosis": "Gnosis Chain", "xdai": "Gnosis Chain", "celo": "Celo", "cronos": "Cronos",
    "ftm": "Fantom", "fantom": "Fantom", "sonic": "Sonic", "ton": "TON", "near": "Near",
    "hyperevm": "HyperEVM", "hyperliquid": "Hyperliquid", "unichain": "Unichain",
    "ink": "Ink", "monad": "Monad", "robinhood": "Robinhood Chain", "robinhood chain": "Robinhood Chain",
    "xrpl": "XRP Ledger", "stellar": "Stellar", "algorand": "Algorand", "cardano": "Cardano",
    "starknet": "Starknet", "kava": "Kava", "moonbeam": "Moonbeam", "world chain": "World Chain Mainnet",
}


def _norm(s):
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def known_chain_names(tokens, deployments=None):
    """Every chain name present in CMC data (token home chains + deployments)."""
    names = {(t.get("platform") or {}).get("name") for t in tokens}
    for deps in (deployments or {}).values():
        for d in deps:
            names.add(d.get("chain"))
    return sorted(n for n in names if n)


def resolve_chain(user_chain, known):
    """Map user input to CMC chain name(s).

    Returns (status, value):
      ("exact", name)       - one CMC chain
      ("ambiguous", [names]) - several CMC chains fit; ask the user
      ("unknown", [similar]) - no chain fits; similar names offered
    """
    q = _norm(user_chain)
    by_norm = {_norm(n): n for n in known}
    if q in ALIASES:
        # Alias targets are CMC's own chain names, valid even if no cached token uses them yet.
        return "exact", ALIASES[q]
    if q in by_norm:
        return "exact", by_norm[q]
    partial = [n for n in known if q and q in _norm(n)]
    if len(partial) == 1:
        return "exact", partial[0]
    if partial:
        return "ambiguous", partial
    similar = difflib.get_close_matches(q, list(by_norm), n=5, cutoff=0.6)
    return "unknown", [by_norm[s] for s in similar]


def deployment_notes(chain_name, contract):
    """Plain-language notes about one chain deployment."""
    notes = []
    if (contract or "").lower() == NATIVE_PLACEHOLDER:
        notes.append(f"native gas coin on {chain_name}: there is no token contract; "
                     "CMC lists the placeholder address 0xEeee...EEeE")
    if "testnet" in (chain_name or "").lower():
        notes.append("TESTNET deployment: test tokens with no real-money value")
    return notes


# ---------------------------------------------------------------- variants

VARIANT_PATTERNS = [
    (re.compile(r"\bbridged\b|\bportal\b|\bwormhole\b|\bbinance-peg\b|\.e\b", re.I), "bridged copy"),
    (re.compile(r"\bwrapped\b", re.I), "wrapped version"),
    (re.compile(r"\blegacy\b|\(old\)|\bv1\b", re.I), "old / legacy version"),
    (re.compile(r"\bmigrated\b", re.I), "migrated token (holders were moved to a new token)"),
]


def variant_kind(name, symbol=""):
    text = f"{name} {symbol}"
    for pat, kind in VARIANT_PATTERNS:
        if pat.search(text):
            return kind
    return None


# Words that describe HOW a copy was made (bridge/issuer names), stripped before comparing.
_COPY_WORDS = {"bridged", "wrapped", "binance-peg", "peg", "pegged", "portal", "wormhole", "legacy",
               "old", "v1", "migrated", "axelar", "vaultbridge", "ton", "multichain", "celer",
               "stargate", "layerzero", "okx", "coinbase", "staked", "on", "by", "the", "token"}


def _core(name):
    """Name without parenthetical chain labels and copy words: 'TON Bridged USDC' -> 'usdc'."""
    text = re.sub(r"\(.*?\)", " ", (name or "").lower())
    words = [w for w in re.split(r"[^a-z0-9.\-]+", text) if w and w not in _COPY_WORDS]
    return " ".join(words)


_VARIANT_INDEX = {"key": None, "rows": []}


def _variant_rows(tokens):
    """Variant-named tokens only (a small subset), computed once per token list."""
    key = (id(tokens), len(tokens))
    if _VARIANT_INDEX["key"] != key:
        rows = []
        for t in tokens:
            kind = variant_kind(t.get("name", ""), t.get("symbol", ""))
            if kind:
                rows.append((t, kind, (t.get("symbol") or "").lower(), _core(t.get("name"))))
        _VARIANT_INDEX.update(key=key, rows=rows)
    return _VARIANT_INDEX["rows"]


def related_variants(answer, tokens, chain=None, exclude_ids=(), limit=8, deployments=None):
    """Likely bridged / wrapped / legacy copies of the answer that carry a DIFFERENT ticker
    (USDC.e, USDbC, axlUSDC, WETH...). Heuristic, so presented as 'likely'.
    A token qualifies when it is variant-named AND, once its copy words and chain labels are
    stripped, what's left is exactly the answer's name or ticker (or a ticker form like 'usdc.e')."""
    base_sym = (answer.get("symbol") or "").lower()
    base_name = (answer.get("name") or "").lower()
    if len(base_sym) < 2:
        return []
    targets = {base_sym, base_name, _core(base_name)}
    sym_forms = {f"{base_sym}.e", f"w{base_sym}", f"cb{base_sym}", f"axl{base_sym}", f"{base_sym}.b"}
    skip = set(exclude_ids) | {answer["id"]}
    out = []
    for t, kind, sym, core in _variant_rows(tokens):
        if t["id"] in skip:
            continue
        if sym == base_sym:
            continue  # same ticker: already covered as a look-alike, not a 'different ticker' copy
        if sym in sym_forms or core in targets:
            home = (t.get("platform") or {}).get("name") or "own blockchain"
            deps = (deployments or {}).get(t["id"], [])
            on_asked = chain and (home == chain or any(d.get("chain") == chain for d in deps))
            n_chains = len({d.get("chain") for d in deps}) or 1
            out.append({"name": t["name"], "symbol": t["symbol"], "id": t["id"], "kind": kind,
                        "listing_status": t.get("listing_status", "active"),
                        "chain": chain if on_asked else home,
                        "also_on_asked_chain": bool(on_asked),
                        "chains_total": n_chains,
                        "_rank": t.get("rank") or 10 ** 9})
    # same chain as asked first, then live before dead, then alphabetical
    # same chain as asked first, then live before dead, then the more established (CMC rank)
    out.sort(key=lambda v: (not v["also_on_asked_chain"], v["listing_status"] != "active",
                            v["_rank"], v["name"]))
    for v in out:
        v.pop("_rank", None)
    return out[:limit]
