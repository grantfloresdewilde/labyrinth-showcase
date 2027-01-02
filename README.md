# Labyrinth — local-first engineering archive discovery

A Python and SQLite prototype for discovering design files, reports, and engineering notes in a large heterogeneous archive without rearranging the originals. This public portfolio edition uses a **fictional engineering dataset**, a new demo taxonomy, and neutral branding. It is derived from generic algorithms in the v0.8.1 development snapshot rather than the operational deployment.

## Why it exists

Finding a useful design file should not depend on knowing its original folder location. Labyrinth keeps a read-only catalog of filenames, sizes, timestamps, and optional content hashes; builds a separate virtual-collection index; and uses a human-review workflow to refine inferred labels. Search and browsing do not move, rename, or delete source files.

![Data flow of the synthetic demonstration](docs/architecture.svg)

*Architecture diagram of the fictional dataset workflow, not a browser screenshot.*

## Run locally

Requirements: Python 3.10+ with SQLite, on a system where loopback servers are permitted. The browser demo needs no AI model or third-party Python packages. Optional thumbnail rendering can use Pillow; native review windows require Tkinter and a graphical desktop.

```sh
python source/demo.py
```

Open http://127.0.0.1:8765. Search for `frame`, open a collection, inspect a sample document, or compare duplicate paths. The first run creates only `.demo/` beside the code, which is excluded from Git. Subsequent runs reuse the sample. Stop with Ctrl+C. To regenerate, move the generated .demo directory out of the repository first. Do not point this portfolio edition at sensitive archives.

```sh
python source/demo.py --prepare-only
cd source
python -m unittest discover -v
```

The preview shows a balanced metadata-only selection and a bounded retrieval example from a pre-seeded **fictional approved label**. No live inference is required or claimed. The original classifier adapter permits explicit opt-in local Ollama calls to loopback; model accuracy, native Windows GUI behavior, and production archive performance have not been verified in this showcase.

## Design decisions

- **Separate source data and derived index.** The read-only catalog acts as the source of truth. The rebuildable SQLite index stores memberships, content-group keys, generation markers, review advice and provenance.
- **Review before application.** Model proposals are pending until approved; source-signature changes invalidate stale approvals and review-preview changes are checked. Cross-domain facets are independent of the primary collection.
- **Retrieval, not retraining.** Only still-current approved examples contribute to bounded, weighted matching; held-out examples and same-content reserved copies are excluded by the selection workflow. No model weights are updated.
- **Read-only browsing.** The web portal binds loopback and guards paths, prevents unauthorized parent traversal and disallows write verbs. Labels never grant permissions. It is intended for controlled local demos, not to be hosted on the public internet.
- **Duplicate grouping.** Exact positive-size, cached SHA-256 and format matches can group displays without modifying source files. Unknown hashes and zero-length files remain distinct; cached matches are not live-verified.

See [architecture](docs/architecture.md) for the data flow and tradeoffs.

## Project status

Source snapshot derived from Labyrinth v0.8.1, adapted for a standalone synthetic example. Actual private archive data, historical Git commits, organizational labels, credential/configuration values, and deployment details are not included. The fictional demo is illustrative, not a performance benchmark. Unit-test output and exact validation scope are recorded in [verification](docs/verification.md).

The December 30, 2026 loopback HTTP smoke checks passed; graphical browser click-through remains unverified. The next validation step is to exercise search, collection navigation, document preview and duplicate details in a browser using only the generated fictional dataset, then capture the verified demo views.

Portfolio presentation by Grant Flores-DeWilde; AI-assisted development and documentation. [Engineering portfolio](https://grantfloresdewilde.github.io/).

No open-source license has been selected for this portfolio edition.
