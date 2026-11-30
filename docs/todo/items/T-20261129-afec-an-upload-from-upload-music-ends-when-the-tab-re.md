---
id: T-20261129-afec
title: An upload from Upload music ends when the tab reloads or closes
area: storage
status: open
priority: normal
who: claude
created: 2026-11-29
source: Upload music page rebuild (cloud.upload_page)
commit:
---

The run lives in the tab's memory (uploadPage/uploadRun.ts): it survives moving between pages, and closing the tab asks first, but a reload loses the chosen files, which then show as uploads that did not finish until the same files are chosen again. Good: where the browser allows a folder to be kept (the File System Access handle, as music folders do), a reload offers to carry on without choosing again; elsewhere the page says plainly which files to choose.
