# MOEX anticipatory paper V1

Run from the repository root with Python 3.11+.

    python3 -m portfolio_engine.paper.anticipatory --output archive.json
    python3 -m portfolio_engine.paper.anticipatory --synthetic --output synthetic.json
    python3 -m unittest discover -s tests -p test_anticipatory.py -v

One frozen experiment per allocation_key. Outputs are exclusive-create snapshots,
never additive legs. Deduplicate copies by allocation_key and reject conflicting
digests. Preserve the original CI artifact and commit for comparison. Hashing
binds records, it cannot prove when an external observation was taken.

Public example uses the PROJECT_STATE summary of paper run 50969052703,
not live marks. Calendar and policy context are manual transcriptions with
review cutoff in UTC. Review source links before use. Estimated dates are
analyst assumptions. Only the February meeting is modeled. No numeric
translation from household inflation expectations to policy moves.
Missing matching consensus, driver, costs and quote force abstention.

Synthetic only: a conditional policy shock in bp vs a same-event consensus
tests one 50 bp NAV tilt funded by cash, with 10% name and 95% gross caps,
5% cash floor after one-way costs, 30 bp cost ceiling and 15 minute quote TTL.
All are test assumptions. No shorting. The event triggers research only.
See test_forward for settle(decision, outcome, reviewed_at), a separate
365-day price-only comparison in NAV bp. No dividends, taxes, financing,
exit costs, or real performance claims. No retrospective scoring of the archive.
