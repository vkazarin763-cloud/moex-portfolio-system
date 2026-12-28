"""Private archive reader, returns aggregates only. Original thesis is not entry evidence."""
from io import BytesIO
from collections import Counter
from hashlib import sha256
import json
from zipfile import ZipFile
from .engine import NAME, require, stamp

PIN="f7087d604f09b9e3e5eb7d11cb4e6e906fff7fbf6a8b4cd53f807973d8efc442"
MEMBER="held-thesis-audit.json"


def audit(path):
    raw=path.read_bytes()
    require(sha256(raw).hexdigest()==PIN,"archive_digest")
    with ZipFile(BytesIO(raw)) as z:
        require(z.namelist().count(MEMBER)==1 and z.getinfo(MEMBER).file_size<4_000_000,"archive_member")
        data=json.loads(z.read(MEMBER))
    require(data["research_only"] is True and data["trading_enabled"] is False,"archive_scope")
    observed=stamp(data["paper_observed_at"])
    rows=data["rows"]
    require(len(rows)==41 and len({r["ticker"] for r in rows})==41,"universe")
    for r in rows:
        require(NAME.fullmatch(r["ticker"]) and r["direction"] in ("LONG","SHORT"),"identity")
        require(stamp(r["original_entry_at"])<=observed,"entry_future")
        require(all(r[k] is False for k in ("approved","eligible","execution_allowed","valuation_packet_ready")),"unexpected_approval")
        require(r["thesis_status"]=="requires_independent_review","thesis_scope")
    return dict(schema="swing-audit/1",research_only=True,trade_enabled=False,source_sha256=PIN,
                observed_at=observed.isoformat(),candidates=len(rows),
                directions=dict(Counter(r["direction"] for r in rows)),watch_only=len(rows),
                eligible_for_entry=0,mode_ready={m:0 for m in ("intraday","short_1_5","medium_2_8w")},
                blockers=["independent_thesis_review","fresh_closed_bars_and_quotes",
                          "market_regime_and_session_calendar","corporate_action_reconciliation",
                          "verified_short_borrow_and_costs"])
