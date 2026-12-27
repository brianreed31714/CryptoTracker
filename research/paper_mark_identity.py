"""Local checks for indicative Solana prices. Never qualifies a liquidation quote."""
import math
import re


_BASE58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def _solana_key(value):
    """Check canonical 32-byte encoding only. This is not on-chain attestation."""
    if type(value) is not str or not 32 <= len(value) <= 44:
        return False
    number = 0
    for char in value:
        digit = _BASE58.find(char)
        if digit < 0:
            return False
        number = number * 58 + digit
    leading = len(value) - len(value.lstrip("1"))
    return leading + (number.bit_length() + 7) // 8 == 32


def _positive_usd(value):
    if type(value) not in (int, float, str):
        return False
    if type(value) is str and not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?", value):
        return False
    try:
        parsed = float(value)
    except (ValueError, OverflowError):
        return False
    return math.isfinite(parsed) and parsed > 0


def indicative_price(mark, mint):
    """Do not accept native-unit prices or infer identity from a lookup key."""
    if type(mark) is not dict or not _solana_key(mint):
        return None
    if (mark.get("mark_status") != "INDICATIVE" or mark.get("chain") != "solana"
            or mark.get("price_unit") != "USD_PER_BASE_TOKEN"
            or mark.get("base_mint") != mint or mark.get("token_address", mint) != mint):
        return None
    quote, pool = mark.get("quote_mint"), mark.get("pair_address")
    if not _solana_key(quote) or not _solana_key(pool) or len({mint,quote,pool}) != 3:
        return None
    price, source = mark.get("price_usd"), mark.get("source_price_usd")
    if not _positive_usd(price) or not _positive_usd(source) or float(price) != float(source):
        return None
    return float(price)


def require_indicative_roster(rows):
    """Recheck the enriched candidate stream before handing it to the paper lab."""
    seen = set()
    for row in rows:
        mint = row.get("token_address") if type(row) is dict else None
        if indicative_price(row, mint) is None or mint in seen:
            raise ValueError("UNAVAILABLE: invalid or duplicate candidate mark")
        seen.add(mint)
