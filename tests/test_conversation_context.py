import importlib.util
import re
import unittest
import unicodedata
from pathlib import Path

spec=importlib.util.spec_from_file_location('context_reducer_test',Path(__file__).resolve().parents[1]/'conversation_context.py')
context=importlib.util.module_from_spec(spec)
spec.loader.exec_module(context)

PRODUCTS=[
    {'sku':'PAN-011','name':'Dell 5490 - RAM 8 GB - Ổ cứng 256 GB','ram_gb':'8','ssd_gb':'256','price_vnd':4900000,'stock':2},
    {'sku':'PAN-037','name':'Surface Go - RAM 4 GB - Ổ cứng 64 GB','ram_gb':'4','ssd_gb':'64','price_vnd':2800000,'stock':2},
    {'sku':'PAN-005','name':'Dell 3400 - RAM 8 GB - Ổ cứng 256 GB','ram_gb':'8','ssd_gb':'256','price_vnd':4500000,'stock':2},
    {'sku':'PAN-002','name':'Dell 3400 - RAM 4 GB - Ổ cứng 128 GB','ram_gb':'4','ssd_gb':'128','price_vnd':3500000,'stock':2},
]

def fold(text):
    return ''.join(c for c in unicodedata.normalize('NFD',text.lower().replace('đ','d')) if not unicodedata.combining(c))

def budget(text):
    q=fold(text)
    match=re.search(r'(\d+)(?:\s*(?:tr|trieu|cu))\s*(\d*)',q)
    return int((int(match[1])+(int(match[2])/10**len(match[2]) if match[2] else 0))*1000000) if match else None

def needs(text):
    return [label for needle,label in [('van phong','văn phòng'),('do hoa','đồ họa'),('hoc','học tập')] if needle in fold(text)]

def confirmation(history):
    return bool(history and history[-1]['role']=='assistant' and 'nhắn OK' in history[-1]['content'] and 'tạo vận đơn' in history[-1]['content'])

def reducer():
    return context.ContextReducer(lambda:PRODUCTS,fold,budget,needs,confirmation,lambda text:text)

def turn(text,actor='customer',mid=None):
    return {'id':mid or text,'actor':actor,'role':'user' if actor=='customer' else 'assistant','content':text}


class ContextTests(unittest.TestCase):
    def test_explicit_switch_and_reference(self):
        state,_=reducer().reduce([turn('thông tin Dell5490'),turn('con này ram bao nhiêu'),turn('xem sf go'),turn('máy đó pin sao')])
        self.assertEqual(state['current_sku'],'PAN-037')
        self.assertEqual(state['discussed_skus'],['PAN-011','PAN-037'])
        self.assertEqual(state['intent'],'product_question')

    def test_ambiguous_does_not_choose_variant(self):
        state,_=reducer().reduce([turn('thông tin Dell 3400'),turn('cho anh con này')])
        self.assertIsNone(state['current_sku'])
        self.assertIsNone(state['selected_sku'])

    def test_multiple_price_quotes_and_cheaper(self):
        history=[turn('so sánh Dell5490 với Surface Go'),turn('PAN-011 giá 4tr8 + PAN-037 giá 2tr7','staff'),turn('cho anh con rẻ hơn')]
        state,_=reducer().reduce(history)
        self.assertEqual(state['quotes']['PAN-011']['amount_vnd'],4800000)
        self.assertEqual(state['quotes']['PAN-037']['actor'],'staff')
        self.assertEqual(state['selected_sku'],'PAN-037')

    def test_first_reference_and_order_change(self):
        history=[turn('Dell5490'),turn('cho anh Surface Go'),turn('đổi sang con lúc đầu')]
        state,_=reducer().reduce(history)
        self.assertEqual(state['current_sku'],'PAN-011')
        self.assertEqual(state['order_status'],'changing_product')

    def test_ack_is_not_confirmation_and_actor_is_preserved(self):
        state,_=reducer().reduce([turn('Dell5490'),turn('OK')])
        self.assertNotEqual(state['order_status'],'confirmed')
        state,_=reducer().reduce([turn('Dell5490'),turn('Nếu đúng vui lòng nhắn OK để tạo vận đơn','bot'),turn('OK')])
        self.assertEqual(state['order_status'],'confirmed')

    def test_budget_slots_and_long_conversation(self):
        history=[turn('Tầm 5 củ'),turn('văn phòng ram 8 ssd 256')]+[turn('dạ','staff') for _ in range(150)]+[turn('vậy văn phòng thì sao')]
        state,_=reducer().reduce(history)
        self.assertEqual((state['budget_vnd'],state['ram_gb'],state['ssd_gb']),(5000000,8,256))
        self.assertEqual(state['needs'],['văn phòng'])

    def test_unknown_model_and_unknown_code_do_not_reuse_old(self):
        for query in ['thông tin PAN-999','thông tin Dell9999','Dell3400 ram 32']:
            state,_=reducer().reduce([turn('Dell5490'),turn(query)])
            self.assertIsNone(state['current_sku'],query)

    def test_multi_card_offer_does_not_focus_last_card(self):
        state,_=reducer().reduce([turn('tư vấn'),turn('PAN-011 giá 4tr9','bot'),turn('PAN-037 giá 2tr8','bot'),turn('con đó thế nào')])
        self.assertIsNone(state['current_sku'])
        self.assertEqual(state['resolution'],'ambiguous_reference')

    def test_human_switches_product_and_quotes_in_separate_message(self):
        history=[turn('Dell5490'),turn('còn mẫu khác không'),turn('Em có Surface Go đó ạ','staff'),turn('tầm 2tr7 ạ','staff'),turn('thông tin máy')]
        state,_=reducer().reduce(history)
        self.assertEqual(state['current_sku'],'PAN-037')
        self.assertEqual(state['quotes']['PAN-037']['amount_vnd'],2700000)

    def test_upgrade_target_is_not_an_in_stock_variant(self):
        state,_=reducer().reduce([turn('Dell5490 nâng RAM 16 được không')])
        self.assertEqual(state['current_sku'],'PAN-011')
        self.assertEqual(state['intent'],'upgrade')

    def test_generic_macbook_does_not_match_pro_generation(self):
        rows=[*PRODUCTS,{'sku':'PAN-029','name':'MacBook - RAM 4 GB - Ổ cứng 128 GB','ram_gb':'4','ssd_gb':'128','price_vnd':3500000,'stock':2}]
        r=context.ContextReducer(lambda:rows,fold,budget,needs,confirmation,lambda text:text)
        state,_=r.reduce([turn('Dell5490'),turn('em có macbook pro2017 đó','staff'),turn('và các thông tin máy')])
        self.assertIsNone(state['current_sku'])
        self.assertTrue(state['unverified_product'])

    def test_compact_human_configuration_resolves_vaio_variant(self):
        rows=[*PRODUCTS,{'sku':'PAN-038','name':'VAIO - RAM 8 GB - Ổ cứng 128 GB','ram_gb':'8','ssd_gb':'128','price_vnd':4200000,'stock':2},
              {'sku':'PAN-039','name':'VAIO - RAM 8 GB - Ổ cứng 512 GB','ram_gb':'8','ssd_gb':'512','price_vnd':5400000,'stock':2}]
        r=context.ContextReducer(lambda:rows,fold,budget,needs,confirmation,lambda text:text)
        state,_=r.reduce([turn('vaio sony chip i3r8ssd128','staff'),turn('gửi hình em xem')])
        self.assertEqual(state['current_sku'],'PAN-038')

    def test_labelled_accuracy(self):
        cases=[
            (['thông tin Dell5490'],'PAN-011','product_question'),
            (['thông tin Dell5490','pin con này sao'],'PAN-011','product_question'),
            (['thông tin Dell5490','cho anh Surface Go'],'PAN-037','select_product'),
            (['Dell5490','Surface Go','thông tin con lúc đầu'],'PAN-011','product_question'),
            (['Dell5490','bớt cho anh được không'],'PAN-011','negotiate'),
            (['Dell5490','4tr5 được không'],'PAN-011','negotiate'),
            (['Dell5490','nâng ram được không'],'PAN-011','upgrade'),
            (['Dell5490','đổi sang Surface Go'],'PAN-037','change_product'),
            (['Dell5490','hủy đơn'],'PAN-011','cancel_order'),
            (['Dell5490','ok'],'PAN-011','acknowledge'),
            (['Dell5490','bao hanh the nao'],'PAN-011','policy_question'),
            (['Dell3400 ram 8 ssd 256'],'PAN-005','product_question'),
            (['Dell5490','thông tin PAN-999'],None,'product_question'),
            (['Dell5490','thông tin Dell9999'],None,'product_question'),
            (['tầm 5 củ','văn phòng'],None,'consult'),
            (['đã nhận máy rồi không lên'],None,'technical_support'),
        ]
        product_ok=intent_ok=0
        for messages,expected_sku,expected_intent in cases:
            state,_=reducer().reduce([turn(t) for t in messages])
            product_ok+=state['current_sku']==expected_sku
            intent_ok+=state['intent']==expected_intent
            self.assertEqual((state['current_sku'],state['intent']),(expected_sku,expected_intent),messages)
        print(f'Labelled fixture: Product Context Accuracy={product_ok}/{len(cases)}; Intent Accuracy={intent_ok}/{len(cases)} (synthetic, not production).')


if __name__=='__main__':unittest.main()
