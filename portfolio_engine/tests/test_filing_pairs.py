import copy
from datetime import datetime,timezone,timedelta
from unittest import TestCase
from portfolio_engine.fundamentals.filing_pairs import collect, coverage, prioritize, record_revision, trial_match

NOW=datetime(2026,12,31,tzinfo=timezone.utc)

def env(rows):
    return dict(research_only=True,trading_enabled=False,rows=rows)

def observation(current,prior):
    return dict(page=5,currency="RUB",scale=3,label="row",value=current,prior=prior)


class FilingTests(TestCase):
    def setUp(self):
        self.row=dict(year=2026,months=6,ticker="TEST",issuer="A",identity_candidate=True,
                      ifrs_indicator=True,issues=[],approved=False,eligible=False,pdf_sha256="a"*64,
                      source=dict(url="https://example.org/a.pdf",sha256="b"*64,
                                  retrieved_at="2026-10-25T00:00:00+00:00"),
                      observations=dict(revenue=observation(2000,1000),profit=observation(-200,100)))
        self.h={"A":dict(issuer_key="A",tickers=["TEST"])}
        self.item=dict(key="a",ticker="TEST",status="exact_extraction_match",eligible=False,
                       approved=False,revision=record_revision(self.row),pdf_sha256="a"*64,
                       source_sha256="b"*64,issues=[],mismatched=[],matched=["profit","revenue"])

    def collect(self,row=None,item=None,now=NOW):
        return collect(dict(progress={"a":row or self.row}),env([item or self.item]),self.h,now)

    def revise(self,obs):
        row=dict(self.row,observations=obs)
        return self.collect(row,dict(self.item,revision=record_revision(row),matched=sorted(obs)))

    def test_signed_flow_and_units(self):
        result=self.collect()["A"]
        self.assertTrue(result["source"]["diagnostic_only"])
        self.assertEqual(result["packet"]["facts"][1]["data"]["current"],"-0.200")
        self.assertEqual(result["packet"]["facts"][1]["data"]["unit"],"million RUB")
        pair=self.revise(dict(cfo=observation(-100,-80),ppe=observation(-50,-150)))
        self.assertEqual(pair["A"]["packet"]["facts"][1]["data"]["metric"],"signed_purchases_of_ppe")
        self.assertFalse(self.revise(dict(cfo=observation(10,8),ppe=observation(5,3))))

    def test_scope_and_invalid_input(self):
        for bad in (dict(approved=True),dict(eligible=True),dict(ticker="OTHER"),dict(issues=["OCR"]),
                    dict(matched=["profit"]),dict(revision="wrong"),dict(pdf_sha256="x"*64),
                    dict(status="partial"),dict(source_sha256="z"*64)):
            self.assertFalse(self.collect(item=dict(self.item,**bad)))
        for bad in (dict(page=0),dict(value=True),dict(prior=None),dict(scale=9),dict(currency="USD"),
                    dict(prior=float("inf")),dict(value="NaN")):
            obs=copy.deepcopy(self.row["observations"])
            obs["profit"].update(bad)
            self.assertFalse(self.revise(obs))
        self.assertFalse(self.collect(now=NOW+timedelta(days=60)))
        self.assertFalse(self.collect(now=NOW-timedelta(days=75)))
        self.h["A"]["tickers"]=["OTHER"]
        self.assertFalse(self.collect())

    def test_ambiguity_and_revision(self):
        self.assertFalse(collect(dict(progress={"a":self.row}),env([self.item,self.item]),self.h,NOW))
        self.row["observations"]["profit"]["value"]=333
        self.assertFalse(self.collect())

    def test_latest_without_mixing_periods(self):
        newer=dict(self.row,months=9)
        rows=[self.item,dict(self.item,key="b",revision=record_revision(newer))]
        pair=collect(dict(progress={"a":self.row,"b":newer}),env(rows),self.h,NOW)["A"]
        self.assertEqual(pair["source"]["period_end"],"2026-09-30")

    def test_coverage_cannot_approve_or_invent_author(self):
        queue=env([dict(issuer_key="A",ticker="TEST",execution_allowed=False)])
        data=env([dict(issuer_key="A",tickers=["TEST"],preliminary_metrics=dict(ticker="TEST",reasons=[]))])
        result=coverage(queue,self.collect(),data)
        self.assertEqual(result["counts"],{"awaiting_diagnostic_analysis":1})
        r=result["rows"][0]
        self.assertFalse(r["gate_pass"] or r["execution_allowed"])
        self.assertIn("revenue_up_second_indicator_down",r["filing"]["flags"])
        self.assertIsNone(trial_match(data))
        self.assertEqual(coverage(queue,{},data)["counts"],{"missing_comparable_filing":1})
        data["rows"][0]["analyst"]=dict(issuer_key="A",provider="groq",review={"ticker":"PHOR"})
        data["rows"][0]["tickers"]=["PHOR"]
        self.assertIsNone(trial_match(data))

    def test_rotation(self):
        entries=[(dict(issuer_key=k,comparison_source={"diagnostic_only":True}),{},k) for k in "ABCD"]
        prioritize(entries,{"A","B","C"},{"A":"2026-12-30","B":"2026-12-29"})
        self.assertEqual([x[-1] for x in entries],list("CBAD"))

    def test_follow_up_never_treats_missing_evidence_as_good(self):
        from portfolio_engine.fundamentals.filing_pairs import next_source_check
        def check(**kw):
            return next_source_check([dict(year=2026,months=6,**kw)],NOW.date())
        self.assertEqual(next_source_check([],NOW.date()),"obtain_recent_filing")
        self.assertEqual(check(issues=["OCR requires independent review"]),"review_scanned_statement")
        self.assertEqual(check(issues=["identity"]),"verify_issuer_and_reporting_basis")
        self.assertEqual(check(issues=["no unambiguous rows"]),"review_unmatched_statement_rows")
        self.assertEqual(check(normalized={"profit":42}),"verify_comparable_columns_and_replay")
