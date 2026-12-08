"""SQLite-backed conversation memory. No network calls or customer content in logs."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from contextlib import contextmanager


class ConversationStore:
    def __init__(self, connection, database_key, summarize, context_version=0):
        self.connection = connection
        self.database_key = database_key
        self.summarize = summarize
        self.context_version = context_version
        self._locks = [threading.RLock() for _ in range(128)]
        self._schema_lock = threading.RLock()
        self._schemas = set()

    @contextmanager
    def guard(self, cid):
        with self._locks[hash(cid) % len(self._locks)]:
            yield

    def ensure(self):
        key = str(self.database_key())
        if key in self._schemas:
            return
        with self._schema_lock:
            if key in self._schemas:
                return
            with self.connection() as db:
                self.migrate(db)
            self._schemas.add(key)

    @staticmethod
    def migrate(db):
        db.execute("""CREATE TABLE IF NOT EXISTS conversation_memory (
            cid TEXT PRIMARY KEY, summary TEXT NOT NULL, structured TEXT NOT NULL,
            revision INTEGER NOT NULL, message_count INTEGER NOT NULL,
            updated REAL NOT NULL, dirty INTEGER NOT NULL DEFAULT 0)""")
        db.execute("""CREATE TABLE IF NOT EXISTS conversation_memory_messages (
            cid TEXT NOT NULL, mid TEXT NOT NULL, ordinal INTEGER NOT NULL,
            role TEXT NOT NULL, body TEXT NOT NULL, actor TEXT NOT NULL DEFAULT '',
            sent_at TEXT NOT NULL DEFAULT '', PRIMARY KEY(cid,mid))""")
        for table, columns in {
            "conversation_memory": {"dirty": "INTEGER NOT NULL DEFAULT 0"},
            "conversation_memory_messages": {
                "actor": "TEXT NOT NULL DEFAULT ''", "sent_at": "TEXT NOT NULL DEFAULT ''"},
        }.items():
            existing = {row[1] for row in db.execute("PRAGMA table_info(" + table + ")")}
            for column, declaration in columns.items():
                if column not in existing:
                    db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {declaration}")
        db.execute("CREATE INDEX IF NOT EXISTS memory_message_order ON conversation_memory_messages(cid,ordinal)")
        db.execute("""CREATE TABLE IF NOT EXISTS conversation_message_origin (
            cid TEXT NOT NULL, mid TEXT NOT NULL, actor TEXT NOT NULL,
            PRIMARY KEY(cid,mid))""")
        db.execute("""CREATE TABLE IF NOT EXISTS conversation_drafts (
            cid TEXT NOT NULL, token TEXT NOT NULL, result TEXT NOT NULL,
            created REAL NOT NULL, PRIMARY KEY(cid,token))""")

    def rows(self, cid):
        self.ensure()
        with self.connection() as db:
            return [dict(row) for row in db.execute(
                "SELECT mid,ordinal,role,body,actor,sent_at FROM conversation_memory_messages WHERE cid=? ORDER BY ordinal", (cid,))]

    @staticmethod
    def turns(rows):
        return [{"id":r["mid"], "role":r["role"], "content":r["body"],
                 "actor":r["actor"] or ("customer" if r["role"]=="user" else "staff"),
                 "sent_at":r["sent_at"]} for r in rows]

    def record(self, cid, ids, history, *, analyze=True):
        self.ensure()
        incoming = {}
        for mid, turn in zip(ids, history):
            role = turn.get("role")
            if role not in {"user", "assistant"} or not isinstance(turn.get("content"), str):
                continue
            actor = turn.get("actor") or ("customer" if role=="user" else "staff")
            if actor not in {"customer", "staff", "bot"}:
                raise ValueError("Unknown conversation actor")
            incoming[str(mid)] = {"mid":str(mid), "role":role, "body":turn["content"],
                                  "actor":actor, "sent_at":str(turn.get("sent_at") or "")}
        with self.guard(cid):
            for attempt in range(4):
                old = self.rows(cid)
                old_map = {row["mid"]:row for row in old}
                ordered = [row["mid"] for row in old]
                original_order = list(ordered)
                anchor = None
                for mid in reversed(incoming):
                    if mid not in old_map:
                        ordered.insert(ordered.index(anchor) if anchor in ordered else len(ordered), mid)
                    anchor = mid
                merged = {**old_map}
                changes = []
                for mid, row in incoming.items():
                    prior = old_map.get(mid)
                    if prior:
                        # An importer without provenance must not erase a known bot origin or timestamp.
                        if prior["actor"]=="bot" and row["actor"]=="staff":
                            row = {**row, "actor":"bot"}
                        if not row["sent_at"]:
                            row = {**row, "sent_at":prior["sent_at"]}
                    merged[mid] = row
                    if not prior or any(prior[k]!=row[k] for k in ("role","body","actor","sent_at")):
                        changes.append(row)
                with self.connection() as db:
                    prior = db.execute("SELECT * FROM conversation_memory WHERE cid=?", (cid,)).fetchone()
                revision = prior["revision"] if prior else 0
                turns = self.turns([merged[mid] for mid in ordered])
                changed = bool(changes) or not prior
                old_fields=json.loads(prior["structured"]) if prior else {}
                dirty = changed or bool(prior and prior["dirty"]) or bool(analyze and self.context_version>old_fields.get('context_version',0))
                if analyze and dirty:
                    # Pure extraction/catalog reads happen BEFORE the write transaction.
                    fields, summary = self.summarize(turns)
                    dirty = False
                else:
                    fields = old_fields
                    summary = prior["summary"] if prior else ""
                if not changed and bool(prior["dirty"])==bool(dirty) and old_fields==fields:
                    return turns
                try:
                    with self.connection() as db:
                        db.execute("BEGIN IMMEDIATE")
                        current = db.execute("SELECT revision FROM conversation_memory WHERE cid=?",(cid,)).fetchone()
                        if (current[0] if current else 0)!=revision:
                            db.rollback()
                            continue
                        positions = {mid:i for i,mid in enumerate(ordered)}
                        db.executemany("""INSERT INTO conversation_memory_messages(cid,mid,ordinal,role,body,actor,sent_at)
                            VALUES(?,?,?,?,?,?,?) ON CONFLICT(cid,mid) DO UPDATE SET
                            role=excluded.role,body=excluded.body,actor=excluded.actor,sent_at=excluded.sent_at""",
                            [(cid,r["mid"],positions[r["mid"]],r["role"],r["body"],r["actor"],r["sent_at"]) for r in changes])
                        if ordered!=original_order:
                            db.executemany("UPDATE conversation_memory_messages SET ordinal=? WHERE cid=? AND mid=?",
                                           [(i,cid,mid) for i,mid in enumerate(ordered)])
                        db.execute("""INSERT INTO conversation_memory(cid,summary,structured,revision,message_count,updated,dirty)
                            VALUES(?,?,?,?,?,?,?) ON CONFLICT(cid) DO UPDATE SET summary=excluded.summary,
                            structured=excluded.structured,revision=excluded.revision,message_count=excluded.message_count,
                            updated=excluded.updated,dirty=excluded.dirty""",
                            (cid,summary,json.dumps(fields,ensure_ascii=False),revision+int(changed),len(turns),time.time(),int(dirty)))
                    return turns
                except sqlite3.OperationalError as error:
                    if getattr(error,"sqlite_errorcode",0)&255 not in {sqlite3.SQLITE_BUSY,sqlite3.SQLITE_LOCKED} or attempt==3:
                        raise
                    time.sleep(.02*(attempt+1))
            raise sqlite3.OperationalError("Conversation changed concurrently; retry required")

    def snapshot(self, cid, recent):
        self.ensure()
        with self.connection() as db:
            row = db.execute("SELECT * FROM conversation_memory WHERE cid=?",(cid,)).fetchone()
            if not row:
                return None
            turns = [dict(r) for r in db.execute("SELECT * FROM conversation_memory_messages WHERE cid=? ORDER BY ordinal DESC LIMIT 30",(cid,))]
        return {"cid":cid,"summary":row["summary"],"structured":json.loads(row["structured"]),
                "short_term":recent(self.turns(list(reversed(turns)))),"message_count":row["message_count"],
                "revision":row["revision"],"dirty":bool(row["dirty"])}

    def origin(self, cid, mid, actor=None):
        self.ensure()
        with self.connection() as db:
            if actor:
                db.execute("INSERT OR REPLACE INTO conversation_message_origin VALUES(?,?,?)",(cid,str(mid),actor))
                db.execute("UPDATE conversation_memory_messages SET actor=? WHERE cid=? AND mid=?",(actor,cid,str(mid)))
            row=db.execute("SELECT actor FROM conversation_message_origin WHERE cid=? AND mid=?",(cid,str(mid))).fetchone()
        return row[0] if row else None

    def origins(self, cid):
        self.ensure()
        with self.connection() as db:
            return dict(db.execute('SELECT mid,actor FROM conversation_message_origin WHERE cid=?',(cid,)))

    def draft(self, cid, token, result=None):
        self.ensure()
        with self.connection() as db:
            if result is not None:
                db.execute('DELETE FROM conversation_drafts WHERE created<?',(time.time()-300,))
                db.execute('INSERT OR REPLACE INTO conversation_drafts VALUES(?,?,?,?)',
                           (cid,token,json.dumps(result,ensure_ascii=False),time.time()))
            row=db.execute('SELECT result FROM conversation_drafts WHERE cid=? AND token=? AND created>?',
                           (cid,token,time.time()-300)).fetchone()
        return json.loads(row[0]) if row else None


def safe_error(label, error):
    """Only allow exception class/code: never str(error), URLs, SQL parameters or chat text."""
    print(json.dumps({"event":label,"error":type(error).__name__,
                      "sqlite_code":getattr(error,"sqlite_errorcode",None),
                      "sqlite_name":getattr(error,"sqlite_errorname",None)},ensure_ascii=True),flush=True)
