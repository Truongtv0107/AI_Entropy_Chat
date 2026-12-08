"""Deterministic, evidence-based dialogue state. Catalogue facts are never generated."""
from __future__ import annotations

import re


def unique(values):
    return list(dict.fromkeys(values))


class ContextReducer:
    VERSION = 3

    def __init__(self, catalog, fold, budget, needs, confirmation, sanitize):
        self.catalog, self.fold, self.budget = catalog, fold, budget
        self.needs, self.confirmation, self.sanitize = needs, confirmation, sanitize

    def intent(self, text, state):
        q=self.fold(text).strip(' .!?')
        if q in {'ok','oki','oke','okay','ok a','da ok','dong y','xac nhan','dung roi','ok em','oke em'}:
            return 'confirm_order' if state.get('order_status')=='awaiting_confirmation' else 'acknowledge'
        if re.search(r'\b(?:huy don|khong lay nua|khong mua nua)\b',q): return 'cancel_order'
        if re.search(r'\b(?:doi|chuyen)\b',q) and not re.search(r'\b(?:doi tra|doi 1|doi mot|doi ram|doi ssd|doi o cung)\b',q): return 'change_product'
        if re.search(r'\b(?:nang|lap them|gan them|them ram|them bo nho)\b',q): return 'upgrade'
        if re.search(r'\b(?:giam|bot|dung gia|gia co dinh|thuong luong)\b',q): return 'negotiate'
        if state.get('focus_skus') and self.budget(text) is not None and re.search(r'\b(?:dc|duoc|chot)\b.{0,15}\b(?:khong|ko|k)\b',q): return 'negotiate'
        if re.search(r'\b(?:so sanh|khac nhau|hon nhau|con nao hon|con nao tot|voi nhau|vs)\b',q): return 'compare_products'
        if re.search(r'\b(?:loi|hong|khong len|khong chay|khong nhan|khong ket noi)\b',q) and re.search(r'\b(?:da mua|mua roi|nhan roi|nhan may|dang dung|may cua)\b',q): return 'technical_support'
        if re.search(r'\b(?:bao hanh|doi tra|kiem hang|dong kiem|phi ship|giao hang|dia chi|cua hang|gio mo cua)\b',q): return 'policy_question'
        if re.search(r'\b(?:lay|chon|chot|giu|cho (?:anh|chi|em|co|chu|toi|minh))\b',q) and self.explicit(text)[0] and not re.search(r'\b(?:thong tin|thong so|chi tiet|gia|bao nhieu|khong|ko|duoc|xin anh|xin hinh)\b|\?',q): return 'select_product'
        if re.search(r'\b(?:thong tin|cau hinh|thong so|chi tiet|gia|bao nhieu|bao tien|nhieu tien|bn|pin|man hinh|camera|mic|loa|ram|ssd|bo nho|con hang|xin anh|xin hinh|gui anh|gui hinh|cho xem)\b',q): return 'product_question'
        if re.search(r'\bcho (?:anh|chi|em|co|chu|toi|minh)\b',q) and self.explicit(text)[0]: return 'select_product'
        if re.search(r'\b(?:lay|chon|chot|giu|cho (?:anh|chi|em|co|chu|toi|minh) (?:con|may|mau))\b',q): return 'select_product'
        if self.budget(text) is not None or self.needs(text) or re.search(r'\b(?:tu van|tim may|may nao|con nao|muon mua|can mua|con (?:con|mau|may) khac)\b',q): return 'consult'
        if re.search(r'\b(?:cam on|thank)\b',q): return 'thanks'
        if re.fullmatch(r'(?:chao|xin chao|hello|hi)(?: .*)?',q): return 'greeting'
        return 'unknown'

    def _index(self, products):
        self.products={p['sku']:p for p in products}
        self.models={}
        for p in products:
            name=self.fold(p['name'].split(' - ',1)[0])
            self.models.setdefault(name,[]).append(p['sku'])
        self.aliases={}
        for name,skus in self.models.items():
            aliases=[name]
            if 'surface go' in name: aliases+=['sf go','sfgo','suface go']
            if name.startswith('nec') and 'x360' in name: aliases+=['nec chrome','nec chromebook']
            if 'vaio' in name: aliases+=['sony vaio','vaio']
            for alias in aliases:
                self.aliases[alias]=unique(self.aliases.get(alias,[])+skus)
        self.patterns=[(re.compile(r'(?<!\w)'+r'\s*'.join(re.escape(p) for p in name.split())+r'(?!\w)'),skus)
                       for name,skus in sorted(self.aliases.items(),key=lambda item:-len(item[0]))]

    def explicit(self, text):
        q=self.fold(text)
        codes=re.findall(r'\bpan[-\s]?(\d{3})\b',q)
        unknown=[f'PAN-{n}' for n in codes if f'PAN-{n}' not in self.products]
        found=[]
        for sku in self.products:
            if re.search(r'(?<![\w.-])'+re.escape(self.fold(sku))+r'(?![\w.-])',q): found.append(sku)
        if codes: found=unique(found+[f'PAN-{n}' for n in codes if f'PAN-{n}' in self.products])
        if not found:
            for pattern,skus in self.patterns:
                if pattern.search(q): found+=skus
        found=unique(found)
        # A family name is not evidence for an unlisted generation/model.
        if not codes and re.search(r'\bmacbook\s*(?:pro|air|\d{4})',q):
            specific=[sku for sku in found if re.search(r'\b(?:pro|air|\d{4})',self.fold(self.products[sku]['name']))]
            if not specific:return [],'unknown_product'
            found=specific
        ram=re.search(r'\bram\s*(\d+)\s*(?:gb|g)?\b|(?<=\d)r(\d+)(?=ssd|s\d|\b)',q)
        ram_value=next((value for value in ram.groups() if value),None) if ram else None
        ssd=re.search(r'(?<![a-z])(?:ssd|o cung|bo nho)\s*(\d+)\s*(?:gb|g)?\b',q)
        if re.search(r'\b(?:nang|lap them|gan them|them ram|them bo nho)\b',q):ram=ssd=None
        if found and (ram or ssd):
            filtered=[sku for sku in found if (not ram or str(self.products[sku]['ram_gb'])==ram_value) and (not ssd or str(self.products[sku]['ssd_gb'])==ssd[1])]
            if not filtered: return [],'configuration_unavailable'
            found=filtered
        if unknown: return [],'unknown_product'
        if not found and re.search(r'\b(?:dell|hp|surface)\s*\d{3,5}\b',q): return [],'unknown_product'
        return found,None

    def resolve(self, text, state):
        found,error=self.explicit(text)
        if found or error: return found,error or 'explicit'
        q=self.fold(text)
        groups=state.get('product_groups',[])
        focus=state.get('focus_skus',[])
        offered=state.get('offered_skus',[])
        if re.search(r'\b(?:luc dau|ban dau|dau tien)\b',q):
            return (groups[0] if groups else []),'first_product'
        if re.search(r'\b(?:ca hai|ca 2|hai con|2 con|hai may|2 may)\b',q):
            return unique(offered or focus),'multiple_reference'
        if re.search(r'\b(?:re hon|dat hon|gia thap hon|gia cao hon)\b',q):
            candidates=unique(offered or focus)
            if len(candidates)<2: return [],'ambiguous_reference'
            prices={sku:state.get('quotes',{}).get(sku,{}).get('amount_vnd',self.products[sku]['price_vnd']) for sku in candidates if sku in self.products}
            target=(max if re.search(r'\b(?:dat hon|cao hon)\b',q) else min)(prices.values())
            return [sku for sku,price in prices.items() if price==target],'relative_price'
        if re.search(r'\b(?:con|may|mau|chiec|cai)\s+(?:nay|do|day|kia|vua roi)\b',q):
            return list(focus),'current_reference' if len(focus)==1 else 'ambiguous_reference'
        if self.intent(text,state)=='product_question' and len(focus)==1:
            return list(focus),'current_question'
        return [],None

    def _price(self,text):
        q=self.fold(text)
        literal=re.search(r'\b(?:gia|bao gia|tong)\s*[:=]?\s*(\d{1,3}(?:[., ]\d{3})+)\s*(?:d|vnd)?\b',q)
        return int(re.sub(r'\D','',literal[1])) if literal else self.budget(text)

    def reduce(self, history):
        self._index(self.catalog())
        state={'context_version':self.VERSION,'budget_vnd':None,'needs':[], 'ram_gb':None,'ssd_gb':None,
               'brand':None,'focus_skus':[],'current_sku':None,'candidate_skus':[], 'discussed_skus':[],
               'product_groups':[],'offered_skus':[],'selected_sku':None,'selected_skus':[],
               'quotes':{},'quoted_price_vnd':None,'product':None,'order_status':'consulting',
               'intent':'unknown','resolution':None,'last_customer_question':'','last_staff_message':'',
               'events':[]}
        prefix=[]
        previous_actor=None
        for number,turn in enumerate(history):
            text=turn.get('content','')
            mid=str(turn.get('id',number))
            actor=turn.get('actor') or ('customer' if turn.get('role')=='user' else 'staff')
            q=self.fold(text)
            if actor=='customer':
                intent=self.intent(text,state)
                found,reason=self.resolve(text,state)
                state['intent']=intent
                state['resolution']=reason
                state['last_customer_question']=self.sanitize(text)
                needs=self.needs(text)
                if needs:
                    state['needs']=needs
                amount=self.budget(text)
                if amount is not None and intent=='consult': state['budget_vnd']=amount
                for field,pattern in [('ram_gb',r'\bram\s*(\d+)'),('ssd_gb',r'\b(?:ssd|o cung|bo nho)\s*(\d+)')]:
                    value=re.search(pattern,q)
                    if value:state[field]=int(value[1])
                explicit,_=self.explicit(text)
                if explicit:
                    state['unverified_product']=False
                    if explicit not in state['product_groups']:state['product_groups'].append(explicit)
                    state['discussed_skus']=unique(state['discussed_skus']+explicit)
                if found:
                    state['focus_skus']=found
                elif reason in {'unknown_product','configuration_unavailable','ambiguous_reference'}:
                    state['focus_skus']=[]
                if intent=='compare_products':
                    if not found:state['focus_skus']=list(state['offered_skus'])
                    state['order_status']='comparing'
                if intent=='negotiate':
                    state['order_status']='negotiating'
                    if amount is not None: state['offer_vnd']=amount
                elif intent=='change_product':
                    state['order_status']='changing_product'
                    if found and len(found)==1 and state['selected_sku']:
                        state['selected_sku']=found[0];state['selected_skus']=found
                elif intent=='select_product' and found:
                    state['selected_skus']=found
                    state['selected_sku']=found[0] if len(found)==1 else None
                    state['order_status']='collecting_details' if len(found)==1 else 'multi_product_order'
                elif intent=='confirm_order' and self.confirmation(prefix):state['order_status']='confirmed'
                elif intent=='cancel_order':state['order_status']='cancel_requested'
                state['events'].append({'mid':mid,'intent':intent,'focus_skus':list(state['focus_skus'])})
            else:
                state['last_staff_message']=self.sanitize(text)
                found,error=self.explicit(text)
                if error=='unknown_product':
                    state['focus_skus']=[]
                    state['unverified_product']=True
                elif found:
                    state['unverified_product']=False
                if found:
                    if previous_actor in {'staff','bot'}:
                        state['offered_skus']=unique(state['offered_skus']+found)
                    else:state['offered_skus']=found
                    state['discussed_skus']=unique(state['discussed_skus']+found)
                    if found not in state['product_groups']:state['product_groups'].append(found)
                    # Do not arbitrarily focus the last card in a multi-card recommendation.
                    switched=state['intent'] in {'change_product','consult'} and len(found)==1 and re.search(r'\b(?:co|gui|xem|mau|may|con)\b',q)
                    if switched:
                        state['offered_skus']=found
                    if not state['focus_skus'] or state.get('focus_from_offer') or switched:
                        state['focus_skus']=list(state['offered_skus']);state['focus_from_offer']=True
                    for line in re.split(r'[\n+;]',text):
                        quoted,_=self.explicit(line)
                        amount=self._price(line)
                        if len(quoted)==1 and amount:
                            state['quotes'][quoted[0]]={'amount_vnd':amount,'actor':actor,'mid':mid}
                elif not error and len(state['focus_skus'])==1 and re.search(r'\b(?:gia|tam|khoang|hon)\b',q) and not re.search(r'\b(?:coc|con lai|nang|them|do hoa|ngan sach)\b',q):
                    amount=self._price(text)
                    if amount:state['quotes'][state['focus_skus'][0]]={'amount_vnd':amount,'actor':actor,'mid':mid}
                if self.confirmation([{'role':'assistant','content':text}]):state['order_status']='awaiting_confirmation'
            if actor=='customer' and state['focus_skus']:state['focus_from_offer']=False
            state['current_sku']=state['focus_skus'][0] if len(state['focus_skus'])==1 else None
            previous_actor=actor
            prefix.append({'role':'user' if actor=='customer' else 'assistant','content':text})
        state['events']=state['events'][-40:]
        state['candidate_skus']=list(state['focus_skus'])
        sku=state['current_sku']
        if sku in self.products:
            item=self.products[sku]
            state['product']={key:item.get(key) for key in ('sku','name','price_vnd','ram_gb','ssd_gb','screen_inches','operating_system')}
            state['quoted_price_vnd']=state['quotes'].get(sku,{}).get('amount_vnd')
        state['message_count']=len(history)
        summary=[]
        if state['budget_vnd'] is not None:summary.append('Ngân sách: '+str(state['budget_vnd'])+' VND')
        if state['needs']:summary.append('Nhu cầu: '+', '.join(state['needs']))
        summary.append('Sản phẩm đã trao đổi: '+', '.join(state['discussed_skus']))
        summary.append('Đang tập trung: '+', '.join(state['focus_skus']))
        for code,quote in state['quotes'].items():summary.append(f'Giá đã báo {code}: {quote["amount_vnd"]} VND ({quote["actor"]})')
        summary.append('Trạng thái: '+state['order_status'])
        return state,'\n'.join(summary)
