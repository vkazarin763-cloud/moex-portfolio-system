"""Injectable page reader for the pinned seven-window producer. No live transport."""
from datetime import timedelta
import math
import time

from news_quota import quota

RESERVE=20
CAP=140


class Incomplete(Exception):
    pass


class NewsPages:
    """One instance per usage receipt. Provider I/O and exclusive lease are external."""

    def __init__(self,receipt,checked_at,started,lease,fetch,*,clock=time.monotonic,sleep=time.sleep):
        self.clock,self.sleep=clock,sleep
        self.started=started  # monotonic immediately BEFORE /usage
        self.calls=self.windows=0
        self.status="blocked"
        self.end=None
        self.seen={}
        self.checked_at=checked_at
        self.lease,self.fetch=lease,fetch
        try:
            limit,left,reset=quota(receipt,checked_at)
            age=clock()-started
            if not (checked_at.utcoffset()==timedelta(0) and 0<=age<=3 and left>=CAP+RESERVE):
                return
            self.deadline=started+min(55,(reset-checked_at).total_seconds() if reset else 55)
            self.gap=max(0.35,60/(limit-RESERVE))
            self.next=started
            if lease is None or not math.isfinite(started) or self.deadline<=clock():
                return
            if lease.acquire("NewsService.getNewsHistory",CAP,RESERVE,self.deadline) is True:
                self.status="collecting"
        except Exception:
            self.status="blocked"

    def _check(self):
        if not self.started<=self.clock()<self.deadline or self.lease.exclusive() is not True:
            raise Incomplete

    def _page(self,start,end,cursor):
        self._check()
        if self.calls>=CAP:
            raise Incomplete
        if self.next>self.clock():
            self.sleep(self.next-self.clock())
        self._check()
        if self.clock()<self.next or self.lease.reserve(self.calls+1) is not True:
            raise Incomplete
        self._check()
        self.calls+=1
        self.next=self.clock()+self.gap
        status,page=self.fetch(start,end,page_size=100,cursor=cursor,timeout=min(5,self.deadline-self.clock()))
        if status==429:
            self.status="rate_limited"
            self.lease.latch()
            raise Incomplete
        self._check()
        if status!=200 or type(page["items"]) is not list or len(page["items"])>100:
            raise Incomplete
        return page

    def get_all_news_history(self,start,end,*,max_pages=20,page_size=100):
        if self.status!="collecting":
            raise Incomplete
        try:
            from portfolio_engine.data.finam_news import normalize_news_page,normalize_news_item
            if (max_pages!=20 or page_size!=100 or end-start!=timedelta(days=1)
                    or start.utcoffset()!=timedelta(0) or end.utcoffset()!=timedelta(0)):
                raise Incomplete
            if self.end is None:
                self.end=end
                if not timedelta(0)<=end-self.checked_at<=timedelta(seconds=5):
                    raise Incomplete
            if end!=self.end-timedelta(days=self.windows):
                raise Incomplete
            latest={}
            cursors=set()
            cursor=""
            for _ in range(20):
                page=self._page(start,end,cursor)
                for item in page["items"]:
                    e=normalize_news_item(item)
                    if (not e.deleted and (not e.published_at or e.published_at>self.end)
                            or e.received_at and e.received_at>self.end):
                        raise Incomplete
                    key=(e.source,e.news_id,e.version)
                    if not e.source or self.seen.setdefault(key,e)!=e:
                        raise Incomplete
                events,cursor=normalize_news_page(page)
                for e in events:
                    key=(e.source,e.news_id)
                    if key not in latest or latest[key].version<e.version:
                        latest[key]=e
                if not cursor:
                    self._check()
                    self.windows+=1
                    if self.windows==7:
                        self.status="pages_only"
                    return tuple(latest.values())
                if cursor in cursors:
                    raise Incomplete
                cursors.add(cursor)
            raise Incomplete
        except Exception:
            if self.status!="rate_limited":
                self.status="incomplete"
            raise Incomplete from None
