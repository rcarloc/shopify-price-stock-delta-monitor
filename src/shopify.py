import re
from datetime import datetime, timezone
from urllib.parse import urlparse

import httpx

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; ShopifyPriceStockDeltaMonitor/0.1; +https://apify.com/accommodating_fuel/shopify-price-stock-delta-monitor)",
    "Accept": "application/json",
}

_COLLECTION_RE = re.compile(r"^/collections/([^/?#]+)", re.I)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_store_target(raw: str) -> tuple[str | None, str | None]:
    """Return (base_url, collection_handle) from Shopify domain, URL, or collection URL."""
    val = (raw or "").strip()
    if not val:
        return None, None
    cand = val if "://" in val else f"https://{val}"
    parsed = urlparse(cand)
    host = (parsed.netloc or "").lower().strip()
    if not host or "." not in host:
        return None, None
    scheme = parsed.scheme if parsed.scheme in ("http", "https") else "https"
    base_url = f"{scheme}://{host}"
    m = _COLLECTION_RE.match(parsed.path or "")
    collection = m.group(1) if m else None
    if collection and collection.lower() == "all":
        collection = None
    return base_url, collection


def _to_float(val) -> float | None:
    if val is None or val == "":
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def normalize_products(payload: dict, base_url: str, scraped_at: str | None = None) -> list[dict]:
    items = payload.get("products") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        return []
    host = (urlparse(base_url).netloc or "").lower()
    now_iso = scraped_at or utc_now_iso()
    out: list[dict] = []

    for raw in items:
        if not isinstance(raw, dict):
            continue
        pid = str(raw.get("id", "")).strip()
        handle = str(raw.get("handle", "")).strip()
        if not pid or not handle:
            continue

        variants = raw.get("variants") or []
        prices = [p for p in (_to_float(v.get("price")) for v in variants if isinstance(v, dict)) if p is not None]
        comp_prices = [p for p in (_to_float(v.get("compare_at_price")) for v in variants if isinstance(v, dict)) if p is not None and p > 0]
        avail_vars = sum(1 for v in variants if isinstance(v, dict) and v.get("available") is True)
        in_stock = avail_vars > 0 if variants else True

        images = raw.get("images") or []
        img_url = None
        if images and isinstance(images[0], dict):
            img_url = images[0].get("src")

        raw_tags = raw.get("tags") or []
        if isinstance(raw_tags, str):
            tags = [t.strip() for t in raw_tags.split(",") if t.strip()]
        elif isinstance(raw_tags, list):
            tags = [str(t).strip() for t in raw_tags if str(t).strip()]
        else:
            tags = []

        min_price = min(prices) if prices else None
        max_price = max(prices) if prices else None
        compare_at = max(comp_prices) if comp_prices else None

        out.append({
            "productKey": f"{host}:{pid}",
            "productId": pid,
            "storeHost": host,
            "handle": handle,
            "title": str(raw.get("title") or "").strip(),
            "vendor": str(raw.get("vendor") or "").strip() or None,
            "productType": str(raw.get("product_type") or "").strip() or None,
            "tags": tags,
            "publishedAt": raw.get("published_at"),
            "updatedAt": raw.get("updated_at"),
            "variantCount": len(variants),
            "availableVariants": avail_vars,
            "inStock": in_stock,
            "minPrice": min_price,
            "maxPrice": max_price,
            "compareAtPrice": compare_at,
            "imageUrl": img_url,
            "productUrl": f"{base_url}/products/{handle}",
            "previousPrice": None,
            "priceDiff": None,
            "priceChangePct": None,
            "deltaStatus": "new",
            "firstSeenAt": now_iso,
            "scrapedAt": now_iso,
            "billable": True,
        })
    return out


async def fetch_store_products(
    client: httpx.AsyncClient,
    base_url: str,
    collection_handle: str | None = None,
    max_pages: int = 2,
    max_products: int = 50,
) -> list[dict]:
    pages = max(1, min(40, int(max_pages or 2)))
    cap = max(1, int(max_products or 50))
    prefix = f"{base_url}/collections/{collection_handle}/products.json" if collection_handle else f"{base_url}/products.json"
    all_rows: list[dict] = []
    seen_ids: set[str] = set()

    for page in range(1, pages + 1):
        r = await client.get(prefix, params={"limit": min(250, cap), "page": page})
        if r.status_code != 200:
            break
        try:
            payload = r.json()
        except Exception:
            break
        rows = normalize_products(payload, base_url)
        if not rows:
            break
        added = 0
        for row in rows:
            pid = row["productId"]
            if pid not in seen_ids:
                seen_ids.add(pid)
                all_rows.append(row)
                added += 1
        if added == 0 or len(rows) < 250 or len(all_rows) >= cap:
            break
    return all_rows


def filter_products(products: list[dict], cfg: dict) -> list[dict]:
    inc_kw = [str(k).strip().lower() for k in (cfg.get("keywords") or []) if str(k).strip()]
    exc_kw = [str(k).strip().lower() for k in (cfg.get("excludeKeywords") or []) if str(k).strip()]
    vendors = {str(v).strip().lower() for v in (cfg.get("vendors") or []) if str(v).strip()}
    ptypes = {str(t).strip().lower() for t in (cfg.get("productTypes") or []) if str(t).strip()}
    in_stock_only = bool(cfg.get("inStockOnly", False))
    min_p = float(cfg.get("minPrice") or 0.0)
    max_p = float(cfg.get("maxPrice") or 0.0)
    limit = int(cfg.get("maxProductsPerStore") or 50)

    kept: list[dict] = []
    for prod in products:
        if in_stock_only and not prod.get("inStock"):
            continue
        price = prod.get("minPrice")
        if min_p > 0 and (price is None or price < min_p):
            continue
        if max_p > 0 and (price is None or price > max_p):
            continue
        if vendors and (prod.get("vendor") or "").strip().lower() not in vendors:
            continue
        if ptypes and (prod.get("productType") or "").strip().lower() not in ptypes:
            continue
        blob = " ".join([
            prod.get("title") or "",
            prod.get("vendor") or "",
            prod.get("productType") or "",
            " ".join(prod.get("tags") or []),
        ]).lower()
        if inc_kw and not any(k in blob for k in inc_kw):
            continue
        if exc_kw and any(k in blob for k in exc_kw):
            continue
        kept.append(prod)
        if len(kept) >= limit:
            break
    return kept


def apply_delta(
    current_products: list[dict],
    prev_state: dict | None,
    now_iso: str,
    delta_mode: bool = False,
    include_removed: bool = False,
) -> tuple[list[dict], dict]:
    prev = prev_state if isinstance(prev_state, dict) else {}
    new_state: dict[str, dict] = {}
    out: list[dict] = []
    seen_keys: set[str] = set()

    for prod in current_products:
        pk = prod["productKey"]
        seen_keys.add(pk)
        old = prev.get(pk)
        cur_p = prod.get("minPrice")
        cur_stock = bool(prod.get("inStock"))

        if not old:
            row = dict(prod)
            row["deltaStatus"] = "new"
            row["firstSeenAt"] = now_iso
            row["billable"] = True
            new_state[pk] = {"firstSeenAt": now_iso, "minPrice": cur_p, "inStock": cur_stock, "snapshot": row}
            out.append(row)
            continue

        first_seen = old.get("firstSeenAt") or now_iso
        old_p = old.get("minPrice")
        old_stock = bool(old.get("inStock"))
        status = "existing"
        pdiff = None
        ppct = None

        if old_p is not None and cur_p is not None and abs(cur_p - old_p) > 0.005:
            pdiff = round(cur_p - old_p, 2)
            ppct = round((pdiff / old_p) * 100.0, 2) if old_p > 0 else None
            status = "price_drop" if cur_p < old_p else "price_increase"
        elif (not old_stock) and cur_stock:
            status = "restocked"
        elif old_stock and (not cur_stock):
            status = "out_of_stock"

        row = dict(prod)
        row["firstSeenAt"] = first_seen
        row["previousPrice"] = old_p
        row["priceDiff"] = pdiff
        row["priceChangePct"] = ppct
        row["deltaStatus"] = status
        row["billable"] = True
        new_state[pk] = {"firstSeenAt": first_seen, "minPrice": cur_p, "inStock": cur_stock, "snapshot": row}

        if not delta_mode or status != "existing":
            out.append(row)

    if delta_mode and include_removed:
        for pk, old in prev.items():
            if pk not in seen_keys and isinstance(old, dict):
                snap = dict(old.get("snapshot") or {"productKey": pk})
                snap["deltaStatus"] = "removed"
                snap["firstSeenAt"] = old.get("firstSeenAt") or now_iso
                snap["scrapedAt"] = now_iso
                snap["billable"] = False
                out.append(snap)

    return out, new_state
