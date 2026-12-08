"""FAQ intent recognizer (stdlib-only). Does not replace catalog/order/policy checks."""
import json
import re
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

DATA = Path(__file__).with_name('faq_intents.json')

def normalize(text):
    x = unicodedata.normalize('NFD', text.casefold()).replace('đ', 'd')
    x = ''.join(c for c in x if unicodedata.category(c) != 'Mn')
    x = re.sub(r'[^a-z0-9\s-]+', ' ', x)
    return ' '.join(x.split())

def classify(message, threshold=0.86):
    """Return {intent, route, score, ...} or None; uncertain inputs fall through to RAG.

    Do not use this matcher to process raw customer phone numbers or addresses.
    The order handler in app.py needs priority while an order is pending.
    """
    if not isinstance(message, str) or not 2 <= len(message) <= 500:
        return None
    q = normalize(message)
    if len(q) < 4 or re.search(r'(?<!\d)(?:0\d{9}|84\d{9})(?!\d)',re.sub(r'\D','',message)):
        return None
    items = json.loads(DATA.read_text(encoding='utf-8'))['intents']
    best = None
    best_score = 0.0
    for item in items:
        for example in item['examples']:
            s = normalize(example)
            if q == s:
                score = 1.0
            else:
                char_ratio = SequenceMatcher(None, q, s).ratio()
                a, b = set(q.split()), set(s.split())
                overlap = len(a & b) / max(len(a | b), 1)
                score = max(char_ratio * 0.94, overlap * 0.92)
            if score > best_score:
                best, best_score = item, score
    if best is None or best_score < threshold:
        return None
    return {'intent':best['intent'],'category':best['category'],
            'route':best['route'],'priority':best['priority'],
            'answer_template':best['answer_template'],'score':round(best_score,3)}

if __name__ == '__main__':
    samples = ['bảo hành bao lâu','có ship tỉnh không','chốt đơn luôn','còn LAP-005 không',
               'máy học lập trình','gặp nhân viên','đơn tôi đến đâu rồi',
               '0901234567', 'xin hỏi laptop chạy phần mềm dựng hình blender giá 8 triệu']
    for sample in samples:
        result = classify(sample)
        print(sample,'=>', result['intent'] if result else 'UNSURE (pass to RAG)')
