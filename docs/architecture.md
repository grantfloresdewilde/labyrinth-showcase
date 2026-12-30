# Architecture and engineering tradeoffs

```mermaid
flowchart LR
    A["Fictional archive files"] --> B["Read-only catalog: name, size, time, hash"]
    B --> C["Deterministic inference + virtual collection index"]
    C --> D["Loopback browser: search, filters, grouped duplicates"]
    C --> E["Metadata sampling / preview"]
    E --> F["Optional local model or synthetic test double"]
    F --> G["Pending suggestion"]
    G --> H["Explicit human review"]
    H --> C
    H --> I["Bounded approved-example retrieval"]
    I --> F
    E --> J["Reserved evaluation folders"]
    J --> K["Read-only accuracy / coverage evaluation"]
```

## Where the engineering lives

- `source/labyrinth.py`: path validation, SQLite read-only queries, local HTTP routes, file and download handling.
- `source/collections_index.py`: scope/generation validation, transactions, membership rebuild, duplicate representation and guarded application of pending/approved labels.
- `source/taxonomy.py` and `taxonomy.json`: deliberately generic, editable hierarchy, activity and purpose tags.
- `source/pilot.py`: reproducible balanced/targeted/random/uncertainty queue selection; branch, revision and duplicate awareness; reservation before evaluation.
- `source/feedback_memory.py`: weighted token overlap, capped examples, signature checks, exclusion of evaluation rows; sparse inverted index instead of an all-pairs search.
- `source/classification_eval.py`: independent export/evaluation with accuracy, coverage and precision when tagged. Tests mock inference rather than claim live model quality.
- `source/demo.py`: synthetic corpus generator and standalone loopback preview.

**Tradeoffs:** path/filename evidence is fast but ambiguous. Manual review is more expensive than guessing and provides inspectable provenance. Synthetic tests validate structural behavior, not archive-wide accuracy or real latency. A future real-data evaluation would require a separately authorized dataset, grouped holdout design, leakage checks, and baselines measured with feedback retrieval disabled/enabled.

The viewer is loopback-only, not a production authentication or document sharing service. File permissions and deployment security are external to the virtual taxonomy. The source catalog can lag; displayed duplicate hashes are cached, not a guarantee about current file bytes.
