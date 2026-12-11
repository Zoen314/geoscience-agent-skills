# Independent review and handoff

## Prepare the evidence packet

Use the existing research log or the [state template](../assets/research-state-template.md). Link bulky outputs at their source. At a handoff, include the scientific question, stage, authority, evidence, live operations, earlier failed routes, and the next executable action or resume trigger.

Give the reviewer the required coverage, physical assumptions, original and effective criteria, tolerance history, input and output identifiers, code revision and local changes, reproduction commands, and execution environment. Identify overall requirements still open. Let the reviewer examine the evidence before reading the investigator's interpretation.

Choose a level of review appropriate to the claim and authorized resources. Identify whether the check used the investigator's own implementation, a fresh read-only reviewer, independent code or data, or human review. A second reader can challenge an inference even when an independent measurement is unavailable.

## Review the claim

- Inspect the inputs, calculations, units, and outputs underlying the conclusion. Check provenance, uncertainty, independence, and coverage of sensitive cases.
- Reuse still-valid verification. Reproduce an inexpensive representative calculation when it can resolve a material question. Identify any checks omitted and the effect on the claim.
- For each blocking issue, state the affected claim, evidence or plausible failure mechanism, expected impact, and the smallest discriminating check. Apply the documented adaptive precision criteria.
- Keep an independent reviewer read-only on the artifact under review. Bind the verdict to the code, data, environment, and criteria examined. If the investigator changes the work, recheck the affected claims.

Use `supported`, `qualified`, or `not_supported` for each central claim. A bounded negative finding can be supported. Record missing required review and its implications. Additional reviewers cannot substitute for missing evidence.

## Resume or close

Suggested stage labels are `exploring`, `waiting`, `reviewing`, `stage_complete`, `needs_discussion`, and `user_paused`. A waiting stage needs an owner and resume trigger. A completed stage needs evidence tied to its effective criteria. An explicitly paused task requires a new continuation request.

In the acceptance report, give the conclusion, scope, decisive cross-checks, review coverage, tolerances, and limitations. At a bottleneck, record the routes already tested, their evidence, remaining uncertainty, and the decision or resource that would make another test informative.
