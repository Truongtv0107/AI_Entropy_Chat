import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


from runtime_fixture import legacy_app as app


class ContextRegressionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent.parent)
        self.db_patch = patch.object(app, 'DB', Path(self.temp.name) / 'test.sqlite3')
        self.db_patch.start()
        app.init()

    def tearDown(self):
        self.db_patch.stop()
        self.temp.cleanup()

    def test_pending_pan005_delivery_question_returns_policy_only(self):
        cid = 'pending-pan005-delivery'
        app.start_order(cid, 'PAN-005', 'Anh Nam')
        before = dict(app.active_order(cid))
        history = [
            {'role': 'assistant', 'content': 'Dell 3400 – mã PAN-005'},
            {'role': 'assistant', 'content': (
                'Tên người nhận: ...\nSố điện thoại: ...\nĐịa chỉ nhận hàng: ...')},
        ]
        with patch.object(app, 'handle_order', side_effect=AssertionError('must not handle order')):
            result = app.prepare_customer_result(app.answer(
                'anh ở Nghệ An liệu bao giờ nhận được', history, cid=cid))

        values = [result.get('text', '')] + list(result.get('parts') or [])
        self.assertIn('ship COD', result['text'])
        self.assertIn('3–4 ngày tùy khu vực', result['text'])
        self.assertNotIn('BẢN THỬ', '\n'.join(values))
        self.assertNotIn('Mã máy', result['text'])
        self.assertNotIn('Tên người nhận', result['text'])
        self.assertEqual(dict(app.active_order(cid)), before)
        self.assertEqual(result.get('sources'), ['policies'])
        self.assertFalse(app.LIVE)

    def test_playful_banter_is_local_and_preserves_pending_order(self):
        cid = 'pending-pan005-playful'
        app.start_order(cid, 'PAN-005', 'Anh Nam')
        before = dict(app.active_order(cid))
        history = [{'role': 'assistant', 'content': 'Dell 3400 – mã PAN-005'}]
        main = 'Dạ, em chỉ có thể hỗ trợ mình mua laptop thôi ạ.'
        approved = set(app.RESPONSE_VARIANTS['romantic_boundary'])
        followup = ('Anh/chị cần mua laptop phục vụ nhu cầu gì, ngân sách bao nhiêu '
                    'để em hỗ trợ chọn máy ạ?')

        with patch.object(app, 'ai_customer_care_route',
                          side_effect=AssertionError('playful banter must stay local')):
            for message in ('em có đi khách ko', 'em co di khach khong',
                            'em đi khách hả', 'có đi khách không em',
                            'em có yêu anh ko', 'em có đi chơi với anh ko',
                            'yêu anh không', 'đi chơi không', 'hẹn hò không',
                            'cho anh xin số', 'anh thích em', 'anh nhớ em quá',
                            'em có người yêu chưa', 'em co chong chua',
                            'đi ăn với anh không', 'đi uống cafe với anh nhé',
                            'gặp riêng không', 'cho anh xin Zalo',
                            'xin Facebook của em', 'em xinh quá làm quen nhé'):
                result = app.prepare_customer_result(
                    app.answer(message, history, cid=cid))
                self.assertEqual(len(result['parts']), 2)
                self.assertIn(result['parts'][0], approved)
                self.assertTrue(result['parts'][0].startswith('Dạ,'))
                self.assertEqual(result['parts'][1], followup)
                self.assertFalse(result['parts'][1].startswith('Dạ,'))
                self.assertEqual(result['text'], '\n\n'.join(result['parts']))
                if message in ('em có yêu anh ko', 'em có đi chơi với anh ko'):
                    self.assertEqual(result['parts'][0], main)
                self.assertFalse(result['handoff'])
                self.assertEqual(dict(app.active_order(cid)), before)

        for real_request in ('cho gặp nhân viên', 'tôi muốn khiếu nại',
                             'em có đi khách ko, cho anh gặp quản lý',
                             'đi chơi game không', 'cho anh xin số máy PAN-035',
                             'shop có giao hàng không', 'yêu cầu bảo hành',
                             'anh thích máy Dell', 'anh nhớ mã máy PAN-005',
                             'số điện thoại đặt hàng là 0901234567',
                             'đi giao hàng cho anh', 'cho gặp nhân viên'):
            self.assertFalse(app.playful_banter_intent(real_request))
        first_boundary = app.romantic_boundary_reply('anh thích em', history)
        repeated_history = history + [{'role': 'assistant', 'content': first_boundary}]
        second_boundary = app.romantic_boundary_reply('anh thích em', repeated_history)
        self.assertNotEqual(first_boundary, second_boundary)
        human = app.faq_dispatch('cho gặp nhân viên', history)
        self.assertTrue(human['handoff'])
        self.assertFalse(app.LIVE)

    def test_study_four_million_cards_match_intro_and_price_window(self):
        history = [
            {'role': 'user', 'content': 'anh cần máy cho học tập'},
            {'role': 'assistant', 'content': 'Anh dự kiến ngân sách khoảng bao nhiêu ạ?'},
        ]
        result = app.prepare_customer_result(app.test_answer('tầm 4tr', history))
        cards = [part for part in result.get('parts', [])
                 if part.lstrip().startswith(('1.', '2.', '3.'))]
        count = len(result['sources'])

        self.assertEqual(count, 3)
        self.assertEqual(len(result['parts']), 4)
        self.assertEqual(len(cards), count)
        self.assertIn(f'{count} lựa chọn', result['parts'][0])
        self.assertNotIn('Chưa cập nhật', result['text'])
        self.assertNotIn('PAN-035', result['sources'])
        self.assertNotIn('cấu hình nhỉnh nhất', result['text'])
        self.assertEqual(result['text'].count('Phù hợp học online.'), 3)
        products = {p['sku']: p for p in app.catalog()}
        for sku in result['sources']:
            self.assertGreaterEqual(products[sku]['price_vnd'], 3_500_000)
            self.assertLessEqual(products[sku]['price_vnd'], 5_000_000)
        self.assertFalse(app.LIVE)

        # Retrieval may return only one document; verified catalog IDs must
        # still render all three cards selected by the plan.
        products = {p['sku']: p for p in app.catalog()}
        docs = [{'id': result['sources'][0], 'kind': 'product',
                 'text': app.product_text(products[result['sources'][0]])}]
        rerendered = app.prepare_customer_result(app.render({
            'product_ids': result['sources'], 'policy_quotes': [],
            'question': 'none', 'handoff': False,
        }, docs, 'học tập tầm 4tr'))
        rerendered_cards = [part for part in rerendered['parts']
                            if part.lstrip().startswith(('1.', '2.', '3.'))]
        self.assertEqual(len(rerendered['parts']), 4)
        self.assertEqual(len(rerendered_cards), 3)
        self.assertEqual(len(rerendered['sources']), 3)
        self.assertEqual(rerendered['text'].count('Phù hợp học online.'), 3)

    def test_office_budget_floor_and_higher_budget_cards(self):
        products = {p['sku']: p for p in app.catalog()}
        for budget_text, lower, upper in (
                ('tầm 3tr', 3_000_000, 4_000_000),
                ('tầm 7tr', 6_500_000, 8_000_000)):
            history = [
                {'role': 'user', 'content': 'anh cần máy làm văn phòng'},
                {'role': 'assistant', 'content': 'Anh dự kiến ngân sách khoảng bao nhiêu ạ?'},
            ]
            result = app.prepare_customer_result(app.test_answer(budget_text, history))
            cards = [part for part in result['parts']
                     if part.lstrip().startswith(('1.', '2.', '3.'))]
            self.assertEqual(len(cards), len(result['sources']))
            self.assertLessEqual(len(cards), 3)
            self.assertNotIn('Chưa cập nhật', result['text'])
            self.assertEqual(result['text'].count('Phù hợp làm việc văn phòng.'), len(cards))
            for sku in result['sources']:
                price = products[sku]['price_vnd']
                self.assertGreaterEqual(price, lower)
                self.assertLessEqual(price, upper)
                self.assertGreaterEqual(price, 3_000_000)

        three_million = app.prepare_customer_result(app.test_answer('tầm 3tr', history))
        self.assertIn('Mức giá cao hơn sẽ có chip/cấu hình khỏe hơn',
                      three_million['text'])
        self.assertFalse(app.LIVE)

    def test_advanced_tasks_require_details_and_verified_discrete_gpu(self):
        for need in ('đồ họa', 'lập trình', 'chơi game'):
            history = [{'role': 'user', 'content': f'anh cần máy {need}'},
                       {'role': 'assistant', 'content': 'Ngân sách bao nhiêu ạ?'}]
            result = app.prepare_customer_result(app.test_answer('tầm 10tr', history))
            self.assertEqual(result['sources'], [])
            self.assertRegex(result['text'].lower(), r'phần mềm|game|tác vụ')

        integrated = {
            'sku': 'TEST-I', 'name': 'Máy GPU tích hợp', 'cpu': 'Intel Core i5',
            'ram_gb': '16', 'ssd_gb': '512', 'gpu': 'Intel Iris Xe',
            'price_vnd': 10_000_000, 'stock': -1,
            'uses': 'chơi game, đồ họa', 'notes': '', 'updated_at': '', '_updated': 0,
        }
        discrete = dict(integrated, sku='TEST-D', name='Máy GPU rời',
                        gpu='NVIDIA RTX 3050', price_vnd=10_500_000)
        with patch.object(app, 'catalog', return_value=[integrated]):
            result = app.advanced_workload_assessment(
                'ngân sách 10 triệu chơi game Valorant')
            self.assertEqual(result['sources'], [])
            self.assertRegex(result['text'].lower(), r'tăng ngân sách|chưa có máy card')
        with patch.object(app, 'catalog', return_value=[integrated, discrete]):
            result = app.advanced_workload_assessment(
                'ngân sách 10 triệu chơi game Valorant')
            self.assertEqual(result['sources'], ['TEST-D'])
            self.assertRegex(result['text'], r'đáp ứng tốt|đáp ứng cơ bản|không phù hợp')
            self.assertIn('RTX 3050', result['text'])
            self.assertNotIn('TEST-I', result['sources'])

        self.assertIn('đồ họa', app.detect_needs('cần card rời để dựng video'))
        self.assertIn('đồ họa', app.detect_needs('card roi edit video'))
        self.assertFalse(app.LIVE)

    def test_light_programming_has_four_million_floor(self):
        history = [{'role': 'user', 'content': 'anh học lập trình, code cơ bản'},
                   {'role': 'assistant', 'content': 'Ngân sách bao nhiêu ạ?'}]
        result = app.prepare_customer_result(app.test_answer('tầm 4tr', history))
        products = {p['sku']: p for p in app.catalog()}
        self.assertTrue(result['sources'])
        self.assertLessEqual(len(result['sources']), 3)
        self.assertEqual(result['text'].count('Phù hợp lập trình nhẹ.'),
                         len(result['sources']))
        self.assertNotIn('Chưa cập nhật', result['text'])
        for sku in result['sources']:
            self.assertGreaterEqual(products[sku]['price_vnd'], 4_000_000)

        for heavy in ('lập trình nặng', 'chạy nhiều máy ảo', 'Docker nhiều',
                      'Android Studio', 'AI/ML'):
            query = f'ngân sách 8 triệu {heavy}'
            response = app.advanced_workload_assessment(query)
            self.assertIsNotNone(response)
            self.assertEqual(response['sources'], [])
        self.assertFalse(app.LIVE)

    def test_surface_followup_keeps_office_consultation(self):
        cid = 'office-surface-followup'
        first = app.consultation_route('tư vấn máy văn phòng', cid)
        second = app.prepare_customer_result(app.consultation_route('tầm 3tr', cid))
        self.assertIn('PAN-037', second['sources'])
        history = [
            {'role': 'user', 'content': 'tư vấn máy văn phòng'},
            {'role': 'assistant', 'content': first['text']},
            {'role': 'user', 'content': 'tầm 3tr'},
            {'role': 'assistant', 'content': second['text']},
            {'role': 'user', 'content': 'cấu hình NEC VH thế nào'},
            {'role': 'assistant', 'content': 'NEC VH – mã PAN-033\nRAM 4 GB · SSD 256 GB'},
        ]
        with app.conn() as c:
            before = dict(c.execute(
                'SELECT budget,needs FROM consultation_sessions WHERE cid=?',
                (cid,)).fetchone())
        result = app.prepare_customer_result(app.answer('con sf thì sao', history, cid=cid))
        self.assertEqual(result['sources'], ['PAN-037'])
        self.assertIn('Surface Go', result['text'])
        self.assertIn('Mã máy: PAN-037', result['text'])
        self.assertIn('Giá: 3.000.000đ', result['text'])
        self.assertIn('RAM 4 GB · SSD 64 GB', result['text'])
        self.assertIn('Pin dùng trên 3 tiếng', result['text'])
        self.assertIn('Phù hợp làm việc văn phòng', result['text'])
        self.assertNotIn('ngân sách', result['text'].lower())
        with app.conn() as c:
            after = dict(c.execute(
                'SELECT budget,needs FROM consultation_sessions WHERE cid=?',
                (cid,)).fetchone())
        self.assertEqual(after, before)

        products = app.catalog()
        surface = next(p for p in products if p['sku'] == 'PAN-037')
        second_surface = dict(surface, sku='PAN-099', name='Surface Pro - RAM 8 GB - Ổ cứng 256 GB')
        ambiguous_history = [{'role': 'assistant', 'content':
                              'Surface Go mã PAN-037\nSurface Pro mã PAN-099'}]
        with patch.object(app, 'catalog', return_value=products + [second_surface]):
            ambiguous = app.recent_brand_or_model_followup(
                'con Surface thì sao', ambiguous_history, cid)
        self.assertIn('đúng mã', ambiguous['text'])
        self.assertEqual(set(ambiguous['sources']), {'PAN-037', 'PAN-099'})
        self.assertFalse(app.LIVE)

    def test_latest_brand_constraint_never_mixes_brands(self):
        products = {p['sku']: p for p in app.catalog()}
        cases = (
            ('Dell', 'Dell'), ('HP', 'HP'), ('NEC', 'NEC'),
            ('Sony VAIO', 'VAIO'), ('Fujitsu', 'Fujitsu'),
            ('Surface', 'Surface'), ('suface', 'Surface'), ('sf', 'Surface'),
            ('MacBook', 'MacBook'), ('Apple', 'MacBook'),
        )
        for alias, expected_brand in cases:
            result = app.prepare_customer_result(
                app.answer(f'có {alias} nào tầm 7tr', [], cid=None))
            self.assertTrue(result['sources'], alias)
            self.assertTrue(all(
                products[sku]['name'].startswith(expected_brand)
                for sku in result['sources']), (alias, result))
            foreign_names = ('HP', 'Dell') if expected_brand == 'Surface' else ()
            for foreign in foreign_names:
                self.assertNotIn(foreign, result['text'])

        surface = app.prepare_customer_result(
            app.answer('có con suface nào tầm 7 tr', [
                {'role': 'user', 'content': 'anh cần máy văn phòng'},
                {'role': 'assistant', 'content': 'Anh muốn tầm giá bao nhiêu?'},
            ]))
        self.assertEqual(surface['sources'], ['PAN-037'])
        self.assertIn('Surface Go', surface['text'])
        self.assertIn('3.000.000', surface['text'])
        self.assertNotIn('HP', surface['text'])
        self.assertNotIn('Dell', surface['text'])
        self.assertIn('cân nhắc', surface['text'])
        self.assertFalse(app.LIVE)

    def test_live_price_commitment_precedes_ai_and_consultation(self):
        greeting = app.prepare_customer_result(app.answer('hi', [], cid='live-price'))
        self.assertEqual(len(greeting['parts']), 3)
        history = [
            {'role': 'user', 'content': 'hi'},
            {'role': 'assistant', 'content': greeting['text']},
        ]
        live_messages = ('anh chốt 2tr5', 'chốt máy 2tr5 qua live',
                         'anh lấy con 2 triệu rưỡi')
        for message in live_messages:
            with patch.object(app, 'ai_customer_care_route',
                              side_effect=AssertionError('live price must precede AI')):
                result = app.prepare_customer_result(
                    app.answer(message, history, cid='live-price'))
            self.assertEqual(set(result['sources']), {'PAN-032', 'PAN-035'})
            self.assertIn('nhiều máy', result['text'])
            self.assertIn('PAN-032', result['text'])
            self.assertIn('PAN-035', result['text'])
            self.assertIn('đúng mã', result['text'])
            self.assertNotRegex(result['text'].lower(), r'học tập|văn phòng|nhu cầu')

        with patch.object(app, 'ai_customer_care_route', return_value=None):
            consultation = app.prepare_customer_result(
                app.answer('anh cần tìm máy 2tr5', history, cid='consult-price'))
        self.assertEqual(consultation['sources'], [])
        self.assertRegex(consultation['text'].lower(),
                         r'nhu cầu|dùng laptop|dùng máy|chủ yếu dùng để')
        self.assertNotIn('đúng mã đang xem trên livestream', consultation['text'])
        self.assertFalse(app.LIVE)


if __name__ == '__main__':
    unittest.main()
