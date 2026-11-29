---
id: T-20261129-bc31
title: Cloud Lucy writes plans by default: how to switch it off, and a fresh evaluation needs your say
area: lucy
status: open
priority: normal
who: owner
created: 2026-11-29
source: the owner's decision of 2026-11-29 (ADR-0490, update of that date)
commit:
---

You switched Cloud Lucy's plans on for every plan on 2026-11-29. Nothing needs doing to keep it on. This item is here so the way back and the open question are written down.

To switch it off for one account: in the staff console, Flags, find 'Lucy's plans in Cloud' (lucy.cloud_plans) and use 'Off for these users', picking the account's owner (Lucy's path is decided for the whole account, as its owner). It takes effect on that account's next message, with no release. 'Off for a tier' and 'Off for everyone' work the same way for more people.

To switch it off for a whole build: set SELECTA_FLAGS=-lucy.cloud_plans on the API service and restart it. Remove it to switch plans back on.

Either way Lucy goes back to her six older tools exactly as they were. Conversations, proposals, saved mixes and the allowance are not touched, and a conversation carries on across the switch.

What you decided it on: part of a three-repeat evaluation that you stopped. Passes did not drop, a message costs a little more, and the drop of at least 15% in model calls that the plan asked for did not happen (Standard went up, 2.43 to 2.51 calls a case; Premium went down, 2.63 to 2.38). The numbers are in ADR-0490.

Needs your say: a fresh evaluation calls a real model and costs real money, so none is run until you ask for one. A full run is still owed to that record (three whole repeats on each plan, both paths). When you want it, say how much may be spent; the runner now says which path each run took, and the older tools are run by name with --flags "-lucy.cloud_plans".

Worth watching until then: what Lucy costs on each plan against the week before the switch. The part evaluation says a message costs a little more on every plan: about 14% on Free, 10% on Standard and 6% on Premium.
