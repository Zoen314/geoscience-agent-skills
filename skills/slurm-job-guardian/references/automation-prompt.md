# Recurring monitoring prompt

Substitute the absolute state-file path for `{{STATE_FILE}}`. Configure the interval in the scheduler. Keep the prompt focused on a single check.

```text
Use $slurm-job-guardian for one monitoring cycle in the originating conversation.
Load {{STATE_FILE}} with guardian_state.py show. Read the cluster, current job
ID, status, and heartbeat ID from state.

For an active monitor, collect scheduler evidence for the current job and check
the registered application progress signal. A connection failure calls for an
observation with kind connection_unavailable. Defer further action in that
case. For a terminal job, verify the agreed output artifacts before recording
completion. Escalate immediately if a required artifact is missing or invalid.

Record the evidence with guardian_state.py observe. Investigate a possible
stall using an independent signal. Confirm ownership and termination before
retrying. Apply only an authorized, evidenced repair and record the new job ID
and exact changes with resubmit. Reconcile uncertain or interrupted submissions
before acting. Escalate if recovery would change the scientific question.

For a terminal monitor, skip cluster queries. If notification_pending is true,
send the agreed escalation summary to the authorized recipient in email_to.
Record mark-notified only after confirmed delivery. Retry a failed notification
at the next wake. Once notification is complete, pause the bound heartbeat
and read back its status. Confirm PAUSED before recording mark-paused.

Report the observation time, cluster, job ID, scheduler state, progress,
failure counts and action in the original conversation. Include notification
and pause verification when applicable.
```
