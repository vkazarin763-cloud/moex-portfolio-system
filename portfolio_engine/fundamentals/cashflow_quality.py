"""Research-only cash flow reconciliation. No provider data persisted."""
from decimal import Decimal, InvalidOperation

def number(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        x = Decimal(str(value))
        return x if x.is_finite() else None
    except (InvalidOperation, ValueError):
        return None

def assess(row, *, bank=False, primary=None):
    """Primary must already be independently verified and identity/period matched.
    Currency is the financial reporting currency, not the trading currency.
    A bridge match alone never verifies a source or authorizes promotion.
    """
    if bank:
        return {"status": "bank_model_required", "promotion_allowed": False}
    issues = []
    ocf, capex, fcf = (number(row.get(k)) for k in ("cfo", "capex", "fcf"))
    residual = None
    if None in (ocf, capex, fcf):
        issues.append("missing_cashflow_fields")
    elif capex < 0:
        issues.append("capex_sign_unresolved")
    else:
        residual = ocf - capex
        tolerance = max(Decimal("1"), max(abs(ocf), abs(capex), abs(fcf))*Decimal("0.0001"))
        if abs(residual-fcf) > tolerance:
            issues.append("reported_fcf_definition_unreconciled")
    for key in ("issuer_key", "period_start", "period_end", "reporting_currency", "accounting_basis"):
        if not row.get(key):
            issues.append("missing_"+key)
    if primary is None:
        issues.append("primary_confirmation_missing")
    else:
        keys = ("issuer_key", "period_start", "period_end", "reporting_currency", "accounting_basis")
        if any(not row.get(k) or row.get(k)!=primary.get(k) for k in keys):
            issues.append("primary_metadata_mismatch")
        else:
            for k in ("cfo","capex","fcf"):
                a,b=number(row.get(k)),number(primary.get(k))
                if a is None or b is None or abs(a-b)>max(Decimal("1"),abs(b)*Decimal("0.0001")):
                    issues.append("primary_"+k+"_unreconciled")
    return {"status":"candidate_requires_review" if issues else "reconciled_candidate",
            "issues":issues,"ocf_less_capex":str(residual) if residual is not None else None,
            "promotion_allowed":False}

def selftest():
    assert assess({"cfo":100,"capex":30,"fcf":70})["ocf_less_capex"]=="70"
    assert "reported_fcf_definition_unreconciled" in assess({"cfo":100,"capex":30,"fcf":100})["issues"]
    assert assess({"cfo":100,"capex":-30,"fcf":70})["ocf_less_capex"] is None
    assert assess({},bank=True)["status"]=="bank_model_required"
    assert not assess({"cfo":100,"capex":30,"fcf":70})["promotion_allowed"]
    assert "missing_cashflow_fields" in assess({"cfo":float("nan"),"capex":30,"fcf":70})["issues"]

if __name__=="__main__":
    selftest()
