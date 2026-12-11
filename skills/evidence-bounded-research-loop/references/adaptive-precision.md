# Adaptive numerical precision

## Choose the scale

Define the observable, units, normalization, reference value, signal size, and decision that depends on the comparison. Estimate statistical uncertainty, discretization error, or reference uncertainty where evidence permits. Inspect sensitive cases and subgroups as well as averages.

For a value `x` and reference `y`, one possible test is `abs(x - y) <= atol + rtol * abs(y)`. Give the absolute tolerance in the observable's units and the relative tolerance as a dimensionless number. Near zero, specify a meaningful absolute scale.

## Evaluate an adjustment

1. Establish which criteria the task permits the investigator to adjust. Exact integrity checks, identities, atom counts, physical parameters, and externally mandated criteria require their specified treatment.
2. Diagnose the discrepancy. Check plausible unit, sign, normalization, convergence, reference, or implementation errors before attributing the difference to precision.
3. Select an effective tolerance using measured uncertainty, a convergence plateau, reference limitations, or a targeted sensitivity comparison. Preserve the original result. A single informative sensitivity check may suffice.
4. Examine the consequences for the claim. Include near-threshold observations. A change in ranking, sign, phase assignment, or mechanism can invalidate a conclusion. Narrow the inference or gather discriminating evidence if it changes.
5. Report the original and effective criteria, the basis for the adjustment, and the outcome under each. Disclose any post-hoc change and whether independent evidence remains available. A held-out dataset used to select a tolerance has become part of calibration.

Keep the timestep, ensemble, potential, solver settings, data selection, and other locked scientific inputs within their existing authorization. When a derived result remains precision-limited, report the other supported findings with that limitation.

## Calibration examples

- Two methods differ by `2e-6` on a dimensionless estimate with established sampling uncertainty of `1e-2`. If a focused check rules out a material implementation error and the decision is insensitive at this scale, `atol=1e-5` may suffice. Record that the original `1e-8` criterion failed.
- A proposed signal is `1e-4` and unexplained disagreement between methods is `1e-3`. The discrepancy can mask or reverse the signal. Treat its direction as unresolved.
- A changed file hash requires an integrity investigation. Numerical agreement of summary statistics cannot establish byte identity.

Record each decision with the metric and units, original and effective criteria, evidence, effect on the conclusion, and pass/fail/unknown under each criterion.
