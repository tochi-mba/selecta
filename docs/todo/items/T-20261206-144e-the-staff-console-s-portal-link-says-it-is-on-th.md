---
id: T-20261206-144e
title: The staff console's portal link says it is on the clipboard when the copy was refused
area: admin
status: open
priority: normal
who: claude
created: 2026-12-06
source: to-do clear, lane ui, 2026-12-06
commit:
---

admin/StripeLive.tsx 'Copy a billing portal link' makes the link, then writes it with navigator.clipboard?.writeText(made.url).catch(() => undefined) and always says 'A billing portal link is on your clipboard.' A browser that refuses (or has no clipboard) leaves staff believing they have a one-time link they do not have. The staff console also mounts no Toaster (CloudApp renders AdminArea outside the Shell), so the shared ui/CopyButton's refusal toast would not show there; admin/ui.tsx CopyId keeps its own Copy and Copied words and shows the whole id when refused, which is right. Good: the portal link is said to be copied only after a real write; when refused, the console shows the link itself so staff can copy it by hand, and says it works once and expires.
