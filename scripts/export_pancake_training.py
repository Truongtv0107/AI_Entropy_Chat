#!/usr/bin/env python3
"""Export anonymized Q&A candidates from delivered Pancake conversations."""

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
API = "https://pages.fm/api/public_api/v2"
POS_API = "https://pos.pages.fm/api/v1"


def load_env():
    path = ROOT / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if line.strip() and not line.lstrip().startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"'))


def api_get(path, params):
    url = f"{API}{path}?{urlencode(params, doseq=True)}"
    request = Request(url, headers={"Accept": "application/json", "User-Agent": "CHATBOT_CTY/1.0"})
    for attempt in range(5):
        try:
            with urlopen(request, timeout=60) as response:
                return json.load(response)
        except HTTPError as exc:
            if exc.code != 429 or attempt == 4:
                detail = exc.read(500).decode("utf-8", "replace")
                raise RuntimeError(f"Pancake API HTTP {exc.code}: {detail}") from exc
            time.sleep(2 ** attempt)


def pos_get(path, api_key, **params):
    params["api_key"] = api_key
    url = f"{POS_API}{path}?{urlencode(params, doseq=True)}"
    request = Request(url, headers={"Accept": "application/json", "User-Agent": "CHATBOT_CTY/1.0"})
    for attempt in range(5):
        try:
            with urlopen(request, timeout=60) as response:
                payload = json.load(response)
            if isinstance(payload, dict) and payload.get("success") is False:
                raise RuntimeError("Pancake POS từ chối yêu cầu: " + str(payload.get("message") or payload.get("error")))
            return payload
        except HTTPError as exc:
            if exc.code != 429 or attempt == 4:
                detail = exc.read(500).decode("utf-8", "replace")
                raise RuntimeError(f"Pancake POS HTTP {exc.code}: {detail}") from exc
            time.sleep(2 ** attempt)


def list_value(payload, *names):
    if isinstance(payload, list):
        return payload
    if not isinstance(payload, dict):
        return []
    for name in names:
        value = payload.get(name)
        if isinstance(value, list):
            return value
    data = payload.get("data")
    if isinstance(data, dict):
        return list_value(data, *names)
    return []


def tag_tokens(conversation):
    values = conversation.get("tags") or conversation.get("conversation_tags") or []
    result = set()
    for tag in values:
        if isinstance(tag, dict):
            for key in ("id", "tag_id", "name", "text"):
                if tag.get(key) is not None:
                    result.add(str(tag[key]).strip().casefold())
        elif tag is not None:
            result.add(str(tag).strip().casefold())
    return result


PRIVATE_LINE = re.compile(
    r"(?im)^.*\b(?:sđt|sdt|điện thoại|dien thoai|phone|địa chỉ|dia chi|address|"
    r"người nhận|nguoi nhan|họ tên|ho ten|tên khách|ten khach)\b.*$"
)
PHONE = re.compile(r"(?<!\d)(?:\+?84|0)[\s.()-]*\d(?:[\s.()-]*\d){7,10}(?!\d)")
EMAIL = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I)
URL = re.compile(r"https?://\S+", re.I)


def anonymize(text):
    text = PRIVATE_LINE.sub("[THÔNG TIN NHẬN HÀNG ĐÃ ẨN]", text or "")
    text = PHONE.sub("[SỐ ĐIỆN THOẠI]", text)
    text = EMAIL.sub("[EMAIL]", text)
    text = URL.sub("[LIÊN KẾT]", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def message_text(message):
    value = message.get("message") or message.get("text") or message.get("content") or ""
    if isinstance(value, dict):
        value = value.get("text") or value.get("message") or ""
    return anonymize(str(value))


def sender_id(message):
    sender = message.get("from") or message.get("sender") or {}
    if isinstance(sender, dict):
        return str(sender.get("id") or sender.get("page_id") or "")
    return str(sender)


def qa_pairs(messages, page_id):
    pairs = []
    pending_customer = []
    pending_staff = []

    def flush():
        if pending_customer and pending_staff:
            question = "\n".join(pending_customer).strip()
            answer = "\n".join(pending_staff).strip()
            if len(question) >= 2 and len(answer) >= 2:
                pairs.append({"messages": [
                    {"role": "user", "content": question},
                    {"role": "assistant", "content": answer},
                ]})
        pending_customer.clear()
        pending_staff.clear()

    ordered = sorted(messages, key=lambda item: str(item.get("inserted_at") or item.get("created_at") or ""))
    for message in ordered:
        text = message_text(message)
        if not text:
            continue
        is_staff = sender_id(message) == page_id or bool(message.get("from_page"))
        if is_staff:
            pending_staff.append(text)
        else:
            if pending_staff:
                flush()
            pending_customer.append(text)
    flush()
    return pairs


def conversation_id(item):
    return str(item.get("id") or item.get("conversation_id") or item.get("conversation", {}).get("id") or "")


def pos_messages(shop_id, order_id, api_key):
    all_messages = []
    current_count = 0
    for _ in range(100):
        payload = pos_get(
            f"/shops/{shop_id}/orders/{order_id}/messages",
            api_key,
            current_count=current_count,
        )
        batch = list_value(payload, "messages", "items", "data")
        if not batch:
            break
        known = {str(item.get("id")) for item in all_messages if item.get("id") is not None}
        fresh = [item for item in batch if item.get("id") is None or str(item.get("id")) not in known]
        all_messages = fresh + all_messages
        current_count += len(batch)
        if current_count == 25 and len(batch) < 25 or current_count > 25 and len(batch) < 30:
            break
        time.sleep(0.22)
    return all_messages


def export_pos(args):
    load_env()
    shop_id = os.getenv("PANCAKE_POS_SHOP_ID", "").strip()
    api_key = os.getenv("PANCAKE_POS_API_KEY", "").strip()
    if not shop_id or not api_key:
        raise SystemExit("Thiếu PANCAKE_POS_SHOP_ID hoặc PANCAKE_POS_API_KEY trong .env")

    orders = []
    for page_number in range(1, args.max_pages + 1):
        payload = pos_get(
            f"/shops/{shop_id}/orders",
            api_key,
            page_size=100,
            page_number=page_number,
            **{"filter_status[]": 3},
        )
        batch = list_value(payload, "orders", "items", "data")
        if not batch:
            break
        orders.extend(order for order in batch if int(order.get("status", 3)) == 3)
        if len(orders) >= args.max_conversations:
            orders = orders[:args.max_conversations]
            break
        if len(batch) < 100:
            break
        time.sleep(0.22)

    output = Path(args.output)
    if not output.is_absolute():
        output = ROOT / output
    output.parent.mkdir(parents=True, exist_ok=True)

    count = 0
    with output.open("w", encoding="utf-8") as stream:
        for order in orders:
            order_id = order.get("id") or order.get("system_id")
            page_id = str(order.get("page_id") or "")
            if not order_id or not page_id:
                continue
            messages = pos_messages(shop_id, order_id, api_key)
            for pair in qa_pairs(messages, page_id):
                pair["metadata"] = {"source": "pancake_pos_delivered", "reviewed": False}
                stream.write(json.dumps(pair, ensure_ascii=False) + "\n")
                count += 1
            time.sleep(0.22)

    print(f"Đã xuất {count} mẫu ẩn danh từ {len(orders)} đơn đã giao vào {output}")
    print("Các mẫu có reviewed=false; cần duyệt thủ công trước khi dùng để huấn luyện hoặc đưa vào FAQ.")


def export(args):
    load_env()
    page_id = os.getenv("PANCAKE_PAGE_ID", "").strip()
    token = os.getenv("PANCAKE_PAGE_TOKEN", "").strip()
    if not page_id or not token:
        raise SystemExit("Thiếu PANCAKE_PAGE_ID hoặc PANCAKE_PAGE_TOKEN trong .env")

    if args.list_tags:
        payload = api_get(f"/pages/{page_id}/tags", {"page_access_token": token})
        tags = list_value(payload, "tags", "items")
        if not tags:
            print("Không tìm thấy nhãn nào hoặc định dạng phản hồi API đã thay đổi.")
            return
        for tag in tags:
            print(f"{tag.get('id') or tag.get('tag_id', '')}\t{tag.get('name') or tag.get('text', '')}")
        return

    wanted = {value.strip().casefold() for value in args.delivered_tag if value.strip()}
    if not wanted:
        raise SystemExit("Cần ít nhất một --delivered-tag (ID hoặc tên nhãn Đã giao trên Pancake)")

    params = {"page_access_token": token, "type": "INBOX"}
    if args.since:
        params["since"] = args.since
    if args.until:
        params["until"] = args.until

    selected = []
    last_id = ""
    for _ in range(args.max_pages):
        if last_id:
            params["last_conversation_id"] = last_id
        payload = api_get(f"/pages/{page_id}/conversations", params)
        conversations = list_value(payload, "conversations", "items")
        if not conversations:
            break
        for conversation in conversations:
            if wanted & tag_tokens(conversation):
                selected.append(conversation)
        new_last = conversation_id(conversations[-1])
        if not new_last or new_last == last_id:
            break
        last_id = new_last
        time.sleep(0.22)

    output = Path(args.output)
    if not output.is_absolute():
        output = ROOT / output
    output.parent.mkdir(parents=True, exist_ok=True)

    count = 0
    with output.open("w", encoding="utf-8") as stream:
        for conversation in selected:
            cid = conversation_id(conversation)
            if not cid:
                continue
            payload = api_get(
                f"/pages/{page_id}/conversations/{cid}/messages",
                {"page_access_token": token},
            )
            messages = list_value(payload, "messages", "items")
            for pair in qa_pairs(messages, page_id):
                pair["metadata"] = {"source": "pancake_delivered", "reviewed": False}
                stream.write(json.dumps(pair, ensure_ascii=False) + "\n")
                count += 1
            time.sleep(0.22)

    print(f"Đã xuất {count} mẫu ẩn danh từ {len(selected)} hội thoại vào {output}")
    print("Các mẫu có reviewed=false; cần duyệt thủ công trước khi dùng để huấn luyện hoặc đưa vào FAQ.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list-tags", action="store_true", help="Liệt kê ID và tên nhãn rồi thoát")
    parser.add_argument("--delivered-tag", action="append", default=[], help="ID hoặc tên nhãn Đã giao; có thể lặp")
    parser.add_argument("--since", type=int, help="Mốc bắt đầu Unix UTC")
    parser.add_argument("--until", type=int, help="Mốc kết thúc Unix UTC")
    parser.add_argument("--max-pages", type=int, default=20, help="Số trang hội thoại tối đa, mỗi trang tối đa 60")
    parser.add_argument("--max-conversations", type=int, default=500, help="Số đơn/hội thoại tối đa khi xuất từ POS")
    parser.add_argument("--output", default="data/training/pancake_delivered.jsonl")
    args = parser.parse_args()
    if args.list_tags or args.delivered_tag:
        export(args)
    else:
        export_pos(args)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("Đã dừng; file xuất có thể chưa hoàn chỉnh.")
