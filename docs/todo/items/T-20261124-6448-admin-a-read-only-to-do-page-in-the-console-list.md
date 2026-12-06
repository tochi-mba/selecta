---
id: T-20261124-6448
title: Admin: a read-only To-do page in the console listing docs/todo items
area: admin
status: done
priority: later
who: claude
created: 2026-11-24
source: doc 07b and the coordinator's admin briefs
commit: 5adb89e3
---

The owner asked for it; it is files in the repo, so low priority.

2026-12-06: admin/todo_list.py and GET /api/admin/todo read docs/todo/items (the checkout's, or /app/docs/todo/items which the service image now copies in), read only, cached a minute; web/src/admin/TodoPage.tsx lists what is left by priority with status, area, who and search filters in the address and each item's fields and words; behind admin.todo_page; tests/test_admin_todo_page.py (4, SQLite), AdminArea.test.tsx, surface inventory and layout sweep tests passed; axe and layout sweep entries added for CI
