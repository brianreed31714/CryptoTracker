"""Synthetic pilot accounting tests only. No order interface or persistent balances."""
from decimal import Decimal
from pilot import VERSION, identity, pilot_terms
from packet import packet
import json


def amount(value):
    if type(value) is not Decimal or not value.is_finite() or value <= 0:
        raise ValueError("Positive decimal required")
    return value


def limits(row):
    # Preserve the frozen control limits even when a design asks for more.
    terms = pilot_terms(row)
    if "stop" in terms:
        return terms["stop"], terms["hold"]
    return {"Whale Luna": (5,60),
            "Regime Filtered": (5,45), "Strict Baseline": (6,30)}[row["definition"]["control"]]


class FixtureBooks:
    def __init__(self, seed):
        self.rows = json.loads(packet())["arms"]
        self.cash = {k:amount(seed) for k in self.rows}
        self.positions = {}
        self.events = {k:[] for k in self.rows}
        self.last = {}

    def mark(self, key, decision, quote, *, size, cap, second):
        row = self.rows[key]
        if (decision["version"] != VERSION or decision["definition"] != identity(row)
                or decision["order_allowed"] is not False or quote["fixture"] is not True
                or quote["risk_checked"] is not True or type(second) is not int
                or second <= self.last.get(key,-1) or type(quote["second"]) is not int
                or second != quote["second"] or not quote["mint"] or not quote["id"]):
            raise ValueError("Unverified fixture")
        bid, ask, fee = map(amount,(quote["bid"],quote["ask"],quote["fee"]))
        if bid>ask or fee>=1:
            raise ValueError("Invalid spread or fee")
        stop, hold = limits(row)
        event = "NO_FILL"
        if key in self.positions:
            mint, opened, basis, units = self.positions[key]
            if mint != quote["mint"]:
                raise ValueError("Wrong mint")
            proceeds = units*bid*(1-fee)
            if proceeds <= basis*(100-stop)/100 or second-opened >= 60*hold:
                self.cash[key] += proceeds
                del self.positions[key]
                event = "SIM_CLOSE"
        elif decision["status"] == "SIGNAL":
            if decision["mint"] != quote["mint"] or decision["cycle"] != quote["cycle"]:
                raise ValueError("Unrelated decision")
            if amount(size)>min(amount(cap),self.cash[key]):
                raise ValueError("Excess fixture size")
            self.positions[key] = (quote["mint"],second,size,size*(1-fee)/ask)
            self.cash[key] -= size
            event = "SIM_OPEN"
        elif decision["status"] != "NO_SIGNAL":
            raise ValueError("Missing evaluation")
        self.events[key].append((second,quote["id"],event,self.cash[key]))
        self.last[key] = second
        return event
