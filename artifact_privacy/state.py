"""Single-host offline replica. Trust comes from a separately controlled latest receipt."""
import json
import os
from pathlib import Path
import sqlite3
import stat
import sys
import time
from contextlib import contextmanager

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import gate
from gate import check, digest, canonical, decode

NAME = "private.sqlite"
ZERO = "0"*64
AUX_LIMIT = 2*1024*1024
SCHEMA = """
CREATE TABLE revisions(seq INTEGER PRIMARY KEY CHECK(seq>0), raw BLOB NOT NULL,
    aux BLOB NOT NULL, receipt BLOB NOT NULL, chain TEXT NOT NULL UNIQUE);
CREATE TRIGGER frozen_update BEFORE UPDATE ON revisions BEGIN SELECT RAISE(ABORT,'immutable'); END;
CREATE TRIGGER frozen_delete BEFORE DELETE ON revisions BEGIN SELECT RAISE(ABORT,'immutable'); END;
PRAGMA user_version=1;
"""


def safe(path, directory=False):
    s = path.lstat()
    check(s.st_uid == os.geteuid())
    if directory:
        check(stat.S_ISDIR(s.st_mode) and stat.S_IMODE(s.st_mode) == 0o700)
    else:
        check(stat.S_ISREG(s.st_mode) and stat.S_IMODE(s.st_mode) == 0o600 and s.st_nlink == 1)


def sync_directory(path):
    fd = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


@contextmanager
def database(root, mode):
    root = Path(root)
    check(root.is_absolute() and ".." not in root.parts and root == root.resolve())
    path = root/NAME
    if mode == "create":
        root.mkdir(mode=0o700)
        safe(root, True)
        os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600))
    safe(root, True)
    safe(path)
    for child in root.iterdir():
        check(child.name in (NAME, NAME+"-journal"))
        safe(child)
    if mode != "create":
        check(path.stat().st_size > 0)
    access = "ro" if mode == "ro" else "rw"
    db = sqlite3.connect(path.as_uri()+"?mode="+access, uri=True, isolation_level=None, timeout=5)
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA synchronous=FULL")
        check(db.execute("PRAGMA journal_mode").fetchone()[0] == "delete")
        if mode == "create":
            db.executescript(SCHEMA)
            sync_directory(root)
            sync_directory(root.parent)
        check(db.execute("PRAGMA user_version").fetchone() == (1,))
        check(set(db.execute("SELECT name FROM sqlite_schema WHERE type='trigger'")) ==
              {("frozen_update",), ("frozen_delete",)})
        if access == "ro":
            db.execute("PRAGMA query_only=ON")
        yield db
    finally:
        db.close()  # rollback on any exception before COMMIT


def chain_hash(previous, raw, aux, receipt):
    return digest(canonical(["state/1", previous, digest(raw), digest(aux), digest(receipt)]))


def unpack(trust):
    check(len(trust) <= 4096)
    t = decode(trust)
    check(set(t) == {"schema","head","chain"} and t["schema"] == "state/1")
    h = t["head"]
    check(set(h) == {"schema","seq","sha256","baseline41","status"})
    check(h["schema"] == "head/1" and h["status"] == "committed")
    check(type(h["seq"]) is int and h["seq"] > 0)
    return canonical(h), t["chain"]


def consumers(aux, seq, fills, prior):
    check(len(aux) <= AUX_LIMIT)
    a = decode(aux)
    check(set(a) == {"monitor","cursors","notifications"})
    check(type(a["monitor"]["seq"]) is int and a["monitor"]["seq"] == seq)
    cursors = a["cursors"]
    check(set(cursors) == {"ocr","sync","alerts"})
    for name, value in cursors.items():
        check(type(value) is int and 0 <= value <= seq)
        if prior:
            check(value >= prior["cursors"][name])
    notes = a["notifications"]
    check(type(notes) is dict)
    check(set(notes) == {f["id"] for f in fills})
    for i, f in enumerate(fills):
        status = notes[f["id"]]
        check(status == "baseline" if i<41 else status in ("claimed","ambiguous","failed","confirmed"))
    if prior:
        if notes != prior["notifications"]:
            check(cursors["alerts"] == seq)
        for key, old in prior["notifications"].items():
            check(notes[key] == old or old == "claimed")
    return a


def audit(db, trust, now):
    """Stream the full byte chain against the external head. Never choose an older row."""
    receipt, target = unpack(trust)
    head = decode(receipt)
    chain, previous, last_aux = ZERO, ZERO, None
    count = 0
    for seq,raw,aux,r,saved in db.execute("SELECT * FROM revisions ORDER BY seq"):
        count += 1
        check(seq == count and len(r) <= 2048 and len(raw) <= gate.LIMIT and len(aux) <= AUX_LIMIT)
        expected = dict(head, seq=seq, sha256=digest(raw))
        check(r == canonical(expected))
        chain = chain_hash(chain, raw, aux, r)
        check(chain == saved)
        obj = decode(raw)
        check(obj["seq"] == seq and obj["parent"] == previous)
        previous = expected["sha256"]
        last_aux = aux
    check(count == head["seq"] and chain == target and r == receipt)
    if count == 1:
        report = seed_check(raw, last_aux, head, now)
    else:
        prev = db.execute("SELECT raw FROM revisions WHERE seq=?", (count-1,)).fetchone()[0]
        report = gate.preflight(receipt,prev,raw,now)
    return raw, decode(last_aux), report


def seed_check(raw, aux, head, now):
    obj, at, fills, _, _ = gate.inspect(raw, head["baseline41"])
    check(obj["seq"] == 1 and obj["parent"] == ZERO and len(fills) == 41)
    check(0 <= now-at <= 96*3600)
    consumers(aux, 1, fills, None)
    return None  # seed alone can never be exported


def initialize(root):
    with database(root, "create"):
        pass


def commit(root, trust, raw, aux, now=None, *, previous_trust=None, hook=None):
    receipt, target = unpack(trust)
    head = decode(receipt)
    seq = head["seq"]
    check(len(raw) <= gate.LIMIT and len(aux) <= AUX_LIMIT)
    with database(root, "rw") as db:
        db.execute("BEGIN IMMEDIATE")
        if now is None:
            now = time.time()
        last = db.execute("SELECT seq,chain FROM revisions ORDER BY seq DESC LIMIT 1").fetchone()
        rev, parent = last or (0,ZERO)
        if rev == seq:
            check(db.execute("SELECT raw,aux FROM revisions WHERE seq=?", (seq,)).fetchone() == (raw,aux))
            audit(db,trust,now)
            return  # no new revision or notification
        check(rev+1 == seq and chain_hash(parent,raw,aux,receipt) == target)
        if rev:
            prev, state, _ = audit(db,previous_trust,now)
            gate.preflight(receipt,prev,raw,now)
            fills = gate.inspect(raw,head["baseline41"])[2]
            consumers(aux,seq,fills,state)
        else:
            check(previous_trust is None)
            seed_check(raw,aux,head,now)
        db.execute("INSERT INTO revisions VALUES(?,?,?,?,?)",(seq,raw,aux,receipt,target))
        audit(db,trust,now)
        if hook:
            hook("before")
        db.execute("COMMIT")
        if hook:
            hook("after")


def restore(root, trust, now=None):
    with database(root,"ro") as db:
        db.execute("BEGIN")
        return audit(db,trust,time.time() if now is None else now)


def backup(root, destination, trust):
    # Destination must be absent. Never replace a working database.
    with database(root,"ro") as src:
        src.execute("BEGIN")
        audit(src,trust,time.time())
        with database(destination,"create") as dst:
            src.backup(dst)
            check(dst.execute("PRAGMA integrity_check").fetchall() == [("ok",)])
            audit(dst,trust,time.time())
        sync_directory(Path(destination))
    restore(destination,trust)


def read_fd(fd, limit):
    with os.fdopen(fd,"rb") as stream:
        data = stream.read(limit+1)
        check(0 < len(data) <= limit)
        return data


def main():
    try:
        op,root,*args = sys.argv[1:]
        check(len(args) == int(op=="backup"))
        if op == "init":
            initialize(root)
            return 0
        trust = read_fd(0,4096)
        if op in ("seed","append"):
            check((decode(unpack(trust)[0])["seq"] == 1) == (op == "seed"))
            commit(root,trust,read_fd(3,gate.LIMIT),read_fd(4,AUX_LIMIT),
                   previous_trust=read_fd(5,4096) if op=="append" else None)
        elif op=="backup":
            backup(root,args[0],trust)
        elif op=="export":
            report = restore(root,trust)[2]
            check(report is not None)
            print(json.dumps(report,sort_keys=True))
        else:
            return 2
        return 0
    except Exception:
        print('{"status":"blocked"}')
        return 2


if __name__ == "__main__":
    sys.exit(main())
