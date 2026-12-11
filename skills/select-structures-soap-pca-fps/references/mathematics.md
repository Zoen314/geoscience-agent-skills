# Mathematical Notes

## SOAP

SOAP expands a Gaussian-smeared neighbor density in radial basis functions and
spherical harmonics. DScribe returns a partial power-spectrum vector. Rotational
invariance comes from summing expansion-coefficient products over magnetic
quantum number; translation invariance comes from centering each local
environment on its atom.

DScribe stores one copy of each symmetric species/radial pair. Let `p_ab` be a
stored term. To recover the dot product of the complete symmetric spectrum,
the metric uses:

```text
w_ab = 1          when a = b
w_ab = sqrt(2)    when a != b
q = normalize(w * p)
```

The factor is `sqrt(2)`, not `2`, because the subsequent dot product squares
the feature weight. The resulting exponent-one normalized SOAP similarity is:

```text
k(x, y) = q(x) dot q(y)
```

This skill performs Euclidean FPS on `q`. For normalized vectors, squared
Euclidean distance and SOAP similarity obey:

```text
||x - y||^2 = 2 - 2 k(x, y)
```

Local SOAP retains one vector per atomic center. Whole-frame `outer` averaging
averages local power spectra and produces one fixed-width vector per frame,
including when atom counts differ.

DScribe definition and averaging modes:
https://singroup.github.io/dscribe/latest/tutorials/descriptors/soap.html

Original SOAP power-spectrum kernel:
https://doi.org/10.1103/PhysRevB.87.184115

## PCA

For centered descriptor matrix `X`, PCA uses the leading right singular vectors
of:

```text
X_centered = U S V^T
Z = X_centered V_d
```

No whitening is applied, so retained directions keep their variance scales.
No second normalization is applied after projection. Separate element channels
avoid fitting common-element statistics over rare-element environments.

## Farthest-Point Sampling

Given selected set `S`, FPS chooses:

```text
x_next = argmax_x min_{s in S} ||x - s||_2
```

The first point is the point nearest the feature centroid. Stable IDs break
exact ties. After every pick, the algorithm updates only each row's current
nearest-anchor distance in bounded blocks. It therefore avoids materializing an
`N x N` distance matrix.

Local FPS operates on atomic environments but publishes the parent frame.
Whole-frame FPS fills the remaining frame budget. This combines sensitivity to
rare local chemistry with broad frame-level diversity.

## Interpretation Boundary

The `legacy_unweighted` compatibility mode normalizes DScribe's stored partial
spectrum without the metric weights. It is reproducible but is not the exact
full-spectrum SOAP dot product.

SOAP/PCA/FPS measures geometric representation diversity. It does not estimate
DFT error, force error, uncertainty, reaction probability, or thermodynamic
weight. Those require separate labels or model-based diagnostics.
