# Indian Markets Live Public Dashboard

A zero-cost **GitHub Pages + GitHub Actions** website with permanent day-by-day archiving.

## Folder Layout
- `index.html` — public dashboard (auto-loads `./data/latest.json` and `./data/dates.json` with a built-in Date Picker)
- `data/latest.json` — newest trading day snapshot
- `data/dates.json` — sorted list of all archived trading dates (newest first)
- `data/history/YYYY-MM-DD.json` — permanent daily snapshots from the day you launch
- `data/raw/YYYY-MM-DD_NSE_BhavCopy.csv` — raw official NSE UDiFF CSV archive
- `scripts/fetch_eod.py` — standard-library Python fetcher (zero pip installs required)
- `.github/workflows/update-eod.yml` — weekday 4:15 PM IST auto-updater

## Go Live in 3 Steps (Free)
1. Upload all files inside this folder to a **public GitHub repository** (keeping the folder structure).
2. Enable **GitHub Pages**: **Settings → Pages → Deploy from a branch → `main` / `/ (root)` → Save**.
3. Enable writes for Actions: **Settings → Actions → General → Workflow permissions → Read and write permissions → Save**.

Your live public URL will be:
`https://<your-username>.github.io/<repo-name>/`

## Sync Full History to Any PC
Run once on each PC:
```bash
git clone https://github.com/<your-username>/<repo-name>.git
```
Whenever you want all past and new days saved locally (including days the PC was off), run:
```bash
git pull
```
You can schedule `git pull` with Windows Task Scheduler or macOS/Linux cron.
