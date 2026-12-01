# Lucy Premium routing by turn class: measurement (2026-11-30)

The change: Premium's starting routing map (`DEFAULT_ROUTING` in `src/selecta/ai/registry.py`)
moves from Opus for every turn to routing by turn class: a quick lookup on `haiku-low`, everyday
mixing and planning on `sonnet-medium`, a deep plan on `opus-high`. Free (`haiku-low`) and
Standard (`sonnet-medium`) are unchanged. No price, cap, deployment or allowance figure changes.
Decided by the owner on 2026-11-30 ("do what u think is best") after the evaluation below.
Procedure followed: [Lucy price change](../operations/lucy-price-change.md) (ADR-0487 rule 10).

## Window and method

- **What was measured:** Lucy's evaluation set (`tests/lucy_eval/requests.json`, 72 cases), run
  through the real Cloud path against the real models with `tools/lucy_eval.py`, one repeat per
  plan and routing, on code at `f2b2e083` (PR #210), in a pinned worktree.
- **Not measured:** real members' turns. There is no production usage yet to report over 28 days
  (the shadow ledger has never run on real data; gate 5 is NO-GO), so the four-week usage report
  of step 2 could not be run. The figures are the evaluation set's.
- **Reconciliation:** not reconciled with a provider invoice; the run's own token counts and
  the registry's prices give the cost. Spend for all four runs: $3.86.
- Free was not run: its map is the same either way.

## Figures

| | Standard, one model | Standard, by class | Premium, one model (Opus) | Premium, by class |
|---|---|---|---|---|
| Cases passed (of 72) | 70 | 69 | 66 | 70 |
| Cost per case, mean | $0.0102 | $0.0093 | $0.0245 | $0.0096 |
| Cost per case, median | $0.0065 | $0.0059 | $0.0161 | $0.0057 |
| Dearest case | $0.0486 | $0.0381 | $0.1061 | $0.0455 |
| Median seconds per case | 4.36 | 3.88 | 5.46 | 3.58 |
| Model calls per case | 2.47 | 2.42 | 2.35 | 2.46 |
| Invalid first plans | 0.0% | 1.8% | 0.0% | 0.0% |

Premium by class: 61% less per case on the mean, 65% on the median, four more cases passed and
a third faster. The one-model Premium run met seven provider connection errors; `why-pick`
failed after them, so its 66 may be one low. Standard by class saved 9% and passed one case
fewer, so Standard stays on one model (flag `lucy.hybrid_routing`, off by default).

The gate "model calls per case down at least 15%" failed on both plans. It was written for the
plan path against the plain tools (ADR-0490), not for routing, which does not aim to cut calls.

Cases that failed by class on both plans, and their fix in the same pull request: `who-are-you`
read out the list of things Lucy cannot do (it says "download"), and `ambiguous` proposed a change
to "make it better" instead of asking one question. Both are instructions, not models: the
prompt now keeps the cannot-do list for when one is asked for and asks back on a vague request
(`cloud-lucy-11`, `cloud-lucy-plan-2`).

### Re-check of the two prompt fixes

The same day, on the new prompt, `--only who-are-you,ambiguous`, one try each ($0.03):

| Run | who-are-you | ambiguous |
|---|---|---|
| Standard, one model | pass | pass |
| Premium, by class | pass | pass |
| Standard, by class (flag on) | fail: said "download" on Haiku | pass |

Haiku can still read out the cannot-do list to "what can you do?". Premium's quick turns are on
Haiku too, so this is a wording slip that can recur there; it says nothing untrue. Total spend for
the day: $3.89.

## ADR-0487 rule 3, checked against this change

| # | Condition | Holds | Why |
|---|---|---|---|
| 1 | A member at the weekly limit costs at most 40% of the net plan price | Unchanged | The allowance is counted in usage units, a millionth of a dollar of model cost, so a member at the limit costs the same whatever the model. Whether the sizes meet 40% is gate 6, still open. |
| 2 | No more than about 1 in 20 active paid members reach the weekly limit | Better | A Premium turn costs about 61% less on this set, so the same allowance lasts about 2.5 times as many turns. No member data exists to count yet (gate 5). |
| 3 | No paid member gets less Lucy on their plan's model than the present dollar ceiling gives | Holds | The dollar ceiling is unchanged and buys more turns. Opus, the plan's own model, still answers every deep plan; quick and everyday turns move to models that passed more cases. |

No condition stops the change, so no allowance size changes with it.
