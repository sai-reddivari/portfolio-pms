# SaiFi local review

The snapshot is frozen on December 17, 2026. This review build adds browser-only features on top of the verified workstation export. The build reads the approved baseline files `output/SaiFi-Release.zip` and `output/SaiFi-release-manifest.json`. These dated data files are private and must be provided separately. It does not need a database, credentials or a feed. The baseline hash and financial checks deliberately reject a different snapshot. Revisit the scenario dates, example IDs, prices, source labels and tests when advancing the snapshot.

## Preview and checks

From the repository root, use Python with pypdf and reportlab, Node with Playwright and installed Chrome.

```sh
PY=".venv/bin/python"
"$PY" saifi_review/build.py
"$PY" saifi_review/verify.py
"$PY" saifi_review/insights_test.py "output/SaiFi-Release.zip"
node --test saifi_review/ideas_test.js
node "workstation/web/release_check.js" output/saifi-review
node saifi_review/hedges_test.js output/saifi-review/site
node saifi_review/check.js
python3 saifi_review/preview.py
```

Open http://127.0.0.1:8918/ or open output/saifi-review/site/index.html offline. With the server running, run `node saifi_review/check.js --http` in another shell with the same NODE_PATH for additional layout checks. Stop the server with Control-C.

## Boundaries

Only output/saifi-review/site contains the browser assets. The other output files are local test evidence and a preserved baseline. Neither the serving script nor the build command deploys content. The hosting service manages access independently.

The calculator uses one historical quote level and estimated fees. The institutional stress example assumes fills at specified limits regardless of size. The desk prototypes are scripted and transient. The trading review checks all 88 FX round trips against 176 fills. The open-position comparison excludes closed positions and cash. Decision categories refer to documented workflows, and uncertain authorship remains unassigned. Declined opportunities show conditional stress outcomes only. The sizing exercise uses an illustrative 30-cent contract and two hypothetical quantities available at that price.
