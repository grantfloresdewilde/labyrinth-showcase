# Verification and scope

Tested December 30, 2026 in a Linux Python 3.12 environment using only generated fixtures and loopback HTTP.

| Check | Result |
| --- | --- |
| Python unittest suite | 66 passed, zero skipped (Pillow available) |
| Demo catalog and collection generation | 14 fictional files indexed; one pre-seeded fictional approved label applied |
| Balanced metadata-only preview and bounded example retrieval | 8 proposed review candidates; 1 matching fictional approved example; no model call |
| CLI entry-point HTTP smoke | 7 local route checks passed, including search, file preview, download, collections, duplicate details, classification |
| Source-file integrity | SHA-256 hashes of all 14 generated archive files unchanged before and after the local HTTP smoke |
| Publication boundary | Generic code and new fictional taxonomy only; no original repository history, private database, real inventory, deployment configuration, or team materials |

Run `python source/demo.py --prepare-only`, then `cd source` and `python -m unittest discover -v` to reproduce. Unit tests cover review gating, stale signatures and rebuilds, duplicate grouping, query filtering, held-out examples, metadata sampling, model request mocks, loopback host restrictions, path traversal and download ranges.

The optional Pillow thumbnail tests ran in this environment. Install Pillow separately in a virtual environment if those tests are desired on another machine. Core demo does not require it.

A Chromium runtime was not available here, so the browser screenshot and JavaScript click-through were not verified by a graphical browser. The architecture illustration is explicitly a diagram, not a screen capture. Actual local-model inference quality, production throughput, native Windows graphical review interfaces, and deployment security are **not** established by these tests. All evaluation examples and displayed files are fictional.

The code is an adapted portfolio snapshot, not a production release. The public branch must begin with a clean file set rather than importing any historical commits.
