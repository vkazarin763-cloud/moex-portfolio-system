from datetime import datetime,timedelta,timezone
from pathlib import Path
import sys
from unittest import TestCase
from unittest.mock import Mock,patch

sys.path.insert(0,str(Path("pinned").resolve()))
from portfolio_engine.data import finam_current_news as producer
from news_pages import NewsPages,Incomplete


class Pages(TestCase):
    def setUp(self):
        self.now=datetime.now(timezone.utc)
        self.tick=0
        self.lease=Mock()
        self.lease.acquire.return_value=self.lease.exclusive.return_value=self.lease.reserve.return_value=True
        self.row=dict(name="NewsService.getNewsHistory",limit="200",remaining="200")
        self.fetch=Mock(return_value=(200,dict(items=[])))

    def reader(self,**changes):
        def wait(seconds):
            self.tick+=seconds
        return NewsPages(dict(quotas=[dict(self.row,**changes)]),self.now,0,self.lease,self.fetch,
                         clock=lambda:self.tick,sleep=wait)

    def window(self,obj):
        return obj.get_all_news_history(self.now-timedelta(days=1),self.now)

    def build(self,obj):
        with patch.object(producer.FinamReadOnlyClient,"from_env") as factory,patch.object(
            producer.Path,"read_text",return_value='{"research_only":true,"results":[]}'):
            factory.return_value.get_all_news_history.side_effect=obj.get_all_news_history
            return producer.build()

    def test_pinned_build(self):
        obj=self.reader()
        out=self.build(obj)
        self.assertTrue(out["complete"])
        self.assertEqual((obj.status,obj.calls,obj.windows),("pages_only",7,7))
        self.assertEqual(self.lease.reserve.call_count,7)
        self.assertGreater(self.tick,2)

    def test_partial(self):
        self.fetch.side_effect=[(200,{"items":[]}), (429,{})]
        obj=self.reader()
        self.assertFalse(self.build(obj)["complete"])
        self.assertEqual(obj.status,"rate_limited")
        self.lease.latch.assert_called_once()
        with self.assertRaises(Incomplete):
            self.window(obj)
        self.assertEqual(self.fetch.call_count,2)

    def test_exclusion(self):
        self.lease.exclusive.return_value=False
        with self.assertRaises(Incomplete):
            self.window(self.reader())
        self.lease.acquire.return_value=False
        self.assertEqual(self.reader().status,"blocked")
        self.fetch.assert_not_called()

    def test_timeout(self):
        self.fetch.side_effect=TimeoutError("private")
        obj=self.reader()
        for _ in range(2):
            with self.assertRaises(Incomplete):
                self.window(obj)
        self.assertEqual(self.lease.reserve.call_count,1)
        self.fetch.assert_called_once()

    def test_ceiling(self):
        self.assertEqual(self.reader(remaining="159").status,"blocked")
        obj=self.reader(remaining="160")
        self.fetch.side_effect=[(200,dict(items=[],next_cursor=str(i))) for i in range(20)]
        with self.assertRaises(Incomplete):
            self.window(obj)
        self.assertEqual(obj.calls,20)

    def test_stale(self):
        obj=self.reader(reset_time=(self.now+timedelta(seconds=1)).isoformat())
        self.tick=1
        with self.assertRaises(Incomplete):
            self.window(obj)
        self.tick=4
        self.assertEqual(self.reader().status,"blocked")
        self.fetch.assert_not_called()

    def test_repeat_cursor(self):
        self.fetch.return_value=(200,dict(items=[],next_cursor="same"))
        with self.assertRaises(Incomplete):
            self.window(self.reader())
        self.assertEqual(self.fetch.call_count,2)

    def test_all_140(self):
        obj=self.reader(remaining="160")
        self.fetch.side_effect=[(200,dict(items=[],next_cursor=str(i) if i<19 else ""))
                                for day in range(7) for i in range(20)]
        self.assertTrue(self.build(obj)["complete"])
        self.assertEqual((obj.calls,self.lease.reserve.call_count),(140,140))
        with self.assertRaises(Incomplete):
            self.window(obj)
        self.assertEqual(self.fetch.call_count,140)

    def test_lost_lease_between_pages(self):
        def fetch(*args,**kw):
            self.lease.exclusive.return_value=False
            return 200,dict(items=[],next_cursor="continue")
        self.fetch.side_effect=fetch
        self.assertFalse(self.build(self.reader())["complete"])
        self.fetch.assert_called_once()

    def test_conflict(self):
        item=dict(id="7",version="1",source="TEST",symbols=[],published_at=self.now.isoformat())
        self.fetch.return_value=(200,dict(items=[item,dict(item,title="different")]))
        self.assertFalse(self.build(self.reader())["complete"])
