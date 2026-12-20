# Outside scheduler for polling

GitHub runs scheduled workflows late or skips them under load. On 20 December 2026 the 15-minute poll ran three times in the day. This Cloudflare Worker starts the poll on time instead. Each successful poll then triggers a site rebuild through `workflow_run` in `.github/workflows/pages.yml`.

```
Cloudflare cron (every 15 min)
  -> workflow_dispatch: poll.yml
    -> on success, workflow_run: pages.yml (rebuild and deploy)
```

The GitHub `schedule` triggers stay in both workflows as a fallback. If both fire in the same slot, the extra poll queues behind the first one and the deploys collapse to one, because of each workflow's `concurrency` group.

## One-time setup

You need a Cloudflare account (the free plan includes Cron Triggers) and Node.js.

1. **Create a GitHub token.** GitHub, Settings, Developer settings, Fine-grained tokens. Resource owner `csodata`, repository access *Only select repositories*: `csodata/observatory`. Repository permissions: **Actions: Read and write**. Nothing else. Pick an expiry and note it.
2. **Log in to Cloudflare from this folder.**

   ```bash
   cd ops/cron-trigger
   npx wrangler login
   ```

3. **Store the token as a Worker secret.** Paste it when prompted; it is never written to disk.

   ```bash
   npx wrangler secret put GITHUB_TOKEN
   ```

4. **Deploy.**

   ```bash
   npx wrangler deploy
   ```

## Checking it works

- Cloudflare dashboard, Workers, `csodata-cron-trigger`, Settings, Trigger Events shows the cron. Logs show "Dispatched poll.yml on main" or the HTTP error.
- On GitHub, the "Poll All 11 UK WaSCs" runs should appear every 15 minutes with the event `workflow_dispatch`, each followed by a "Deploy Observatory to GitHub Pages" run with the event `workflow_run`.

```bash
gh run list --repo csodata/observatory --limit 10
```

## When the token expires

Dispatches start failing with HTTP 401 and polling falls back to GitHub's own schedule. Create a new token as in step 1 and run `npx wrangler secret put GITHUB_TOKEN` again. No redeploy is needed.
