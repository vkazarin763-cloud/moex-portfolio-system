from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .signal_filter import MAX_SIGNAL_AGE_HOURS
from .instrument_metadata import describe_instrument, validate_trade_levels
from .provider_identity import content_fingerprint, provider_identity

SCHEMA = """
CREATE TABLE IF NOT EXISTS signals (
 signal_id TEXT PRIMARY KEY, source TEXT NOT NULL, source_url TEXT NOT NULL,
 author TEXT, published_at TEXT, collected_at TEXT NOT NULL, instrument TEXT,
 direction TEXT, horizon TEXT, timeframe TEXT, entry_text TEXT, entry_price REAL,
 stop_price REAL, target_prices TEXT NOT NULL, raw_text TEXT NOT NULL,
 completeness TEXT NOT NULL, parse_notes TEXT NOT NULL,
 system_target_prices TEXT NOT NULL DEFAULT '[]',
 system_target_reference_price REAL, system_target_observed_at TEXT,
 system_target_atr REAL,
 provider_id TEXT, content_fingerprint TEXT
);
CREATE TABLE IF NOT EXISTS price_observations (
 id INTEGER PRIMARY KEY AUTOINCREMENT, instrument TEXT NOT NULL,
 observed_at TEXT NOT NULL, price REAL NOT NULL, source TEXT NOT NULL,
 UNIQUE(instrument, observed_at, source)
);
CREATE TABLE IF NOT EXISTS virtual_trades (
 signal_id TEXT PRIMARY KEY, instrument TEXT NOT NULL, direction TEXT NOT NULL,
 horizon TEXT, opened_at TEXT NOT NULL, entry_price REAL NOT NULL,
 latest_at TEXT NOT NULL, latest_price REAL NOT NULL, gross_return_pct REAL NOT NULL,
 status TEXT NOT NULL DEFAULT 'open', exit_at TEXT, exit_price REAL,
 exit_reason TEXT, remaining_fraction REAL NOT NULL DEFAULT 1.0,
 realized_return_pct REAL NOT NULL DEFAULT 0.0, tp1_hit INTEGER NOT NULL DEFAULT 0,
 tp1_exit_at TEXT, tp1_exit_price REAL,
 FOREIGN KEY(signal_id) REFERENCES signals(signal_id)
);
CREATE TABLE IF NOT EXISTS option_ideas (
 signal_id TEXT PRIMARY KEY, underlying_symbol TEXT NOT NULL, option_type TEXT NOT NULL,
 strike REAL NOT NULL, expiration_date TEXT NOT NULL, action TEXT NOT NULL,
 option_symbol TEXT, resolution_status TEXT NOT NULL DEFAULT 'unresolved',
 FOREIGN KEY(signal_id) REFERENCES signals(signal_id)
);
CREATE TABLE IF NOT EXISTS option_virtual_trades (
 signal_id TEXT PRIMARY KEY, option_symbol TEXT NOT NULL, action TEXT NOT NULL,
 opened_at TEXT NOT NULL, entry_premium REAL NOT NULL, latest_at TEXT NOT NULL,
 latest_premium REAL NOT NULL, gross_return_pct REAL NOT NULL,
 status TEXT NOT NULL DEFAULT 'open', FOREIGN KEY(signal_id) REFERENCES option_ideas(signal_id)
);
CREATE TABLE IF NOT EXISTS option_strategy_ideas (
 strategy_id TEXT PRIMARY KEY, source TEXT NOT NULL, source_url TEXT NOT NULL,
 author TEXT, published_at TEXT, underlying_symbol TEXT, strategy_type TEXT,
 parsed_legs TEXT NOT NULL, parsing_status TEXT NOT NULL, raw_text TEXT NOT NULL,
 collected_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS paper_tracking_exclusions (
 signal_id TEXT PRIMARY KEY, reason TEXT NOT NULL,
 FOREIGN KEY(signal_id) REFERENCES signals(signal_id)
);
CREATE TABLE IF NOT EXISTS signal_observations (
 canonical_signal_id TEXT NOT NULL,
 source TEXT NOT NULL,
 source_url TEXT NOT NULL,
 first_seen_at TEXT NOT NULL,
 last_seen_at TEXT NOT NULL,
 seen_count INTEGER NOT NULL DEFAULT 1,
 author TEXT, provider_id TEXT, content_fingerprint TEXT,
 PRIMARY KEY(canonical_signal_id, source, source_url),
 FOREIGN KEY(canonical_signal_id) REFERENCES signals(signal_id)
);
CREATE TABLE IF NOT EXISTS agent_trade_plans (
 signal_id TEXT PRIMARY KEY, plan_json TEXT NOT NULL, created_at TEXT NOT NULL,
 FOREIGN KEY(signal_id) REFERENCES signals(signal_id)
);
CREATE TABLE IF NOT EXISTS trade_management_state (
 signal_id TEXT PRIMARY KEY, direction TEXT NOT NULL, entry_price REAL NOT NULL,
 initial_stop REAL NOT NULL, current_stop REAL NOT NULL,
 current_target REAL NOT NULL, targets_json TEXT NOT NULL,
 last_bar_at TEXT, updated_at TEXT NOT NULL,
 FOREIGN KEY(signal_id) REFERENCES signals(signal_id)
);
CREATE TABLE IF NOT EXISTS trade_management_history (
 id INTEGER PRIMARY KEY AUTOINCREMENT, signal_id TEXT NOT NULL,
 evaluated_at TEXT NOT NULL, bar_at TEXT NOT NULL, action TEXT NOT NULL,
 close_price REAL, r_multiple REAL, current_stop REAL, proposed_stop REAL,
 current_target REAL, proposed_target REAL, decision_json TEXT NOT NULL,
 UNIQUE(signal_id,bar_at),
 FOREIGN KEY(signal_id) REFERENCES signals(signal_id)
);
CREATE TABLE IF NOT EXISTS trade_management_comparisons (
 signal_id TEXT PRIMARY KEY, evaluated_at TEXT NOT NULL, last_bar_at TEXT NOT NULL,
 baseline_status TEXT NOT NULL, baseline_r REAL NOT NULL,
 adaptive_status TEXT NOT NULL, adaptive_r REAL NOT NULL,
 difference_r REAL NOT NULL, comparison_json TEXT NOT NULL,
 FOREIGN KEY(signal_id) REFERENCES signals(signal_id)
);
"""


def _dt(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def count_independent_sources(db: sqlite3.Connection, signal_id: str) -> int:
    """Count distinct providers while excluding exact cross-provider text copies."""
    current = db.execute(
        """SELECT instrument,direction,horizon,timeframe,published_at
           FROM signals WHERE signal_id=?""", (signal_id,)
    ).fetchone()
    if not current:
        return 0
    instrument, direction, horizon, timeframe, published_at = current
    if not instrument or not direction or not published_at:
        return 0

    candidates = db.execute(
        """SELECT signal_id,source,source_url,author,raw_text,provider_id,content_fingerprint
           FROM signals
           WHERE instrument=? AND direction=? AND published_at IS NOT NULL
             AND (NULLIF(TRIM(horizon),'') IS NULL OR NULLIF(TRIM(?),'') IS NULL
                  OR LOWER(TRIM(horizon))=LOWER(TRIM(?)))
             AND (NULLIF(TRIM(timeframe),'') IS NULL OR NULLIF(TRIM(?),'') IS NULL
                  OR LOWER(TRIM(timeframe))=LOWER(TRIM(?)))
             AND ABS((julianday(published_at)-julianday(?))*1440)<=10""",
        (instrument, direction, horizon, horizon, timeframe, timeframe, published_at),
    ).fetchall()

    provider_fingerprints: dict[str, set[str]] = {}
    for candidate_id, source, source_url, author, raw_text, stored_provider, stored_fp in candidates:
        provider_id = stored_provider or provider_identity(source, source_url, author)
        fingerprint = stored_fp or content_fingerprint(raw_text)
        provider_fingerprints.setdefault(provider_id, set()).add(fingerprint)
        observations = db.execute(
            """SELECT source,source_url,provider_id,content_fingerprint
               FROM signal_observations WHERE canonical_signal_id=?""",
            (candidate_id,),
        ).fetchall()
        for obs_source, obs_url, obs_provider, obs_fp in observations:
            obs_id = obs_provider or provider_identity(
                obs_source, obs_url, author if obs_source == source else None
            )
            provider_fingerprints.setdefault(obs_id, set()).add(obs_fp or fingerprint)

    fingerprint_owners: dict[str, set[str]] = {}
    for provider_id, fingerprints in provider_fingerprints.items():
        for fingerprint in fingerprints:
            fingerprint_owners.setdefault(fingerprint, set()).add(provider_id)

    credited = set()
    for provider_id, fingerprints in provider_fingerprints.items():
        if any(
            len(fingerprint_owners[fingerprint]) == 1
            or provider_id == sorted(fingerprint_owners[fingerprint])[0]
            for fingerprint in fingerprints
        ):
            credited.add(provider_id)
    return len(credited)


def _normalized_signal_text(value: str) -> str:
    value = value.lower()
    value = re.sub(r"https?://\S+", " ", value)
    value = re.sub(r"@[a-z0-9_]+", " ", value)
    # Ignore Telegram preview metadata that changes on every collection.
    value = re.sub(r"(?:👍|🔥|❤|❤️|👏|💬)\s*\d+", " ", value)
    value = re.sub(r"\b\d+\s*(?:views?|просмотр(?:а|ов)?)\b", " ", value)
    value = re.sub(r"\s+\d{1,2}:\d{2}\s*$", " ", value)
    value = re.sub(r"[^\w]+", " ", value, flags=re.UNICODE)
    return " ".join(value.split())

class Ledger:
    def __init__(self, path: str | Path = "data/signals.sqlite3"):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path)
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript(SCHEMA)
        # Additive migrations keep existing paper-trade databases compatible.
        migrations = {
            "signals": {
                "system_target_prices": "TEXT NOT NULL DEFAULT '[]'",
                "system_target_reference_price": "REAL",
                "system_target_observed_at": "TEXT",
                "system_target_atr": "REAL",
                "provider_id": "TEXT",
                "content_fingerprint": "TEXT",
            },
            "signal_observations": {
                "author": "TEXT",
                "provider_id": "TEXT",
                "content_fingerprint": "TEXT",
            },
            "virtual_trades": {
                "remaining_fraction": "REAL NOT NULL DEFAULT 1.0",
                "realized_return_pct": "REAL NOT NULL DEFAULT 0.0",
                "tp1_hit": "INTEGER NOT NULL DEFAULT 0",
                "tp1_exit_at": "TEXT",
                "tp1_exit_price": "REAL",
            },
        }
        for table, columns in migrations.items():
            present = {
                row[1] for row in self.db.execute(f"PRAGMA table_info({table})").fetchall()
            }
            for column, definition in columns.items():
                if column not in present:
                    self.db.execute(
                        f"ALTER TABLE {table} ADD COLUMN {column} {definition}"
                    )
        # Backfill identity metadata for existing databases without changing trade data.
        signal_rows = self.db.execute(
            "SELECT signal_id,source,source_url,author,raw_text FROM signals"
        ).fetchall()
        for signal_id, source, source_url, author, raw_text in signal_rows:
            self.db.execute(
                """UPDATE signals SET provider_id=?,content_fingerprint=?
                   WHERE signal_id=? AND (provider_id IS NULL OR content_fingerprint IS NULL)""",
                (provider_identity(source, source_url, author),
                 content_fingerprint(raw_text), signal_id),
            )
        observation_rows = self.db.execute(
            """SELECT o.canonical_signal_id,o.source,o.source_url,
                      s.source,s.source_url,s.author,s.raw_text
               FROM signal_observations o JOIN signals s
                 ON s.signal_id=o.canonical_signal_id"""
        ).fetchall()
        for canonical_id, source, source_url, canonical_source, canonical_url, author, raw_text in observation_rows:
            observation_author = author if source == canonical_source and source_url == canonical_url else None
            self.db.execute(
                """UPDATE signal_observations SET author=COALESCE(NULLIF(author,''),?),
                       provider_id=COALESCE(provider_id,?),
                       content_fingerprint=COALESCE(content_fingerprint,?)
                   WHERE canonical_signal_id=? AND source=? AND source_url=?""",
                (observation_author, provider_identity(source, source_url, observation_author),
                 content_fingerprint(raw_text), canonical_id, source, source_url),
            )
        self.db.commit()

    def _record_signal_observation(self, canonical_id: str, signal: dict[str, Any]) -> dict[str, Any]:
        source = str(signal.get("source") or "unknown")
        source_url = str(signal.get("source_url") or "")
        author = signal.get("author")
        provider_id = provider_identity(source, source_url, author)
        fingerprint = content_fingerprint(signal.get("raw_text"))
        now = str(signal.get("collected_at") or datetime.now(timezone.utc).isoformat())
        prior = self.db.execute(
            "SELECT 1 FROM signal_observations WHERE canonical_signal_id=? AND source=? AND source_url=?",
            (canonical_id, source, source_url),
        ).fetchone()
        self.db.execute(
            """INSERT INTO signal_observations
               (canonical_signal_id,source,source_url,first_seen_at,last_seen_at,
                seen_count,author,provider_id,content_fingerprint)
               VALUES(?,?,?,?,?,1,?,?,?)
               ON CONFLICT(canonical_signal_id,source,source_url) DO UPDATE SET
                 last_seen_at=excluded.last_seen_at,
                 seen_count=signal_observations.seen_count+1,
                 author=COALESCE(NULLIF(excluded.author,''),signal_observations.author),
                 provider_id=excluded.provider_id,
                 content_fingerprint=excluded.content_fingerprint""",
            (canonical_id, source, source_url, now, now, author, provider_id, fingerprint),
        )
        self.db.commit()
        independent = count_independent_sources(self.db, canonical_id)
        return {
            "canonical_signal_id": canonical_id,
            "observation_repeat": bool(prior),
            "distinct_sources": independent,
            "distinct_providers": independent,
            "cross_source_confirmed": independent > 1,
        }

    def save_signal(self, signal: dict[str, Any]) -> dict[str, Any]:
        fields = ["signal_id","source","source_url","author","published_at","collected_at",
                  "instrument","direction","horizon","timeframe","entry_text","entry_price",
                  "stop_price","target_prices","raw_text","completeness","parse_notes",
                  "provider_id","content_fingerprint"]
        values = [signal.get(k) for k in fields]
        values[17] = values[17] or provider_identity(
            signal.get("source"), signal.get("source_url"), signal.get("author")
        )
        values[18] = values[18] or content_fingerprint(signal.get("raw_text"))
        published_at = signal.get("published_at")
        raw_text = signal.get("raw_text") or ""
        if published_at:
            day = published_at[:10]
            existing = self.db.execute(
                "SELECT signal_id, raw_text, instrument, direction, published_at FROM signals WHERE substr(published_at,1,10)=?",
                (day,),
            ).fetchall()
            normalized = _normalized_signal_text(raw_text)
            duplicate = None
            for row in existing:
                if _normalized_signal_text(row[1]) != normalized or row[3] != signal.get("direction"):
                    continue
                if row[2] and signal.get("instrument") and row[2] != signal.get("instrument"):
                    continue
                try:
                    if row[4] and abs((_dt(published_at) - _dt(row[4])).total_seconds()) > 600:
                        continue
                except (TypeError, ValueError):
                    continue
                duplicate = row
                break
            if duplicate:
                if duplicate[2] is None and signal.get("instrument"):
                    self.db.execute(
                        """UPDATE signals SET instrument=?, direction=?, horizon=?, timeframe=?,
                           entry_text=?, entry_price=?, stop_price=?, target_prices=?,
                           completeness=?, parse_notes=? WHERE signal_id=?""",
                        (
                            signal.get("instrument"), signal.get("direction"), signal.get("horizon"),
                            signal.get("timeframe"), signal.get("entry_text"), signal.get("entry_price"),
                            signal.get("stop_price"),
                            json.dumps(signal.get("target_prices") or [], ensure_ascii=False),
                            signal.get("completeness") or "incomplete",
                            json.dumps(signal.get("parse_notes") or [], ensure_ascii=False),
                            duplicate[0],
                        ),
                    )
                # A later observation may expose the author missing from the
                # canonical row. Promote it only for the same source URL, and
                # never replace an author already attributed to that row.
                incoming_author = str(signal.get("author") or "").strip()
                if incoming_author:
                    canonical = self.db.execute(
                        """SELECT source,source_url,author FROM signals
                           WHERE signal_id=?""",
                        (duplicate[0],),
                    ).fetchone()
                    if (canonical and canonical[0] == signal.get("source")
                            and canonical[1] == signal.get("source_url")
                            and not str(canonical[2] or "").strip()):
                        self.db.execute(
                            """UPDATE signals SET author=?,provider_id=?
                               WHERE signal_id=? AND (author IS NULL OR TRIM(author)='')""",
                            (
                                incoming_author,
                                provider_identity(canonical[0], canonical[1], incoming_author),
                                duplicate[0],
                            ),
                        )
                observed = self._record_signal_observation(duplicate[0], signal)
                return {"status": "duplicate", **observed}

        values[13] = json.dumps(values[13] or [], ensure_ascii=False)
        values[16] = json.dumps(values[16] or [], ensure_ascii=False)
        cur = self.db.execute(
            "INSERT OR IGNORE INTO signals (" + ",".join(fields) + ") VALUES (" +
            ",".join("?" for _ in fields) + ")", values)
        if cur.rowcount:
            canonical_id = str(signal["signal_id"])
            status = "new"
        else:
            row = self.db.execute(
                "SELECT signal_id FROM signals WHERE signal_id=?", (signal.get("signal_id"),)
            ).fetchone()
            canonical_id = str(row[0]) if row else str(signal.get("signal_id") or "")
            status = "duplicate"
        observed = self._record_signal_observation(canonical_id, signal)
        return {"status": status, **observed}

    def deduplicate_existing_signals(self) -> dict[str, int]:
        """Quarantine legacy copies of the same near-simultaneous public post.

        Keep the earliest virtual entry as canonical. Duplicate rows and trades are
        retained for audit, but excluded from future tracking and performance.
        """
        rows = self.db.execute(
            """SELECT signal_id,raw_text,instrument,direction,published_at
               FROM signals WHERE published_at IS NOT NULL
               ORDER BY published_at,signal_id"""
        ).fetchall()
        groups: dict[tuple[str, str, str, str], list[tuple]] = {}
        for row in rows:
            signal_id, raw_text, instrument, direction, published_at = row
            if direction not in ("LONG", "SHORT"):
                continue
            try:
                published = _dt(published_at)
                bucket_minute = (published.minute // 10) * 10
                bucket = published.replace(minute=bucket_minute, second=0, microsecond=0).isoformat()
            except (TypeError, ValueError):
                continue
            key = (bucket, direction, instrument or "unknown", _normalized_signal_text(raw_text or ""))
            groups.setdefault(key, []).append(row)

        duplicate_signals = 0
        duplicate_trades = 0
        for group in groups.values():
            if len(group) < 2:
                continue
            ids = [row[0] for row in group]
            placeholders = ",".join("?" for _ in ids)
            trade_rows = self.db.execute(
                f"""SELECT signal_id,opened_at FROM virtual_trades
                    WHERE signal_id IN ({placeholders}) AND status IN ('open','closed')
                    ORDER BY opened_at,signal_id""", ids
            ).fetchall()
            canonical_id = trade_rows[0][0] if trade_rows else group[0][0]
            for row in group:
                signal_id = row[0]
                if signal_id == canonical_id:
                    continue
                cur = self.db.execute(
                    """UPDATE virtual_trades SET status='duplicate',
                       exit_reason=? WHERE signal_id=? AND status IN ('open','closed')""",
                    (f"Duplicate public signal copy; canonical signal {canonical_id}", signal_id),
                )
                duplicate_trades += cur.rowcount
                self.db.execute(
                    """INSERT OR IGNORE INTO paper_tracking_exclusions(signal_id,reason)
                       VALUES(?,?)""",
                    (signal_id, f"Duplicate public signal copy; canonical signal {canonical_id}"),
                )
                duplicate_signals += 1
        self.db.commit()
        return {"duplicate_signals_quarantined": duplicate_signals,
                "duplicate_virtual_trades_quarantined": duplicate_trades}

    def quarantine_stale_pending_signals(self, now: datetime | None = None) -> dict[str, int]:
        """Permanently exclude pending signals outside the same 72-hour age policy as Telegram."""
        current = now or datetime.now(timezone.utc)
        if current.tzinfo is None:
            current = current.replace(tzinfo=timezone.utc)
        rows = self.db.execute(
            """SELECT s.signal_id,s.published_at
               FROM signals s
               LEFT JOIN virtual_trades t ON t.signal_id=s.signal_id
               WHERE t.signal_id IS NULL AND s.instrument IS NOT NULL
                 AND s.direction IN ('LONG','SHORT') AND s.published_at IS NOT NULL
                 AND NOT EXISTS (SELECT 1 FROM option_ideas o WHERE o.signal_id=s.signal_id)
                 AND NOT EXISTS (
                     SELECT 1 FROM paper_tracking_exclusions x WHERE x.signal_id=s.signal_id
                 )"""
        ).fetchall()
        stale = 0
        future = 0
        invalid = 0
        for signal_id, published_at in rows:
            try:
                age_hours = (current - _dt(published_at)).total_seconds() / 3600
            except (TypeError, ValueError):
                reason = "Invalid publication timestamp; excluded from virtual tracking"
                invalid += 1
            else:
                if age_hours > MAX_SIGNAL_AGE_HOURS:
                    reason = (
                        f"Stale signal: publication is older than "
                        f"{MAX_SIGNAL_AGE_HOURS} hours; excluded from virtual tracking"
                    )
                    stale += 1
                elif age_hours < 0:
                    reason = "Future publication timestamp; excluded from virtual tracking"
                    future += 1
                else:
                    continue
            self.db.execute(
                "INSERT OR IGNORE INTO paper_tracking_exclusions(signal_id,reason) VALUES(?,?)",
                (signal_id, reason),
            )
        self.db.commit()
        return {
            "stale_signals_quarantined": stale,
            "future_timestamp_signals_quarantined": future,
            "invalid_timestamp_signals_quarantined": invalid,
        }

    def add_price(self, instrument: str, observed_at: str, price: float, source: str) -> None:
        if price <= 0:
            raise ValueError("Price must be positive")
        self.db.execute("INSERT OR IGNORE INTO price_observations(instrument,observed_at,price,source) VALUES(?,?,?,?)",
                        (instrument, observed_at, price, source))
        self.db.commit()

    def open_virtual_trade(self, signal_id: str, observed_at: str, price: float,
                           price_source: str) -> bool:
        row = self.db.execute("SELECT instrument,direction,published_at,horizon FROM signals WHERE signal_id=?",
                              (signal_id,)).fetchone()
        if not row:
            raise KeyError(signal_id)
        excluded = self.db.execute(
            "SELECT 1 FROM paper_tracking_exclusions WHERE signal_id=?", (signal_id,)
        ).fetchone()
        if excluded:
            return False
        instrument, direction, published_at, horizon = row
        if not instrument or direction not in ("LONG", "SHORT") or not published_at:
            return False
        try:
            age_hours = (_dt(observed_at) - _dt(published_at)).total_seconds() / 3600
        except (TypeError, ValueError):
            return False
        if age_hours < 0 or price <= 0:
            return False
        if age_hours > MAX_SIGNAL_AGE_HOURS:
            self.db.execute(
                """INSERT OR IGNORE INTO paper_tracking_exclusions(signal_id,reason)
                   VALUES(?,?)""",
                (signal_id, f"Stale signal: publication is older than {MAX_SIGNAL_AGE_HOURS} hours; excluded from virtual tracking"),
            )
            self.db.commit()
            return False
        exists = self.db.execute("SELECT 1 FROM virtual_trades WHERE signal_id=?", (signal_id,)).fetchone()
        if exists:
            return False
        # A fresh same-direction post while a paper position is already open is
        # treated as confirmation, not as another stacked entry. Quarantine it
        # permanently so it cannot open later after the original trade closes.
        same_direction_open = self.db.execute(
            """SELECT signal_id FROM virtual_trades
               WHERE instrument=? AND direction=? AND status='open'
               ORDER BY opened_at LIMIT 1""",
            (instrument, direction),
        ).fetchone()
        if same_direction_open:
            reason = (
                "Repeated same-direction signal while virtual trade "
                f"{same_direction_open[0]} is already open; treated as confirmation"
            )
            self.db.execute(
                "INSERT OR IGNORE INTO paper_tracking_exclusions(signal_id,reason) VALUES(?,?)",
                (signal_id, reason),
            )
            self.db.commit()
            return False
        self.add_price(instrument, observed_at, price, price_source)
        self.db.execute("""INSERT INTO virtual_trades
            (signal_id,instrument,direction,horizon,opened_at,entry_price,latest_at,latest_price,gross_return_pct)
            VALUES(?,?,?,?,?,?,?,?,0)""",
            (signal_id,instrument,direction,horizon,observed_at,price,observed_at,price))
        self.db.commit()
        return True

    def paper_tracking_exclusion_reason(self, signal_id: str) -> str | None:
        row = self.db.execute(
            "SELECT reason FROM paper_tracking_exclusions WHERE signal_id=?",
            (signal_id,),
        ).fetchone()
        return str(row[0]) if row else None

    def mark_to_market(self, instrument: str, observed_at: str, price: float, source: str) -> int:
        self.add_price(instrument, observed_at, price, source)
        rows = self.db.execute(
            """SELECT signal_id,direction,entry_price,latest_at,
                      remaining_fraction,realized_return_pct
               FROM virtual_trades WHERE instrument=? AND status='open'""",
            (instrument,),
        ).fetchall()
        updated = 0
        for signal_id, direction, entry, opened_at, remaining, realized in rows:
            if _dt(observed_at) < _dt(opened_at):
                continue
            ret = ((price / entry) - 1) * 100
            if direction == "SHORT":
                ret = -ret
            total_return = float(realized or 0) + float(remaining) * ret
            self.db.execute(
                """UPDATE virtual_trades
                   SET latest_at=?,latest_price=?,gross_return_pct=?
                   WHERE signal_id=?""",
                (observed_at, price, total_return, signal_id),
            )
            updated += 1
        self.db.commit()
        return updated

    def close_virtual_trade(self, signal_id: str, observed_at: str, price: float, reason: str) -> bool:
        row = self.db.execute(
            """SELECT direction,entry_price,status,opened_at,
                      remaining_fraction,realized_return_pct
               FROM virtual_trades WHERE signal_id=?""",
            (signal_id,),
        ).fetchone()
        if not row or row[2] != "open" or price <= 0 or _dt(observed_at) < _dt(row[3]):
            return False
        direction, entry, _, _, remaining, realized = row
        ret = ((price / entry) - 1) * 100
        if direction == "SHORT":
            ret = -ret
        total_return = float(realized or 0) + float(remaining) * ret
        self.db.execute(
            """UPDATE virtual_trades SET latest_at=?,latest_price=?,gross_return_pct=?,
               status='closed',exit_at=?,exit_price=?,exit_reason=?,remaining_fraction=0
               WHERE signal_id=?""",
            (observed_at, price, total_return, observed_at, price, reason, signal_id),
        )
        self.db.commit()
        return True

    def partially_close_virtual_trade(
        self, signal_id: str, observed_at: str, price: float,
        reason: str = "take_profit_1",
    ) -> bool:
        """Realize 50% of the original paper position at TP1; keep the rest open."""
        row = self.db.execute(
            """SELECT direction,entry_price,status,opened_at,
                      remaining_fraction,realized_return_pct,tp1_hit
               FROM virtual_trades WHERE signal_id=?""",
            (signal_id,),
        ).fetchone()
        if (
            not row or row[2] != "open" or row[6] or price <= 0
            or _dt(observed_at) <= _dt(row[3]) or float(row[4]) < 0.5
        ):
            return False
        direction, entry, _, _, remaining, realized, _ = row
        ret = ((price / entry) - 1) * 100
        if direction == "SHORT":
            ret = -ret
        closed_fraction = 0.5
        new_remaining = max(0.0, float(remaining) - closed_fraction)
        new_realized = float(realized or 0) + closed_fraction * ret
        total_return = new_realized + new_remaining * ret
        self.db.execute(
            """UPDATE virtual_trades
               SET latest_at=?,latest_price=?,gross_return_pct=?,
                   remaining_fraction=?,realized_return_pct=?,tp1_hit=1,
                   tp1_exit_at=?,tp1_exit_price=?,exit_reason=?
               WHERE signal_id=?""",
            (
                observed_at, price, total_return, new_remaining, new_realized,
                observed_at, price, reason, signal_id,
            ),
        )
        self.db.commit()
        return True

    def close_trades_on_levels(self, instrument: str, observed_at: str, price: float) -> dict[str, int]:
        """Apply stop loss, then 50% TP1 and final TP2 to open paper trades."""
        counts = {"stop_loss": 0, "take_profit": 0, "partial_take_profit": 0}
        if price <= 0:
            return counts
        rows = self.db.execute(
            """SELECT t.signal_id,t.direction,s.stop_price,s.target_prices,
                      s.system_target_prices,t.opened_at,t.entry_price,t.tp1_hit
               FROM virtual_trades t JOIN signals s ON s.signal_id=t.signal_id
               WHERE t.instrument=? AND t.status='open'""",
            (instrument,),
        ).fetchall()
        for (
            signal_id, direction, stop_price, provider_target_json,
            system_target_json, opened_at, entry_price, tp1_hit,
        ) in rows:
            if _dt(observed_at) <= _dt(opened_at):
                continue
            try:
                provider_targets = json.loads(provider_target_json or "[]")
            except (TypeError, ValueError):
                provider_targets = []
            try:
                system_targets = json.loads(system_target_json or "[]")
            except (TypeError, ValueError):
                system_targets = []
            raw_targets = provider_targets if provider_targets else system_targets
            targets = []
            for value in raw_targets if isinstance(raw_targets, list) else []:
                try:
                    number = float(value)
                except (TypeError, ValueError):
                    continue
                if number > 0:
                    targets.append(number)
            if direction == "LONG":
                valid_stop = isinstance(stop_price, (int, float)) and 0 < stop_price < entry_price
                valid_targets = sorted(target for target in targets if target > entry_price)
                stop_hit = valid_stop and price <= stop_price
                tp1_hit_now = bool(valid_targets) and price >= valid_targets[0]
                tp2_hit_now = len(valid_targets) > 1 and price >= valid_targets[1]
            elif direction == "SHORT":
                valid_stop = isinstance(stop_price, (int, float)) and stop_price > entry_price
                valid_targets = sorted(
                    (target for target in targets if target < entry_price), reverse=True
                )
                stop_hit = valid_stop and price >= stop_price
                tp1_hit_now = bool(valid_targets) and price <= valid_targets[0]
                tp2_hit_now = len(valid_targets) > 1 and price <= valid_targets[1]
            else:
                continue

            if stop_hit:
                if self.close_virtual_trade(signal_id, observed_at, price, "stop_loss"):
                    counts["stop_loss"] += 1
                continue

            # A single provider target retains legacy full-exit behavior.
            if len(valid_targets) == 1 and tp1_hit_now:
                if self.close_virtual_trade(signal_id, observed_at, price, "take_profit"):
                    counts["take_profit"] += 1
                continue

            if len(valid_targets) > 1 and tp1_hit_now and not tp1_hit:
                if self.partially_close_virtual_trade(signal_id, observed_at, price):
                    counts["partial_take_profit"] += 1

            # If one quote gaps through both targets, the partial and final
            # realization use that observed quote; no unobserved fill is invented.
            if len(valid_targets) > 1 and tp2_hit_now:
                if self.close_virtual_trade(signal_id, observed_at, price, "take_profit_2"):
                    counts["take_profit"] += 1
        return counts

    def close_trades_on_signal_or_timeout(self, instrument: str, observed_at: str,
                                          price: float) -> dict[str, int]:
        """Close open paper trades on a later opposite signal or horizon timeout.

        Maximum holding periods are elapsed-time safeguards, evaluated only
        against a fresh in-session quote by the Finam sync workflow:
        intraday=8h, short=3d, medium=5d, long=20d, unspecified=24h.
        """
        counts = {"reverse_signal": 0, "time_exit": 0}
        if price <= 0:
            return counts
        holding_periods = {
            "intraday": timedelta(hours=8),
            "short": timedelta(days=3),
            "medium": timedelta(days=5),
            "long": timedelta(days=20),
        }
        rows = self.db.execute(
            """SELECT signal_id,direction,horizon,opened_at
               FROM virtual_trades
               WHERE instrument=? AND status='open'""",
            (instrument,),
        ).fetchall()
        for signal_id, direction, horizon, opened_at in rows:
            if _dt(observed_at) <= _dt(opened_at):
                continue
            opposite = "SHORT" if direction == "LONG" else "LONG"
            reverse = self.db.execute(
                """SELECT 1 FROM signals s
                   WHERE s.instrument=? AND s.direction=?
                     AND s.published_at>? AND s.published_at<=?
                     AND NOT EXISTS (SELECT 1 FROM option_ideas o WHERE o.signal_id=s.signal_id)
                     AND NOT EXISTS (SELECT 1 FROM paper_tracking_exclusions x WHERE x.signal_id=s.signal_id)
                   LIMIT 1""",
                (instrument, opposite, opened_at, observed_at),
            ).fetchone()
            if reverse:
                if self.close_virtual_trade(signal_id, observed_at, price, "reverse_signal"):
                    counts["reverse_signal"] += 1
                continue
            # Unknown or absent horizon gets a conservative 24-hour safety cap.
            max_holding = holding_periods.get(horizon, timedelta(hours=24))
            if _dt(observed_at) - _dt(opened_at) >= max_holding:
                if self.close_virtual_trade(signal_id, observed_at, price, "time_exit"):
                    counts["time_exit"] += 1
        return counts

    def pending_virtual_signals(self) -> list[dict[str, Any]]:
        rows = self.db.execute("""SELECT s.signal_id,s.instrument,s.direction,s.published_at
            FROM signals s LEFT JOIN virtual_trades t ON t.signal_id=s.signal_id
            WHERE t.signal_id IS NULL AND s.instrument IS NOT NULL
              AND s.direction IN ('LONG','SHORT') AND s.published_at IS NOT NULL
              AND NOT EXISTS (SELECT 1 FROM option_ideas o WHERE o.signal_id=s.signal_id)
              AND NOT EXISTS (
                  SELECT 1 FROM paper_tracking_exclusions x WHERE x.signal_id=s.signal_id
              )""").fetchall()
        return [{"signal_id":r[0],"instrument":r[1],"direction":r[2],"published_at":r[3]} for r in rows]

    def normalize_pending_instrument(self, signal_id: str, instrument: str) -> bool:
        cur = self.db.execute("""UPDATE signals SET instrument=? WHERE signal_id=?
            AND NOT EXISTS (SELECT 1 FROM virtual_trades WHERE virtual_trades.signal_id=signals.signal_id)""",
            (instrument, signal_id))
        self.db.commit()
        return cur.rowcount > 0

    def reject_pending_instrument(self, signal_id: str, reason: str) -> bool:
        row = self.db.execute("SELECT parse_notes FROM signals WHERE signal_id=?", (signal_id,)).fetchone()
        if not row:
            return False
        notes = json.loads(row[0] or "[]")
        note = "Excluded from Finam virtual tracking: " + reason[:180]
        if note not in notes:
            notes.append(note)
        cur = self.db.execute("""UPDATE signals SET instrument=NULL,parse_notes=? WHERE signal_id=?
            AND NOT EXISTS (SELECT 1 FROM virtual_trades WHERE virtual_trades.signal_id=signals.signal_id)""",
            (json.dumps(notes, ensure_ascii=False), signal_id))
        self.db.commit()
        return cur.rowcount > 0

    def invalidate_open_trades_for_instrument(self, instrument: str, reason: str) -> int:
        """Keep bad legacy trades in the archive, but exclude them from live tracking and P&L."""
        cur = self.db.execute(
            """UPDATE virtual_trades SET status='invalid', exit_reason=?
               WHERE instrument=? AND status='open'""",
            (("Invalid instrument: " + reason)[:300], instrument))
        self.db.commit()
        return cur.rowcount

    def archive_virtual_statistics(self) -> dict[str, int]:
        """Start a clean paper-trading baseline while retaining the complete audit history.

        Every pre-reset signal is quarantined so neither paper trading nor Telegram
        can replay it. Existing stock/futures and option trades are archived, old
        price observations and technical cache are cleared, and queued notifications
        are archived. Already-sent Telegram messages and fingerprints are retained.
        """
        trades = self.db.execute(
            "SELECT COUNT(*) FROM virtual_trades WHERE status != 'archived'"
        ).fetchone()[0]
        option_trades = self.db.execute(
            "SELECT COUNT(*) FROM option_virtual_trades WHERE status != 'archived'"
        ).fetchone()[0]
        observations = self.db.execute("SELECT COUNT(*) FROM price_observations").fetchone()[0]
        # Freeze every signal collected before the reset, including those that
        # had never opened a virtual trade, so none can be replayed as a new entry.
        excluded = self.db.execute(
            """INSERT OR IGNORE INTO paper_tracking_exclusions(signal_id,reason)
               SELECT signal_id,'Pre-reset signal; excluded from clean baseline'
               FROM signals"""
        ).rowcount
        self.db.execute(
            """UPDATE virtual_trades SET status='archived',
               exit_reason='Archived at clean statistics reset'
               WHERE status != 'archived'"""
        )
        self.db.execute(
            """UPDATE option_virtual_trades SET status='archived'
               WHERE status != 'archived'"""
        )
        tables = {row[0] for row in self.db.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()}
        queued_notifications = 0
        if "telegram_notification_state" in tables:
            queued_notifications = self.db.execute(
                """UPDATE telegram_notification_state
                   SET status='archived',updated_at=?,
                       last_error='Pre-reset notification archived'
                   WHERE status NOT IN ('sent','archived')""",
                (datetime.now(timezone.utc).isoformat(),),
            ).rowcount
        if "telegram_technical_cache" in tables:
            self.db.execute("DELETE FROM telegram_technical_cache")
        self.db.execute("DELETE FROM price_observations")
        self.db.commit()
        return {
            "archived_virtual_trades": trades,
            "archived_option_virtual_trades": option_trades,
            "pre_reset_signals_quarantined": excluded,
            "archived_queued_telegram_notifications": queued_notifications,
            "cleared_price_observations": observations,
        }

    def open_trade_instruments(self) -> list[str]:
        rows = self.db.execute("SELECT DISTINCT instrument FROM virtual_trades WHERE status='open'").fetchall()
        return [r[0] for r in rows]

    def get_agent_trade_plan(self, signal_id: str) -> dict[str, Any] | None:
        row = self.db.execute(
            "SELECT plan_json FROM agent_trade_plans WHERE signal_id=?", (signal_id,)
        ).fetchone()
        if not row:
            return None
        try:
            value = json.loads(row[0])
            return value if isinstance(value, dict) and value.get("available") else None
        except (TypeError, ValueError):
            return None

    def open_trade_management_candidates(self, instrument: str) -> list[dict[str, Any]]:
        rows = self.db.execute(
            """SELECT signal_id,direction,entry_price,opened_at
               FROM virtual_trades WHERE instrument=? AND status='open'""",
            (instrument,),
        ).fetchall()
        return [
            {"signal_id": row[0], "direction": row[1],
             "entry_price": float(row[2]), "opened_at": row[3]}
            for row in rows
        ]

    def get_trade_management_state(self, signal_id: str) -> dict[str, Any] | None:
        row = self.db.execute(
            """SELECT direction,entry_price,initial_stop,current_stop,current_target,
                      targets_json,last_bar_at
               FROM trade_management_state WHERE signal_id=?""",
            (signal_id,),
        ).fetchone()
        if not row:
            return None
        try:
            targets = json.loads(row[5] or "[]")
        except (TypeError, ValueError):
            targets = []
        return {
            "direction": row[0], "entry": float(row[1]),
            "initial_stop": float(row[2]), "current_stop": float(row[3]),
            "current_target": float(row[4]), "targets": targets,
            "last_bar_at": row[6],
        }

    def initialize_trade_management(
        self, signal_id: str, direction: str, entry_price: float,
        initial_stop: float, targets: list[float], observed_at: str,
    ) -> bool:
        if direction not in {"LONG", "SHORT"} or entry_price <= 0 or initial_stop <= 0:
            return False
        if not targets or any(float(value) <= 0 for value in targets):
            return False
        risk = entry_price - initial_stop if direction == "LONG" else initial_stop - entry_price
        if risk <= 0:
            return False
        self.db.execute(
            """INSERT OR IGNORE INTO trade_management_state
               (signal_id,direction,entry_price,initial_stop,current_stop,current_target,
                targets_json,last_bar_at,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (signal_id, direction, entry_price, initial_stop, initial_stop,
             float(targets[-1]), json.dumps(targets), None, observed_at),
        )
        self.db.commit()
        return self.db.execute(
            "SELECT 1 FROM trade_management_state WHERE signal_id=?", (signal_id,)
        ).fetchone() is not None

    def record_trade_management_decision(
        self, signal_id: str, evaluated_at: str, decision: dict[str, Any],
    ) -> bool:
        if not decision.get("available"):
            return False
        bar_at = str(decision.get("last_closed_h1_at") or "")
        if not bar_at:
            return False
        state = self.get_trade_management_state(signal_id)
        if not state or (state.get("last_bar_at") and bar_at <= state["last_bar_at"]):
            return False
        action = str(decision.get("action") or "NO_UPDATE")
        proposed_stop = float(decision.get("proposed_stop") or state["current_stop"])
        proposed_target = float(decision.get("target") or state["current_target"])
        if state["direction"] == "LONG":
            proposed_stop = max(state["current_stop"], proposed_stop)
            proposed_target = max(state["current_target"], proposed_target)
        else:
            proposed_stop = min(state["current_stop"], proposed_stop)
            proposed_target = min(state["current_target"], proposed_target)
        self.db.execute(
            """INSERT OR IGNORE INTO trade_management_history
               (signal_id,evaluated_at,bar_at,action,close_price,r_multiple,current_stop,
                proposed_stop,current_target,proposed_target,decision_json)
               VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (signal_id, evaluated_at, bar_at, action, decision.get("close"),
             decision.get("r_multiple"), state["current_stop"], proposed_stop,
             state["current_target"], proposed_target,
             json.dumps(decision, ensure_ascii=False)),
        )
        self.db.execute(
            """UPDATE trade_management_state SET current_stop=?,current_target=?,
               last_bar_at=?,updated_at=? WHERE signal_id=?""",
            (proposed_stop, proposed_target, bar_at, evaluated_at, signal_id),
        )
        self.db.commit()
        return True

    def save_trade_management_comparison(
        self, signal_id: str, evaluated_at: str, comparison: dict[str, Any],
    ) -> bool:
        if not comparison.get("available"):
            return False
        baseline = comparison.get("baseline") or {}
        adaptive = comparison.get("adaptive") or {}
        last_bar_at = str(comparison.get("last_closed_h1_at") or "")
        if not last_bar_at:
            return False
        self.db.execute(
            """INSERT INTO trade_management_comparisons
               (signal_id,evaluated_at,last_bar_at,baseline_status,baseline_r,
                adaptive_status,adaptive_r,difference_r,comparison_json)
               VALUES(?,?,?,?,?,?,?,?,?)
               ON CONFLICT(signal_id) DO UPDATE SET
                 evaluated_at=excluded.evaluated_at,
                 last_bar_at=excluded.last_bar_at,
                 baseline_status=excluded.baseline_status,
                 baseline_r=excluded.baseline_r,
                 adaptive_status=excluded.adaptive_status,
                 adaptive_r=excluded.adaptive_r,
                 difference_r=excluded.difference_r,
                 comparison_json=excluded.comparison_json
               WHERE excluded.last_bar_at >= trade_management_comparisons.last_bar_at""",
            (signal_id, evaluated_at, last_bar_at,
             str(baseline.get("status") or "unknown"),
             float(baseline.get("realized_or_mark_r") or 0),
             str(adaptive.get("status") or "unknown"),
             float(adaptive.get("realized_or_mark_r") or 0),
             float(comparison.get("difference_r") or 0),
             json.dumps(comparison, ensure_ascii=False)),
        )
        self.db.commit()
        return True

    def closed_trade_comparison_instruments(self) -> list[str]:
        rows = self.db.execute(
            """SELECT DISTINCT t.instrument
               FROM trade_management_comparisons c
               JOIN virtual_trades t ON t.signal_id=c.signal_id
               WHERE t.status='closed'
                 AND (c.baseline_status='open' OR c.adaptive_status='open')"""
        ).fetchall()
        return [row[0] for row in rows]

    def closed_trade_comparison_candidates(self, instrument: str) -> list[dict[str, Any]]:
        rows = self.db.execute(
            """SELECT t.signal_id,t.direction,t.entry_price,t.opened_at,p.plan_json
               FROM trade_management_comparisons c
               JOIN virtual_trades t ON t.signal_id=c.signal_id
               JOIN agent_trade_plans p ON p.signal_id=t.signal_id
               WHERE t.instrument=? AND t.status='closed'
                 AND (c.baseline_status='open' OR c.adaptive_status='open')""",
            (instrument,),
        ).fetchall()
        result = []
        for signal_id, direction, entry, opened_at, plan_json in rows:
            try:
                plan = json.loads(plan_json or "{}")
            except (TypeError, ValueError):
                plan = {}
            if isinstance(plan, dict) and plan.get("available"):
                result.append({
                    "signal_id": signal_id, "direction": direction,
                    "entry_price": float(entry), "opened_at": opened_at,
                    "plan": plan,
                })
        return result

    def trade_management_report(self) -> dict[str, Any]:
        totals = self.db.execute(
            """SELECT COUNT(*),
                      SUM(baseline_status='closed' AND adaptive_status='closed'),
                      AVG(CASE WHEN baseline_status='closed' AND adaptive_status='closed'
                               THEN baseline_r END),
                      AVG(CASE WHEN baseline_status='closed' AND adaptive_status='closed'
                               THEN adaptive_r END),
                      AVG(CASE WHEN baseline_status='closed' AND adaptive_status='closed'
                               THEN difference_r END),
                      SUM(difference_r > 0),
                      SUM(baseline_status='open' OR adaptive_status='open')
               FROM trade_management_comparisons"""
        ).fetchone()
        actions = self.db.execute(
            """SELECT action,COUNT(*) AS decisions
               FROM trade_management_history GROUP BY action ORDER BY decisions DESC"""
        ).fetchall()
        return {
            "management_snapshots": self.db.execute(
                "SELECT COUNT(*) FROM trade_management_history"
            ).fetchone()[0] or 0,
            "trades_with_management": self.db.execute(
                "SELECT COUNT(DISTINCT signal_id) FROM trade_management_history"
            ).fetchone()[0] or 0,
            "actions": [{"action": row[0], "count": row[1]} for row in actions],
            "comparison_trades": totals[0] or 0,
            "both_methods_completed": totals[1] or 0,
            "completed_baseline_avg_r": round(totals[2], 4) if totals[2] is not None else None,
            "completed_adaptive_avg_r": round(totals[3], 4) if totals[3] is not None else None,
            "completed_adaptive_minus_baseline_avg_r": round(totals[4], 4) if totals[4] is not None else None,
            "adaptive_ahead_current_snapshot": totals[5] or 0,
            "still_open_in_one_or_both_methods": totals[6] or 0,
            "comparison_policy": "only_closed_both_methods_are_used_for_completed_average",
            "mode": "shadow_only_no_virtual_trade_exit_changes",
        }

    def save_option_strategy_idea(self, idea: dict[str, Any]) -> None:
        """Store multi-leg option analysis separately; never treat it as an underlying signal."""
        self.db.execute(
            """INSERT INTO option_strategy_ideas
               (strategy_id,source,source_url,author,published_at,underlying_symbol,
                strategy_type,parsed_legs,parsing_status,raw_text,collected_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(strategy_id) DO UPDATE SET
                 source=excluded.source,
                 source_url=excluded.source_url,
                 author=excluded.author,
                 published_at=excluded.published_at,
                 underlying_symbol=excluded.underlying_symbol,
                 strategy_type=excluded.strategy_type,
                 parsed_legs=excluded.parsed_legs,
                 parsing_status=excluded.parsing_status,
                 raw_text=excluded.raw_text,
                 collected_at=excluded.collected_at""",
            (idea["strategy_id"], idea["source"], idea["source_url"], idea.get("author"),
             idea.get("published_at"), idea.get("underlying_symbol"), idea.get("strategy_type"),
             json.dumps(idea.get("parsed_legs") or [], ensure_ascii=False),
             idea.get("parsing_status", "review_required"), idea["raw_text"],
             idea["collected_at"]),
        )
        self.db.commit()

    def option_strategy_report(self) -> dict[str, Any]:
        total, review = self.db.execute(
            """SELECT COUNT(*),SUM(parsing_status='review_required')
               FROM option_strategy_ideas"""
        ).fetchone()
        return {"option_strategy_ideas_total": total or 0,
                "option_strategy_ideas_review_required": review or 0}

    def save_option_idea(self, signal_id: str, idea: dict[str, Any]) -> None:
        """Persist a fully specified option idea separately from stock/futures signals."""
        required = ("underlying_symbol", "option_type", "strike", "expiration_date", "action")
        if any(idea.get(key) in (None, "") for key in required):
            return
        if idea["option_type"] not in ("CALL", "PUT") or idea["action"] not in ("BUY", "SELL"):
            return
        self.db.execute(
            """INSERT OR IGNORE INTO option_ideas
               (signal_id,underlying_symbol,option_type,strike,expiration_date,action,
                option_symbol,resolution_status) VALUES(?,?,?,?,?,?,?,?)""",
            (signal_id, idea["underlying_symbol"], idea["option_type"], float(idea["strike"]),
             idea["expiration_date"], idea["action"], idea.get("option_symbol"),
             idea.get("resolution_status", "unresolved")),
        )
        self.db.commit()

    def pending_option_ideas(self) -> list[dict[str, Any]]:
        rows = self.db.execute("""SELECT o.signal_id,o.underlying_symbol,o.option_type,o.strike,
            o.expiration_date,o.action,o.option_symbol,o.resolution_status,s.published_at
            FROM option_ideas o JOIN signals s ON s.signal_id=o.signal_id
            LEFT JOIN paper_tracking_exclusions x ON x.signal_id=o.signal_id
            WHERE x.signal_id IS NULL AND (
                o.resolution_status='unresolved' OR
                (o.resolution_status='resolved' AND o.option_symbol IS NOT NULL AND
                 NOT EXISTS (SELECT 1 FROM option_virtual_trades t WHERE t.signal_id=o.signal_id))
            ) ORDER BY s.published_at""").fetchall()
        keys = ("signal_id","underlying_symbol","option_type","strike","expiration_date",
                "action","option_symbol","resolution_status","published_at")
        return [dict(zip(keys, row)) for row in rows]

    def resolve_option_idea(self, signal_id: str, option_symbol: str) -> None:
        self.db.execute("""UPDATE option_ideas SET option_symbol=?,resolution_status='resolved'
            WHERE signal_id=? AND resolution_status='unresolved'""", (option_symbol, signal_id))
        self.db.commit()

    def open_option_virtual_trade(self, signal_id: str, observed_at: str,
                                  premium: float, source: str) -> bool:
        row = self.db.execute("""SELECT o.option_symbol,o.action,s.published_at
            FROM option_ideas o JOIN signals s ON s.signal_id=o.signal_id
            WHERE o.signal_id=? AND o.resolution_status='resolved'""", (signal_id,)).fetchone()
        if not row:
            return False
        option_symbol, action, published_at = row
        if not option_symbol or not published_at or premium <= 0 or _dt(observed_at) < _dt(published_at):
            return False
        if self.db.execute("SELECT 1 FROM option_virtual_trades WHERE signal_id=?", (signal_id,)).fetchone():
            return False
        self.db.execute("""INSERT INTO option_virtual_trades
            (signal_id,option_symbol,action,opened_at,entry_premium,latest_at,latest_premium,gross_return_pct)
            VALUES(?,?,?,?,?,?,?,0)""",
            (signal_id, option_symbol, action, observed_at, premium, observed_at, premium))
        self.db.commit()
        return True

    def mark_option_to_market(self, option_symbol: str, observed_at: str, premium: float) -> int:
        if premium <= 0:
            return 0
        rows = self.db.execute("""SELECT signal_id,action,entry_premium,opened_at
            FROM option_virtual_trades WHERE option_symbol=? AND status='open'""",
            (option_symbol,)).fetchall()
        updated = 0
        for signal_id, action, entry, opened_at in rows:
            if _dt(observed_at) < _dt(opened_at):
                continue
            ret = ((premium / entry) - 1) * 100
            if action == "SELL":
                ret = -ret
            self.db.execute("""UPDATE option_virtual_trades SET latest_at=?,latest_premium=?,
                gross_return_pct=? WHERE signal_id=?""", (observed_at, premium, ret, signal_id))
            updated += 1
        self.db.commit()
        return updated

    def option_report(self) -> dict[str, Any]:
        ideas = self.db.execute("""SELECT COUNT(*),SUM(resolution_status='resolved'),
            SUM(resolution_status='unresolved') FROM option_ideas""").fetchone()
        trades = self.db.execute("""SELECT COUNT(*),SUM(status='open'),AVG(gross_return_pct)
            FROM option_virtual_trades WHERE status='open'""").fetchone()
        by_contract = self.db.execute("""SELECT i.option_type,i.action,COUNT(t.signal_id),
            AVG(t.gross_return_pct) FROM option_ideas i LEFT JOIN option_virtual_trades t
            ON t.signal_id=i.signal_id AND t.status='open'
            GROUP BY i.option_type,i.action ORDER BY i.option_type,i.action""").fetchall()
        return {"option_ideas_total": ideas[0] or 0, "option_ideas_resolved": ideas[1] or 0,
            "option_ideas_unresolved": ideas[2] or 0, "option_virtual_trades_open": trades[1] or 0,
            "option_virtual_trades_total": trades[0] or 0,
            "option_avg_open_return_pct": trades[2],
            "option_performance_by_type_action": [
                {"option_type":r[0],"action":r[1],"trades":r[2],"avg_return_pct":r[3]}
                for r in by_contract]}

    def report(self, finam_client=None) -> dict[str, Any]:
        signals = self.db.execute("SELECT COUNT(*), SUM(completeness='complete'), SUM(completeness='incomplete') FROM signals").fetchone()
        trades = self.db.execute("""SELECT COUNT(*), SUM(status='open'), AVG(gross_return_pct)
            FROM virtual_trades WHERE status IN ('open','closed')""").fetchone()
        invalid_trades = self.db.execute(
            "SELECT COUNT(*) FROM virtual_trades WHERE status='invalid'").fetchone()[0]
        archived_trades = self.db.execute(
            "SELECT COUNT(*) FROM virtual_trades WHERE status='archived'").fetchone()[0]
        sources = self.db.execute("SELECT source,COUNT(*) FROM signals GROUP BY source ORDER BY COUNT(*) DESC").fetchall()
        grouped = self.db.execute("""SELECT s.source,COALESCE(s.author,'unknown'),COALESCE(s.direction,'unknown'),
            COALESCE(s.horizon,'unknown'),COUNT(t.signal_id),AVG(t.gross_return_pct)
            FROM signals s LEFT JOIN virtual_trades t
              ON t.signal_id=s.signal_id AND t.status IN ('open','closed')
            GROUP BY s.source,s.author,s.direction,s.horizon ORDER BY s.source,s.author,s.direction,s.horizon""").fetchall()
        performance = [{"source":r[0],"author":r[1],"direction":r[2],"horizon":r[3],
                        "virtual_trades":r[4],"avg_gross_return_pct":r[5]} for r in grouped]
        trade_rows = self.db.execute("""
            SELECT t.signal_id,t.instrument,t.direction,t.horizon,t.opened_at,t.entry_price,
                   t.latest_at,t.latest_price,t.gross_return_pct,t.status,t.exit_at,t.exit_price,
                   t.exit_reason,s.stop_price,s.target_prices
            FROM virtual_trades t JOIN signals s ON s.signal_id=t.signal_id
            WHERE t.status IN ('open','closed')
            ORDER BY t.opened_at DESC,t.signal_id
        """).fetchall()
        virtual_trade_details = []
        type_groups: dict[str, dict[str, Any]] = {}
        for row in trade_rows:
            (signal_id,instrument,direction,horizon,opened_at,entry_price,latest_at,
             latest_price,return_pct,status,exit_at,exit_price,exit_reason,stop_price,
             target_json) = row
            metadata = describe_instrument(finam_client, instrument)
            levels = validate_trade_levels(direction, entry_price, stop_price, target_json)
            virtual_trade_details.append({
                "signal_id": signal_id, "instrument": instrument, **metadata,
                "direction": direction, "horizon": horizon, "status": status,
                "opened_at": opened_at, "entry_price": entry_price,
                "latest_at": latest_at, "latest_price": latest_price,
                "gross_return_pct": round(return_pct, 4), "stop_price": stop_price,
                "target_prices": json.loads(target_json or "[]") if target_json else [],
                **levels, "exit_at": exit_at, "exit_price": exit_price,
                "exit_reason": exit_reason,
            })
            group = type_groups.setdefault(metadata["instrument_type"], {
                "instrument_type": metadata["instrument_type"], "tracked_trades": 0,
                "open_trades": 0, "closed_trades": 0, "wins": 0, "losses": 0,
                "avg_closed_return_pct": None,
            })
            group["tracked_trades"] += 1
            if status == "open":
                group["open_trades"] += 1
            else:
                group["closed_trades"] += 1
                group["wins"] += int(return_pct > 0)
                group["losses"] += int(return_pct < 0)
        for group in type_groups.values():
            returns = [item["gross_return_pct"] for item in virtual_trade_details
                       if item["instrument_type"] == group["instrument_type"]
                       and item["status"] == "closed"]
            if returns:
                group["avg_closed_return_pct"] = round(sum(returns) / len(returns), 4)
            closed = group["closed_trades"]
            group["win_rate_pct"] = round(group["wins"] / closed * 100, 2) if closed else None
        return {"signals_total": signals[0], "signals_complete": signals[1] or 0,
                "signals_incomplete": signals[2] or 0, "virtual_trades_total": trades[0],
                "virtual_trades_open": trades[1] or 0, "virtual_trades_invalid": invalid_trades, "virtual_trades_archived": archived_trades,
                "all_virtual_trades_avg_gross_return_pct": trades[2],
                "virtual_trade_details": virtual_trade_details,
                "performance_by_instrument_type": list(type_groups.values()),
                "signals_by_source": {k:v for k,v in sources},
                "performance_by_source_author_direction_horizon": performance}

    def source_performance_report(self) -> dict[str, Any]:
        """Rank sources and authors on closed trades; expose open trades separately."""
        def aggregate(group_field: str) -> list[dict[str, Any]]:
            if group_field not in {"source", "author"}:
                raise ValueError("Unsupported performance grouping")
            key_expr = ("s.source" if group_field == "source" else
                        "COALESCE(NULLIF(TRIM(s.author), ''), 'unknown')")
            rows = self.db.execute(f"""
                SELECT {key_expr} AS group_name,
                       COUNT(t.signal_id) AS tracked_trades,
                       SUM(CASE WHEN t.status='closed' THEN 1 ELSE 0 END) AS closed_trades,
                       SUM(CASE WHEN t.status='open' THEN 1 ELSE 0 END) AS open_trades,
                       SUM(CASE WHEN t.status='closed' AND t.gross_return_pct > 0 THEN 1 ELSE 0 END) AS wins,
                       SUM(CASE WHEN t.status='closed' AND t.gross_return_pct < 0 THEN 1 ELSE 0 END) AS losses,
                       AVG(CASE WHEN t.status='closed' THEN t.gross_return_pct END) AS avg_closed_return_pct,
                       SUM(CASE WHEN t.status='closed' THEN t.gross_return_pct ELSE 0 END) AS sum_closed_return_pct,
                       AVG(CASE WHEN t.status='open' THEN t.gross_return_pct END) AS avg_open_return_pct
                FROM signals s
                JOIN virtual_trades t ON t.signal_id=s.signal_id
                WHERE t.status IN ('open','closed')
                GROUP BY group_name
                ORDER BY avg_closed_return_pct DESC, closed_trades DESC, group_name
            """).fetchall()
            groups = []
            for row in rows:
                closed = row[2] or 0
                wins = row[4] or 0
                groups.append({
                    group_field: row[0], "tracked_trades": row[1],
                    "closed_trades": closed, "open_trades": row[3] or 0,
                    "wins": wins, "losses": row[5] or 0,
                    "win_rate_pct": round(wins / closed * 100, 2) if closed else None,
                    "avg_closed_return_pct": round(row[6], 4) if row[6] is not None else None,
                    "sum_closed_return_pct": round(row[7] or 0, 4),
                    "avg_open_return_pct": round(row[8], 4) if row[8] is not None else None,
                })
            ranked = [item for item in groups if item["closed_trades"] > 0]
            eligible = [item for item in ranked if item["closed_trades"] >= 5]
            eligible_rank = {id(item): index for index, item in enumerate(eligible, 1)}
            for item in ranked:
                item["sample_status"] = "sufficient" if item["closed_trades"] >= 5 else "preliminary"
                item["rank"] = eligible_rank.get(id(item))
            return ranked

        pair_rows = self.db.execute("""
            SELECT s.source, COALESCE(NULLIF(TRIM(s.author), ''), 'unknown') AS author,
                   COUNT(t.signal_id) AS tracked_trades,
                   SUM(CASE WHEN t.status='closed' THEN 1 ELSE 0 END) AS closed_trades,
                   SUM(CASE WHEN t.status='open' THEN 1 ELSE 0 END) AS open_trades,
                   SUM(CASE WHEN t.status='closed' AND t.gross_return_pct > 0 THEN 1 ELSE 0 END) AS wins,
                   SUM(CASE WHEN t.status='closed' AND t.gross_return_pct < 0 THEN 1 ELSE 0 END) AS losses,
                   AVG(CASE WHEN t.status='closed' THEN t.gross_return_pct END) AS avg_closed_return_pct,
                   SUM(CASE WHEN t.status='closed' THEN t.gross_return_pct ELSE 0 END) AS sum_closed_return_pct,
                   AVG(CASE WHEN t.status='open' THEN t.gross_return_pct END) AS avg_open_return_pct
            FROM signals s JOIN virtual_trades t ON t.signal_id=s.signal_id
            WHERE t.status IN ('open','closed')
            GROUP BY s.source, author
            ORDER BY avg_closed_return_pct DESC, closed_trades DESC, s.source, author
        """).fetchall()
        pairs = []
        for row in pair_rows:
            closed, wins = row[3] or 0, row[5] or 0
            pairs.append({
                "source": row[0], "author": row[1], "tracked_trades": row[2],
                "closed_trades": closed, "open_trades": row[4] or 0,
                "wins": wins, "losses": row[6] or 0,
                "win_rate_pct": round(wins / closed * 100, 2) if closed else None,
                "avg_closed_return_pct": round(row[7], 4) if row[7] is not None else None,
                "sum_closed_return_pct": round(row[8] or 0, 4),
                "avg_open_return_pct": round(row[9], 4) if row[9] is not None else None,
            })
        ranked_pairs = [item for item in pairs if item["closed_trades"] > 0]
        for item in ranked_pairs:
            item["sample_status"] = "sufficient" if item["closed_trades"] >= 5 else "preliminary"
            item["rank"] = None
        eligible_pairs = [item for item in ranked_pairs if item["closed_trades"] >= 5]
        for index, item in enumerate(eligible_pairs, 1):
            item["rank"] = index
        def aggregate_dimension(field: str) -> list[dict[str, Any]]:
            if field not in {"direction", "instrument", "horizon"}:
                raise ValueError("Unsupported performance dimension")
            rows = self.db.execute(f"""
                SELECT COALESCE(NULLIF(TRIM(s.{field}), ''), 'unknown') AS dimension,
                       COUNT(*) AS tracked,
                       SUM(t.status='closed') AS closed,
                       SUM(t.status='open') AS opened,
                       SUM(CASE WHEN t.status='closed' AND t.gross_return_pct > 0 THEN 1 ELSE 0 END) AS wins,
                       AVG(CASE WHEN t.status='closed' THEN t.gross_return_pct END) AS avg_closed,
                       SUM(CASE WHEN t.status='closed' THEN t.gross_return_pct ELSE 0 END) AS sum_closed
                FROM signals s JOIN virtual_trades t ON t.signal_id=s.signal_id
                WHERE t.status IN ('open','closed')
                GROUP BY dimension
                ORDER BY closed DESC, dimension
            """).fetchall()
            result = []
            for row in rows:
                closed = row[2] or 0
                result.append({
                    field: row[0], "tracked_trades": row[1], "closed_trades": closed,
                    "open_trades": row[3] or 0, "wins": row[4] or 0,
                    "win_rate_pct": round((row[4] or 0) / closed * 100, 2) if closed else None,
                    "avg_closed_return_pct": round(row[5], 4) if row[5] is not None else None,
                    "sum_closed_return_pct": round(row[6] or 0, 4),
                    "sample_status": "sufficient" if closed >= 5 else "preliminary",
                })
            return result

        return {
            "ranking_basis": "closed virtual trades only; gross return before fees",
            "minimum_sample_trades": 5,
            "minimum_sample_warning": "Only groups with at least 5 closed trades receive a rank; smaller samples are preliminary and must not be treated as evidence of source quality",
            "ranked_sources": aggregate("source"),
            "ranked_authors": aggregate("author"),
            "ranked_sources_authors": ranked_pairs,
            "all_sources_authors": pairs,
            "performance_by_direction": aggregate_dimension("direction"),
            "performance_by_instrument": aggregate_dimension("instrument"),
            "performance_by_horizon": aggregate_dimension("horizon"),
        }

    def close(self) -> None:
        self.db.close()
