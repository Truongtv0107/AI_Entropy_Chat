#!/usr/bin/env python3
"""Download confirmed/processing orders from Pancake POS into flat JSON."""

import json
import argparse
import os
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
BASE = "https://pos.pages.fm/api/v1"
INCLUDED_STATUSES = (1, 8, 9, 2, 3, 16)


def load_env():
    for line in (ROOT / ".env").read_text(encoding="utf-8-sig").splitlines():
        if line.strip() and not line.lstrip().startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"'))


def get_json(path, params):
    request = Request(f"{BASE}{path}?{urlencode(params, doseq=True)}", headers={"Accept": "application/json"})
    for attempt in range(5):
        try:
            with urlopen(request, timeout=60) as response:
                return json.load(response)
        except HTTPError as exc:
            if exc.code != 429 or attempt == 4:
                raise
            time.sleep(2 ** attempt)


def records(payload):
    value = payload.get("data", payload.get("orders", [])) if isinstance(payload, dict) else payload
    if isinstance(value, dict):
        value = value.get("orders", value.get("items", []))
    return value if isinstance(value, list) else []


def money(value, currency):
    if value in (None, ""):
        return None
    number = float(value)
    return number / 100 if str(currency).upper().endswith("100") else number


def item_text(items):
    parts = []
    for item in items or []:
        info = item.get("variation_info") or {}
        name = info.get("name") or info.get("display_id") or str(item.get("variation_id") or "Sản phẩm")
        sku = info.get("display_id") or info.get("barcode") or ""
        quantity = item.get("quantity") or 0
        parts.append(f"{name}" + (f" [{sku}]" if sku else "") + f" x{quantity}")
    return "; ".join(parts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default=str(ROOT / "data" / "cache" / "pancake_confirmed_orders.json"))
    parser.add_argument("--refresh", action="store_true", help="Bỏ cache và tải lại từ Pancake POS")
    args = parser.parse_args()
    load_env()
    shop_id = os.getenv("PANCAKE_POS_SHOP_ID", "").strip()
    api_key = os.getenv("PANCAKE_POS_API_KEY", "").strip()
    if not shop_id or not api_key:
        raise SystemExit("Thiếu PANCAKE_POS_SHOP_ID hoặc PANCAKE_POS_API_KEY trong .env")
    output = Path(args.output)
    if output.exists() and not args.refresh:
        cached = json.loads(output.read_text(encoding="utf-8"))
        print(json.dumps({"orders": len(cached), "output": str(output), "source": "cache"}, ensure_ascii=False))
        return
    orders = []
    seen_ids = set()
    seen_pages = set()
    page = 1
    while page <= 100:
        payload = get_json(
            f"/shops/{shop_id}/orders",
            [("api_key", api_key), ("page_size", 100), ("page_number", page)]
            + [("filter_status[]", status) for status in INCLUDED_STATUSES],
        )
        batch = records(payload)
        if not batch:
            break
        signature = tuple(str(order.get("id") or order.get("system_id") or "") for order in batch)
        if signature in seen_pages:
            break
        seen_pages.add(signature)
        for order in batch:
            order_id = str(order.get("id") or order.get("system_id") or "")
            if order_id and order_id not in seen_ids and int(order.get("status", -1)) in INCLUDED_STATUSES:
                seen_ids.add(order_id)
                orders.append(order)
        if len(batch) < 100:
            break
        page += 1
        time.sleep(0.22)

    flat = []
    for order in orders:
        address = order.get("shipping_address") or {}
        currency = order.get("order_currency") or ""
        flat.append({
            "order_id": str(order.get("id") or ""),
            "system_id": str(order.get("system_id") or ""),
            "created_at": order.get("inserted_at") or "",
            "updated_at": order.get("updated_at") or "",
            "status_code": order.get("status"),
            "status": order.get("status_name") or "",
            "customer_name": order.get("bill_full_name") or address.get("full_name") or "",
            "phone": order.get("bill_phone_number") or address.get("phone_number") or "",
            "address": address.get("full_address") or address.get("new_full_address") or address.get("address") or "",
            "products": item_text(order.get("items")),
            "quantity": order.get("total_quantity") or 0,
            "total": money(order.get("total_price_after_sub_discount", order.get("total_price")), currency),
            "shipping_fee": money(order.get("shipping_fee"), currency),
            "cod": money(order.get("cod"), currency),
            "currency": str(currency).removesuffix("100"),
            "page_id": str(order.get("page_id") or ""),
            "conversation_id": str(order.get("conversation_id") or ""),
            "note": order.get("note") or "",
            "source": order.get("order_sources_name") or "Pancake POS",
        })
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(flat, ensure_ascii=False), encoding="utf-8")
    try:
        output.chmod(0o600)
    except OSError:
        pass
    print(json.dumps({"orders": len(flat), "output": str(output), "source": "pancake_api"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
