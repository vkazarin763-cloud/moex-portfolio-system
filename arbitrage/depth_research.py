"""Contract-count depth research. Never promotes a hypothesis to verified trade depth."""
from collections import Counter
from decimal import Decimal
from arbitrage.depth_reset_shadow_replay import ContractHypothesis
from arbitrage.rest_verify import rest_fingerprint

def inspect_top(symbol, payload, contract_size):
    """Use exact REST top sizes, not the stream's floored diagnostic sizes."""
    if type(contract_size) is not int or contract_size < 1:
        raise ValueError("invalid contract size")
    top = rest_fingerprint(symbol, payload)
    if top is None:
        return {"status": "missing_two_sided"}
    quantities = top[2:]
    if any(not q.is_finite() or q <= 0 for q in quantities):
        raise ValueError("invalid quantity")
    integer = all(q == q.to_integral_value() for q in quantities)
    nonmultiple = sum(q % Decimal(contract_size) != 0 for q in quantities)
    return dict(status="observed", bid_price=str(top[0]), ask_price=str(top[1]),
                raw_bid=str(quantities[0]), raw_ask=str(quantities[1]),
                integer_quantities=integer,
                inconsistent_with_whole_contracts_in_underlying=nonmultiple if integer else None,
                units_verified=False)

class ParallelDepthStudy:
    """Same strict stream; two hypotheses, isolated from the official paper journal."""
    def __init__(self, metadata):
        if metadata.get("trade_enabled") is not False:
            raise ValueError("paper metadata required")
        self.models = {}
        self.raw_counts = {}
        self.required = {}
        for pair, units in metadata["units"].items():
            symbols = metadata["pairs"][pair]
            sizes = [metadata["sizes"][s] for s in symbols]
            if len(symbols)!=2 or len(set(symbols))!=2 or any(not s.endswith("@RTSX") for s in symbols):
                raise ValueError("eligible futures pair required")
            self.models[pair] = {
                "contract_depth_strict_reference": ContractHypothesis(units, sizes),
                "contract_depth_retained_reference": ContractHypothesis(units, sizes, retain_reference=True),
            }
            self.required[pair] = [units//sizes[0]]*2+[units//sizes[1]]*2
            self.raw_counts[pair] = Counter()

    def feed(self, row):
        pair = row["pair"]
        if pair not in self.models:
            return
        if row.get("quantity_verified") is not False or row.get("exchange_freshness_verified") is not False:
            raise ValueError("unexpected evidence semantics")
        d = row["depth"]
        if len(d)!=4 or any(type(q) is not int or q<0 for q in d):
            raise ValueError("invalid depth")
        for model in self.models[pair].values():
            model.feed(row)
        counts = self.raw_counts[pair]
        counts["strict_rows"] += 1
        counts["contract_hypothesis_pass"] += int(all(q>=n for q,n in zip(d,self.required[pair])))
        original = self.models[pair]["contract_depth_strict_reference"].units
        counts["original_depth_pass"] += int(all(q>=original for q in d))

    def result(self):
        return dict(research_only=True, trade_enabled=False, depth_units_verified=False,
                    exchange_freshness_verified=False, cost_model_verified=False,
                    carry_included=False,
                    pairs={p:dict(required_raw_if_contracts=self.required[p],
                        raw_observation_counts=dict(self.raw_counts[p]),
                        hypotheses={name:m.summarized() for name,m in models.items()})
                        for p,models in self.models.items()})
