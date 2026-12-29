import copy
from datetime import datetime,timedelta,timezone
from hashlib import sha256
from io import BytesIO
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile
from .engine import RULES,signature
from .observe import import_cohort,cohort_summary,observe,decode,calendar_table,expected_bars,observe_external

NOW=datetime(2026,12,28,12,1,tzinfo=timezone.utc)
ASOF=NOW-timedelta(minutes=2)


def iso(t):
    return t.isoformat()


def input_data():
    rows=[dict(ticker="TESTL",direction="LONG",qty=1,opened_at=iso(ASOF-timedelta(hours=1))),
          dict(ticker="TESTS",direction="SHORT",qty=2,opened_at=iso(ASOF-timedelta(hours=1)))]
    paper=dict(research_only=True,trading_enabled=False,status="indicative_paper_pilot",observed_at=iso(ASOF),
               book=dict(positions={r["ticker"]:dict(qty=r["qty"]*(1 if r["direction"]=="LONG" else -1),
                                                     execution_allowed=False,avg=123) for r in rows}))
    journal=dict(research_only=True,trading_enabled=False,open_positions=rows)
    return paper,journal


def zipped(paper=None,journal=None):
    if paper is None:paper,journal=input_data()
    b=BytesIO()
    with ZipFile(b,"w") as z:
        z.writestr("experimental-paper.json",json.dumps(paper))
        z.writestr("experimental-trade-journal.json",json.dumps(journal))
    return b.getvalue()


def receipt(raw):
    return dict(repo="vkazarin763-cloud/moex-portfolio-system",workflow_id=461639256,run_id=1,
                run_attempt=1,head_sha="1"*40,head_branch="main",conclusion="success",artifact_id=2,
                artifact_name="linked-readiness",sha256=sha256(raw).hexdigest(),
                created_at=iso(ASOF+timedelta(seconds=30)))


def cohort():
    raw=zipped();return import_cohort(raw,receipt(raw),iso(ASOF+timedelta(minutes=1)))


def packet(c):
    schedule=[]
    for i in range(50):
        day=NOW.date()-timedelta(days=49-i)
        a=datetime.combine(day,datetime.min.time(),timezone.utc)+timedelta(hours=6)
        b=a+timedelta(hours=12)
        schedule.append(dict(session=i+1,intervals=[[iso(a),iso(b)]]))
    table,s=calendar_table(schedule,NOW)
    frames={}
    for ticker,sign in (("TESTL",1),("TESTS",-1)):
        frames[ticker]={}
        for mode in RULES:
            expected=expected_bars(mode,table,NOW); n=len(expected); bars=[]
            for i,(session,start,end) in enumerate(expected):
                value=10000-sign*(n-1-i)*10
                bars.append(dict(seq=i,session=session,start=iso(start),end=iso(end),known_at=iso(end),
                                 index_end=iso(end),index_known_at=iso(end),open=value-sign,
                                 high=value+2,low=value-2,close=value,index=10000,
                                 volume=2000 if i==n-1 else 1000))
            frames[ticker][mode]=bars
    return dict(schema="swing-bars/1",source_kind="synthetic",source_receipt_sha256="b"*64,
                cohort_sha256=signature(c),at=iso(NOW),calendar=schedule,frames=frames,
                price_unit="kopecks",volume_unit="shares")


class TestWatch(unittest.TestCase):
    def test_import_private_fields_stripped(self):
        c=cohort();s=cohort_summary(c)
        self.assertEqual(s["directions"],{"LONG":1,"SHORT":1})
        self.assertEqual(s["entry_eligible"],0)
        self.assertEqual(set(c["candidates"]["TESTL"]),{"direction","thesis","known_at"})
        self.assertTrue(all(x["thesis"]=="WATCH" for x in c["candidates"].values()))
    def test_digest(self):
        raw=zipped()
        with self.assertRaisesRegex(ValueError,"archive_digest"):
            import_cohort(raw+b"x",receipt(raw),iso(NOW))
    def test_not_main(self):
        raw=zipped();r=receipt(raw);r["head_branch"]="research"
        with self.assertRaisesRegex(ValueError,"receipt_identity"):import_cohort(raw,r,iso(NOW))
    def test_failed_source(self):
        raw=zipped();r=receipt(raw);r["conclusion"]="failure"
        with self.assertRaisesRegex(ValueError,"receipt_identity"):import_cohort(raw,r,iso(NOW))
    def test_scope_and_mismatch(self):
        p,j=input_data();j["open_positions"][1]["direction"]="LONG";raw=zipped(p,j)
        with self.assertRaisesRegex(ValueError,"journal_mismatch"):import_cohort(raw,receipt(raw),iso(NOW))
        p,j=input_data();p["trading_enabled"]=True;raw=zipped(p,j)
        with self.assertRaisesRegex(ValueError,"paper_scope"):import_cohort(raw,receipt(raw),iso(NOW))
    def test_duplicates(self):
        p,j=input_data();j["open_positions"][1]=copy.deepcopy(j["open_positions"][0]);raw=zipped(p,j)
        with self.assertRaisesRegex(ValueError,"identity"):import_cohort(raw,receipt(raw),iso(NOW))
        with self.assertRaisesRegex(ValueError,"duplicate_key"):decode(b'{"x":1,"x":2}')
    def test_future_source(self):
        raw=zipped()
        with self.assertRaisesRegex(ValueError,"source_time"):import_cohort(raw,receipt(raw),iso(ASOF))
    def test_no_promotion(self):
        c=cohort();c["candidates"]["TESTL"]["thesis"]="ACTIVE"
        with self.assertRaisesRegex(ValueError,"cohort_candidate"):cohort_summary(c)
    def test_observe_all_three(self):
        c=cohort();r=observe(c,packet(c))
        self.assertEqual(r["paper_fills"],0);self.assertEqual(r["entry_eligible"],0)
        self.assertTrue(all(v=={"watch_pattern_present":2} for v in r["modes"].values()),r)
    def test_external_not_verified(self):
        c=cohort();p=packet(c);p["source_kind"]="externally_captured"
        r=observe_external(*capture(c,p));self.assertFalse(r["external_provenance_verified"])
        self.assertTrue(all(v=={"structure_valid_external_unverified":2} for v in r["modes"].values()))
    def test_future_availability(self):
        c=cohort();p=packet(c);p["frames"]["TESTL"]["intraday"][-1]["index_known_at"]=iso(NOW+timedelta(seconds=1))
        self.assertEqual(observe(c,p)["modes"]["intraday"]["data_not_available_at_observation"],1)
    def test_open_daily_and_gap(self):
        c=cohort();p=packet(c);p["frames"]["TESTL"]["medium_2_8w"][-1]["end"]=iso(NOW)
        self.assertEqual(observe(c,p)["modes"]["medium_2_8w"]["calendar_or_index_alignment"],1)
        p=packet(c);p["frames"]["TESTL"]["short_1_5"].pop(4)
        self.assertEqual(observe(c,p)["modes"]["short_1_5"]["insufficient_closed_bars"],1)
    def test_retroactive(self):
        c=cohort();p=packet(c);p["at"]=iso(ASOF)
        with self.assertRaisesRegex(ValueError,"retroactive_observation"):observe(c,p)
    def test_stale_cohort(self):
        c=cohort();c["source_observed_at"]=iso(ASOF-timedelta(days=3))
        r=observe(c,packet(c));self.assertTrue(all(v=={"stale_cohort":2} for v in r["modes"].values()))
    def test_unknown_ticker_and_calendar(self):
        c=cohort();p=packet(c);p["frames"]["UNKNOWN"]={}
        with self.assertRaisesRegex(ValueError,"unknown_ticker"):observe(c,p)
        p=packet(c);p["calendar"][1]["session"]=9
        with self.assertRaisesRegex(ValueError,"calendar_gap_or_overlap"):observe(c,p)
    def test_receipt_cohort_binding(self):
        c=cohort();p=packet(c);p["cohort_sha256"]="0"*64
        with self.assertRaisesRegex(ValueError,"packet_scope"):observe(c,p)
    def test_sequence_gap(self):
        c=cohort();p=packet(c);p["frames"]["TESTL"]["intraday"][-1]["seq"]+=1
        self.assertEqual(observe(c,p)["modes"]["intraday"]["sequence_gap"],1)
    def test_units_invalid(self):
        c=cohort();p=packet(c);p["price_unit"]="rubles"
        with self.assertRaisesRegex(ValueError,"packet_units"):observe(c,p)
    def test_cli_no_clobber(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);raw=zipped();(root/"a.zip").write_bytes(raw)
            (root/"receipt.json").write_text(json.dumps(receipt(raw)))
            cmd=[sys.executable,"-B","-m","swing_bot","import-watch","--archive",str(root/"a.zip"),
                 "--receipt",str(root/"receipt.json"),"--captured-at",iso(ASOF+timedelta(minutes=1)),
                 "--output",str(root/"watch.json")]
            out=subprocess.check_output(cmd);self.assertEqual(out,subprocess.check_output(cmd))
            c=decode((root/"watch.json").read_bytes());(root/"packet.json").write_text(json.dumps(packet(c)))
            observed=json.loads(subprocess.check_output([sys.executable,"-B","-m","swing_bot","observe",
                "--cohort",str(root/"watch.json"),"--packet",str(root/"packet.json")]))
            self.assertEqual(observed["entry_eligible"],0)
            (root/"watch.json").write_text("{}")
            self.assertNotEqual(subprocess.run(cmd,capture_output=True).returncode,0)


class AuditWatch(unittest.TestCase):
    def test_float_identity(self):
        raw=zipped()
        with self.assertRaises(ValueError):
            import_cohort(raw,dict(receipt(raw),workflow_id=461639256.0),iso(NOW))

    def test_mixed_clocks(self):
        p,j=input_data()
        j["observed_at"]=iso(NOW)
        raw=zipped(p,j)
        with self.assertRaises(ValueError):
            import_cohort(raw,receipt(raw),iso(NOW))

    def test_conflicting_position(self):
        p,j=input_data()
        p["book"]["positions"]["TESTL"]["direction"]="SHORT"
        raw=zipped(p,j)
        with self.assertRaises(ValueError):
            import_cohort(raw,receipt(raw),iso(NOW))

    def test_negative_sequence(self):
        c=cohort(); p=packet(c)
        for bar in p["frames"]["TESTL"]["intraday"]:
            bar["seq"]-=100
        self.assertIn("sequence_gap",observe(c,p)["modes"]["intraday"])

    def test_overflow(self):
        with self.assertRaises(ValueError):
            decode(b'{"number":1e999}')

    def test_public_replay(self):
        from .__main__ import save_private
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"watch"
            path.write_bytes(b"{}")
            path.chmod(0o644)
            with self.assertRaises(ValueError):
                save_private(path,{})

    def test_unpinned_external(self):
        c=cohort(); p=packet(c)
        p["source_kind"]="externally_captured"
        with self.assertRaises(ValueError):
            observe(c,p)

    def test_capture_substitution(self):
        args=list(capture(cohort()))
        for i in range(4):
            changed=args.copy()
            changed[i]+=b" "
            with self.assertRaises(ValueError):
                observe_external(*changed)
        for field,value in (("provider","OTHER"),("coverage",{}),("available_at",iso(NOW+timedelta(minutes=1)))):
            with self.assertRaises(ValueError):
                observe_external(*capture(cohort(),**{field:value}))

    def test_external_index_alignment_and_time(self):
        c=cohort(); p=packet(c)
        p["frames"]["TESTL"]["intraday"][-1]["index_start"]=iso(NOW)
        p["frames"]["TESTS"]["intraday"][-1]["known_at"]=iso(NOW)
        r=observe_external(*capture(c,p,available_at=iso(NOW-timedelta(seconds=1))))
        self.assertEqual(r["modes"]["intraday"],{"calendar_or_index_alignment":1,
                                                "data_not_available_at_observation":1})
        p["index_unit"]="rubles"
        with self.assertRaises(ValueError):
            observe_external(*capture(c,p))

    def test_open_session_without_complete_hour(self):
        c=cohort(); p=packet(c)
        p["calendar"][-1]["intervals"][0][0]=iso(NOW-timedelta(minutes=10))
        self.assertEqual(observe_external(*capture(c,p))["modes"]["short_1_5"],
                         {"bar_session_mismatch":2})

    def test_shifted_sequence(self):
        c=cohort(); p=packet(c)
        for bar in p["frames"]["TESTL"]["intraday"]:
            bar["seq"]+=1
        self.assertEqual(observe_external(*capture(c,p))["modes"]["intraday"]["sequence_origin"],1)

    def test_external_cli(self):
        with tempfile.TemporaryDirectory() as d:
            *files,pin=capture(cohort())
            cmd=[sys.executable,"-B","-m","swing_bot","observe","--receipt-pin",pin]
            for key,raw in zip(("cohort","packet","calendar","capture-receipt"),files):
                path=Path(d)/key
                path.write_bytes(raw)
                cmd.extend(["--"+key,str(path)])
            output=subprocess.check_output(cmd)
            self.assertNotIn(b"TESTL",output)
            report=json.loads(output)
            self.assertEqual((report["entry_eligible"],report["paper_fills"]),(0,0))
            self.assertFalse(report["external_provenance_verified"])
            path.write_bytes(b"private_marker")
            failed=subprocess.run(cmd,capture_output=True)
            self.assertNotEqual(failed.returncode,0)
            self.assertEqual(failed.stderr+failed.stdout,b"offline_input_or_output_rejected\n")

    def test_limits_and_symlink(self):
        with self.assertRaises(ValueError):
            decode(b" "*16_000_001)
        from .__main__ import save_private
        with tempfile.TemporaryDirectory() as d:
            target=Path(d)/"target"
            link=Path(d)/"link"
            link.symlink_to(target)
            with self.assertRaises(ValueError):
                save_private(link,{})
            self.assertFalse(target.exists())


def capture(c,p=None,**overrides):
    p=packet(c) if p is None else copy.deepcopy(p)
    p.update(schema="swing-bars/2",source_kind="externally_captured")
    p.setdefault("index_unit","index_points_e4")
    del p["source_receipt_sha256"]
    cal=dict(schema="swing-calendar/1",sessions=p.pop("calendar"))
    for modes in p["frames"].values():
        for bars in modes.values():
            for bar in bars:
                bar.setdefault("index_start",bar["start"])
    raw=[json.dumps(obj).encode() for obj in (c,p,cal)]
    r=dict(schema="swing-capture/1",provider="MOEX_ISS",board="TQBR",index="IMOEX",
           calendar_source="MOEX",available_at=iso(NOW),
           coverage={t:{m:len(b) for m,b in modes.items()} for t,modes in p["frames"].items()})
    for name,data in zip(("cohort","bars","calendar"),raw):
        r[name+"_sha256"]=sha256(data).hexdigest()
    r.update(overrides)
    receipt_raw=json.dumps(r).encode()
    return (*raw,receipt_raw,sha256(receipt_raw).hexdigest())


if __name__=="__main__":
    unittest.main()


class CalendarPreflight(unittest.TestCase):
    def test_public_dates_without_intervals(self):
        from .observe import preflight
        for i in range(12):
            day=(datetime(2026,12,30)+timedelta(days=i)).date().isoformat()
            r=preflight(day)
            expected=("unknown" if i==0 else "closed" if i<=4 else
                      "additional" if i in (8,10,11) else "standard")
            self.assertEqual(r["market"],expected)
            self.assertEqual(r["rusfarind"],"not_calculated")
            self.assertIsNone(r["board_intervals"])
            self.assertIsNone(r["economic_session"])
            self.assertFalse(r["trade_enabled"])
            self.assertEqual(r["entry_eligible"],0)
        with self.assertRaises(ValueError):
            preflight("2027-01-11")

    def test_closure_vs_outage(self):
        from .observe import preflight
        self.assertEqual(preflight("2027-01-03","empty")["status"],"CLOSED")
        self.assertEqual(preflight("2027-01-03","present")["reason"],"unexpected_stock_data")
        self.assertEqual(preflight("2027-01-04","empty")["reason"],"coverage_unknown")
        self.assertEqual(preflight("2027-01-04","outage")["reason"],"provider_outage")
        self.assertEqual(preflight("2027-01-04","present","RUSFARIND")["reason"],"wrong_index")

    def test_no_calendar_day_relabel(self):
        from .observe import external_calendar_issue
        self.assertEqual(external_calendar_issue("medium_2_8w",[],NOW,"FINAM"),
                         "finam_calendar_day_unmapped")

    def test_timestamp_precision(self):
        from .observe import capture_time
        with self.assertRaises(ValueError):
            capture_time("2027-01-07T16:00:00.0000001Z")
        self.assertEqual(capture_time("2027-01-07T19:00:00+03:00"),
                         capture_time("2027-01-07T16:00:00Z"))

    def test_cli_extra_and_regular(self):
        for d,bounds in ((7,["09:50","19:00"]),(8,["06:50","23:50"])):
            result=json.loads(subprocess.check_output([sys.executable,"-B","-m","swing_bot",
                "calendar-preflight","--date",f"2027-01-{d:02}","--stock-response","present"]))
            self.assertEqual(result["equity_outer_bounds_msk"],bounds)
            self.assertEqual(result["required_closed_bars"],{"M15":12,"H1":24,"D1":42})
            self.assertEqual(result["status"],"UNKNOWN")
            self.assertEqual(result["api_calls"],0)
            self.assertEqual(result["paper_fills"],0)

    def test_reject_interval_claims_without_bars(self):
        from .observe import external_calendar_issue,capture_time
        # Deliberately invalid claims, never calendar fixtures for market use.
        for date_text,reason in (("2027-01-01","market_closed_conflict"),
                                 ("2027-01-04","outside_equity_envelope"),
                                 ("2027-01-07","additional_index_and_session_unknown")):
            a=capture_time(date_text+"T01:00:00+03:00")
            now=a+timedelta(hours=2)
            table,_=calendar_table([{"session":1,"intervals":[[iso(a),iso(now+timedelta(hours=1))]]}],now,True)
            for mode in ("intraday","short_1_5"):
                self.assertEqual(external_calendar_issue(mode,table,now,"FINAM"),reason)
