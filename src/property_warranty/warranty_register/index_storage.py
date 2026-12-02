from collections import defaultdict
from contextlib import contextmanager, closing
from pathlib import Path
import sqlite3

from ..contracts import Rejected, WarrantyProvisionEdition, decode, encode


SCHEMA = """
CREATE TABLE IF NOT EXISTS releases (release INTEGER PRIMARY KEY, base INTEGER, policy TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS revisions_by_key (
  release INTEGER NOT NULL, object_key TEXT NOT NULL, data TEXT,
  PRIMARY KEY(release,object_key)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS terms_by_revision (
  release INTEGER NOT NULL, object_key TEXT NOT NULL, term TEXT NOT NULL, frequency INTEGER NOT NULL,
  PRIMARY KEY(release,object_key,term)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS blocked_objects (object_key TEXT PRIMARY KEY, blocked_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS latest_objects (object_key TEXT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS applied (
  operation TEXT PRIMARY KEY, content TEXT NOT NULL, event TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS issued (
  request TEXT PRIMARY KEY, principal TEXT NOT NULL, content TEXT NOT NULL,
  evaluated_head INTEGER NOT NULL, statement TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS building_releases (
  building TEXT PRIMARY KEY,
  release INTEGER NOT NULL,
  state TEXT NOT NULL,
  operation_id TEXT NOT NULL,
  reasons TEXT NOT NULL DEFAULT '[]'
);
INSERT OR IGNORE INTO releases VALUES (0, NULL, '{}');
"""


class ChainDB:
    def __init__(self, location):
        self.location = Path(location)
        self.location.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.location)) as db:
            db.execute('PRAGMA journal_mode = WAL').fetchone()
            db.executescript(SCHEMA)

    @contextmanager
    def open_clause_transaction(self, append=False):
        with closing(sqlite3.connect(self.location, isolation_level=None, timeout=5)) as connection:
            connection.execute('BEGIN IMMEDIATE' if append else 'BEGIN DEFERRED')
            with connection:
                yield connection


def latest_clause_release(db):
    return db.execute('SELECT release FROM releases ORDER BY release DESC LIMIT 1').fetchone()[0]


def load_clause_policy(db, clause_version):
    fields = db.execute('SELECT policy FROM releases WHERE release = ?', (clause_version,)).fetchone()
    if fields is None:
        raise Rejected('unknown-revision', 'No publication matches the requested revision', 404)
    return decode(fields[0])


def update_warranty_provision_records(db, clause_edition_id, modifications, removed, clause_blocked, codec):
    for entity in modifications:
        key = entity['id']
        data = entity | {'_revision': clause_edition_id}
        clause_request_body = encode(data)
        db.execute('INSERT INTO revisions_by_key VALUES (?,?,?)', (clause_edition_id, key, clause_request_body))
        db.execute('INSERT OR REPLACE INTO latest_objects VALUES (?,?)', (key, clause_request_body))
        db.executemany('INSERT INTO terms_by_revision VALUES (?,?,?,?)',
                       ((clause_edition_id, key, term, value) for term, value in codec(data).items()))
    db.executemany('INSERT INTO revisions_by_key VALUES (?,?,NULL)', ((clause_edition_id, key) for key in removed))
    db.executemany('INSERT OR IGNORE INTO blocked_objects VALUES (?,?)', ((key, clause_edition_id) for key in clause_blocked))


CURRENT_KEYS = """
WITH RECURSIVE lineage(release) AS (
    SELECT ? UNION ALL
    SELECT base FROM releases JOIN lineage USING (release) WHERE base IS NOT NULL
), revisions AS (
    SELECT object_key, MAX(release) AS release
    FROM revisions_by_key JOIN lineage USING (release)
    WHERE object_key NOT IN (SELECT object_key FROM blocked_objects)
    GROUP BY object_key
), surviving AS (
    SELECT object_key, release, data FROM revisions JOIN revisions_by_key USING (object_key,release)
    WHERE data IS NOT NULL
)
"""


def load_clause_release(db, clause_number, clause_head_version):
    rules = load_clause_policy(db, clause_number)
    data = db.execute(CURRENT_KEYS + 'SELECT data FROM surviving ORDER BY object_key', (clause_number,))
    warranty_provision_records = tuple(decode(blob) for (blob,) in data)
    inverted = defaultdict(dict)
    tokens = db.execute(CURRENT_KEYS + 'SELECT term,object_key,frequency FROM surviving JOIN terms_by_revision USING(object_key,release)', (clause_number,))
    for term, key, frequency in tokens:
        inverted[term][key] = frequency
    valid = {key: decode(blob) for key, blob in db.execute('SELECT object_key,data FROM latest_objects')}
    return WarrantyProvisionEdition(clause_number, clause_head_version, rules, warranty_provision_records, dict(inverted), valid, load_clause_policy(db, clause_head_version))


def load_building_releases(db):
    """Return the persisted per-building enabled-release pointers."""
    rows = db.execute('SELECT building, release, state, operation_id, reasons FROM building_releases').fetchall()
    return {building: {'release': release, 'state': state, 'operation_id': operation_id,
                       'reasons': decode(reasons)}
            for building, release, state, operation_id, reasons in rows}


def apply_building_decisions(db, adjudication):
    """Upsert the adjudication's building pointers inside the publish transaction."""
    for decision in adjudication.decisions:
        db.execute(
            'INSERT INTO building_releases (building, release, state, operation_id, reasons) '
            'VALUES (?,?,?,?,?) ON CONFLICT(building) DO UPDATE SET release=excluded.release, '
            'state=excluded.state, operation_id=excluded.operation_id, reasons=excluded.reasons',
            (decision.building, decision.release, decision.state, adjudication.operation_id,
             encode(list(decision.reasons))))
