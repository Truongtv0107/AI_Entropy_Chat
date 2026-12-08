import importlib.util
import io
import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager,redirect_stdout
from pathlib import Path

spec=importlib.util.spec_from_file_location('conversation_store_test',Path(__file__).resolve().parents[1]/'conversation_store.py')
module=importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class ConversationStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)/'test.sqlite3'
        self.statements=[]
        with self.connection() as db:
            db.execute('PRAGMA journal_mode=WAL')
        self.store=module.ConversationStore(self.connection,lambda:self.path,self.summarize)

    def tearDown(self):
        self.temp.cleanup()

    @contextmanager
    def connection(self):
        db=sqlite3.connect(self.path,timeout=3)
        db.row_factory=sqlite3.Row
        db.set_trace_callback(self.statements.append)
        try:
            with db:
                yield db
        finally:
            db.close()

    def summarize(self,turns):
        # Independent writes must be possible while summary/catalog work is running.
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            db.rollback()
        return {'last':turns[-1]['content']},'summary'

    def test_unchanged_poll_does_not_write(self):
        history=[{'role':'user','content':'5 triệu văn phòng'}]
        self.store.record('c',['1'],history,analyze=False)
        self.statements.clear()
        self.store.record('c',['1'],history,analyze=False)
        self.assertFalse(any(sql.split()[0].upper() in {'INSERT','UPDATE','DELETE','BEGIN'} for sql in self.statements))

    def test_summary_does_not_hold_writer_transaction(self):
        self.store.record('c',['1'],[{'role':'user','content':'máy văn phòng'}])
        self.assertEqual(self.store.snapshot('c',lambda h:h)['revision'],1)

    def test_order_backfill_edits_and_duplicate_ids(self):
        self.store.record('c',['2','3'],[{'role':'user','content':'b'},{'role':'assistant','content':'c','actor':'bot'}],analyze=False)
        self.store.record('c',['1','2'],[{'role':'user','content':'a'},{'role':'user','content':'b'}],analyze=False)
        self.store.record('c',['3','3'],[{'role':'assistant','content':'c'},{'role':'assistant','content':'c edited'}],analyze=False)
        turns=self.store.turns(self.store.rows('c'))
        self.assertEqual([r['id'] for r in turns],['1','2','3'])
        self.assertEqual(turns[-1]['actor'],'bot')
        self.assertEqual(turns[-1]['content'],'c edited')

    def test_thirty_conversations_and_same_conversation_race(self):
        def write(index):
            self.store.record('c'+str(index),['q'],[{'role':'user','content':str(index)}])
        with ThreadPoolExecutor(max_workers=30) as pool:
            list(pool.map(write,range(30)))
            list(pool.map(lambda i:self.store.record('shared',[str(i)],[{'role':'user','content':str(i)}],analyze=False),range(30)))
        for i in range(30):
            self.assertEqual(self.store.snapshot('c'+str(i),lambda h:h)['structured']['last'],str(i))
        self.assertEqual(len(self.store.rows('shared')),30)

    def test_readonly_error_and_safe_logging(self):
        self.store.ensure()
        @contextmanager
        def readonly():
            db=sqlite3.connect(self.path.as_uri()+'?mode=ro',uri=True)
            db.row_factory=sqlite3.Row
            try:
                with db: yield db
            finally: db.close()
        store=module.ConversationStore(readonly,lambda:self.path,self.summarize)
        with self.assertRaises(sqlite3.OperationalError) as caught:
            store.record('c',['1'],[{'role':'user','content':'private-customer-content'}],analyze=False)
        output=io.StringIO()
        with redirect_stdout(output):module.safe_error('memory_write',caught.exception)
        log=json.loads(output.getvalue())
        self.assertEqual(log['sqlite_name'],'SQLITE_READONLY')
        self.assertNotIn('private-customer-content',output.getvalue())
        self.assertTrue(output.getvalue().isascii())

    def test_old_schema_migration_and_reopen(self):
        with self.connection() as db:
            db.execute('CREATE TABLE conversation_memory(cid TEXT PRIMARY KEY,summary TEXT NOT NULL,structured TEXT NOT NULL,revision INTEGER NOT NULL,message_count INTEGER NOT NULL,updated REAL NOT NULL)')
            db.execute('CREATE TABLE conversation_memory_messages(cid TEXT,mid TEXT,ordinal INTEGER,role TEXT,body TEXT,PRIMARY KEY(cid,mid))')
            db.execute("INSERT INTO conversation_memory VALUES('old','old summary','{}',1,1,0)")
            db.execute("INSERT INTO conversation_memory_messages VALUES('old','1',0,'user','hello')")
        self.store.record('old',['2'],[{'role':'assistant','content':'reply','actor':'bot'}])
        reopened=module.ConversationStore(self.connection,lambda:self.path,self.summarize)
        self.assertEqual(reopened.snapshot('old',lambda h:h)['message_count'],2)


if __name__=='__main__':unittest.main()
