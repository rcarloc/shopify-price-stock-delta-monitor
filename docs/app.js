"use strict";

function parseStoreTarget(raw) {
  const val = String(raw || "").trim();
  if (!val) return { baseUrl: null, collectionHandle: null };
  const cand = val.includes("://") ? val : `https://${val}`;
  let u;
  try {
    u = new URL(cand);
  } catch {
    return { baseUrl: null, collectionHandle: null };
  }
  const host = (u.hostname || "").toLowerCase();
  if (!host || !host.includes(".")) return { baseUrl: null, collectionHandle: null };
  const baseUrl = `${u.protocol === "http:" ? "http:" : "https:"}//${host}`;
  const m = u.pathname.match(/^\/collections\/([^/?#]+)/i);
  const col = m && m[1].toLowerCase() !== "all" ? m[1] : null;
  return { baseUrl, collectionHandle: col };
}

function normalizeProducts(payload, baseUrl) {
  const items = payload && Array.isArray(payload.products) ? payload.products : [];
  let host = "";
  try {
    host = new URL(baseUrl).hostname.toLowerCase();
  } catch {
    host = "";
  }
  return items
    .filter((p) => p && p.id != null && p.handle)
    .map((p) => {
      const variants = Array.isArray(p.variants) ? p.variants : [];
      const prices = variants.map((v) => parseFloat(v.price)).filter((n) => Number.isFinite(n));
      const compPrices = variants.map((v) => parseFloat(v.compare_at_price)).filter((n) => Number.isFinite(n) && n > 0);
      const avail = variants.filter((v) => v.available === true).length;
      return {
        productKey: `${host}:${p.id}`,
        productId: String(p.id),
        storeHost: host,
        handle: p.handle,
        title: String(p.title || "").trim(),
        vendor: p.vendor || "",
        productType: p.product_type || "",
        minPrice: prices.length ? Math.min(...prices) : null,
        maxPrice: prices.length ? Math.max(...prices) : null,
        compareAtPrice: compPrices.length ? Math.max(...compPrices) : null,
        availableVariants: avail,
        variantCount: variants.length,
        inStock: variants.length ? avail > 0 : true,
        updatedAt: p.updated_at || "",
        productUrl: `${baseUrl}/products/${p.handle}`,
      };
    });
}

function csvEscape(v) {
  const s = String(v == null ? "" : v);
  if (/[",\n\r]/.test(s)) return `"${s.replace(/"/g, '""')}"`;
  return s;
}

function toCsv(rows) {
  const cols = [
    "productKey",
    "storeHost",
    "title",
    "vendor",
    "productType",
    "minPrice",
    "maxPrice",
    "compareAtPrice",
    "inStock",
    "availableVariants",
    "updatedAt",
    "productUrl",
  ];
  return [cols.join(","), ...rows.map((r) => cols.map((c) => csvEscape(r[c])).join(","))].join("\r\n");
}

if (typeof document !== "undefined") {
  let allProducts = [];
  const $ = (id) => document.getElementById(id);

  function downloadFile(name, mime, text) {
    const blob = new Blob([text], { type: mime });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  }

  function filteredProducts() {
    const q = ($("filter-q").value || "").trim().toLowerCase();
    const maxP = parseFloat($("max-price").value);
    const stockOnly = $("stock-only").checked;
    return allProducts.filter((p) => {
      if (stockOnly && !p.inStock) return false;
      if (Number.isFinite(maxP) && maxP > 0 && (p.minPrice == null || p.minPrice > maxP)) return false;
      if (q) {
        const hay = `${p.title} ${p.vendor} ${p.productType}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }

  function renderProducts() {
    const rows = filteredProducts();
    $("result-count").textContent = `Showing ${rows.length} of ${allProducts.length} products`;
    const list = $("products-list");
    list.innerHTML = "";
    if (!rows.length) {
      list.innerHTML = '<div class="empty">No matching products found.</div>';
      return;
    }
    const frag = document.createDocumentFragment();
    for (const p of rows) {
      const card = document.createElement("article");
      card.className = "card";
      const priceText = p.minPrice != null ? `$${p.minPrice.toFixed(2)}` : "N/A";
      const stockBadge = p.inStock ? '<span class="tag ok">In Stock</span>' : '<span class="tag oos">Out of Stock</span>';
      card.innerHTML = `
        <div class="card-head">
          <span class="badge">${p.storeHost} &middot; ${p.vendor || "Shopify"}</span>
          <span class="price">${priceText}</span>
        </div>
        <h3><a target="_blank" rel="noopener"></a></h3>
        <div class="card-foot">
          <span class="meta"></span>
          <span>${stockBadge}</span>
        </div>
      `;
      const link = card.querySelector("h3 a");
      link.href = p.productUrl || "#";
      link.textContent = p.title;
      card.querySelector(".card-foot .meta").textContent = `${p.productType || "Catalog"} · ${p.availableVariants}/${p.variantCount} variants available`;
      frag.appendChild(card);
    }
    list.appendChild(frag);
  }

  async function runFetch() {
    const raw = $("store-input").value.trim();
    const status = $("status");
    if (!raw) return;
    $("fetch-btn").disabled = true;
    status.textContent = "Fetching public /products.json catalog...";
    try {
      const parsed = parseStoreTarget(raw);
      if (!parsed.baseUrl) throw new Error("Enter a valid Shopify domain or URL.");
      const endpoint = parsed.collectionHandle
        ? `${parsed.baseUrl}/collections/${encodeURIComponent(parsed.collectionHandle)}/products.json?limit=100`
        : `${parsed.baseUrl}/products.json?limit=100`;
      const r = await fetch(endpoint);
      if (!r.ok) throw new Error(`HTTP ${r.status} (storefront may block browser CORS or disable /products.json; try Apify Actor or allbirds.com / colourpop.com).`);
      const data = await r.json();
      allProducts = normalizeProducts(data, parsed.baseUrl);
      status.textContent = `Loaded ${allProducts.length} live Shopify products directly from ${parsed.baseUrl}.`;
      renderProducts();
    } catch (err) {
      status.textContent = `Error: ${err.message}`;
    } finally {
      $("fetch-btn").disabled = false;
    }
  }

  document.addEventListener("DOMContentLoaded", () => {
    $("fetch-btn").addEventListener("click", runFetch);
    $("filter-q").addEventListener("input", renderProducts);
    $("max-price").addEventListener("input", renderProducts);
    $("stock-only").addEventListener("change", renderProducts);
    document.querySelectorAll("[data-example]").forEach((btn) => {
      btn.addEventListener("click", () => {
        $("store-input").value = btn.getAttribute("data-example");
        runFetch();
      });
    });
    $("dl-csv").addEventListener("click", () => {
      const rows = filteredProducts();
      if (rows.length) downloadFile("shopify-products.csv", "text/csv;charset=utf-8", toCsv(rows));
    });
    $("dl-json").addEventListener("click", () => {
      const rows = filteredProducts();
      if (rows.length) downloadFile("shopify-products.json", "application/json;charset=utf-8", JSON.stringify(rows, null, 2));
    });
    runFetch();
  });
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = { parseStoreTarget, normalizeProducts, toCsv };
}
