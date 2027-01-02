# Phase 3 Setup: Free AI Voice Agent (Cloudflare Worker)

Cost: **$0 / completely free** (no credit card required).

## How failover works
When you ask a question in the dashboard's **Market Voice Guide**, this Worker tries your free keys in order until one responds:
1. **Google AI Studio (Gemini)** (`GEMINI_API_KEY`)
2. **Groq** (`GROQ_API_KEY`)
3. **OpenRouter `:free` models** (`OPENROUTER_API_KEY`)
4. **Built-in browser Voice Guide** (automatic fallback if all limits are hit)

Tip: you can even paste **multiple keys separated by commas** for any provider (e.g. `key1,key2`) and the Worker rotates through them automatically.

## Step 1: Get free API keys (pick 1, 2, or all 3)
- **Google AI Studio (Gemini):** https://aistudio.google.com/app/apikey
- **Groq:** https://console.groq.com/keys
- **OpenRouter:** https://openrouter.ai/keys

## Step 2: Create the free Cloudflare Worker
1. Sign up (free, no card) at https://dash.cloudflare.com/
2. Go to **Workers & Pages** → **Create** → **Create Worker**.
3. Give it a name like `indian-stocks-voice-ai` and click **Deploy**.
4. Click **Edit code**, delete the starter code, paste the full contents of `worker/worker.js`, and click **Deploy**.

## Step 3: Add your keys as encrypted Secrets (never in GitHub!)
Inside your Worker, go to **Settings** → **Variables and Secrets** → **Add**:
- Type: **Secret**, Name: `GEMINI_API_KEY`, Value: *(your Gemini key)*
- Type: **Secret**, Name: `GROQ_API_KEY`, Value: *(your Groq key)*
- Type: **Secret**, Name: `OPENROUTER_API_KEY`, Value: *(your OpenRouter key)*

Optional plain-text **Variables** (defaults already match your live site; forks can override them):
- `ALLOWED_ORIGIN` → `https://mmohanreddy84-gif.github.io`
- `DATA_BASE_URL` → `https://mmohanreddy84-gif.github.io/indian-stocks-dashboard/data`

Click **Deploy** to save secrets.

## Step 4: Connect the Worker URL in your dashboard
1. Copy your Worker URL (e.g. `https://indian-stocks-voice-ai.<your-name>.workers.dev`).
2. Open your live dashboard, click **Ask Voice Guide** → click the **⚙️ AI** button.
3. Paste your Worker URL and click **Save**. It stays private in your browser (`localStorage`) and is never pushed to GitHub.
