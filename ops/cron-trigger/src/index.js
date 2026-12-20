// Starts the "Poll All 11 UK WaSCs" workflow on time.
//
// GitHub's own `schedule` trigger is best-effort and was observed running
// every few hours instead of every 15 minutes. This Worker calls the
// workflow_dispatch API on a Cloudflare Cron Trigger instead. A successful
// poll then triggers the Pages rebuild through `workflow_run`
// (.github/workflows/pages.yml).
//
// Config (wrangler.toml [vars]): GITHUB_REPO, WORKFLOW_FILE, GITHUB_REF.
// Secret (wrangler secret put GITHUB_TOKEN): fine-grained token with
// "Actions: Read and write" on the one repository only.

async function dispatchPoll(env) {
  const url = `https://api.github.com/repos/${env.GITHUB_REPO}/actions/workflows/${env.WORKFLOW_FILE}/dispatches`;
  const res = await fetch(url, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${env.GITHUB_TOKEN}`,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
      "User-Agent": "csodata-cron-trigger",
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ ref: env.GITHUB_REF }),
  });
  if (res.status !== 204) {
    const body = await res.text();
    // Throwing marks the cron invocation as failed in the Cloudflare dashboard.
    throw new Error(`workflow_dispatch failed: HTTP ${res.status} ${body.slice(0, 300)}`);
  }
  console.log(`Dispatched ${env.WORKFLOW_FILE} on ${env.GITHUB_REF}`);
}

export default {
  async scheduled(controller, env, ctx) {
    if (!env.GITHUB_TOKEN) throw new Error("GITHUB_TOKEN secret is not set");
    ctx.waitUntil(dispatchPoll(env));
  },

  // No public HTTP entry point: nobody can trigger a poll by visiting the URL.
  async fetch() {
    return new Response("Not found", { status: 404 });
  },
};
