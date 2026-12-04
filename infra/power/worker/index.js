// The cloud power timer (docs/operations/cloud-power.md). GitHub's own cron on this repo runs
// hours late or not at all, so this Cloudflare Worker's cron trigger starts
// .github/workflows/cloud-power.yml with action `apply` every 15 minutes; GitHub starts a
// dispatched run within seconds. The workflow then sleeps or wakes staging and production as
// infra/power/schedule.json says. The Render key never leaves GitHub: this Worker only holds
// GITHUB_TOKEN, a fine-grained token that can start this one repository's workflows and nothing
// else. It answers no web requests.

const DISPATCH =
  "https://api.github.com/repos/tochi-mba/selecta/actions/workflows/cloud-power.yml/dispatches";

export async function dispatch(token, fetcher = fetch) {
  const response = await fetcher(DISPATCH, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
      "User-Agent": "selecta-cloud-power-timer",
    },
    // environment and hours are required inputs; `apply` covers every environment
    body: JSON.stringify({
      ref: "main",
      inputs: { action: "apply", environment: "staging", hours: "1" },
    }),
  });
  if (response.status !== 204) {
    const detail = (await response.text()).slice(0, 300);
    throw new Error(`GitHub answered ${response.status}: ${detail}`);
  }
}

export default {
  async scheduled(_controller, env, ctx) {
    if (!env.GITHUB_TOKEN) throw new Error("GITHUB_TOKEN is not set");
    ctx.waitUntil(dispatch(env.GITHUB_TOKEN));
  },
  async fetch() {
    return new Response("Not found", { status: 404 });
  },
};
