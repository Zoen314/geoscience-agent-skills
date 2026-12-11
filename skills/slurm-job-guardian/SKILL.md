---
name: slurm-job-guardian
description: Monitor a submitted Slurm job at a requested hourly interval. Track progress and retry lineage, distinguish connection loss from job failure, and verify that monitoring stops after completion or escalation.
---

# Slurm job guardian

Use this skill to follow one Slurm job from submission or attach to an existing job by cluster and job ID. The [state helper](scripts/guardian_state.py) stores observations and returns a decision for each check. The host supplies the Slurm connection, a scheduler for recurring checks in the original conversation (a thread heartbeat), and an authorized escalation email channel. The helper itself runs locally with the Python standard library.

## Register the job

1. Identify the cluster, owner, working directory, submission script, requested resources and wall time. Confirm the expected outputs, an application progress signal and the recipient authorized to receive escalation details. Keep connection credentials in the site's usual credential store.
2. For an authorized new submission, capture the job ID from `sbatch --parsable` before any semicolon-delimited cluster suffix. For an existing job, verify ownership and use its current ID. Identify the submitted script, SHA-256 hash and output paths where available.
3. Choose a private local directory for state. Use one writer per monitor and serialize registration in each state directory. Run `find` by cluster and job ID. Reuse an active match. Otherwise run `init` and retain the returned state-file path.

These local examples assume the skill directory is the current directory. Replace the values with the verified job details and authorized recipient.

```sh
python scripts/guardian_state.py find --state-root ./guardian-state --cluster example --job-id 12345
python scripts/guardian_state.py init \
  --state-root ./guardian-state --monitor-id example-12345 \
  --cluster example --job-id 12345 --interval-hours 2 \
  --email-to alerts@example.org --workdir /scratch/example/run \
  --submit-command 'sbatch --parsable run.slurm' \
  --slurm-script /scratch/example/run/run.slurm \
  --stdout-path /scratch/example/run/slurm-12345.out
```

State includes job IDs, paths, the recipient, progress fingerprints and change history. Include only short, sanitized log excerpts. The helper filters common credential assignments and sensitive audit keys.

## Start recurring checks

Observe the first 180 seconds after submission. Record whether the job queued, ran or failed. Apply the [failure policy](references/failure-policy.md) to early failures. Before recording a successful completion, verify any required outputs.

For an active monitor, configure one heartbeat with kind `heartbeat` and destination `thread` in the originating conversation. Convert the requested whole-hour interval to minutes. For example, two hours corresponds to `FREQ=MINUTELY;INTERVAL=120` in a scheduler that accepts recurrence rules. Render the [one-cycle prompt](references/automation-prompt.md) with the absolute state-file path. Bind the ID returned by the scheduler immediately.

```sh
python scripts/guardian_state.py set-automation \
  --state-file ./guardian-state/example-12345.json \
  --automation-id example-heartbeat --automation-name 'Slurm job 12345' \
  --automation-kind heartbeat --automation-destination thread
```

If creation fails, report monitoring as unarmed. If binding fails after creation, pause that specific heartbeat and verify its status. If the job finishes during initial observation, report its terminal outcome and whether any heartbeat was created.

## Run one check

Load the state with `show --state-file FILE`. For an active job, use the site's configured Slurm connection to query only the current job and its known logs. Pass the result to `observe`. The optional fingerprint should describe measurable progress such as the last completed timestep. Omit it when evidence is unavailable.

```sh
python scripts/guardian_state.py observe \
  --state-file ./guardian-state/example-12345.json --job-id 12345 \
  --slurm-state RUNNING --progress-fingerprint 'timestep=48000' \
  --detail 'Latest complete thermodynamic output row'
```

| Decision | Action |
| --- | --- |
| `continue`, `continue_unverified` | Record the scheduler state or its uncertainty and check again at the next interval. |
| `defer` | A connection check failed. Keep the job and failure counters unchanged. |
| `investigate_stall` | Seek a second, independent progress signal. A quiet log alone is insufficient evidence for cancellation. |
| `retry` | Verify that the owned job has stopped. Apply one evidenced, authorized correction, submit once and record its new ID with `resubmit`. |
| `awaiting_resubmission`, `stale_observation` | Reconcile the recorded lineage with scheduler evidence before any further action. A repeated observation must never trigger a duplicate submission. |
| `pause_complete`, `pause_cancelled`, `pause_escalate`, `already_terminal` | Perform the terminal actions below. |
| `terminal_pause_verified` | Report the recorded outcome. |

For example, after verifying a failed node, an authorized replacement job can be recorded with `resubmit --state-file FILE --new-job-id 12346 --changes-json '{"excluded_node":"node-01"}'`. Include the precise repair and any old and new script hashes. If the scheduler may already have accepted a replacement, recover its ID before considering another submission.

## Stop and report

A successful runtime check requires `COMPLETED`, exit code `0:0`, and any agreed artifact checks. If an artifact is missing or invalid, call `escalate --state-file FILE --reason REASON` while the monitor is still active. Scientific acceptance requires separate analysis.

On human escalation, send the agreed diagnostic summary to the authorized recipient in `email_to`. After confirmed delivery, record `mark-notified --state-file FILE`. If delivery fails, retain the pending notification for the next check. Skip email for healthy checks, completion and confirmed user cancellation.

When the monitor is terminal and notification is complete, pause its bound heartbeat, verify its status is `PAUSED` in the scheduler, then run `mark-paused --state-file FILE`. A later wake retries pending notification or pause verification without querying the cluster. Preserve the terminal record.

Report the cluster, job ID, interval, initial observation, state-file path and heartbeat ID when monitoring starts. At termination, report the reason, job lineage, failure counts, artifact checks, and delivery and pause status as applicable.
