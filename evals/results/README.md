# Results register

One record per executed batch. A record is a claim about runs that happened, so it names
the exact configuration, the case digests and the denominator.

## Record format

```json
{
  "batchId": "2026-12-01-r17-pilot",
  "experiment": "R17",
  "authorization": {"approvedBy": "owner", "approvedAt": "2026-12-01", "maxSpend": "unknown"},
  "configuration": {"runner": "name and version", "model": "id and digest",
                    "quantization": "none", "permissionMode": "restricted"},
  "cases": [{"caseId": "n03-intermediate-hop", "digest": "..."}],
  "plannedRuns": 108,
  "completedRuns": 0,
  "infrastructureFailures": 0,
  "spend": {"kind": "unknown", "amount": null},
  "outcomes": [],
  "limitations": [],
  "artifacts": []
}
```

Required in every record: `plannedRuns`, `completedRuns`, `infrastructureFailures`,
case-level outcomes or the explicit reason there are none, and `limitations`. Missing usage
or cost fields stay `null`; they are never zero-filled.

## Batches

| Batch | Experiment | Runs | Record |
| --- | --- | --- | --- |
| 0.1 | none | 0 | [2026-12-01-no-provider-runs.md](2026-12-01-no-provider-runs.md) |

No model, agent CLI, provider or native machine has been executed for this evaluation
version. The offline replay suite is a harness check, not a run record.
