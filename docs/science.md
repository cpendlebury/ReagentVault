# ReagentVault sequence science

This document describes the sequence calculations in `app/services/sequence_service.py`:
what each one computes, which convention it uses, how it is verified, and what
is still missing. It is the reference for anyone who needs to know whether a
number from ReagentVault can be trusted.

The calculations are ported from OpenFreezer's `sequence_handler.py`. The
conventions and limitations below were established by a validity review
(see the change log at the end).

## Status

| Calculation | Status | Verified against |
|---|---|---|
| Nucleotide squeeze | Ported | Unit tests |
| GC content | Ported; rejects ambiguous bases | Hand-checked values |
| Molecular weight (DNA, linear single stranded) | Ported; 5′-OH convention | Biopython, with the known HPO₃ offset pinned in tests |
| Melting temperature, legacy | Ported; approximation | Wallace rule matches Biopython; long formula regression-pinned only |
| Melting temperature, nearest-neighbour | Added (not in legacy) | Biopython `Tm_NN` under identical conditions |
| Reverse complement | Ported via Biopython | Unit tests |
| Codon table | Ported | Checked against the standard genetic code (all 64 codons) |
| Translation, one frame | Ported; several modes | Frame-one output matches Biopython on random sequences |
| Translation, longest ORF across frames | Ported | Single regression case |
| Peptide mass | Ported; rejects non-amino-acid characters | Biopython, agreement within 0.0005 kDa |
| RNA molecular weight | Ported; uses Biopython's linear RNA weight (5′-phosphate, 3′-OH) | Exact agreement with Biopython on the tested sequences |
| RNA GC content, uridine content, reverse complement | Added (not in legacy); DNA definitions with the RNA alphabet | Hand-computed values |
| mRNA ORF check | Added (not in legacy): frame, AUG start, stop, internal stops | Hand-built transcripts |
| RNA weight with modified residues, poly(A) tail, and cap | Added (not in legacy); modified residues on the canonical convention, cap mass supplied by the caller | Canonical equality, methyl increments, tail equality |
| Template linearisation | Added (not in legacy): unique cutters outside the ORF, nearest to the ORF end | Constructed circular template with hand-computed cut positions |
| ORF scanning (`findVectorORFs`) | Ported | Regression tests; reverse-frame report, overlap labels, and splice ORFs ported. |
| Restriction analysis | Ported; linear and circular maps; band and full analysis output ported | Biopython `Bio.Restriction`; regression and cross-check tests. |
| Sequence features and annotations | Ported (model and feature types); storage against sequences added, scoping pending | Unit tests and API tests. |
| Translation, codons with N | Ported; such codons translate to X so coordinates stay aligned | Unit tests on hand-built sequences |
| Splice ORFs (`getSpliceORFs`) | Ported; coordinates mapped back to the original vector | Hand-derived coordinates on a constructed donor and acceptor pair |
| LoxP recombination assembly | Ported | Regression tests with hand-computed sequences |
| Non-recombinant assembly, including degenerate sites | Ported; overhangs at degenerate cuts compared on the sequence | Hand-derived sequences; Biopython search positions |
| Oligo map and sequencing primer mapping | Ported; wired to stored oligo profiles and vector sequences | Unit and API tests; the map is rendered as a PDF |
| Hybrid cloning sites (with optional linkers, degenerate sites) | Ported; the legacy 5' fallback pending | Hand-derived sequences; junction from Biopython cut markers and the bases at the cut |
| Gateway entry and expression clones | Ported (BP and LR reactions); no linker support, as in the legacy routines | Hand-derived sequences; chained entry to expression case |
| Vector map drawing (`drawMap`) | Circle, unit marker, feature arcs, labels, and legend ported. `drawMap2` is not ported: it is an unused prototype in the legacy code | Geometry tests with hand-derived angles and a render test |
| Stored sequences and property API | Added (not legacy): sequences are stored per reagent and their properties are computed on demand | API tests |

No parity test has yet compared ReagentVault output with legacy OpenFreezer
output for the same input. That is the next verification step, and it needs a
worked example from the legacy system.

## Conventions

Every convention is a contract. Changing one changes results, so each change
must update this document and the tests.

### Vector sequence assembly

- A recombination vector is assembled by replacing the single LoxP site of a
  parent vector with the portion of an insert parent vector that lies between
  its two LoxP sites, flanked by the LoxP sites themselves, as in the legacy
  `constructRecombSequence` routine.
- A primer derived linker is the leading portion of a primer sequence that
  precedes the insert sequence; the legacy `linker_from_oligo` routine collects
  it by walking the primer until the remaining primer sequence matches the
  start of the insert sequence.
- Insert translation slices the insert sequence between the one based
  inclusive cDNA start and end coordinates and translates the fragment with the
  legacy open/closed mode; the resolved coordinates are mapped back into the
  full insert sequence.

### Molecular weight

For a linear single stranded DNA oligonucleotide with a 5′ hydroxyl and a 3′
hydroxyl:

```
MW = Σ (count(base) × residue mass(base)) − 61.964
```

Residue masses in Daltons: A 313.209, G 329.208, C 289.184, T 304.196.

Biopython's `molecular_weight(seq, 'DNA')` assumes a 5′ phosphate, which adds
one HPO₃ (79.97 Da). For the same sequence, ReagentVault's value is lower by that
amount. The test suite pins this difference. Choose the convention that matches
how the oligo was synthesized.

Returns `-1` for an empty sequence.

### Melting temperature, legacy

Two formulas, selected by length:

- Fewer than 14 bases (Wallace rule): `Tm = 2 × (A + T) + 4 × (G + C)`
- 14 bases or more: `Tm = 64.9 + 41.0 × (G + C − 16.4) / N`, where N is the length

The second formula is a Marmur-style approximation for 50 mM sodium. It has no
correction for oligo concentration, primer concentration, or divalent cations.
It is inaccurate for GC-rich or long oligos. For a 24-mer with the sequence
GGCGCG repeated, it gives 77.9 °C where the nearest-neighbour model gives 84.8 °C.

The legacy formula is kept for parity with OpenFreezer. For primer selection,
use `calculate_tm_nn`.

Returns `-1` for an empty sequence.

### Melting temperature, nearest-neighbour

`calculate_tm_nn` uses Biopython's `MeltingTemp.Tm_NN` with:

- 50 mM sodium,
- 250 nM oligo concentration,
- no second strand (`dnac2 = 0`), appropriate for a primer in excess over a
  non-self-complementary target.

It refuses sequences shorter than 8 bases. Biopython returns meaningless values
below that length; for example, `ATGC` gives −41 °C.

### GC content

```
GC% = 100 × (G + C) / N
```

Rounded to two decimals. Returns `0` for an empty sequence.

### Reverse complement

Computed by Biopython's `Seq.reverse_complement()`, then lower-cased to match
the legacy output. Biopython handles N and IUPAC codes; this function does not
reject them.

### Translation

The codon table is the standard genetic code (NCBI table 1). Frames are one
based. A frame starts at offset `frame − 1` in the DNA.

Modes, selected by the legacy open/closed value (case-insensitive):

| Mode | Behaviour |
|---|---|
| `open with atg` | Translation starts at the first ATG and runs to the end. A stop codon before the first ATG is ignored. A stop codon after it discards the translation. |
| `open no atg` / `open, no atg` | Translation runs from the start of the frame to the end. Any stop codon discards the translation. |
| `closed with atg` | Starts at the first ATG and ends at the first stop codon, which is included. Returns `None` if no stop codon is reached. |
| `closed no atg` / `closed, no atg` | Starts at the first base of the frame and ends at the first stop codon, which is included. Returns `None` if no stop codon is reached. |
| `special cdna with utrs` | Translates the whole frame and picks the longest ATG-initiated open reading frame between stop codons. Returns `None` if the frame has no stop codon. |
| `non-coding` / `none` | Returns an empty translation. |

An unrecognized mode returns an empty translation with coordinates −1.

Coordinates are one based and inclusive on the DNA strand. A `ProteinSequence`
with `seq_start` or `seq_end` of −1 did not resolve a start or end.

A complete codon that contains N or any other character outside A, C, G, and T
is translated as X. Every codon keeps one residue, so protein positions stay
aligned with codon positions, and the coordinates derived from them map back
onto the DNA. The legacy code dropped such codons, which shifted those
coordinates and could remove a whole ORF from the scan. The true residue is not
inferred, and an ambiguous codon can hide a stop codon. A peptide containing X
has a peptide mass of 0.0, as in the legacy code.

`translate_all` runs frames 1 to 3 in the chosen mode and returns the longest
protein. Ties keep the earlier frame.

### Peptide mass

```
mass (kDa) = (Σ residue mass + 18.0) / 1000
```

Residue masses are the legacy average values, which are free amino acid masses
minus one water. Adding one water gives the chain mass. The chain ends at the
first `*`.

- `B` counts as D and `Z` counts as E, following the NCBI convention used by
  the legacy code.
- A sequence containing `X` returns `0.0`. This is the legacy behaviour and is
  preserved for parity.
- Any other character raises `ValueError`. The legacy code printed an error
  and returned `0.0`.

### Restriction analysis

The restriction analysis searches a DNA sequence against an enzyme set with
Biopython's `Bio.Restriction`, as the legacy OpenFreezer analysis did.

- Vectors are treated as circular molecules and inserts as linear ones. The
  legacy vector branch of `cgi/restriction.py` set the topology to circular and
  the insert branch to linear.
- Cut positions are one based and point at the first base of the 3' fragment,
  that is the first base after the cut on the forward strand. For a linear
  molecule the digest fragments are the sequence before the first cut, between
  consecutive cuts, and after the last cut. For a circular molecule the last
  fragment wraps from the final cut back to the first, so the last band is
  measured from the final cut to the first one.
- A molecule that no enzyme cuts is a single fragment of the full sequence
  length.
- Ambiguous bases (IUPAC codes) are accepted and degenerate enzyme recognition
  sites are honoured, because Biopython's restriction code matches them. The
  mass, GC, and Tm functions reject ambiguous bases; restriction analysis does
  not.
- The cut description of an enzyme comes from Biopython's `elucidate` method,
  which marks the cut on the forward and reverse strands, and the compatible end
  calculation lists the enzymes that produce compatible overhangs.

The legacy handling of degenerate and hybrid restriction sites is delegated to
Biopython 1.88, which is the behaviour the port preserves.

### Sequence features

A sequence feature annotates a DNA or protein sequence with a type, a name,
coordinates, and optionally a descriptor.

- The feature type is a category such as "Promoter" or "Tag"; the feature name
  is the value such as "lacO1".
- Start and end are one based and inclusive, or zero when unresolved; the size
  is the absolute difference between end and start, as in the legacy
  calculation.
- The direction is "forward" or "reverse" and defaults to "forward", as in the
  legacy constructor. The descriptor type and name carry the feature
  description, for example "Tag Position" with "N-terminus".
- Protein translations carry the legacy default features, "Cleavage Site",
  "Miscellaneous", and "Tag"; callers may attach a custom feature list.

Features are stored against sequences, with the legacy taxonomy selected by
sequence type. Scoping them to vector or insert types is still pending, and
RNA has no feature taxonomy in the legacy code, so RNA features are refused.
Cloning sites and linkers are stored as features with their own types.

## Validation rules

| Input | Behaviour |
|---|---|
| Whitespace (spaces, tabs, line breaks) | Removed before calculation. Pasted sequences are accepted. |
| N or any IUPAC ambiguity code in mass, GC, or Tm | `ValueError`. The legacy code counted N in the length but not in the numerators, producing silently wrong values; this is not carried over. |
| Unsupported character in a restriction sequence | `ValueError`. Restriction analysis accepts IUPAC ambiguity codes and rejects characters outside the IUPAC nucleotide alphabet. |
| Unknown restriction enzyme name | `ValueError`. |
| Lower case | Accepted; converted to upper case. |
| Empty sequence | Mass and Tm return `-1`; GC returns `0`. |
| Non-amino-acid character in peptide mass | `ValueError`. |

## Known limitations

- Legacy Tm is not salt-corrected. Use `calculate_tm_nn` for primers.
- Molecular weight is for linear single stranded DNA (`calculate_mw`) and linear
  single stranded RNA (`calculate_mw_rna`). Double stranded, circular, and
  modified molecules are not handled.
- Ambiguous codons translate to X; the residue they could encode is not
  inferred, and an ambiguous codon can hide a stop codon.
- The stored sequence API exposes GC, mass, Tm, reverse complement, uridine
  content, and peptide mass for sequences saved against a reagent, a vector
  assembly preview driven by stored sites and linkers, restriction sites and
  bands, the restriction map and analysis text, and GenBank and FASTA exports.
  Primer and oligo mapping are exposed through the oligo API and the web UI.
- Sequences are stored in the `sequence` table, one record per reagent, type,
  and role. The legacy `Sequences_tbl` is not migrated yet; no legacy data is
  available.
- Overlapping restriction sites keep the behaviour of Biopython 1.88, as in the
  legacy analysis; the overlapping-site limitation is tracked as an open item.
- Vector sequence assembly covers the LoxP recombination replacement with primer
  derived linkers, non-recombinant assembly (including degenerate sites), hybrid
  assembly with optional linkers, and Gateway entry and expression clones. Still
  pending: the legacy fallback for the hybrid 5' sequence, linker placement in
  Gateway clones. Primer mapping and the oligo map are wired to stored oligo
  profiles.

## Verification

Tests are in `tests/test_sequence_service.py`. They have two kinds:

- **Regression tests** pin the values produced by the legacy formulas. They
  catch changes to the arithmetic but do not show that the formulas are right.
- **Cross-check tests** compare with Biopython, an independent implementation.
  They include the standard codon table, frame-one translation of random
  sequences, peptide mass, the Wallace rule, nearest-neighbour Tm, the HPO₃
  offset, restriction cut positions, and restriction band sizes.

A cross-check does not prove that a convention is the right one for a given
lab. The convention choice is documented above so that a lab can decide.

The insert translation cross-check compares the peptide mass of a translated
cDNA fragment with Biopython's protein mass under the same residue masses, and
the assembled sequences are covered by regression tests with hand computed
reference values.

The oligo map preparation compares the sequencing primer placement against the
hand computed coordinates of the primer features, and the drawing of the map
onto a ReportLab canvas is covered by a rendering test. The sequencing primer
map content is covered by regression tests over hand computed primer blocks.

The GenBank export content is covered by regression tests over the vector
header, the cDNA insert feature qualifiers, and the promoter feature, and the
origin lines are pinned against the hand computed sequence chunks. A Biopython
GenBank parse of the export must return the same sequence, with no parser
warnings.

The FASTA export content is covered by regression tests over the DNA, protein,
and RNA sequence exports, with the sequence length and the translation window
pinned against hand computed values. A Biopython FASTA parse must return the
same identifier and sequence.

Export validity is a separate check from parity. The legacy output contained
defects that made the files invalid (see the change log), and those were
corrected rather than reproduced.

The stored sequence API is covered by `tests/test_sequences_api.py`: CRUD and
reagent cascade, whitespace and case normalization, IUPAC acceptance, rejection
of a DNA sequence containing U, duplicate type and role, coordinate validation,
and the property dispatch for DNA, RNA, and protein, including the HTTP 400
path for ambiguous input. The property values are checked against the pure
service; the formulas themselves are covered by the sequence service tests.

## Remaining scientific work

From the checklist in the formal plan, section 13:

- Parity testing against legacy output for a worked example. The legacy code
  is Python 2 and imports MySQLdb, so it cannot run in this environment.
- Confirmation of the legacy Tm formula against the User Guide.
- The legacy RNA constant of 159.0 is not reproduced. It matches no end group
  convention that could be identified.
- The legacy fallback that searches for the hybrid 5' sequence in the parent.
- Linkers in Gateway clones. The legacy routines accept none, but the callers compute
  them, so the intended placement needs a decision.
- The legend box for small reagent types, and golden-image checks of the
  drawings.
- `drawMap2` is not ported. Nothing in the legacy code calls it, its call is
  commented out, its arcs are never added, and its labels are placed on the
  diagonal. It is an unfinished prototype, kept here as a possible future layout.
- Database wiring for the oligo, primer, GenBank, FASTA and assembly inputs.
- Typed reagents with type-specific properties.
- Future direction: RNA secondary structure and folding free energy with ViennaRNA.
  Folding matters for mRNA stability and translation, and Biopython does not
  provide it. It would be a new dependency and needs its own decision on
  parameters and temperature, so it is recorded here and not implemented.

## Change log

- **Oligo profiles and their mapping output (added, not legacy).** The `oligo`
  table gives an oligo reagent its legacy display code, protocol, and oligo
  type, with one profile per reagent and the DNA kept in `sequence`.
  `OligoService` selects the sequencing oligos (protocol `sequencing`, a stored
  DNA sequence, the code or `O` plus the reagent id as display id), builds the
  sequencing primer map with the overlapping vector features and cDNA bounds,
  and draws the oligo map to a PDF. The map is the sequencing primer map of the
  vector; the full vector feature map remains the separate `drawMap` port.

- **Restriction analysis and exports over stored sequences (added, not legacy).**
  `SequenceStoreService` runs the restriction search and digest bands on a
  stored DNA sequence, with linear or circular topology, and builds the legacy
  band report and full analysis text. It also builds the GenBank export from the
  stored reagent header, the DNA sequence, and its features, and the FASTA
  export of a DNA, RNA, or protein sequence. The reagent identifier stands in
  for the accession, because there is no accession property yet. The exports
  are returned as text and are not stored.

- **Assembly preview from stored inputs (added, not legacy).** `SequenceStoreService`
  reads a vector's DNA sequence and its 5'/3' cloning site and linker features
  and calls the pure construction routines: LoxP recombination, non-recombinant
  (with the reverse insert flag), and hybrid. Explicit site pairs and linkers in
  the request override the stored values, so the legacy pairing rules do not
  have to be guessed. The result is returned as a preview and is not persisted.
  A site or linker type stored more than once is refused, because assembly
  cannot choose between the values.

- **Stored sequence features (added, not legacy).** The `sequence_feature`
  table annotates a stored sequence with the legacy feature fields: taxonomy
  type, value, one based inclusive coordinates, direction, and descriptor
  pair. Feature types are matched case insensitively against the taxonomy of
  the sequence type and stored in canonical spelling; cloning sites and
  linkers are features, not separate tables. Coordinates are both zero or both
  positive with start not greater than end, and the identical feature cannot
  be stored twice. Stored features convert to the service's `SequenceFeature`
  value object, which is the input the assembly, map, and export kernels take.
  RNA features are refused because the legacy taxonomy defines none.

- **Stored sequences and property API (added, not legacy).** The `sequence`
  table stores DNA, RNA, and protein sequences against a reagent, one per type
  and role, with an optional translation frame and coordinates. Text is
  whitespace-stripped, upper-cased, and validated against the full IUPAC
  alphabet of its type. `SequenceStoreService` persists the records and
  dispatches them to the pure calculations; `GET /api/sequences/{id}/properties`
  returns GC, molecular weight, legacy Tm, nearest-neighbour Tm for DNA of at
  least eight bases, reverse complement, uridine content, or peptide mass by
  type. Ambiguous input that a calculation refuses returns HTTP 400 with the
  calculation's reason. Derived values are not stored.

- **Template linearisation (added, not legacy).** `find_linearisation_sites`
  lists the enzymes that cut a circular DNA template exactly once, with the cut
  outside the ORF, nearest to the ORF end first. The distance is counted around
  the circle. The check does not test whether a recognition site overlaps the ORF.

- **Modified RNA weight, poly(A) tail, and cap (added, not legacy).**
  `calculate_mw_rna_modified` weighs a residue list that may contain pseudouridine
  (PSI, same weight as U), N1-methylpseudouridine (M1PSI, U plus CH2) and
  5-methylcytidine (M5C, C plus CH2). The nucleotide weights and the link water
  are Biopython's, so unmodified input agrees exactly with `calculate_mw_rna`. A
  poly(A) tail is added as A residues at the 3' end. The 5' cap is not derived:
  the caller supplies its mass, because the cap structure, not the sequence,
  sets it. A zero default gives the weight without a cap.

- **RNA composition and mRNA ORF check (added, not legacy).**
  `calculate_gc_rna`, `calculate_uridine_content_rna` and `reverse_complement_rna`
  apply the DNA definitions to the RNA alphabet. The reverse complement pairs A
  with U and returns upper case, since RNA has no legacy routine to match.
  `check_mrna_orf` reports whether an ORF is in frame, starts with AUG, ends with
  a stop, and has no internal stop. None of these is in the legacy code.

- **RNA weight matches Biopython exactly.** `calculate_mw_rna` now calls
  Biopython's linear RNA weight, instead of its own residue masses and a water
  term. Biopython's weight is not a fixed water correction: it uses its own
  per-residue table and subtracts one water per phosphodiester link, so the
  earlier residue constants differed by up to about 0.3 Da. The end group
  convention is therefore Biopython's, a 5′ phosphate and a 3′ hydroxyl. The
  tests now require exact agreement. The DNA weight still uses the 5′-hydroxyl
  convention described above, which differs from Biopython by one HPO₃.

- **RNA molecular weight.** `calculate_mw_rna` ports `calculateMW_RNA`
  with the RNA residue masses, which the legacy code's own comment gives. The
  legacy code used the DNA masses for A, G and C, so its results were wrong for
  most sequences. The port takes a 5′ phosphate and 3′ hydroxyl end group and
  adds one water, as Biopython does, and it agrees with Biopython to within 0.025
  Da. The legacy constant of 159.0 is not reproduced because no end group
  convention could be identified that gives it; this is a decision to confirm.
  The RNA alphabet is A, C, G and U only, so DNA and ambiguous characters are
  refused. A U in a DNA sequence now points to the RNA routine. An empty
  sequence gives 0, as the legacy routine did. RNA reverse complement, GC content
  and melting temperature have no legacy routine and are not ported.

- **`drawMap2` recorded as not ported.** The legacy `drawMap2` is a
  prototype. Its call is commented out and `drawMap()` is the only active
  routine. Its arc paths are created but never added to the drawing, its labels
  are placed at `origin + fStart` on both axes, and it is hard-coded to one test
  reagent and writes a fixed PNG name. Porting it would reproduce a drawing that
  shows nothing useful, so it is not ported. The legacy author may have intended
  a second layout (a blue circle of radius 350, white fill, 15-unit arcs). That
  layout could be developed later as a parameterised variant of the existing
  drawing functions. No code changes were needed for this entry.

- **Vector map labels and legend.** `plan_vector_map_labels` splits the
  features into map labels, for features longer than 150 nt, and the lower left
  list, largest first. `vector_map_leader` gives each label's leader line and
  text placement from its start base. `draw_vector_map_labels` and
  `draw_vector_map_legend` draw them, with the legend's cloning site and linker
  entries always shown. Two legacy issues are not carried over. The leader
  offsets used math.sin and math.cos of 45, which are radians, so the leaders
  were not at 45 degrees. The legacy legend box for fifteen or fewer feature
  names can extend above the top of the page; the port keeps the legacy layout,
  and the question is open for the golden-image review. Checks are against hand
  computed placements, not against legacy output.

- **Vector map drawing, geometry and arcs.** `vector_map_arc` gives each
  feature's arc start angle and extent, with base p occupying the span from
  (p - 1) to p units. `draw_vector_map_base` draws the page, the circle, and the
  unit marker. `draw_vector_map_arcs` draws a coloured arc per feature and
  refuses a feature type with no colour. The legacy routine measured the span
  from the start base to the end base, which left the first base outside its
  arc and shifted every arc by one base; that is not carried over. Labels, the
  legend, `drawMap2`, and features across the origin are pending. The geometry
  is checked against hand-derived angles, not against legacy output.

- **Comment policy compliance.** The module header now describes the current
  port: its role, its direction of control, its conventions for the assembly
  and splice routines, and its known gaps. `_hybrid_junction` now raises
  `VectorConstructionError` for degenerate enzymes, where it raised
  `NotImplementedError` with a message that said degenerate sites were not yet
  ported. The message now names `_junction_from_molecules`, which handles them.
  The non-recombinant docstring says hybrid sites are built by
  `construct_hybrid_vector`. The misspelt `_TRIPHLET_TABLE` is renamed to
  `_TRIPLET_TABLE`. Two arithmetic spots carry comments on the frame offset and
  the site start.

- **Gateway entry and expression clones.** `construct_entry_vector` ports the
  legacy `entryVectorSequence` (the BP reaction) and `construct_expression_vector`
  ports `expressionVectorSequence` (the LR reaction). The insert is trimmed to
  its attB boundaries, and the trimmed insert replaces the parent region between
  attP1 and attP2. The clone region between the attL boundaries replaces the
  destination region between attR1 and attR2. Each attP and attR site must occur
  exactly once. Legacy defects not carried over: the attP2 check tested a
  position for truth, so a site at position zero was refused; the site search
  was case sensitive while the count was not; `str.replace` replaced every copy
  of the removed region; a missing boundary gave a silently wrong slice; and the
  expression routine returned an empty string when the attR order was wrong. The
  legacy Gateway routines accept no linkers, although the callers compute them.
  Two callers in `vector_sequence.py` pass three arguments and insert IDs where
  the routines take two arguments and sequences, so they would fail as written.
  That is a finding from reading the code and has not been run.

- **Degenerate cloning sites in hybrid construction.** `construct_hybrid_vector`
  now accepts degenerate enzymes. Sites are located by Biopython search and the
  site start is computed from the cut position, because a literal search cannot
  find a degenerate site. For a degenerate pair the junction is built from the
  bases actually present at the two sites, as the legacy `getHybridDegenerate`
  intended: the left flank from the left molecule, and the overhang and right
  flank from the right molecule. The overhang bases must match, or the
  construction is refused. For unambiguous enzymes the junction still follows the
  enzyme pattern, so existing results do not change. The legacy routine had
  branches that read variables never set, a 3' overhang read from the 5' cut,
  flanks taken from the pattern with IUPAC letters, and `Seq.tostring()`, which
  current Biopython lacks. None of these is carried over. A degenerate pair needs
  its partner site in the insert, because the overhang comes from there. The
  legacy fallback for the hybrid 5' sequence is still not ported.

- **Degenerate cloning sites in non-recombinant construction.**
  `construct_non_recombinant_vector` no longer rejects degenerate enzymes. For
  them it compares the overhang bases at the cut on the parent and on the insert,
  as the legacy overhang check did, and raises `VectorConstructionError` when
  they differ. The enzyme's pattern does not fix those bases: for MabI, the
  overhang CCWGG allows CCAGG and CCTGG, which do not anneal. One deviation from
  the legacy check: for distinct enzymes the legacy code compared the first 3'
  cut, but the construction uses the last 3' cut, so the check now uses the same
  cut as the construction. Degenerate sites in hybrid construction, which the
  legacy `getHybridDegenerate` handled with broken branches, were still pending
  at this point. The later change to degenerate hybrid junctions resolves them.
  That routine built junctions from the site pattern with IUPAC letters, and the
  later version reads the flanks from the actual molecule.

- **Hybrid cloning sites, with optional linkers.** `construct_hybrid_vector`
  ports the legacy hybrid routine for the three combinations of hybrid and plain
  sites, with linkers optional and empty by default. `_hybrid_junction` builds
  each junction from the elucidated enzyme sites: the left enzyme's flank, the
  shared overhang, and the right enzyme's flank. Biopython's cut markers give the
  overhang directly, so the legacy slice arithmetic, which assumed equal flanks,
  is not used. Linkers are supported because the lab code uses them. Stored
  5' and 3' linker properties, and primer-derived linkers, are passed into the
  construction routines. Two legacy defects are not carried over. In the two
  hybrid case the 3' site was copied as well as replaced, and the checks for a
  site at position 0 rejected valid sites. A legacy call in
  `vector_sequence.py` passes the insert linker list in place of the reverse
  flag of the non-recombinant routine. That call has not been run, so the bug is
  a finding from reading the code, not a tested result. Degenerate sites and the
  legacy fallback for the hybrid 5' sequence are not ported.

- **Non-recombinant vector construction, non-degenerate sites.**
  `construct_non_recombinant_vector` ports the legacy
  `constructNonRecombSequence` for non-degenerate, non-hybrid cloning sites.
  The parent vector is cut at its first 5' site and last 3' site, the insert at
  its first 5' site and last 3' site, and the insert region replaces the parent
  region between the cuts. Identical enzymes search linearly and distinct enzymes
  search circularly, as the legacy code did. The reverse insert option is
  ported. Three legacy behaviours are not carried over. A parent without a 3'
  site returned an empty string, and now raises `VectorConstructionError`. A 3'
  cut at the first base also returned an empty string, and is now valid. The
  legacy `hybrid` method is defined twice in `DNAHandler`, and the second
  definition, which takes linker arguments, replaces the first. The call with
  four arguments therefore fails, so hybrid cloning sites cannot be assembled
  in the legacy code. Hybrid sites are not yet ported here, and degenerate
  sites raise `NotImplementedError`.

- **Optional cut cap for the full restriction analysis.**
  `find_restriction_analysis_text` takes `max_cuts`, default `None`. When it is
  given, the listing keeps the enzymes that cut at least once and at most
  `max_cuts` times, and drops enzymes that do not cut. `None` keeps the full
  listing of the legacy routine. The cap was a proposal in a legacy comment,
  and its purpose is to keep frequent cutters, which fragment the molecule,
  out of the map. A value below one is refused.

- **Restriction map output.** `find_restriction_map_report` ports the band
  report of the legacy `rMap_specific` routine: the reagent header, the sorted
  band sizes of the circular digest, and a blank line. `find_restriction_analysis_text`
  ports the full analysis of the legacy `rMap_full` routine, using Biopython's
  `print_that` for the layout. Two legacy defects are not carried over. The
  full routine opened its output file and never wrote to it, so its analysis
  was never saved. Its proposed cap of three cut sites per enzyme was a comment
  and was never implemented, so this port lists every enzyme that cuts, and the
  cap remains an open decision. The band calculation now counts a position cut
  by two enzymes once, where the legacy code produced a zero-length band.

- **Splice ORFs.** `find_splice_orfs` and `find_splice_orf_report` port the
  legacy `getSpliceORFs` routine. Each splice donor is paired with the nearest
  acceptor after it, the interval between them is removed, and the fused
  sequence is translated in both orientations. ORF coordinates are mapped back
  onto the original vector by re-inserting the removed interval, and reverse
  ORFs use the same rule as the reverse frame report. Three legacy defects were
  not carried over: a donor with no following acceptor was paired with the
  previous donor's acceptor; only the end of a spliced ORF was remapped, so an
  ORF that started downstream of the splice had a wrong start; and the section
  heading was repeated for each ORF. Tests use a constructed donor and acceptor
  pair with hand-derived coordinates. The legacy code cannot be run here
  (Python 2 with MySQLdb), so this is not a parity run.

- **Open reading frame report and overlap labels.** `find_vector_frames_report`
  ports the legacy `getAllFrames` report: forward and reverse frame sections,
  numbered ORFs of at least 100 residues, start and stop positions (reverse
  ORFs swapped, as in the legacy report), length, molecular weight, sequence,
  and overlapping features. Molecular weight is written with twelve significant
  digits, as the legacy Python 2 output did. Overlap labels now use the feature
  taxonomy names. The legacy comparisons used `cdna insert`, `polya`, `origin`,
  and `tag type`, which the taxonomy never produces, so those labels silently
  fell back to the feature name. The same fix applies to the primer map labels
  and to the GenBank cDNA check. Splice ORFs and the map drawing are not ported.

- **Reading frame defect fixes.** Corrected the translation and ORF scan
  defects found in review, which the legacy code shared.
  - Codons containing N or other ambiguity codes translate to X instead of
    being dropped. Dropping a codon shifted the protein positions away from the
    DNA, so coordinates were wrong and an ORF could drop out of the scan.
  - ORF scanning takes each ORF's start from its position in the protein.
    The legacy code searched the protein for the ORF string, so repeated ORFs
    all reported the first one's coordinates.
  - A 3′ tail with no stop codon is no longer reported as an ORF. The legacy
    code added a stop that was not in the sequence, which gave a negative start.
  - The special cDNA mode takes the start of its chosen ORF from its position,
    which fixes the same repeated-sequence problem.
  - Closed modes that reach the end of the sequence without a stop codon return
    `None`, not an unresolved result with an end of −1.
  - Open modes that stop immediately return unresolved coordinates of −1 for
    both ends, not a start of 1 with an end of 0.
  - A cDNA start below 1 with a positive end raises `ValueError`, not an empty
    fragment.

- **Export validity fixes.** Corrected the legacy output defects that produced
  invalid files, checked by parsing the output with Biopython.
  - FASTA: line separators are now line feeds. The legacy code wrote a
    literal backslash and r, so readers saw no sequence. Whitespace is removed
    from the DNA and RNA bodies.
  - GenBank: removed the stray closing parenthesis from forward promoter,
    polyA signal, origin, and intron locations; the LOCUS date uses the
    `DD-MMM-YYYY` form; the REFERENCE line follows the standard
    `1  (bases 1 to N)` form; the literal `&#44;` in DEFINITION is now a comma;
    empty KEYWORDS, SOURCE, and ORGANISM fields hold `.`; and the ORIGIN block
    has no blank line after its heading.
  - Not changed: `/SECDrawas` and the `CDS` feature key for tags and selectable
    markers are syntactically valid but not standard GenBank usage.

- **FASTA export port.** `SequenceService` now assembles the FASTA format
  content of a sequence with `find_fasta_content`: the identifier line with the
  sequence length, the sequence body, and the closing line, with the protein
  export naming the translated window of the longest open reading frame.
  Regression tests cover the DNA, protein, and RNA exports.

- **GenBank export port.** `SequenceService` now assembles the GenBank format
  content of a vector with `find_genbank_content`: the LOCUS, DEFINITION, and
  REFERENCE header lines, one FEATURES block entry per vector feature with its
  qualifiers, and the ORIGIN sequence lines. Regression tests cover the vector
  header, the cDNA insert feature qualifiers, and the promoter feature.

- **Vector oligo map port.** `SequenceService` now collects the sequencing
  primer features mapped onto a vector with `find_sequencing_primer_features`,
  prepares them for drawing with `prepare_oligo_map_features`, and draws the
  map onto a ReportLab canvas with `draw_oligo_map`. The drawing uses the most
  recent ReportLab release installed in the environment. Regression tests cover
  the primer placement, the preparation order, and the rendering.

- **Sequencing primer mapping port.** `SequenceService.find_sequencing_primer_map`
  builds the sequencing primer mapping content for a vector, applying the
  legacy status filter and the exact match rule through the reverse
  complement, and listing the overlapping features.

- **Vector oligo output port.** The `getOligos` content assembly is covered by
  the same `SequenceService.find_sequencing_primer_map` port and its tests; the
  database wiring behind the oligo and feature records was pending at that
  point and is now provided by the oligo profile API.

- **Vector sequence assembly and insert translation port.** `SequenceService`
  now assembles a recombination vector by replacing the parent vector's single
  LoxP site with the portion of the insert parent vector between its two LoxP
  sites, derives primer linkers with the legacy `linker_from_oligo` walk, slices
  an insert between its cDNA coordinates, translates the fragment, maps the
  resolved coordinates back into the full insert sequence, and attaches the
  peptide mass. Regression tests cover the LoxP replacement, the linkers, and
  the insert translation; the translated peptide mass is cross-checked with
  Biopython.

- **Vector reading frame calculation port.** `SequenceService.find_vector_frames`
  returns the open reading frames of a vector in forward and reverse
  orientation, applying the legacy start and stop coordinate swap for reverse
  frames.

- **Sequence feature model port.** `SequenceFeature` now models type, name,
  start, end, direction, size, and descriptor, and protein translations carry
  the legacy default features. The feature type taxonomy is carried as module
  constants.

- **Restriction analysis port.** `SequenceService` now searches the full known
  enzyme set or a named subset with Biopython's `Bio.Restriction`, treating
  vectors as circular and inserts as linear, and computes linear and circular
  digest band sizes. Regression and Biopython cross-check tests were added in
  the same change. The API did not expose the analysis at that point; the
  stored sequence API now does.

- **Validity review, after commit `de7f24f`.** Documented the molecular weight
  convention and the legacy Tm limits. Added the nearest-neighbour Tm. Made
  ambiguous bases an error in mass, GC, and Tm. Made peptide mass reject
  non-amino-acid characters. Added Biopython cross-checks. Corrected the status
  of translation from "done" to "partial".
