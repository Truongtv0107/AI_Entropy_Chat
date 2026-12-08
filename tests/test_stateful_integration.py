import json
import sqlite3
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from runtime_fixture import runtime as a,app as e


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.patches=[]
        def use(target,name,value):
            p=patch.object(target,name,value);p.start();self.patches.append(p)
        use(e,'DB',Path(self.temp.name)/'bot.sqlite3')
        use(e,'TEST_MODE',True)
        use(a.live,'TRACKING_DB',Path(self.temp.name)/'tracking.sqlite3')
        use(a.live,'SOURCES',{'1':('Test page','page-test','not-a-real-key')})
        e.init()
        a.context_store.ensure()
        a.live.initialize_tracking()
        with a.live.open_tracking() as db,db:
            db.execute('CREATE TABLE live_outbox(source TEXT,conversation TEXT,request TEXT,status TEXT,body TEXT,PRIMARY KEY(source,conversation,request))')
        self.conv={'id':'test-c','name':'Test customer','time':'2026-12-08T01:00:00Z','customer':'buyer','kind':'INBOX'}
        self.cid='pancake:1:test-c'
        self.messages=[]

    def tearDown(self):
        for p in reversed(self.patches):p.stop()
        self.temp.cleanup()

    def msg(self,number,text,actor='customer'):
        return {'id':f'm-{number}','message':text,'from':{'id':'buyer'} if actor=='customer' else {'id':'staff','admin_name':'Staff'},
                'inserted_at':f'2026-12-08T01:{number//60%60:02}:{number%60:02}Z'}

    def draft(self,messages,pending=None):
        ids=pending or [messages[-1]['id']]
        def page(source,path,offset=0):
            end=max(0,len(messages)-offset)
            return {'messages':messages[max(0,end-30):end]}
        with patch.object(a.live,'context',return_value=('1','test-c',self.conv,'/mock')), \
             patch.object(a.live,'tracked_messages',return_value=page(None,None)), \
             patch.object(a.live,'read_history',side_effect=page), \
             patch.object(a.live,'pending_ids',return_value=ids):
            return a.live.draft(self.cid,ids,e)

    def test_long_history_sync_past_old_limit_and_restart(self):
        messages=[self.msg(0,'Tầm 5 củ'),self.msg(1,'Văn phòng với đồ họa')]
        messages += [self.msg(i,'Dạ ạ','staff') for i in range(2,351)]
        messages.append(self.msg(351,'Vậy văn phòng thì sao'))
        result=self.draft(messages)
        self.assertIn('PAN-',result['text'])
        snapshot=a.read_conversation_memory(self.cid)
        self.assertEqual(snapshot['structured']['budget_vnd'],5000000)
        self.assertEqual(snapshot['message_count'],352)
        reopened=a._store_module.ConversationStore(lambda:e.conn(),lambda:e.DB,a.structured_conversation_memory,context_version=2)
        self.assertEqual(reopened.snapshot(self.cid,a.short_term_memory)['structured']['needs'],['văn phòng'])

    def test_named_products_reference_and_cached_draft(self):
        messages=[self.msg(0,'thông tin Dell5490'),self.msg(1,'Em gửi Dell5490 PAN-011','staff'),self.msg(2,'thông tin Surface Go'),self.msg(3,'Em gửi PAN-037','staff'),self.msg(4,'thông tin con lúc đầu')]
        first=self.draft(messages)
        self.assertIn('Dell 5490',first['text'])
        self.assertNotIn('Surface Go',first['text'])
        with patch.object(e,'stateful_product_reply',side_effect=AssertionError('Must reuse completed receipt')):
            second=self.draft(messages)
        self.assertEqual(first,second)

    def test_compare_quotes_switch_and_validate_inventory(self):
        prices={p['sku']:p['price_vnd'] for p in a.stock_catalog()}
        messages=[self.msg(0,'so sánh Dell5490 với Surface Go'),self.msg(1,f'PAN-011 giá {prices["PAN-011"]:,}đ + PAN-037 giá {prices["PAN-037"]:,}đ','staff'),self.msg(2,'cho anh con rẻ hơn')]
        selected=self.draft(messages)
        self.assertIn('PAN-037',selected['text'])
        self.assertEqual(e.active_order(self.cid)['sku'],'PAN-037')
        changed=self.draft([*messages,self.msg(3,'đổi sang Dell5490')])
        self.assertIn('PAN-011',changed['text'])
        self.assertEqual(e.active_order(self.cid)['sku'],'PAN-011')
        with e.conn() as db:
            a.ensure_inventory(db)
            db.execute('INSERT OR REPLACE INTO inventory_availability VALUES(?,0)',('PAN-011',))
        sold=self.draft([*messages,self.msg(3,'đổi sang Dell5490'),self.msg(4,'cho anh con này')])
        self.assertIn('hết hàng',sold['text'])

    def test_staff_answer_stale_draft_and_no_send(self):
        messages=[self.msg(0,'thông tin Dell5490')]
        draft=self.draft(messages)
        new=[*messages,self.msg(1,'Em đã gửi đủ cấu hình rồi ạ.','staff')]
        with patch.object(a.live,'tracked_messages',return_value={'messages':new}), \
             patch.object(a.live,'pancake',side_effect=AssertionError('Must never send stale draft')):
            with self.assertRaises(ValueError):
                a.validate_draft_before_send(self.cid,draft['draft_token'],draft['text'],'1',self.conv,'/mock')
        ignored=self.draft(new,['m-0'])
        self.assertTrue(ignored['already_answered'])

    def test_bot_staff_and_customer_provenance_and_raw_only(self):
        a.context_store.origin(self.cid,'m-1','bot')
        with patch.object(e,'openai_json',side_effect=AssertionError('Sync must not call GPT')):
            a.store_pancake_raw_memory('1',self.conv,[self.msg(0,'tầm 5 củ'),self.msg(1,'PAN-011 giá 4tr9','staff'),self.msg(2,'xin ảnh','customer')])
        rows=a.context_store.rows(self.cid)
        self.assertEqual([r['actor'] for r in rows],['customer','bot','customer'])
        self.assertTrue(a.read_conversation_memory(self.cid)['dirty'])

    def test_price_offer_is_not_a_new_budget_consultation(self):
        result=self.draft([self.msg(0,'thông tin Dell5490'),self.msg(1,'giá 6tr2 ạ','staff'),self.msg(2,'6tr dc ko e')])
        self.assertIn('không giảm',result['text'])
        self.assertNotIn('ngân sách',result['text'])
        self.assertNotIn('PAN-',result['text'])

    def test_component_and_price_questions_answer_requested_field(self):
        with e.conn() as db:
            a.ensure_inventory(db)
            db.execute('INSERT INTO inventory_displays VALUES(?,?)',('PAN-011','14'))
        history=[{'role':'user','content':'thông tin Dell5490'},{'role':'assistant','content':'Dell5490 PAN-011'}]
        pin=e.answer('pin sao em',history)
        self.assertIn('3 tiếng',pin['text'])
        self.assertNotIn('Giá ',pin['text'])
        screen=e.answer('màn hình bao nhiêu inch',history)
        self.assertIn('14',screen['text'])
        self.assertNotIn('4.900.000',screen['text'])
        price=e.answer('bn vậy b',history)
        self.assertIn('giá',price['text'])
        self.assertIn('Dell 5490',price['text'])

    def test_human_unknown_model_blocks_old_machine_reply(self):
        result=self.draft([self.msg(0,'Dell5490'),self.msg(1,'thế em có macbook pro2017 đó ạ','staff'),self.msg(2,'tầm 6tr7 ạ','staff'),self.msg(3,'và các thông tin máy')])
        self.assertTrue(result['handoff'])
        self.assertNotIn('PAN-029',result['text'])
        self.assertNotIn('Dell 5490',result['text'])

    def test_photo_request_keeps_matching_image(self):
        with e.conn() as db:
            a.ensure_inventory(db)
            db.execute('INSERT INTO inventory_images VALUES(?,?,?)',('PAN-011','image/png',b'test-image'))
        result=self.draft([self.msg(0,'Dell5490'),self.msg(1,'xin hình máy')])
        self.assertEqual(result['product_photo']['sku'],'PAN-011')

    def test_preview_restores_history_outside_twenty_message_window(self):
        key='demo:preview:context-window-test'
        history=[{'role':'user','content':'tầm 5 củ'},{'role':'user','content':'văn phòng'}]+[{'role':'assistant','content':'Dạ em ghi nhận ạ.'} for _ in range(30)]
        a.remember_conversation(key,[str(i) for i in range(len(history))],history)
        result=a.preview_answer({'session_id':'context-window-test','message':'Vậy văn phòng thì sao'})
        self.assertIn('PAN-',result['text'])
        self.assertNotIn('ngân sách khoảng bao nhiêu',result['text'])

    def test_readonly_memory_does_not_break_inbox_read(self):
        with patch.object(a.context_store,'record',side_effect=sqlite3.OperationalError('attempt to write a readonly database')):
            self.assertFalse(a.store_pancake_raw_memory('1',self.conv,[self.msg(0,'hello')]))

    def test_thirty_parallel_full_contexts(self):
        def request(index):
            start=time.perf_counter()
            cid=f'load-{index}'
            sku='PAN-011' if index%2 else 'PAN-037'
            turns=[{'role':'user','content':f'thông tin {sku}','actor':'customer'}]
            a.remember_conversation(cid,['q'],turns)
            with a.memory_scope(cid):
                result=e.answer(f'thông tin {sku}',[],cid=cid)
            self.assertIn(sku,result['sources'])
            return time.perf_counter()-start
        with ThreadPoolExecutor(max_workers=30) as pool:
            timings=sorted(pool.map(request,range(30)))
        print(json.dumps({'synthetic_clients':30,'p50_seconds':round(timings[15],3),'p95_seconds':round(timings[28],3),'external_api_calls':0}))


if __name__=='__main__':unittest.main()
