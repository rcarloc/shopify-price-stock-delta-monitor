import asyncio
import json
import pathlib
import re
import subprocess
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from src.main import _sanitize_store_name, _state_key, run_actor
from src.shopify import (
    apply_delta,
    fetch_store_products,
    filter_products,
    normalize_products,
    parse_store_target,
)

DOCS = pathlib.Path(__file__).resolve().parents[1] / "docs"


class TestShopifyUnits(unittest.TestCase):
    def test_parse_store_target(self):
        self.assertEqual(parse_store_target("https://www.allbirds.com"), ("https://www.allbirds.com", None))
        self.assertEqual(parse_store_target("colourpop.com"), ("https://colourpop.com", None))
        self.assertEqual(
            parse_store_target("https://www.allbirds.com/collections/mens-runners"),
            ("https://www.allbirds.com", "mens-runners"),
        )
        self.assertEqual(parse_store_target("not-a-domain"), (None, None))

    def test_normalize_and_filter(self):
        payload = {
            "products": [
                {
                    "id": 1001,
                    "handle": "tree-runner",
                    "title": "Wool Runner",
                    "vendor": "Allbirds",
                    "product_type": "Shoes",
                    "tags": "wool, running",
                    "variants": [
                        {"price": "98.00", "compare_at_price": "120.00", "available": True},
                        {"price": "110.00", "available": False},
                    ],
                },
                {
                    "id": 1002,
                    "handle": "gift-card",
                    "title": "Gift Card",
                    "vendor": "Allbirds",
                    "product_type": "Gift",
                    "variants": [{"price": "50.00", "available": False}],
                },
            ]
        }
        prods = normalize_products(payload, "https://www.allbirds.com")
        self.assertEqual(len(prods), 2)
        self.assertEqual(prods[0]["minPrice"], 98.0)
        self.assertEqual(prods[0]["maxPrice"], 110.0)
        self.assertEqual(prods[0]["compareAtPrice"], 120.0)
        self.assertEqual(prods[0]["availableVariants"], 1)
        self.assertTrue(prods[0]["inStock"])
        self.assertFalse(prods[1]["inStock"])

        kept = filter_products(prods, {"inStockOnly": True, "keywords": ["runner"], "maxPrice": 100})
        self.assertEqual([p["productId"] for p in kept], ["1001"])

    def test_apply_delta_events(self):
        p1 = {"productKey": "a.com:1", "minPrice": 100.0, "inStock": True}
        p2 = {"productKey": "a.com:2", "minPrice": 50.0, "inStock": False}
        p3 = {"productKey": "a.com:3", "minPrice": 40.0, "inStock": True}

        out1, st1 = apply_delta([p1, p2, p3], None, "2026-12-13T00:00:00Z", delta_mode=True, include_removed=True)
        self.assertEqual(len(out1), 3)

        # Run 2: p1 price drop, p2 restocked, p3 removed, p4 new
        p1_drop = {"productKey": "a.com:1", "minPrice": 80.0, "inStock": True}
        p2_restock = {"productKey": "a.com:2", "minPrice": 50.0, "inStock": True}
        p4_new = {"productKey": "a.com:4", "minPrice": 25.0, "inStock": True}
        out2, _ = apply_delta([p1_drop, p2_restock, p4_new], st1, "2026-12-14T00:00:00Z", delta_mode=True, include_removed=True)
        statuses = {r["productKey"]: (r["deltaStatus"], r["billable"], r.get("priceChangePct")) for r in out2}
        self.assertEqual(statuses["a.com:1"], ("price_drop", True, -20.0))
        self.assertEqual(statuses["a.com:2"], ("restocked", True, None))
        self.assertEqual(statuses["a.com:4"], ("new", True, None))
        self.assertEqual(statuses["a.com:3"], ("removed", False, None))

    def test_main_budget_cap(self):
        self.assertEqual(_sanitize_store_name("my_store/1!"), "my-store-1")
        self.assertEqual(len(_state_key("https://www.allbirds.com")), 30)
        fake_kv = type("KV", (), {"get_value": AsyncMock(return_value=None), "set_value": AsyncMock()})()
        fake_mgr = type("Mgr", (), {
            "calculate_max_event_charge_count_within_limit": lambda self, ev: 1,
            "get_pricing_info": lambda self: type("P", (), {"is_pay_per_event": True})(),
        })()
        pushed, charged = [], []

        async def _push(rows):
            pushed.extend(rows)

        async def _charge(event_name, count, idempotency_key):
            charged.append((event_name, count))
            return type("R", (), {"charged_count": count})()

        sample = [
            {"productKey": "allbirds.com:1", "minPrice": 98.0, "inStock": True, "title": "A", "vendor": "X", "productType": "Y", "tags": []},
            {"productKey": "allbirds.com:2", "minPrice": 99.0, "inStock": True, "title": "B", "vendor": "X", "productType": "Y", "tags": []},
        ]
        with patch("src.main.Actor.get_charging_manager", return_value=fake_mgr), \
             patch("src.main.Actor.open_key_value_store", new=AsyncMock(return_value=fake_kv)), \
             patch("src.main.Actor.push_data", new=_push), \
             patch("src.main.Actor.charge", new=_charge), \
             patch("src.main.fetch_store_products", new=AsyncMock(return_value=sample)):
            asyncio.run(run_actor({"stores": ["https://www.allbirds.com"], "deltaMode": True}))
        self.assertEqual(len(pushed), 1)
        self.assertEqual(charged, [("product", 1)])


class TestShopifyDocsAndLive(unittest.TestCase):
    def test_docs_and_node(self):
        for name in ("index.html", "app.js", "robots.txt", "sitemap.xml", "d8f4a92c6b1e4073a5c8f19e2d4b7a63.txt"):
            self.assertTrue((DOCS / name).exists())
        html = (DOCS / "index.html").read_text(encoding="utf-8")
        self.assertIn("28a9e392ba214ce3b0c98f9e4c1db54a", html)
        m = re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)
        self.assertIsNotNone(m)
        json.loads(m.group(1))
        subprocess.run(["node", "--check", str(DOCS / "app.js")], check=True)
        script = (
            "const s = require('./docs/app.js');"
            "const p = s.parseStoreTarget('https://www.allbirds.com/collections/mens-runners');"
            "if (p.baseUrl !== 'https://www.allbirds.com' || p.collectionHandle !== 'mens-runners') process.exit(1);"
            "const rows = s.normalizeProducts({products:[{id:1,handle:'a',title:'Shoe, \"1\"',variants:[{price:'98.00',available:true}]}]}, 'https://www.allbirds.com');"
            "if (rows[0].minPrice !== 98 || !s.toCsv(rows).includes('\"Shoe, \"\"1\"\"\"')) process.exit(2);"
        )
        subprocess.run(["node", "-e", script], cwd=DOCS.parent, check=True)

    def test_live_shopify_feeds(self):
        async def _run():
            async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
                a = await fetch_store_products(client, "https://www.allbirds.com", max_pages=1, max_products=3)
                c = await fetch_store_products(client, "https://colourpop.com", max_pages=1, max_products=3)
                return a, c

        a, c = asyncio.run(_run())
        self.assertGreater(len(a), 0)
        self.assertGreater(len(c), 0)
        self.assertGreater(a[0]["minPrice"], 0)
        self.assertTrue(c[0]["title"] and c[0]["productUrl"].startswith("https://colourpop.com/products/"))


if __name__ == "__main__":
    unittest.main()
