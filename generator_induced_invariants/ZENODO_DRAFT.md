# Generator-induced invariants: what to deposit on Zenodo as version 2 (draft)

**Plain-language summary.** Version 1 is already on Zenodo: record 25018527 (doi:10.5281/zenodo.25018527), concept
DOI 10.5281/zenodo.23411023 (all versions). Version 2 is a **new version of that record**, not a new upload, so it
keeps the concept DOI and gets a version DOI of its own. Version 2 was deposited on 2026-12-09 as record 25018767 (doi:10.5281/zenodo.25018767). The PDF on the version 1
record matches `generator_induced_invariants_v1.pdf` byte for byte (md5 checked 2026-12-09).
- What changed: version 2 cites two 2026 results on structured lattices, the automorphism-based key recovery for HAWK
  (van Gent and Pulles; Straznickas and Weis, ePrint 2026/1593) and Anthropic's quasi-polynomial quantum algorithms for
  search Module-LWE. They go into Remark 1, two new items in Section 5 and the Limitations, where "no structural attack
  on Module-LWE is known" now reads "of practical cost". A "Changes in version 2" paragraph before the epistemic
  conventions says so. The case study, the diagnostic and its checksum are unchanged.
- To publish it: open the version 1 record (zenodo.org/records/25018527), choose **New version**, remove the version 1 PDF, upload
  `generator_induced_invariants_v2.pdf`, keep `design_matrix_rank.py` (unchanged), and update the settings below.
- `generator_induced_invariants_v1.tex` and `.pdf` are kept as deposited (md5 `a2a1f2d0496743d43d5217fe1f6159c7`).
  `build_pdf.py` now builds version 2.

## Files

| File | md5 | |
|---|---|---|
| `generator_induced_invariants_v2.pdf` | `5a5f754ecc1fb1527c31647a407a9ad7` | 12 pages. `build_pdf.py` builds it and rebuilds it byte-identical |
| `design_matrix_rank.py` | `7da8ea561cb2a7e4329f4802cd6ff8d1` | unchanged from version 1; from `diagnostics/`; SHA-256 `24a0d4c6…ba54e876`, as printed in the note's Section 7 |

Zenodo shows each uploaded file's md5 on the record page; it should match the table.

## Record settings

- **Resource type:** Publication / Preprint.
- **Title:** "Generator-induced invariants in lattice public keys: a pre-standardization rank diagnostic".
- **Creator:** Gifford, Matthew (Independent researcher, Hollister, California, USA).
- **Version:** v2. **Publication date:** the day you deposit. Add a version note: "Adds the 2026 HAWK automorphism
  key recovery and quasi-polynomial quantum algorithms for Module-LWE to Remark 1, Section 5 and the Limitations; the
  case study and the diagnostic are unchanged."
- **Licence:** CC BY 4.0, as for the SLWE note. It will cover the script as well. Creative Commons advises against its
  licences for software; if you would rather the script carry an open-source licence such as MIT, that is your call,
  and a licence line in the file's header would change its checksum, so the note's Section 7 would need the new one
  (`build_pdf.py` refuses to build until they match).
- **Keywords:** post-quantum cryptography; lattice-based cryptography; Module-LWE; structured public keys; design
  matrix; rank deficiency; cryptanalysis; negative result; evaluation methodology; sedenions.
- **Related identifiers:**
  - doi:10.5281/zenodo.23270248 (the SLWE negative-result note, all versions), relation "references". The note's
    bibliography cites version 2 (doi:10.5281/zenodo.23352161) because its figures come from that version. The record
    link uses the all-versions DOI, as the *Fluid Lattice Topology* notice does, so that readers land on the latest
    version.
  - doi:10.5281/zenodo.20078312 (*Fluid Lattice Topology*), relation "references".
  - The "is supplemented by" GitHub link: replace commit `848e588` with the merge commit of the version 2 PR once it
    is merged.

## Description

Paste `ZENODO_DESCRIPTION_v2.txt`: version 1's description (`ZENODO_DESCRIPTION.txt`, kept as deposited) with a version 2 paragraph after the abstract, which is unchanged in version 2. Its first paragraph is the note's abstract, checked word for word against the
PDF (319 words); the second points to the full break; the third describes the accompanying script.

## IACR ePrint (optional)

The PDF is suitable for ePrint as it stands. Suggested category: "Attacks and cryptanalysis". If you post it, post the
version 2 PDF.
