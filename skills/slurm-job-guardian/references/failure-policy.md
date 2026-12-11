# Evidence and recovery policy

## Establish what happened

Confirm cluster, owner, current job ID, working directory and submitted command. Compare the script hash if available. Query the scheduler before interpreting logs. The following are typical queries for a known job ID.

```sh
squeue -j "$JID" -h -o '%i|%T|%M|%R'
sacct -X -j "$JID" -n -P -o JobIDRaw,State%32,ExitCode,Elapsed,NodeList,Reason
scontrol show job -o "$JID"
```

Use the accounting record for the allocation being monitored. A job disappearing from the queue can precede an accounting update. Leave the outcome unverified until the terminal state and exit code are available.

Use the most specific progress signal the application exposes.

| Application | Fingerprint |
| --- | --- |
| LAMMPS | Last completed timestep in the thermodynamic output |
| DeepMD | Last numeric training step in `lcurve.out` |
| VASP | Ionic or electronic iteration in `OSZICAR` |
| Other applications | Last complete work unit or checkpoint index, supplemented by log size, modification time or resource counters |

An unchanged fingerprint on successive running observations requests a stall investigation. Wait a full check interval and corroborate with an independent signal before diagnosing a stall. Escalate uncertainty. Only cancel a confirmed stalled job when its ownership and cancellation authorization are established. Verify its terminal status before resubmitting.

## Classify the observation

- **Connection unavailable.** An unreachable scheduler or authentication failure provides no evidence about job health. Use observation kind `connection_unavailable`. The helper returns `defer` and preserves both failure counters.
- **Active.** Pending, configuring, running, completing, suspended and resizing jobs can all be healthy. Report queue reasons and available progress.
- **Recoverable failure.** Node loss, preemption or a time limit with a verified checkpoint can permit recovery. Diagnose the cause before assigning failure class `recoverable`.
- **Configuration failure.** For a reproducible path, module, syntax or input-format error, use failure class `configuration`. Require a newly evidenced correction for each attempt.
- **User cancellation.** Once a deliberate cancellation is confirmed, use failure class `user_cancelled` with the terminal scheduler state. Close the monitor.

## Bound the retry

Count each failed job ID once. A new monitor escalates on its fifth failed lineage member or fifth consecutive configuration failure. Existing monitors retain their recorded limits. Configuration failures also contribute to the overall count. A different failure class resets the consecutive configuration counter.

When authorized, resume from a verified checkpoint, exclude a faulty node, choose an equivalent resource or correct an unambiguous path, module or script error. Change a seed only if its exact field is known and the scientific protocol permits it. Back up each edited input and record its old and new SHA-256 digest.

Keep the timestep, ensemble, temperature, pressure, thermostat, barostat, basis cutoff, sampling grid, convergence criteria, model, potential and dataset fixed. If a scientific change is needed, or no evidenced recovery exists, call `escalate` immediately. Apply the same policy during the initial observation and every subsequent check.

## Escalation report

Include the cluster, timestamp, root and current job IDs, full lineage, working directory, submitted script hash, scheduler state and exit code. Give a short sanitized diagnostic, failure counts, every attempted correction and the reason recovery stopped. Send through the authorized notification channel and record delivery after confirmation.
