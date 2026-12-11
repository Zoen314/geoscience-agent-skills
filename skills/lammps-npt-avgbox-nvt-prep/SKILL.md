---
name: lammps-npt-avgbox-nvt-prep
description: Estimate an equal-volume cubic cell length for an NVT run from the equilibrated portion of a LAMMPS NPT thermo log. Report the averaging window, mean volume, fluctuations, temperature, and pressure while preserving the input structures.
---

# Estimate a fixed volume from an NPT run

Use this workflow when choosing a volume for a subsequent NVT simulation. The [report script](scripts/report_npt_avgbox.py) reads a thermo log in LAMMPS metal units and prints a statistical summary to standard output.

## Prepare the thermo log

1. Identify the system, temperature, pressure, interaction model, unit style, and barostat used. Prefer an existing run at the requested conditions.
2. For a new short equilibration, use the agreed simulation settings. The example below samples every 20 steps over 10,000 steps. Define `TEMP` in kelvin and `PBAR` in bar before using this fragment.
3. Supply a log containing only the intended NPT segment, with evenly spaced thermo samples. The parser pools matching thermo tables and assigns equal weight to each selected row.

```lammps
thermo          20
thermo_style    custom step time temp pe ke etotal press vol
thermo_modify   flush yes

timestep        0.001
fix             npt_target all npt temp ${TEMP} ${TEMP} 0.1 iso ${PBAR} ${PBAR} 1.0
run             10000
```

This example uses `units metal`, where pressure is measured in bar (10,000 bar = 1 GPa), lengths in ångströms, and volumes in cubic ångströms.

## Calculate the report

Run the following command from the skill directory.

```bash
python scripts/report_npt_avgbox.py --log lammps_npt.log
```

The default `--start-fraction 0.25` discards the first quarter of the **step range**. Samples at the cutoff are included. Choose another fraction in [0, 1) when equilibration diagnostics justify a different window.

The report includes the first and last steps, cutoff, sample counts, arithmetic mean and range of volumes, population standard deviation, relative standard deviation, and the cubic length `L = mean(volume)^(1/3)`. Temperature and pressure averages appear when their columns are present. The script reads the log without writing coordinates or structure files.

## Interpret the result

Inspect the volume time series for drift and verify that average temperature and pressure are consistent with the target conditions. A short trajectory may require a longer equilibration. The reported standard deviation describes sample fluctuations. Estimating the uncertainty in the mean requires accounting for temporal correlations.

An equal-volume cube is appropriate only when a cubic target is justified. To preserve the shape of an anisotropic or triclinic cell, analyze the cell vectors or lengths and tilt factors separately. Volume alone cannot determine those quantities.
