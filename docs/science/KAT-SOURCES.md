# KAT sources — verification report (2026-12-09)

## Verified by Crossref

| benchmark | id | Crossref result | verdict |
|---|---|---|---|
| phys.mms.heat_source.1 | 10.2514/2.457 | Roache, "Verification of Codes and Calculations", 1998 | PASS |
| phys.energy.oscillator.1 | 10.1007/3-540-30666-8 | "Geometric Numerical Integration", 2006 | PASS |

## Removed from the shipped manifest (pending source)

| benchmark | id | status |
|---|---|---|
| phys.msd.undamped.1 | pdf:rao-mechanical-vibrations-2017 | REMOVED — PDF/ledger pending |
| phys.heat.mode.1 | pdf:carslaw-jaeger-1959 | REMOVED — PDF/ledger pending |
| phys.rc.charge.1 | pdf:horowitz-hill-art-of-electronics-2015 | REMOVED — PDF/ledger pending |

No DOI was invented for these three. They must be ingested through `c5t-paper`
(DOI/arXiv, title, sha256, ledger) before the source becomes verified; until then
`PENDING_KAT_SOURCES` says `page: "unverified"`.

## Ledger link (Phys v0.7)

The two shipped benchmarks are `INDETERMINATE` until the caller's Paper ledger has
`doi:10.2514/2.457` (page 3) and `doi:10.1007/3-540-30666-8` (page 5). Crossref
verified the DOIs only; those page numbers were not checked against a PDF.
