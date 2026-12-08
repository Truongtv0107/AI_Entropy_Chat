import copy
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from runtime_fixture import legacy_app as app


def event(mid='m1'):
    return {'page_id': 'p1', 'event_type': 'messaging', 'data': {
        'conversation': {'id': 'c1', 'type': 'INBOX', 'from': {'id': 'customer'}, 'tags': []},
        'message': {'id': mid, 'type': 'INBOX', 'from': {'id': 'customer'}, 'message': 'Tư vấn laptop 12 triệu'}}}


class BotTests(unittest.TestCase):
    def setUp(self):
        self.ai_context_patch = patch.dict(app.os.environ, {'AI_CONTEXT_ROUTER': 'false'})
        self.ai_context_patch.start()
        self.temp = tempfile.TemporaryDirectory()
        self.db_patch = patch.object(app, 'DB', Path(self.temp.name) / 'test.sqlite3')
        self.db_patch.start()
        self.page_patch = patch.object(app, 'PAGE', 'p1')
        self.page_patch.start()
        self.mode_patch = patch.object(app, 'TEST_MODE', False)
        self.mode_patch.start()
        self.catalog_patch = patch.object(app, 'catalog', return_value=[{
            'sku': 'DEMO-01', 'name': 'Laptop mẫu', 'cpu': 'i5', 'ram_gb': '16',
            'ssd_gb': '512', 'gpu': 'Iris', 'price_vnd': 12000000, 'stock': 3,
            'uses': 'văn phòng; học tập', 'notes': 'Dữ liệu mẫu',
            'updated_at': '2026-11-07T00:00:00Z', '_updated': time.time(),
        }])
        self.catalog_patch.start()
        app.init()

    def tearDown(self):
        self.catalog_patch.stop()
        self.mode_patch.stop()
        self.page_patch.stop()
        self.db_patch.stop()
        self.ai_context_patch.stop()
        self.temp.cleanup()

    def test_pancake_duplicate_and_outgoing(self):
        self.assertEqual(app.enqueue(event()), 'queued')
        self.assertEqual(app.enqueue(event()), 'duplicate')
        outgoing = event('m2')
        outgoing['data']['message']['from']['id'] = 'p1'
        self.assertEqual(app.enqueue(outgoing), 'outgoing_ignored')
        with app.conn() as c:
            self.assertEqual(c.execute('SELECT count(*) FROM jobs').fetchone()[0], 1)

    def test_wrong_page_comment_attachment(self):
        e = event()
        e['page_id'] = 'other'
        self.assertEqual(app.enqueue(e), 'ignored')
        e = event()
        e['data']['conversation']['type'] = 'COMMENT'
        self.assertEqual(app.enqueue(e), 'ignored')
        e = event()
        e['data']['message']['message'] = ''
        self.assertEqual(app.enqueue(e), 'ignored_attachment')

    def test_pause_tag_prevents_send(self):
        e = event()
        e['data']['conversation']['tags'] = [123]
        with patch.object(app, 'PAUSE_TAGS', {'123'}):
            app.enqueue(e)
        with app.conn() as c:
            job = c.execute('SELECT * FROM jobs').fetchone()
        with patch.object(app, 'answer') as generate, patch.object(app, 'send') as send:
            app.process(job)
            generate.assert_not_called()
            send.assert_not_called()

    def test_real_rag_retrieval_ranking_and_stale_index(self):
        docs = [('sku', 'Laptop học tập RAM 16 GB', 'product'), ('policy', 'Bảo hành 12 tháng', 'policy')]
        def embed(texts):
            return [[1., 0.] if 'Laptop' in t else [0., 1.] for t in texts]
        with patch.object(app, 'knowledge', return_value=docs), patch.object(app, 'embeddings', side_effect=embed):
            app.index()
            found = app.retrieve('Laptop học tập')
            self.assertEqual([d['id'] for d in found], ['sku'])
            with patch.object(app, 'EMBED', 'changed'):
                with self.assertRaises(ValueError):
                    app.retrieve('Laptop')

    def test_openai_embedding_order(self):
        response = {'data': [
            {'index': 1, 'embedding': [0.0, 1.0]},
            {'index': 0, 'embedding': [1.0, 0.0]},
        ]}
        with patch.object(app, 'AI_PROVIDER', 'openai'), patch.object(app, 'openai_json', return_value=response) as call:
            self.assertEqual(app.embeddings(['a', 'b']), [[1.0, 0.0], [0.0, 1.0]])
            self.assertEqual(call.call_args.args[0], '/embeddings')

    def test_openai_structured_response_is_rendered(self):
        response = {
            'status': 'completed',
            'output': [{'type': 'message', 'content': [{
                'type': 'output_text',
                'text': json.dumps({'product_ids': [], 'policy_quotes': [], 'question': 'budget', 'handoff': False}),
            }]}],
        }
        docs = [{'id': 'DEMO-01', 'kind': 'product', 'text': 'Laptop mẫu'}]
        with patch.object(app, 'TEST_MODE', False), patch.object(app, 'AI_PROVIDER', 'openai'), \
             patch.object(app, 'retrieve', return_value=docs), patch.object(app, 'openai_json', return_value=response) as call:
            result = app.answer('Tư vấn laptop văn phòng ngân sách 15 triệu', [])
            self.assertIn('ngân sách', result['text'])
            self.assertEqual(call.call_args.args[0], '/responses')
            payload = call.call_args.args[1]
            self.assertEqual(payload['text']['format']['type'], 'json_schema')
            self.assertFalse(payload['store'])

    def test_live_answer_collects_context_before_rag(self):
        with patch.object(app, 'TEST_MODE', False), patch.object(app, 'retrieve') as retrieve:
            first = app.answer('Ngân sách 15 triệu', [])
            self.assertIn('15 triệu', first['text'])
            self.assertIn('chủ yếu', first['text'])
            history = [{'role': 'user', 'content': 'Dùng cho văn phòng'}]
            second = app.answer('Tư vấn giúp tôi', history)
            self.assertIn('ngân sách', second['text'])
            retrieve.assert_not_called()

    def test_short_greeting_starts_a_fresh_conversation(self):
        old_history = [
            {'role': 'user', 'content': '15 triệu chơi game'},
            {'role': 'assistant', 'content': app.FALLBACK},
        ]
        for greeting in ('hi', 'hello', 'chào', 'alo', 'xin chào'):
            with self.subTest(greeting=greeting):
                result = app.answer(greeting, old_history)
                self.assertFalse(result['handoff'])
                self.assertIn('ngân sách', result['text'])
                self.assertNotEqual(result['text'], app.FALLBACK)

    def test_messages_after_greeting_do_not_reuse_old_requirements(self):
        history = [
            {'role': 'user', 'content': '15 triệu chơi game'},
            {'role': 'assistant', 'content': app.FALLBACK},
            {'role': 'user', 'content': 'hi'},
            {'role': 'assistant', 'content': 'Em chào anh/chị'},
        ]
        self.assertEqual(app.conversation_query('5tr', history), 'hi\n5tr')

    def test_product_rag_text_contains_price_stock_and_update(self):
        p = app.catalog()[0]
        text = app.product_text(p)
        self.assertIn('12.000.000đ', text)
        self.assertIn('Tồn kho 3', text)
        self.assertIn(p['updated_at'], text)

    def test_render_blocks_unknown_stale_out_of_stock_and_over_budget(self):
        p = {'sku': 'a', 'name': 'Máy A', 'cpu': 'i5', 'ram_gb': '16', 'ssd_gb': '512',
             'gpu': 'Iris', 'price_vnd': 12000000, 'stock': 2, 'uses': 'văn phòng',
             'updated_at': 'now', '_updated': time.time()}
        docs = [{'id': 'a', 'kind': 'product', 'text': 'Máy A'}]
        plan = {'product_ids': ['a', 'invented'], 'policy_quotes': [], 'question': 'none', 'handoff': False}
        with patch.object(app, 'catalog', return_value=[p]):
            self.assertIn('12.000.000', app.render(plan, docs, 'ngân sách 15 triệu')['text'])
            self.assertTrue(app.render(plan, docs, 'dưới 10 triệu')['handoff'])
            p['stock'] = 0
            self.assertTrue(app.render(plan, docs, '')['handoff'])
            p['stock'] = 2
            p['_updated'] -= 90000
            with patch.object(app, 'DATA_APPROVED', True):
                self.assertTrue(app.render(plan, docs, '')['handoff'])

    def test_policy_fabrication_rejected(self):
        docs = [{'id': 'p', 'kind': 'policy', 'text': 'Bảo hành 12 tháng với lỗi nhà sản xuất.'}]
        plan = {'product_ids': [], 'policy_quotes': [{'id': 'p', 'quote': 'Bảo hành 36 tháng'}],
                'question': 'none', 'handoff': False}
        with patch.object(app, 'catalog', return_value=[]):
            self.assertTrue(app.render(plan, docs, '')['handoff'])
            plan['policy_quotes'][0]['quote'] = 'Bảo hành 12 tháng'
            self.assertIn('với lỗi nhà sản xuất', app.render(plan, docs, '')['text'])

    def test_pancake_http_200_success_false_is_failure(self):
        with patch.object(app, 'post_json', return_value={'success': False}):
            with self.assertRaises(RuntimeError):
                app.send('c1', 'Xin chào')

    def test_preview_cannot_send_to_pancake(self):
        with patch.object(app, 'TEST_MODE', True), patch.object(app, 'post_json') as post:
            with self.assertRaises(RuntimeError):
                app.send('c1', 'Dữ liệu mẫu')
            post.assert_not_called()

    def test_local_preview_filters_budget_and_need(self):
        with patch.object(app, 'catalog', wraps=app.catalog):
            result = app.test_answer('Laptop văn phòng dưới 15 triệu')
            self.assertFalse(result['handoff'])
            self.assertIn('DEMO-01', result['text'])
            self.assertNotIn('DEMO-02', result['text'])
            self.assertIn('BẢN THỬ', result['text'])
        self.assertIn('ngân sách', app.test_answer('Laptop văn phòng')['text'])
        self.assertIn('chủ yếu', app.test_answer('Laptop 15 triệu')['text'])

    def test_local_preview_remembers_previous_messages(self):
        history = [
            {'role': 'user', 'content': 'Ngân sách 15 triệu'},
            {'role': 'assistant', 'content': app.QUESTIONS['needs']},
        ]
        with patch.object(app, 'TEST_MODE', True):
            result = app.answer('Dùng học tập và văn phòng', history)
        self.assertFalse(result['handoff'])
        self.assertIn('DEMO-01', result['text'])
        self.assertNotEqual(result['text'], app.QUESTIONS['budget'])

    def test_consultation_understands_natural_child_study_phrase(self):
        cid = 'preview:natural-study'
        with patch.object(app, 'TEST_MODE', True):
            first = app.answer('tư vấn', [], cid=cid)
            self.assertIn('ngân sách', first['text'])
            second = app.answer('2 tr', [], cid=cid)
            self.assertIn('học tập', second['text'])
            third = app.answer('cho con nhà chị học', [], cid=cid)
        self.assertNotIn('shop nhận chốt máy', third['text'].lower())
        self.assertIn('2 triệu', third['text'])

    def test_greeting_is_natural_and_does_not_show_command_menu(self):
        result = app.answer('chào em', [])
        self.assertIn('Em chào', result['text'])
        self.assertNotIn('CHỐT + MÃ', result['text'])
        self.assertNotIn('**', result['text'])

    def test_natural_shopping_phrase_starts_consultation(self):
        cid = 'preview:natural-shopping'
        result = app.answer('anh cần máy cho cu nhà anh học online', [], cid=cid)
        self.assertIn('ngân sách', result['text'])
        self.assertNotIn('gửi mã máy', result['text'].lower())
        with app.conn() as c:
            state = c.execute('SELECT needs FROM consultation_sessions WHERE cid=?', (cid,)).fetchone()
        self.assertEqual(state['needs'], 'học tập')

    def test_natural_family_shopping_keeps_context_across_short_turns(self):
        """A normal three-message sales chat must not fall into generic FAQ."""
        cid = 'preview:natural-family-shopping'
        first = app.answer('anh cần mua máy cho con', [], cid=cid)
        self.assertIn('ngân sách', first['text'])

        second = app.answer('tầm 2 tr', [], cid=cid)
        self.assertIn('2 triệu', second['text'])
        self.assertIn('học tập', second['text'])

        third = app.answer('cho nó học online', [], cid=cid)
        self.assertNotIn('gửi mã máy hoặc cấu hình', third['text'].lower())
        self.assertIn('2 triệu', third['text'])

    def test_budget_and_use_case_is_advice_not_live_price_order(self):
        products = []
        for sku, price in (('026', 1900000), ('025', 1700000), ('024', 1500000)):
            item = copy.deepcopy(app.catalog()[0])
            item.update({'sku': sku, 'name': f'Laptop học tập {sku}',
                         'price_vnd': price, 'stock': 3,
                         'uses': 'học tập; văn phòng'})
            products.append(item)
        with patch.object(app, 'catalog', return_value=products):
            result = app.answer('anh cần mua máy 2 tr cho con học online', [],
                                cid='preview:budget-and-use-case')
        self.assertIn('026', result['text'])
        self.assertIn('học tập', result['text'])
        self.assertNotIn('mã máy đang hiện trên live', result['text'].lower())

    def test_approved_response_examples_vary_with_context(self):
        replies = {
            app.response_phrase('budget', text, [{'role': 'user', 'content': text}])
            for text in ('mua máy cho con', 'cần laptop đi làm', 'tìm máy giúp chị',
                         'anh muốn mua laptop', 'tư vấn máy học tập')
        }
        self.assertGreaterEqual(len(replies), 2)
        self.assertTrue(all('ngân sách' in reply for reply in replies))

    def test_ai_context_is_redacted_before_openai(self):
        response = {
            'status': 'completed',
            'output': [{'type': 'message', 'content': [{'type': 'output_text', 'text': json.dumps({
                'intent': 'consult', 'sku': '', 'budget_vnd': 2000000,
                'needs': ['học tập'], 'confidence': 0.98,
            })}]}],
        }
        history = [{'role': 'user', 'content':
                    'Tên người nhận: Nguyễn Văn A\nSĐT: 0901234567\nĐịa chỉ: 12 Nguyễn Trãi'}]
        with patch.dict(app.os.environ, {'AI_CONTEXT_ROUTER': 'true'}), \
             patch.object(app, 'TEST_MODE', False), \
             patch.object(app, 'AI_PROVIDER', 'openai'), \
             patch.object(app, 'openai_json', return_value=response) as call:
            plan = app.ai_conversation_intent('email a@example.com, cần máy học', history)
        sent = call.call_args.args[1]['input']
        self.assertEqual(plan['intent'], 'consult')
        self.assertNotIn('0901234567', sent)
        self.assertNotIn('Nguyễn Văn A', sent)
        self.assertNotIn('12 Nguyễn Trãi', sent)
        self.assertNotIn('a@example.com', sent)
        self.assertIn('ĐÃ ẨN', sent)

    def test_online_abbreviation_does_not_fall_into_rag(self):
        cid = 'preview:online-abbreviation'
        with patch.object(app, 'TEST_MODE', True), patch.object(app, 'learned_faq_answer') as learned:
            result = app.answer('anh cần mua máy cho đứa trẻ nhà anh học onl', [], cid=cid)
        self.assertIn('ngân sách', result['text'])
        learned.assert_not_called()

    def test_recommendation_reads_like_sales_advice_not_debug_data(self):
        products = []
        for index, price in enumerate((1900000, 1700000, 1500000), 1):
            item = copy.deepcopy(app.catalog()[0])
            item.update({'sku': f'LOW-{index}', 'name': f'Laptop học tập {index}',
                         'price_vnd': price, 'stock': index, 'uses': 'học tập; văn phòng'})
            products.append(item)
        with patch.object(app, 'TEST_MODE', True), patch.object(app, 'catalog', return_value=products):
            result = app.test_answer('ngân sách 2 triệu học tập')
        self.assertIn('em nghiêng về mã', result['text'])
        self.assertIn('Anh/chị muốn em', result['text'])
        self.assertNotIn('Nguồn:', result['text'])
        self.assertNotIn('Cập nhật:', result['text'])
        self.assertNotIn('Giá dữ liệu hiện tại:', result['text'])
        self.assertGreaterEqual(len(result['parts']), 5)
        self.assertIn('1.', result['parts'][1])
        self.assertIn('2.', result['parts'][2])
        self.assertIn('3.', result['parts'][3])

    def test_natural_selection_after_recommendation_starts_order(self):
        products = []
        for sku, price in (('026', 1900000), ('025', 1700000), ('024', 1500000)):
            item = copy.deepcopy(app.catalog()[0])
            item.update({'sku': sku, 'name': f'Laptop mẫu {sku}', 'price_vnd': price,
                         'stock': 3, 'uses': 'học tập; văn phòng'})
            products.append(item)
        history = [{'role': 'assistant', 'content':
                    '1. Laptop mẫu 026 – mã 026\n2. Laptop mẫu 025 – mã 025\n3. Laptop mẫu 024 – mã 024'}]
        with patch.object(app, 'catalog', return_value=products):
            result = app.answer('cho anh lấy mã 025 đi', history, cid='preview:choose-025')
        self.assertIn('Mã máy: 025', result['text'])
        self.assertIn('Tên người nhận:', result['text'])
        self.assertNotIn('Em đây', result['text'])

    def test_compact_vietnamese_budget_2tr5(self):
        self.assertEqual(app.budget_limit('lấy máy 2tr5'), 2_500_000)
        product = copy.deepcopy(app.catalog()[0])
        product.update({'sku': 'LIVE-25', 'name': 'Máy livestream 2tr5',
                        'price_vnd': 2500000, 'stock': 2})
        with patch.object(app, 'catalog', return_value=[product]):
            result = app.answer('lấy máy 2tr5', [], cid='preview:compact-budget')
        self.assertIn('Mã máy: LIVE-25', result['text'])
        self.assertIn('Tên người nhận:', result['text'])

    def test_natural_filler_selection_starts_order(self):
        products = []
        for sku in ('032', '031'):
            item = copy.deepcopy(app.catalog()[0])
            item.update({'sku': sku, 'name': f'Laptop mẫu {sku}', 'stock': 3})
            products.append(item)
        history = [{'role': 'assistant', 'content':
                    'Em chọn mã 032. Nếu muốn tiết kiệm, mình cân nhắc mã 031.'}]
        with patch.object(app, 'catalog', return_value=products):
            result = app.answer('thế để anh mã 032 đó đi', history,
                                cid='preview:natural-filler-choice')
        self.assertIn('Mã máy: 032', result['text'])
        self.assertIn('Tên người nhận:', result['text'])
        self.assertNotIn('Em đây', result['text'])

    def test_natural_request_for_recommended_product_details(self):
        product = copy.deepcopy(app.catalog()[0])
        product.update({'sku': '025', 'name': 'Laptop mẫu 025', 'stock': 3})
        history = [{'role': 'assistant', 'content':
                    'Nếu muốn tiết kiệm thêm, mình cân nhắc mã 025.'}]
        with patch.object(app, 'catalog', return_value=[product]):
            result = app.answer('cho anh thông tin mã 025', history)
        self.assertIn('Mã máy: 025', result['text'])
        self.assertIn('Laptop mẫu 025', result['text'])
        self.assertNotIn('Em đây', result['text'])

    def test_condition_follow_up_uses_recent_product_context(self):
        product = copy.deepcopy(app.catalog()[0])
        product.update({'sku': '025', 'name': 'Laptop mẫu 025'})
        history = [
            {'role': 'assistant', 'content': 'Mã máy: 025\nTên máy: Laptop mẫu 025'},
            {'role': 'user', 'content': 'máy còn tốt không em'},
            {'role': 'assistant', 'content': 'Dạ, máy đã qua sử dụng nhưng vẫn hoạt động tốt ạ.'},
        ]
        with patch.object(app, 'catalog', return_value=[product]):
            result = app.answer('pin ntn em', history)
        self.assertIn('mã 025', result['text'].lower())
        self.assertIn('pin', result['text'].lower())
        self.assertIn('trên 3 tiếng liên tục', result['text'].lower())
        self.assertIn('phụ thuộc', result['text'].lower())
        self.assertNotIn('Em đây', result['text'])
        self.assertFalse(result['handoff'])

    def test_natural_pronoun_selection_starts_checkout(self):
        product = copy.deepcopy(app.catalog()[0])
        product.update({'sku': '025', 'name': 'Laptop mẫu 025', 'stock': 3})
        history = [
            {'role': 'assistant', 'content': 'Mã máy: 025\nTên máy: Laptop mẫu 025'},
            {'role': 'user', 'content': 'pin ntn em'},
            {'role': 'assistant', 'content':
             'Dạ, với mã 025, pin dùng trên 3 tiếng liên tục.'},
        ]
        with patch.object(app, 'catalog', return_value=[product]):
            result = app.answer('thế anh lấy con đó', history,
                                cid='preview:pronoun-checkout')
        self.assertIn('Mã máy: 025', result['text'])
        self.assertIn('Tên người nhận:', result['text'])
        self.assertIn('Số điện thoại:', result['text'])
        self.assertIn('Địa chỉ nhận hàng:', result['text'])
        self.assertNotIn('ngân sách', result['text'].lower())

    def test_product_question_does_not_accidentally_start_order(self):
        product = copy.deepcopy(app.catalog()[0])
        product.update({'sku': '032', 'name': 'Laptop mẫu 032', 'stock': 3})
        history = [{'role': 'assistant', 'content': 'Em đề xuất mã 032.'}]
        with patch.object(app, 'catalog', return_value=[product]), patch.object(app, 'TEST_MODE', True):
            result = app.answer('mã 032 giá bao nhiêu?', history)
        self.assertNotIn('Tên người nhận:', result['text'])

    def test_live_price_order_asks_for_sku_when_price_is_ambiguous(self):
        first = copy.deepcopy(app.catalog()[0])
        first.update({'sku': 'LIVE-A', 'price_vnd': 2500000, 'stock': 2})
        second = {**first, 'sku': 'LIVE-B'}
        with patch.object(app, 'catalog', return_value=[first, second]):
            result = app.answer('để anh con máy 2tr5', [])
        self.assertIn('nhiều máy', result['text'])
        self.assertIn('LIVE-A', result['text'])
        self.assertIn('LIVE-B', result['text'])

    def test_order_confirmation_is_split_into_clear_messages(self):
        result = app.answer('lấy mã DEMO-01', [])
        self.assertEqual(len(result['parts']), 4)
        self.assertIn('chọn mẫu', result['parts'][0])
        self.assertIn('DEMO-01', result['parts'][1])
        self.assertIn('Chính sách', result['parts'][2])
        self.assertIn('Tên người nhận:', result['parts'][3])
        self.assertIn('nhắn OK', result['parts'][3])

    def test_stale_demo_allowed_until_data_is_approved(self):
        app.catalog()[0]['_updated'] = time.time() - 90000
        with patch.object(app, 'TEST_MODE', False), patch.object(app, 'DATA_APPROVED', False):
            result = app.test_answer('Laptop văn phòng dưới 15 triệu', [])
            self.assertFalse(result['handoff'])
            self.assertIn('BẢN THỬ', result['text'])
        plan = {'product_ids': ['DEMO-01'], 'policy_quotes': [], 'question': 'none', 'handoff': False}
        docs = [{'id': 'DEMO-01', 'kind': 'product', 'text': 'Laptop mẫu'}]
        with patch.object(app, 'DATA_APPROVED', True):
            self.assertTrue(app.render(plan, docs, 'văn phòng 15 triệu')['handoff'])

    def test_short_gaming_reply_uses_context_without_repeating(self):
        history = [
            {'role': 'user', 'content': 'hello'},
            {'role': 'assistant', 'content': app.QUESTIONS['budget']},
            {'role': 'user', 'content': '5tr'},
        ]
        result = app.test_answer('gaming', history)
        self.assertFalse(result['handoff'])
        self.assertIn('5 triệu', result['text'])
        self.assertIn('chơi game nào', result['text'])
        self.assertNotIn('học tập, văn phòng', result['text'])

    def test_named_game_without_catalog_match_gives_useful_tradeoff(self):
        result = app.test_answer('5tr chơi Liên Minh', [])
        self.assertFalse(result['handoff'])
        self.assertIn('chưa có máy nào', result['text'])
        self.assertIn('tăng ngân sách', result['text'])

    def test_order_intent_uses_the_only_recent_recommendation(self):
        history = [{'role': 'assistant', 'content': 'Laptop A [DEMO-01]\nNguồn: DEMO-01'}]
        result = app.answer('chốt đơn', history)
        self.assertFalse(result['handoff'])
        self.assertIn('DEMO-01', result['text'])
        self.assertIn('số điện thoại và địa chỉ nhận hàng', result['text'])

    def test_order_with_sku_confirms_once_instead_of_recommending_again(self):
        result = app.answer('lấy mã này DEMO-01', [])
        self.assertFalse(result['handoff'])
        self.assertIn('đã chọn', result['text'])
        self.assertIn('12.000.000đ', result['text'])
        self.assertIn('CHƯA TẠO ĐƠN THẬT', result['text'])
        self.assertIn('số điện thoại và địa chỉ nhận hàng', result['text'])
        self.assertNotIn('lọc được các phương án', result['text'])

    def test_unknown_order_sku_is_rejected(self):
        result = app.answer('chốt mã LAP-999', [])
        self.assertFalse(result['handoff'])
        self.assertIn('không tìm thấy mã LAP-999', result['text'])

    def test_order_collects_phone_and_address_then_confirms(self):
        selected = app.answer('lấy mã DEMO-01', [])
        history = [{'role': 'assistant', 'content': selected['text']}]
        result = app.answer('SĐT 0901234567, địa chỉ 12 Nguyễn Trãi, Hà Nội', history)
        self.assertFalse(result['handoff'])
        self.assertIn('090***567', result['text'])
        self.assertIn('12 Nguyễn Trãi, Hà Nội', result['text'])
        self.assertIn('CHƯA TẠO ĐƠN THẬT', result['text'])

    def test_order_details_ask_only_for_missing_field(self):
        selected = app.answer('lấy mã DEMO-01', [])
        history = [{'role': 'assistant', 'content': selected['text']}]
        result = app.answer('0901234567', history)
        self.assertIn('bổ sung địa chỉ', result['text'])

    def test_order_keeps_phone_when_address_arrives_in_next_message(self):
        selected = app.answer('lấy mã DEMO-01', [])
        history = [
            {'role': 'assistant', 'content': selected['text']},
            {'role': 'user', 'content': '0901234567'},
            {'role': 'assistant', 'content': 'Dạ, em đã nhận được số điện thoại cho mã DEMO-01. Anh/chị bổ sung địa chỉ nhận hàng đầy đủ giúp em ạ.'},
        ]
        result = app.answer('12 Nguyễn Trãi, Hà Nội', history)
        self.assertIn('090***567', result['text'])
        self.assertIn('12 Nguyễn Trãi, Hà Nội', result['text'])

    def test_order_resolves_ordinal_and_price_references(self):
        first = app.catalog()[0]
        second = {**first, 'sku': 'DEMO-02', 'name': 'Laptop đắt hơn', 'price_vnd': 14000000}
        history = [{'role': 'assistant', 'content': 'Máy một [DEMO-01]\nMáy hai [DEMO-02]'}]
        with patch.object(app, 'catalog', return_value=[first, second]):
            self.assertIn('DEMO-02', app.answer('anh lấy con thứ hai', history)['text'])
            self.assertIn('DEMO-01', app.answer('chốt con rẻ hơn', history)['text'])
            self.assertIn('DEMO-02', app.answer('lấy con cuối cùng', history)['text'])

    def test_colloquial_order_phrases_are_recognized(self):
        phrases = [
            'để anh con đấy', 'để chị con đấy', 'anh lấy con đấy',
            'gửi cho anh con đấy', 'anh chị chốt con đấy', 'tôi lấy con đấy',
            'ok lấy con này', 'ưng em này', 'chốt luôn', 'anh mua máy này',
            'giữ máy cho chị', 'đặt hàng nhé', 'lên đơn giúp anh', 'đặt cọc con này',
            'ship con này', 'giao mẫu đó cho tôi', 'múc con này', 'quat con nay',
            'toi lay con day', 'chot luon nhe', 'máy này nhé',
        ]
        history = [{'role': 'assistant', 'content': 'Em đề xuất Laptop mẫu [DEMO-01].'}]
        for phrase in phrases:
            with self.subTest(phrase=phrase):
                result = app.answer(phrase, history)
                self.assertIn('DEMO-01', result['text'])
                self.assertIn('số điện thoại và địa chỉ nhận hàng', result['text'])

    def test_colloquial_order_with_multiple_products_asks_which_one(self):
        products = app.catalog() + [{**app.catalog()[0], 'sku': 'DEMO-02'}]
        history = [{'role': 'assistant', 'content': 'Máy A [DEMO-01]\nMáy B [DEMO-02]'}]
        with patch.object(app, 'catalog', return_value=products):
            result = app.answer('anh lấy con đấy', history)
        self.assertIn('muốn chọn mẫu nào', result['text'])
        self.assertIn('DEMO-01', result['text'])
        self.assertIn('DEMO-02', result['text'])

    def test_preview_http_errors_return_json(self):
        from io import BytesIO
        from unittest.mock import Mock
        cases = [([], 400), ({'message': 'Xin chào', 'session_id': 'test-session'}, 503)]
        with patch.object(app, 'answer', side_effect=RuntimeError('private detail')):
            for payload, status in cases:
                with self.subTest(status=status):
                    body = json.dumps(payload).encode()
                    handler = object.__new__(app.Handler)
                    handler.path = '/test/chat'
                    handler.client_address = ('127.0.0.1', 1234)
                    handler.headers = {'Content-Length': str(len(body))}
                    handler.rfile = BytesIO(body)
                    handler.reply = Mock()
                    handler.do_POST()
                    code, response = handler.reply.call_args.args
                    self.assertEqual(code, status)
                    self.assertIn('error', response)
                    self.assertNotIn('private detail', response['error'])

    def test_worker_persists_failure_handoff_without_live_send(self):
        app.enqueue(event())
        with app.conn() as c:
            job = c.execute('SELECT * FROM jobs').fetchone()
        with patch.object(app, 'LIVE', False), patch.object(app, 'answer', side_effect=RuntimeError()), patch.object(app, 'send') as send:
            app.process(job)
            send.assert_not_called()
        with app.conn() as c:
            job = c.execute('SELECT * FROM jobs').fetchone()
            self.assertEqual(job['status'], 'handoff_draft')
            self.assertTrue(json.loads(job['answer'])['handoff'])


if __name__ == '__main__':
    unittest.main()
