---
id: T-20261201-51a1
title: Publish the browser stem model's release (Spleeter, one gh command)
area: devices
status: open
priority: high
who: owner
created: 2026-12-01
source: docs/verification/bf-tier3-spleeter-2026-12-01.md, 2026-12-01
commit:
---

Browsers fetch the stem splitter (Spleeter 4stems, ONNX) from SelectaDJ's own site, which takes it from a GitHub release at build time (web/models.vite.ts); until that release exists the splitter reads as not published and songs play whole. The file is on this PC at C:\Users\tochi\Documents\Code\selecta\build\spleeter\spleeter-4stems-16k.onnx (157,283,047 bytes, SHA-256 f55b7b52fe247ffb2da91cae70cdc723b25a9f0c6095f79127cccdcc0f897773) with its MIT notice LICENSE beside it; python tools/spleeter_onnx_export.py export rebuilds it byte for byte. From C:\Users\tochi\Documents\Code\selecta run: gh release create model-spleeter-4stems-16k-1 build/spleeter/spleeter-4stems-16k.onnx build/spleeter/LICENSE --repo tochi-mba/selecta --prerelease --title "Model: Spleeter 4stems 16 kHz (ONNX) for the browser" --notes "Browser stem model served from SelectaDJ's own site. Spleeter 4stems (Deezer), MIT. SHA-256 f55b7b52fe247ffb2da91cae70cdc723b25a9f0c6095f79127cccdcc0f897773." Then let the site rebuild (any deploy): its build log says 'stem model: ... in 8 parts'. Good: on a fast desktop with cloud.browser_stems on, the stems card offers the 157 MB download, the device measures itself once, and stem moves play.
