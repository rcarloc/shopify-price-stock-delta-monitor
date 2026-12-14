import hashlib
import re

import httpx
from apify import Actor

from .shopify import (
    HEADERS,
    apply_delta,
    fetch_store_products,
    filter_products,
    parse_store_target,
    utc_now_iso,
)

DEFAULT_STORES = ["https://www.allbirds.com", "https://colourpop.com"]
EVENT = "product"


def _sanitize_store_name(raw: str | None) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9-]", "-", (raw or "").strip()).strip("-")
    return cleaned or "shopify-price-stock-delta-state"


def _state_key(target: str) -> str:
    digest = hashlib.sha256(target.strip().lower().encode("utf-8")).hexdigest()[:24]
    return f"state-{digest}"


async def run_actor(data: dict | None) -> None:
    cfg = data if isinstance(data, dict) else {}
    raw_stores = cfg.get("stores")
    stores = [str(s).strip() for s in raw_stores if str(s).strip()] if isinstance(raw_stores, list) else []
    if not stores:
        stores = list(DEFAULT_STORES)

    delta_mode = bool(cfg.get("deltaMode", False))
    include_removed = bool(cfg.get("includeRemoved", False))
    max_pages = int(cfg.get("maxPagesPerStore") or 2)
    max_products = int(cfg.get("maxProductsPerStore") or 50)
    now_iso = utc_now_iso()

    kv_store = None
    if delta_mode:
        store_name = _sanitize_store_name(cfg.get("stateStoreName"))
        try:
            kv_store = await Actor.open_key_value_store(name=store_name)
        except Exception as exc:
            Actor.log.warning("Named KV store %r unavailable (%s); falling back to default.", store_name, exc)
            kv_store = await Actor.open_key_value_store()

    manager = Actor.get_charging_manager()

    async with httpx.AsyncClient(headers=HEADERS, timeout=20.0, follow_redirects=True) as client:
        for idx, target in enumerate(stores):
            base_url, col_handle = parse_store_target(target)
            if not base_url:
                Actor.log.warning("Invalid store target %r skipped (free)", target)
                continue

            try:
                raw_prods = await fetch_store_products(
                    client,
                    base_url,
                    collection_handle=col_handle,
                    max_pages=max_pages,
                    max_products=max(max_products, 250) if delta_mode else max_products,
                )
            except Exception as exc:
                Actor.log.warning("Store %r fetch failed: %s", target, exc)
                continue

            if not raw_prods:
                Actor.log.info("store=%r returned 0 public /products.json items (free)", target)
                continue

            filtered = filter_products(raw_prods, cfg)
            if delta_mode and kv_store is not None:
                skey = _state_key(target)
                prev_state = await kv_store.get_value(skey)
                rows, new_state = apply_delta(
                    filtered,
                    prev_state=prev_state,
                    now_iso=now_iso,
                    delta_mode=True,
                    include_removed=include_removed,
                )
            else:
                rows = [dict(p, deltaStatus="new", firstSeenAt=now_iso, billable=True) for p in filtered]
                new_state = None

            if not rows:
                Actor.log.info("store=%r had 0 net-new price/stock changes in delta mode (free)", target)
                continue

            remaining = manager.calculate_max_event_charge_count_within_limit(EVENT)
            if remaining is not None and remaining >= 0:
                kept_rows = []
                billable_kept = 0
                for row in rows:
                    if row.get("billable"):
                        if billable_kept >= remaining:
                            continue
                        billable_kept += 1
                    kept_rows.append(row)
                rows = kept_rows

            if not rows:
                Actor.log.info("Budget limit reached on %r", target)
                break

            billable_count = sum(1 for r in rows if r.get("billable"))
            await Actor.push_data(rows)
            if billable_count > 0:
                receipt = await Actor.charge(event_name=EVENT, count=billable_count, idempotency_key=f"store-{idx}")
                if manager.get_pricing_info().is_pay_per_event and receipt.charged_count != billable_count:
                    Actor.log.warning(
                        "Requested charge=%d for %r, confirmed=%d",
                        billable_count,
                        target,
                        receipt.charged_count,
                    )

            if delta_mode and kv_store is not None and new_state is not None:
                await kv_store.set_value(_state_key(target), new_state)

            Actor.log.info("store=%r pushed=%d billable=%d delta=%s", target, len(rows), billable_count, delta_mode)


async def main() -> None:
    async with Actor:
        data = await Actor.get_input()
        await run_actor(data)


if __name__ == "__main__":
    import asyncio

    asyncio.run(main())
