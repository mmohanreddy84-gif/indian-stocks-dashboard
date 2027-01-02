/**
 * Phase 3: Free Multi-Provider AI Voice Agent Proxy (Cloudflare Worker)
 *
 * Failover chain (100% free tiers, automatic on 429 / 404 / quota / timeout / 5xx):
 *   1. Google AI Studio (Gemini)   -> secret: GEMINI_API_KEY (gemini-3.5-flash-lite -> gemini-3.1-flash-lite)
 *   2. Groq                        -> secret: GROQ_API_KEY (auto-picks live model if default returns 404)
 *   3. OpenRouter                  -> secret: OPENROUTER_API_KEY (evergreen "openrouter/free" router)
 *   (Browser dashboard falls back to its built-in rule-based Voice Guide if all fail.)
 */

const CACHE_TTL_SECONDS = 15 * 60;
const REQUEST_TIMEOUT_MS = 12000;

function corsHeaders(env, origin) {
  const allowed = (env.ALLOWED_ORIGIN || "https://mmohanreddy84-gif.github.io").trim().replace(/\/$/, "");
  const isAllowed =
    origin === allowed ||
    origin === "http://localhost:8000" ||
    origin === "http://127.0.0.1:8000" ||
    origin === "http://localhost:5500";
  return {
    "Access-Control-Allow-Origin": isAllowed ? origin : allowed,
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type",
    "Vary": "Origin",
  };
}

function jsonResp(body, status, headers) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json; charset=utf-8", ...headers },
  });
}

async function fetchWithTimeout(url, options = {}, timeoutMs = REQUEST_TIMEOUT_MS) {
  const controller = new AbortController();
  const id = setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(url, { ...options, signal: controller.signal });
  } finally {
    clearTimeout(id);
  }
}

async function fetchJsonSafe(url) {
  try {
    const r = await fetchWithTimeout(url, { cf: { cacheTtl: 300, cacheEverything: true } }, 6000);
    if (!r.ok) return null;
    return await r.json();
  } catch {
    return null;
  }
}

function buildCompactContext(latest, memory, news, deals) {
  const parts = [];
  if (latest) {
    parts.push(`Snapshot Date: ${latest.asOfDate || "unknown"}`);
    if (Array.isArray(latest.indices)) {
      parts.push(
        "Indices: " +
          latest.indices
            .map((i) => `${i.name}: ${i.close} (${i.pctChange >= 0 ? "+" : ""}${i.pctChange}%)`)
            .join("; ")
      );
    }
    if (Array.isArray(latest.sectors) && latest.sectors.length) {
      parts.push(
        "Sectors: " +
          latest.sectors.map((s) => `${s.name}: ${s.pctChange >= 0 ? "+" : ""}${s.pctChange}%`).join(", ")
      );
    }
    if (latest.nseMarketBreadth) {
      parts.push(
        `NSE Breadth: ${latest.nseMarketBreadth.advances} advancing, ${latest.nseMarketBreadth.declines} declining`
      );
    }
    if (Array.isArray(latest.history) && latest.history.length) {
      parts.push(
        "Recent History: " +
          latest.history
            .slice(-6)
            .map((h) => `${h.date} NIFTY ${h.nifty} SENSEX ${h.sensex}`)
            .join(" | ")
      );
    }
    if (Array.isArray(latest.gainers) && latest.gainers.length) {
      parts.push(
        "Top Gainers: " +
          latest.gainers
            .slice(0, 5)
            .map((g) => `${g.symbol !== "—" ? g.symbol : g.name} ₹${g.price} (+${g.pctChange}%)`)
            .join(", ")
      );
    }
    if (Array.isArray(latest.losers) && latest.losers.length) {
      parts.push(
        "Top Losers: " +
          latest.losers
            .slice(0, 5)
            .map((l) => `${l.symbol !== "—" ? l.symbol : l.name} ₹${l.price} (${l.pctChange}%)`)
            .join(", ")
      );
    }
  }
  if (memory && typeof memory.daysTracked === "number") {
    parts.push(`Persistent Memory Days Tracked: ${memory.daysTracked}`);
    if (Array.isArray(memory.insights) && memory.insights.length) {
      parts.push("Memory Patterns: " + memory.insights.slice(0, 3).join(" | "));
    }
  }
  if (news && Array.isArray(news.items) && news.items.length) {
    parts.push(
      "Latest Headlines: " +
        news.items
          .slice(0, 4)
          .map((n) => `[${n.source}] ${n.title}`)
          .join(" | ")
    );
  }
  if (deals && Array.isArray(deals.items) && deals.items.length) {
    parts.push(
      "Recent Bulk/Block Deals: " +
        deals.items
          .slice(0, 4)
          .map((d) => `${d.client} ${d.side} ${d.symbol} @ ₹${d.price}`)
          .join(" | ")
    );
  }
  return parts.join("\n");
}

function splitKeys(raw) {
  return (raw || "")
    .split(",")
    .map((k) => k.trim())
    .filter(Boolean);
}

async function callGemini(apiKey, model, systemPrompt, userPrompt) {
  const url = `https://generativelanguage.googleapis.com/v1beta/models/${encodeURIComponent(
    model
  )}:generateContent?key=${encodeURIComponent(apiKey)}`;
  const r = await fetchWithTimeout(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      systemInstruction: { parts: [{ text: systemPrompt }] },
      contents: [{ role: "user", parts: [{ text: userPrompt }] }],
      generationConfig: { temperature: 0.2, maxOutputTokens: 260 },
    }),
  });
  if (!r.ok) {
    const errText = await r.text().catch(() => "");
    throw new Error(`HTTP ${r.status} (${model}) ${errText.slice(0, 80)}`);
  }
  const data = await r.json();
  const text = data?.candidates?.[0]?.content?.parts?.[0]?.text?.trim();
  if (!text) throw new Error("Empty response");
  return text;
}

async function callOpenAICompat(url, apiKey, model, systemPrompt, userPrompt, extraHeaders = {}) {
  const r = await fetchWithTimeout(url, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${apiKey}`,
      ...extraHeaders,
    },
    body: JSON.stringify({
      model,
      temperature: 0.2,
      max_tokens: 260,
      messages: [
        { role: "system", content: systemPrompt },
        { role: "user", content: userPrompt },
      ],
    }),
  });
  if (!r.ok) {
    const errText = await r.text().catch(() => "");
    throw new Error(`HTTP ${r.status} (${model}) ${errText.slice(0, 80)}`);
  }
  const data = await r.json();
  const text = data?.choices?.[0]?.message?.content?.trim();
  if (!text) throw new Error("Empty response");
  return text;
}

async function pickLiveGroqModel(apiKey) {
  const r = await fetchWithTimeout("https://api.groq.com/openai/v1/models", {
    headers: { Authorization: `Bearer ${apiKey}` },
  });
  if (!r.ok) throw new Error(`models HTTP ${r.status}`);
  const data = await r.json();
  const ids = (data?.data || [])
    .map((m) => String(m.id || ""))
    .filter(
      (id) =>
        id &&
        !id.includes("whisper") &&
        !id.includes("tts") &&
        !id.includes("guard") &&
        !id.includes("embed") &&
        !id.includes("playai")
    );
  const preferred =
    ids.find((id) => id.includes("llama-4")) ||
    ids.find((id) => id.includes("llama-3.3")) ||
    ids.find((id) => id.includes("llama-3.1")) ||
    ids.find((id) => id.includes("qwen")) ||
    ids[0];
  if (!preferred) throw new Error("No active Groq chat models");
  return preferred;
}

async function hashKey(str) {
  const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(str));
  return Array.from(new Uint8Array(buf))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("")
    .slice(0, 32);
}

export default {
  async fetch(request, env, ctx) {
    const origin = request.headers.get("Origin") || "";
    const headers = corsHeaders(env, origin);

    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers });
    }

    const url = new URL(request.url);

    if (request.method === "GET" && (url.pathname === "/health" || url.pathname === "/")) {
      return jsonResp(
        {
          ok: true,
          providersConfigured: {
            gemini: splitKeys(env.GEMINI_API_KEY).length > 0,
            groq: splitKeys(env.GROQ_API_KEY).length > 0,
            openrouter: splitKeys(env.OPENROUTER_API_KEY).length > 0,
          },
          models: {
            gemini: env.GEMINI_MODEL || "gemini-3.5-flash-lite",
            groq: env.GROQ_MODEL || "auto-discover",
            openrouter: env.OPENROUTER_MODEL || "openrouter/free",
          },
          cacheTtlSeconds: CACHE_TTL_SECONDS,
        },
        200,
        headers
      );
    }

    if (request.method !== "POST") {
      return jsonResp({ error: "Use POST /ask with JSON { question }" }, 405, headers);
    }

    let body;
    try {
      body = await request.json();
    } catch {
      return jsonResp({ error: "Invalid JSON body" }, 400, headers);
    }

    const question = String(body?.question || "").trim().slice(0, 400);
    if (!question) {
      return jsonResp({ error: "Missing question" }, 400, headers);
    }

    const base = (env.DATA_BASE_URL || "https://mmohanreddy84-gif.github.io/indian-stocks-dashboard/data").replace(
      /\/$/,
      ""
    );

    const [latest, memory, news, deals] = await Promise.all([
      fetchJsonSafe(`${base}/latest.json`),
      fetchJsonSafe(`${base}/memory.json`),
      fetchJsonSafe(`${base}/news.json`),
      fetchJsonSafe(`${base}/deals.json`),
    ]);

    const snapshotDate = latest?.asOfDate || "unknown";
    const cacheId = await hashKey(`${snapshotDate}|${question.toLowerCase()}`);
    const cacheUrl = new Request(`https://cache.internal/ask/${cacheId}`);
    const cache = caches.default;

    const cached = await cache.match(cacheUrl);
    if (cached) {
      const data = await cached.json();
      return jsonResp({ ...data, cached: true }, 200, headers);
    }

    const contextText = buildCompactContext(latest, memory, news, deals);
    const systemPrompt = [
      "You are the friendly Market Voice Guide for an Indian stock market dashboard.",
      "Answer in plain, simple, beginner-friendly English in 2 to 4 short sentences so it sounds natural when read aloud.",
      "Use ONLY the verified numbers provided below. Never invent prices, news, deals, or guaranteed predictions.",
      "Include a brief reminder only if the user asks for buy/sell advice: this dashboard is educational, not SEBI-registered investment advice.",
    ].join(" ");

    const userPrompt = `LIVE DASHBOARD DATA:\n${contextText || "No live data loaded yet."}\n\nUSER QUESTION: ${question}`;

    const attempts = [];
    const errors = [];

    const geminiModels = env.GEMINI_MODEL
      ? [env.GEMINI_MODEL]
      : ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"];
    for (const key of splitKeys(env.GEMINI_API_KEY)) {
      for (const m of geminiModels) {
        attempts.push({
          name: `Gemini (${m})`,
          run: () => callGemini(key, m, systemPrompt, userPrompt),
        });
      }
    }

    for (const key of splitKeys(env.GROQ_API_KEY)) {
      attempts.push({
        name: "Groq",
        run: async () => {
          const model = env.GROQ_MODEL || (await pickLiveGroqModel(key));
          return callOpenAICompat(
            "https://api.groq.com/openai/v1/chat/completions",
            key,
            model,
            systemPrompt,
            userPrompt
          );
        },
      });
    }

    for (const key of splitKeys(env.OPENROUTER_API_KEY)) {
      attempts.push({
        name: "OpenRouter",
        run: () =>
          callOpenAICompat(
            "https://openrouter.ai/api/v1/chat/completions",
            key,
            env.OPENROUTER_MODEL || "openrouter/free",
            systemPrompt,
            userPrompt,
            { "HTTP-Referer": env.ALLOWED_ORIGIN || "https://mmohanreddy84-gif.github.io" }
          ),
      });
    }

    if (!attempts.length) {
      return jsonResp(
        { error: "No free API keys configured in Worker secrets yet.", fallback: true },
        503,
        headers
      );
    }

    for (const attempt of attempts) {
      try {
        const answer = await attempt.run();
        const payload = {
          answer,
          provider: attempt.name,
          asOfDate: snapshotDate,
          cached: false,
        };
        const toCache = new Response(JSON.stringify(payload), {
          headers: {
            "Content-Type": "application/json",
            "Cache-Control": `public, max-age=${CACHE_TTL_SECONDS}`,
          },
        });
        ctx.waitUntil(cache.put(cacheUrl, toCache));
        return jsonResp(payload, 200, headers);
      } catch (err) {
        errors.push(`${attempt.name}: ${err.message}`);
      }
    }

    return jsonResp(
      {
        error: "All free AI providers hit limits or timed out.",
        details: errors,
        fallback: true,
      },
      502,
      headers
    );
  },
};
