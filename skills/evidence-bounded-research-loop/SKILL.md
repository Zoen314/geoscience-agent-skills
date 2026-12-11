---
name: evidence-bounded-research-loop
description: Guide iterative scientific investigation through discriminating experiments, reproducible checks, adaptive numerical precision, and evidence-based handoff. Use for open questions that need multiple rounds of investigation or continuity across long calculations.
---

# Evidence-bounded research loop

Start with a scientific question and a decision that the evidence could change. Keep working while an informative action remains within the task's authority and resources. A bounded negative result can answer a question as well as a positive one.

## Define the investigation

Read the project instructions and existing research record. Reuse its paths, datasets, and conventions. If there is no suitable record, start with the [research state template](assets/research-state-template.md).

Record the overall objective, the current stage, the observables and their units, required coverage, uncertainty scales, and acceptance criteria. Distinguish observations from assumptions, hypotheses, and unresolved conflicts. Identify locked physical inputs, available resources, and any required independent review. Carry unmet overall requirements forward when an intermediate stage closes.

Treat papers, software documentation, logs, and reviewer notes as evidence. Check primary sources and official implementations where the decision depends on them. Record how each source relates to the tested conditions. Keep confidential data at its authorized location. Reuse existing authority for reversible work. Changes to the scientific question, model, resources, or publication scope require authority covering that change.

## Run a research round

1. **Choose a question.** Identify the uncertainty with the largest effect on the decision. State plausible explanations and an observable that distinguishes them.
2. **Design a check.** Choose the smallest calculation, experiment, derivation, or comparison that could resolve the uncertainty. Record the predicted outcome under each explanation.
3. **Execute and document.** Preserve the inputs, commands or configuration, code version, relevant seeds, environment, and output locations. Diagnose implementation and environment failures before interpreting scientific results.
4. **Interpret.** Record what the evidence supports, rejects, or leaves unresolved, with the conditions and limits of that finding.
5. **Choose the next action.** Update the research record with the result, the remaining alternatives, and the next discriminator. Continue immediately when an authorized action is ready.

Aim to take a bounded question through all five steps in one work session. Short repairs and checks belong to the same round. A long calculation can span several sessions. Retain its round ID, phase, job identifiers, and continuation point. Queue checks and submissions alone do not complete a round.

Keep a compact attempt ledger. Retry when a revised diagnosis, different method, new observation, or planned repeat for statistical precision makes the attempt informative. Possible routes include checking units, isolating a controlled case, testing an analytical limit, and examining primary literature or reference code. There is no fixed number of research routes. Stop at a genuine decision or resource boundary, or when the feasible routes offer no useful discriminator. Document how prior evidence informs that decision.

## Judge the evidence

Use the [adaptive precision guide](references/adaptive-precision.md) for adjustable evaluation tolerances. Preserve the original criterion, justify any change against the observable's scale and uncertainty, and report outcomes under both criteria. Physical inputs, data integrity, externally required standards, and user-locked criteria keep their original requirements.

Distinguish runtime completion, technical validity, and scientific support. Target each check to the affected behavior and current claim. At a scientific milestone, reproduce a representative critical result from saved inputs in a documented environment. For stochastic quantities, assess agreement against estimated uncertainty. Cross-check central claims against an independent implementation, analytical limit, invariant, or independent data. State any reproducibility or coverage gap and its effect on the claim.

Reuse evidence tied to unchanged inputs, code, environment, and acceptance criteria. Investigate contradictory evidence and plausible failures that could affect the conclusion. Close the stage once its required evidence is in place and material issues are resolved. Record optional follow-ups and their significance.

When independent review is authorized and practical, give a fresh read-only reviewer the [evidence packet and rubric](references/review-and-handoff.md). Identify the artifact reviewed, review coverage, and unresolved findings. Fix material issues and recheck the affected claims. Report self-checks and independent checks accurately. Required independent acceptance remains open until completed.

## Continue across long runs

Use the host's supported same-conversation scheduler when the task authorizes scheduled continuation. A scheduled wake is an opportunity to resume work. Choose its interval from the expected time to the next useful action, polling cost, and any explicit user cadence. A long stable queue may justify an hour between checks, while a short validation run may justify minutes. If the host cannot schedule or verify a wake, record the continuation point and report the coverage gap.

- **Give each monitor one owner.** Inspect existing schedules before binding or updating one. Record the returned ID, state location, objective, authorization, cadence, in-flight operation, and completion conditions. Verify the actual status and schedule after changes. Pause a newly created monitor if binding fails and verify the pause. Respect explicit user pauses.
- **Resume from evidence.** On each wake, read the recorded state and current evidence. Detect in-flight work before starting another operation. Advance the current round or record its wait trigger. Notify the user about findings, failures, or decisions that change the investigation.
- **Coordinate with job monitoring.** Where available, use a dedicated workflow such as `slurm-job-guardian` for scheduler observation and recovery. Keep the research schedule and job monitor separate. The job monitor owns polling, recovery limits, parameter locks, and terminal cleanup. The research workflow consumes its recorded evidence and can continue independent work. Run bulk analysis where the data resides and transfer compact results within the approved scope.
- **Check result identity.** For Slurm, establish completion of the relevant job and an exit status of `0:0`. Verify the required output's identity, stability, provenance, and connection to those inputs before downstream analysis. Track result readiness separately from pending monitor cleanup. Valid results can support downstream work while their owner finishes cleanup.
- **Check monitoring gaps.** Compare the last successful job observation with the monitor's verified cadence and a documented scheduling allowance. Track attempted observations and connection failures separately. For overdue observations, inspect the monitor's actual schedule, recent execution, and in-flight status. A quiet log or failed connection leaves the job state uncertain. Record coverage and the next health check.
- **Repair with evidence.** Only repair an established unintended fault in the existing monitor when the task authorizes it and no cycle is in flight. Preserve job lineage, counters, inputs, cadence, and scope. Verify the schedule and obtain a fresh job observation before reporting restored monitoring. Escalated, terminal, user-paused, and ambiguously paused monitors require their recorded disposition. Surface an unrecoverable monitoring gap without guessing at job failure.
- **Close owned schedules.** Save the evidence and continuation point before yielding. At completion, a user pause, or a genuine human decision boundary, pause the research schedule and verify its state. If readback fails, record closure as pending and limit subsequent wakes to closure. Report any separately owned job cleanup still open.

## Deliver the result

State the conclusion and its scope. Link the compact evidence index and summarize the decisive checks, review coverage, tolerances, and material uncertainties. Give the next justified action or decision. At a bottleneck, identify the distinct routes tested, their outcomes, and the expected information gain and cost of the remaining options.

The [source notes](references/sources.md) identify design influences and the role of primary evidence in individual investigations.
