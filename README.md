# Shopify Store Products & Price/Stock Delta Monitor

Monitor any Shopify store's public product catalog and track **price and stock changes** over time.

[![Apify](https://img.shields.io/badge/Apify-Store-5A3E9A)](https://apify.com/accommodating_fuel/shopify-price-stock-delta-monitor)
[![Live Browser Demo](https://img.shields.io/badge/Live_Demo-Browser-blue)](https://rcarloc.github.io/shopify-price-stock-delta-monitor/)
[![GitHub](https://img.shields.io/badge/Source-GitHub-black)](https://github.com/rcarloc/shopify-price-stock-delta-monitor)

- **Apify:** https://apify.com/accommodating_fuel/shopify-price-stock-delta-monitor
- **Live Browser Demo:** https://rcarloc.github.io/shopify-price-stock-delta-monitor/
- **GitHub:** https://github.com/rcarloc/shopify-price-stock-delta-monitor

## How it works

The Actor reads the public Shopify endpoints `/products.json` and `/collections/{handle}/products.json?limit=250`.

- Zero login / no Shopify credentials required
- Zero proxies
- Zero actor-start, page or store fees

## Net-New Delta Mode

Set `deltaMode=true` to persist product snapshots in a **Named KV Store** (`stateStoreName`, default `shopify-price-stock-delta-state`). In delta mode the Actor outputs and bills **only changes**:

| deltaStatus | Meaning |
| --- | --- |
| `new` | Product seen for the first time |
| `price_drop` | Price decreased — includes `previousPrice`, `priceDiff`, `priceChangePct` |
| `price_increase` | Price increased |
| `restocked` | Product back in stock |
| `out_of_stock` | Product went out of stock |
| `removed` | Product disappeared — free via `includeRemoved=true` (`billable=false`) |

Unchanged products are skipped in delta mode, and empty or `403` stores cost **$0**.

## Pricing

Flat PPE pricing: **$0.0005 per delivered product** ($0.50 per 1,000 products). Removed records (`includeRemoved=true`) are free.

## Input

```json
{
  "stores": ["https://www.allbirds.com", "https://colourpop.com"],
  "keywords": [],
  "excludeKeywords": [],
  "vendors": [],
  "productTypes": [],
  "inStockOnly": false,
  "minPrice": 0,
  "maxPrice": 0,
  "deltaMode": false,
  "includeRemoved": false,
  "stateStoreName": "shopify-price-stock-delta-state",
  "maxPagesPerStore": 2,
  "maxProductsPerStore": 50
}
```

| Key | Description |
| --- | --- |
| `stores` | Store URLs to monitor |
| `keywords` | Only keep products matching these keywords |
| `excludeKeywords` | Skip products matching these keywords |
| `vendors` | Filter by vendor |
| `productTypes` | Filter by product type |
| `inStockOnly` | Keep only in-stock products |
| `minPrice` / `maxPrice` | Price range filter |
| `deltaMode` | Enable Net-New Delta Mode |
| `includeRemoved` | Also emit removed products (free) |
| `stateStoreName` | Named KV Store for snapshots |
| `maxPagesPerStore` | Max pages fetched per store |
| `maxProductsPerStore` | Max products processed per store |

## Output

`productKey`, `productId`, `storeHost`, `handle`, `title`, `vendor`, `productType`, `tags`, `variantCount`, `availableVariants`, `inStock`, `minPrice`, `maxPrice`, `compareAtPrice`, `previousPrice`, `priceDiff`, `priceChangePct`, `productUrl`, `deltaStatus`, `billable`.

## Quick API & MCP Integration

### cURL

```bash
curl -X POST "https://api.apify.com/v2/acts/accommodating_fuel~shopify-price-stock-delta-monitor/run-sync-get-dataset-items?token=$APIFY_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"stores":["https://www.allbirds.com"],"deltaMode":true}'
```

### Python

```python
from apify_client import ApifyClient

client = ApifyClient(token="APIFY_TOKEN")
run = client.actor("accommodating_fuel/shopify-price-stock-delta-monitor").call(
    run_input={"stores": ["https://www.allbirds.com"], "deltaMode": True}
)
items = client.dataset(run["defaultDatasetId"]).list_items().items
print(items[:3])
```

### MCP server

```bash
npx @apify/actors-mcp-server --actors accommodating_fuel/shopify-price-stock-delta-monitor
```

## n8n + Slack alerts

Import the ready-made workflow that watches for price drops and posts to Slack:
https://github.com/rcarloc/shopify-price-stock-delta-monitor/blob/main/n8n/shopify-price-drop-slack-alert.json

## Related Delta-Mode Actors

| Actor | Link |
| --- | --- |
| Appstore Reviews Delta Monitor | https://apify.com/accommodating_fuel/appstore-reviews-delta-monitor |
| ATS Jobs Delta Scraper | https://apify.com/accommodating_fuel/ats-jobs-delta-scraper |
| HistDiff | https://apify.com/accommodating_fuel/histdiff |

## FAQ

**Do I need a Shopify account or API key?**
No. The Actor reads public `/products.json` endpoints only — no login, no proxies.

**How much does it cost?**
$0.0005 per delivered product ($0.50 per 1,000 products). Unchanged products are skipped in delta mode, removed records are free, and empty or 403 stores cost $0.

**What does delta mode store?**
Product snapshots in a Named KV Store (`stateStoreName`, default `shopify-price-stock-delta-state`), so only new products and price/stock changes are output.

**Which changes are detected?**
`new`, `price_drop`, `price_increase`, `restocked`, `out_of_stock`, and (free) `removed`.
