"""Compare frozen individual and grouped scanner responses. No fetch or activation."""
from math import isfinite

import market_scanner_2 as scanner

from analysis.cryp13.fixture_evidence import digest, require


def _buckets(addresses, rows):
    require(type(rows) is list and rows)
    buckets = {mint:[] for mint in addresses}
    seen = set()
    for pair in rows:
        require(pair["chainId"]=="solana")
        pool = pair["pairAddress"]
        require(type(pool) is str and pool.strip() and pool not in seen)
        seen.add(pool)
        mint = pair["baseToken"]["address"]
        # A pool mentioning another requested token on the quote side
        # cannot be silently attributed to that token as a base observation.
        require(mint in buckets and pair["quoteToken"]["address"] not in buckets)
        usd = pair["liquidity"]["usd"]
        require(type(usd) in (int,float) and isfinite(usd) and usd>=0)
        buckets[mint].append(pair)
    require(all(buckets.values()))
    return buckets


def _selected(pairs):
    selected = scanner.choose_best_pair(pairs)
    require(selected is not None)
    amount = scanner.safe_number(selected["liquidity"]["usd"])
    # The existing max() takes the first tie. A grouped response may
    # arrive in another order, so ties cannot establish stable parity.
    require(sum(scanner.safe_number(p["liquidity"]["usd"])==amount for p in pairs)==1)
    metrics = scanner.calculate_metrics(selected)
    passed = scanner.passes_filters(selected,metrics)
    score = scanner.calculate_score(metrics) if passed else None
    return digest([selected,metrics,passed,score]),passed


def compare_frozen(addresses, individual, grouped):
    """Return counts only. The caller supplies paired captures from the same sample.

    The individual inventory is essential. A response containing one pair
    per mint can still omit a higher-liquidity pool. No fallback requests.
    """
    require(type(addresses) is list and 0<len(addresses)<=scanner.MAX_TOKENS_PER_RUN)
    require(all(type(m) is str and m.strip() for m in addresses))
    require(len(addresses)==len(set(addresses)) and set(individual)==set(addresses))
    chunks = [addresses[i:i+30] for i in range(0,len(addresses),30)]
    require(type(grouped) is list and len(chunks)==len(grouped))
    reference, proposed = [],[]
    changed = 0
    for batch,rows in zip(chunks,grouped):
        buckets = _buckets(batch,rows)
        for mint in batch:
            original = _buckets([mint],individual[mint])[mint]
            candidate = buckets[mint]
            changed += sorted(map(digest,original))!=sorted(map(digest,candidate))
            reference.append(_selected(original))
            proposed.append(_selected(candidate))
    differences = sum(a!=b for a,b in zip(reference,proposed))
    return dict(requested=len(addresses),groups=len(chunks),inventory_changes=changed,
                selected_changes=differences,passed=sum(item[1] for item in proposed),
                sample_equal=not (changed or differences),activation_allowed=False)
