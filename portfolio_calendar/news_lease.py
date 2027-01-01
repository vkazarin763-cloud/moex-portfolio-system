"""Private PostgreSQL adapter for NewsPages. Never loads a service key."""
import time
from contextlib import contextmanager
import re


@contextmanager
def connect(host,password,ca):
    import psycopg
    if not re.fullmatch(r"db\.[a-z0-9]+\.supabase\.co",host) or not ca or not password:
        raise ValueError("invalid connection policy")
    with psycopg.connect(host=host,user="portfolio_news_meter",dbname="postgres",
                         password=password,port=5432,sslmode="verify-full",sslrootcert=ca,
                         connect_timeout=4,autocommit=True,
                         options="-c statement_timeout=1000 -c lock_timeout=500") as db:
        yield db


class Lease:
    def __init__(self,db,slot,proof,worker):
        self.db=db
        self.ids=slot,proof,worker
        self.deadline=0
        self.started=False
        self.failed=False

    def _call(self,op,n=0):
        if op!="429" and (self.failed or time.monotonic()>=self.deadline):
            return False
        try:
            ok=self.db.autocommit and self.db.execute(
                "select portfolio_budget.news(%s,%s,%s,%s,%s)",(op,*self.ids,n)).fetchone()==(True,)
        except Exception:
            ok=False
        if not ok:
            self.failed=True
        return ok

    def acquire(self,method,cap,reserve,deadline):
        if self.started or (method,cap,reserve)!=("NewsService.getNewsHistory",140,20):
            return False
        self.started=True
        self.deadline=deadline
        return self._call("acquire",cap)

    def exclusive(self):
        return self._call("check")

    def reserve(self,n):
        return self._call("page",n)

    def latch(self):
        self.failed=True
        self._call("429")


def permit(slot,receipt,checked_at):
    from hashlib import sha256
    from datetime import timezone
    from news_quota import quota
    limit,left,reset=quota(receipt,checked_at)
    if reset is None:
        raise ValueError("unverified window")
    stamp=lambda t:t.astimezone(timezone.utc).isoformat(timespec="microseconds")
    proof=sha256(f"news/1|{slot}|{stamp(checked_at)}|{limit}|{left}|{stamp(reset)}".encode()).hexdigest()
    return slot,proof,checked_at,reset,limit,left


def attest(db,slot,receipt,checked_at):
    """Only for a trusted supervisor with verified origin and fleet exclusion."""
    if not db.autocommit:
        raise ValueError("requires autocommit")
    db.execute("insert into portfolio_budget.news_permits "
               "(slot,evidence,observed,reset_at,quota,remaining) values (%s,%s,%s,%s,%s,%s)",
               permit(slot,receipt,checked_at))


def reader(db,slot,worker,receipt,checked_at,started,fetch):
    """One lease per worker. Missing reset never reaches the DB or fetch."""
    from news_pages import NewsPages
    proof=permit(slot,receipt,checked_at)[1]
    return NewsPages(receipt,checked_at,started,Lease(db,slot,proof,worker),fetch)
