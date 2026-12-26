import copy
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest

from portfolio_engine.fundamentals import forecast_registry as m


def blob(rows=None, key="rows"):
    return json.dumps({"research_only":True,"trading_enabled":False,key:rows or []},
                      ensure_ascii=False).encode()


SOURCE=blob([{"issuer":"INN:1234567890","ticker":"TEST","period":"2026-09-30","historical_revenue":"100"}])
SOURCE_SHA=sha256(SOURCE).hexdigest()
F_AT="2026-12-26T02:50:00+00:00"
A_AT="2028-03-02T10:00:00+00:00"


def forecast(case="base", amount="110", **updates):
    return dict(issuer="INN:1234567890",ticker="TEST",metric="annual_revenue",
                scope="consolidated reported IFRS annual revenue",unit="RUB million",
                period_start="2027-01-01",period_end="2027-12-31",case=case,
                method_id="revenue-scenario",method_version="v1",
                forecast_as_of="2026-12-26",source_observed_at="2026-12-26",
                source_artifact_sha256=SOURCE_SHA,predicted=amount,
                status="explicit_hypothesis_not_forecast", **updates)


def actual_record(**updates):
    f=forecast()
    d={k:f[k] for k in m.ACTUAL_KEY}
    d.update(status="primary_actual_reviewed",actual="115",published_at="2028-03-01",
             observed_at="2028-03-01T22:00:00+00:00",source_document_sha256="b"*64,
             source_url="https://example.invalid/financial-statements",source_locator="p. 7 revenue")
    d.update(updates)
    return d


def package_actual(row):
    source=blob([row])
    rec=dict(row,source_artifact_sha256=sha256(source).hexdigest(),
             source_json_pointer="/rows/0")
    return blob([rec],"actual_records"),source,rec


def seed(rows=None, when=F_AT):
    s=rows if rows is not None else [forecast("downside","100"),forecast(),forecast("upside","120")]
    return m.append_registry(None,forecast=blob(s,"forecast_records"),recorded_at=when,
                             illustrative=True,source_artifacts=[SOURCE])


def add_actual(reg,row,when=A_AT):
    intake,source,_=package_actual(row)
    return m.append_registry(reg,actual=intake,expected_prior_head=reg["head_sha256"],
                             illustrative=True,recorded_at=when,source_artifacts=[source])


class ForecastRegistryTests(unittest.TestCase):
    def test_exact_decimal_does_not_round_to_default_context(self):
        self.assertEqual(m.explicit_decimal("123456789012345678901234567890.1200"),
                         "123456789012345678901234567890.12")
        for bad in [True, float("nan"), 1.1, "1e10", "Infinity"]:
            with self.assertRaises(ValueError):
                m.explicit_decimal(bad)

    def test_prospective_baseline_no_fake_performance(self):
        r=seed()
        self.assertEqual(len(r["events"]),3)
        e=m.evaluate(r,as_of=F_AT)
        self.assertEqual(e["forecast_count"],3)
        self.assertEqual(e["pending_horizon_count"],3)
        self.assertEqual(e["evaluated_hypothesis_count"],0)
        self.assertEqual(e["evaluated_case_groups"],[])
        self.assertIs(e["illustrative"],True)
        self.assertIs(e["trading_enabled"],False)

    def test_explicit_scenarios_not_trading(self):
        f=forecast()
        for status in ("verified", "conditional_only", None):
            bad=dict(f,status=status)
            with self.assertRaisesRegex(ValueError,"promoted"):
                seed([bad])
        with self.assertRaises(ValueError):
            seed([dict(f,case="single")])
        bad=dict(f)
        del bad["status"]
        with self.assertRaises(ValueError):
            seed([bad])

    def test_same_day_source_vs_intraday_future(self):
        r=seed()
        self.assertEqual(r["events"][0]["payload"]["source_observed_at"],"2026-12-26")
        for f in (dict(forecast(),source_observed_at="2026-12-27"),
                  dict(forecast(),source_observed_at="2026-12-26T03:00:00Z"),
                  dict(forecast(),forecast_as_of="2026-12-27",source_observed_at="2026-12-26")):
            with self.assertRaises(ValueError):
                seed([f])

    def test_no_backdated_entry_or_fake_genuine_clock(self):
        with self.assertRaisesRegex(ValueError,"before target"):
            seed(when="2027-01-01T00:00:00Z")
        with self.assertRaisesRegex(ValueError,"illustrative"):
            m.append_registry(None,forecast=blob([forecast()],"forecast_records"),recorded_at=F_AT,
                              source_artifacts=[SOURCE])
        r=seed()
        with self.assertRaisesRegex(ValueError,"before previous"):
            m.append_registry(r,forecast=blob([forecast()],"forecast_records"),expected_prior_head=r["head_sha256"],
                              illustrative=True,recorded_at="2026-12-25T01:00:00Z")

    def test_idempotent_semantic_rerun_after_horizon_and_conflict(self):
        r=seed()
        head=r["head_sha256"]
        before=copy.deepcopy(r)
        p=[forecast("upside","120.00"),forecast("base","110.0"),forecast("downside","100.000")]
        again=m.append_registry(r,forecast=blob(p,"forecast_records"),expected_prior_head=head,
                               illustrative=True,recorded_at=A_AT)
        self.assertEqual(again,r)
        self.assertEqual(r,before)
        with self.assertRaisesRegex(ValueError,"immutable record conflict"):
            m.append_registry(r,forecast=blob([forecast(amount="999")],"forecast_records"),expected_prior_head=head,
                              illustrative=True,recorded_at=A_AT)

    def test_binding_and_duplicate_source_failure(self):
        batch=blob([forecast()],"forecast_records")
        for src in ([],[SOURCE+b" "]):
            with self.assertRaisesRegex(ValueError,"missing exact source"):
                m.append_registry(None,forecast=batch,illustrative=True,recorded_at=F_AT,source_artifacts=src)
        with self.assertRaisesRegex(ValueError,"duplicate record"):
            seed([forecast(),forecast()])

    def test_conditional_driver_metadata_is_frozen(self):
        f=dict(forecast(),parameters={"growth_pct":"4.0"},anchor_fingerprint="e"*64)
        r=seed([f])
        self.assertEqual(r["events"][0]["payload"]["input_metadata"]["parameters"],{"growth_pct":"4.0"})
        bad=dict(f,parameters={"growth_pct":"5.0"})
        with self.assertRaisesRegex(ValueError,"immutable record conflict"):
            m.append_registry(r,forecast=blob([bad],"forecast_records"),expected_prior_head=r["head_sha256"],
                              illustrative=True,recorded_at=A_AT)

    def test_registry_integrity_and_mode(self):
        r=seed()
        bad=copy.deepcopy(r);bad["events"][0]["payload"]["predicted"]="999"
        with self.assertRaisesRegex(ValueError,"chain"):
            m.validate_registry(bad)
        bad=copy.deepcopy(r);bad["illustrative"]=False
        with self.assertRaisesRegex(ValueError,"chain"):
            m.validate_registry(bad)
        with self.assertRaisesRegex(ValueError,"trusted prior"):
            m.append_registry(r,illustrative=True,recorded_at=A_AT)
        with self.assertRaisesRegex(ValueError,"head mismatch"):
            m.append_registry(r,illustrative=True,recorded_at=A_AT,expected_prior_head="f"*64)

    def test_post_period_source_matched_error_and_envelope(self):
        r=seed()
        pending=m.evaluate(r,as_of=A_AT)
        self.assertEqual(pending["pending_actual_count"],3)
        rr=add_actual(r,actual_record())
        e=m.evaluate(rr,as_of=A_AT)
        self.assertEqual(e["evaluated_hypothesis_count"],3)
        self.assertEqual(e["distinct_actual_count"],1)
        self.assertEqual(e["completed_scenario_envelopes"],1)
        self.assertEqual(e["actual_within_scenario_envelopes"],1)
        base=next(x for x in e["evaluated_case_groups"] if x["case"]=="base")
        self.assertEqual(base["signed_bias"],"-5.0000000000")
        self.assertEqual(base["mae"],"5.0000000000")
        self.assertEqual(base["rmse"],"5.0000000000")
        self.assertEqual(base["mape_denominator_count"],1)
        earlier=m.evaluate(rr,as_of=F_AT)
        self.assertEqual(earlier["evaluated_hypothesis_count"],0)
        self.assertEqual(earlier["evaluation_prefix_head_sha256"],r["head_sha256"])

    def test_no_actual_leakage_or_mismatch(self):
        r=seed()
        for bad in [actual_record(published_at="2027-12-31"),
                    actual_record(observed_at="2028-02-28"),
                    actual_record(observed_at="2028-04-01"),
                    actual_record(status="estimated")]:
            with self.assertRaises(ValueError):
                add_actual(r,bad)
        rr=add_actual(r,actual_record(scope="different perimeter"))
        e=m.evaluate(rr,as_of=A_AT)
        self.assertEqual(e["evaluated_hypothesis_count"],0)
        # The source document metadata is not sufficient: the exact source
        # row at the JSON pointer has to match the actual content.
        _,src,rec=package_actual(actual_record())
        with self.assertRaisesRegex(ValueError,"differs from exact"):
            m.append_registry(r,actual=blob([dict(rec,actual="999")],"actual_records"),
                              source_artifacts=[src],expected_prior_head=r["head_sha256"],
                              illustrative=True,recorded_at=A_AT)

    def test_revisions_freeze_original_actual(self):
        r=add_actual(seed(),actual_record())
        later="2028-05-01T10:00:00Z"
        revised=actual_record(actual="125",source_document_sha256="c"*64,
                              published_at="2028-04-25",observed_at="2028-04-26")
        rr=add_actual(r,revised,when=later)
        e=m.evaluate(rr,as_of=later)
        self.assertEqual({x["actual"] for x in e["rows"]},{"115"})
        self.assertEqual({x["later_actual_revisions"] for x in e["rows"]},{1})
        early=m.evaluate(rr,as_of=A_AT)
        self.assertEqual({x["later_actual_revisions"] for x in early["rows"]},{0})

    def test_zero_actual_mape_undefined(self):
        e=m.evaluate(add_actual(seed([forecast()]),actual_record(actual="0")),as_of=A_AT)
        self.assertIsNone(e["evaluated_case_groups"][0]["mape_pct"])
        self.assertEqual(e["evaluated_case_groups"][0]["mape_denominator_count"],0)

    def test_unspecified_scope_withholds_score(self):
        f=forecast()
        del f["scope"]
        r=add_actual(seed([f]),actual_record())
        e=m.evaluate(r,as_of=A_AT)
        self.assertEqual(e["blocked_scope_count"],1)
        self.assertEqual(e["evaluated_hypothesis_count"],0)

    def test_atomic_no_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"registry.json"
            m.atomic_new(p,{"a":"b"})
            with self.assertRaises(ValueError):
                m.atomic_new(p,{"x":"y"})
            self.assertEqual(json.loads(p.read_bytes()),{"a":"b"})


if __name__=="__main__":
    unittest.main()

