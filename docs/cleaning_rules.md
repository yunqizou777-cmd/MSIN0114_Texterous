# Cleaning rules

This mirrors the dissertation's Section 3.5. Each rule below states what
the code does, and — where the rule rests on an interpretation of the raw
data rather than a documented fact from either source — flags it
explicitly as a **stated modelling assumption**.

Implementation: `src/vacancy_pipeline/cleaning.py` (pure functions, unit
tested in `tests/test_cleaning.py`), wired together over full chunks in
`src/vacancy_pipeline/features.py`.

## Region / state (`state_clean`)

Trim whitespace on the raw region (Bundesland) field. Left blank (`""`)
for the four structurally malformed placeholder records (see
`is_placeholder` below) — their raw region value is itself a generic
placeholder ("Österreich" / "Austria"), not a real Bundesland, so treating
it as one would misrepresent them as belonging to a specific Austrian
state.

## District (`district_clean`)

The raw district (Bezirk) field uses at least three inconsistent formats
for a city ("Stadt") district, plus a prefix form for a few statutory
cities:

- `"X Stadt"` (space suffix), e.g. `"Graz Stadt"`
- `"X(Stadt)"` (parenthesis, no space), e.g. `"Wien(Stadt)"`
- `"X-Stadt"` (hyphen), e.g. `"Innsbruck-Stadt"`
- `"Stadt X"` (prefix), e.g. `"Stadt Linz"`, `"Stadt Steyr"`, `"Stadt Wels"`

All four are harmonised into a single `"X (Stadt)"` format. The
corresponding rural ("Land") district variants (e.g. `"Innsbruck-Land"`,
`"Krems(Land)"`) are **left unmodified** — the dissertation only specifies
harmonisation for the Stadt suffix, and Stadt/Land are genuinely different
districts, not formatting variants of each other.

**Stated modelling assumption:** a bare `"Wien"` or `"Wiener Neustadt"`
label — no `Stadt`/`Land` qualifier at all — is treated as referring to
the city district, and is harmonised to `"Wien (Stadt)"` /
`"Wiener Neustadt (Stadt)"` accordingly. This is an assumption, not a
verified fact about how the source scrapers assign bare labels.

**Known limitation:** the raw data contains the same bare-label ambiguity
for several other statutory cities (`"Graz"`, `"Linz"`, `"Innsbruck"`,
`"Klagenfurt"`, `"Krems"`, `"Sankt Pölten"`, `"Villach"` all appear
without a qualifier alongside their own Stadt/Land variants). The
dissertation's stated assumption only covers Wien and Wiener Neustadt, so
these other bare labels are deliberately left as their own, separate
`district_clean` categories rather than being merged into either the
Stadt or Land district. This fragments those cities' district-level
counts slightly and should be read as a scope decision, not an oversight.

## Industry (`industry_clean`)

The 14 German-language category labels named in the dissertation's data
dictionary are kept as-is. Where the raw category field is a numeric code
instead of one of those labels, the record is bucketed as
`"Unclassified (numeric code)"` so it stays visible in industry-level
analysis rather than being silently dropped.

**Data note:** profiling the full raw corpus found 16 distinct
German-language category labels in use (not 14), plus 15 distinct numeric
codes (84-98). The bucketing rule itself does not depend on the exact
count — any non-numeric value is passed through, any numeric value is
bucketed — so this does not change the cleaning logic, but the label
count is flagged here since it differs from the number stated in the
dissertation text and is worth double-checking against the source
codebook.

## Employment type (`employment_type_clean`)

Every record from an apprenticeship file (`lehrstellen`) is
`"Apprenticeship"`, regardless of any other field. For standard vacancies
(`stellen`), the raw working-time field is mapped:

| Raw value | `employment_type_clean` |
|---|---|
| `"Ganztags"` | `"Full-time"` |
| `"Teilzeit"` | `"Part-time"` |
| `"Ganztags oder Teilzeit"` | `"Full-time or part-time"` |
| anything else, including missing | `"Not reported"` |

Nothing is imputed — a missing value is `"Not reported"`, never guessed as
full-time or part-time.

**Data note:** Source A does not populate the working-time field at all
for standard vacancies (100% missing in the raw data), so every Source A
standard-vacancy record is `"Not reported"` as a direct, structural
consequence of that source's field coverage — not a random gap, and not
comparable to a genuinely-missing value on Source B. Any comparison of
employment-type mix between sources must account for this before drawing
conclusions.

## Job title (`job_title_clean`)

Gender-marker suffixes are stripped — patterns like `(m/w/d)`, `(w/m)`,
`(m/w)`, `(m/w/x)`, matched case-insensitively. Whitespace is collapsed to
single spaces and trimmed.

**Stated modelling assumption on case normalisation:** German job titles
in this data routinely carry meaningful internal capitalisation (e.g.
`"LagerarbeiterIn"`), which a blanket lowercase/title-case pass would
destroy. Only titles that are **entirely upper-case** in the raw data — a
minority scrape artefact on Source A (e.g. `"IT-SUPPORT TECHNIKER"`) — are
re-cased (to `"It-Support Techniker"`); every other title's original
casing is preserved as-is.

## Title-missing flag (`title_missing`)

Flags (1/0) records whose raw title exactly equals
`"Vollanzeige des Stellenangebots"` — German for "full display of the job
posting" — the literal placeholder string one source's scraper writes
when it fails to capture the real title and company for a posting.
Flagged records keep every other field and remain in
volume/regional/industry/employment-type analysis, but are excluded from
job-title-level analysis (Figure 5) and from fingerprinting (`fp_key` is
null).

This affects Source B only: in the full dataset, 100% of Source B
apprenticeship (`lehrstellen`) records carry this placeholder title, and a
substantial share of Source B standard-vacancy records do too. Source A
does not exhibit this pattern.

## Structural placeholder flag (`is_placeholder`)

A handful of records (four in the full ~4.6M-row dataset) have **both**
the raw region and raw district fields collapsed to the generic value
`"Österreich"` ("Austria" — the country name, not a real Bundesland or
Bezirk), with no company recorded and the title-missing placeholder as
their title too. These are invalid scrape artefacts, not real vacancy
records: they are excluded from every statistic in this pipeline and from
fingerprinting. `is_placeholder = 1` is only ever set when **both**
region and district equal the placeholder value — a record with just one
of the two malformed is not flagged this way.

## Company (`company_clean`)

Not one of the dissertation's Table 1 output fields in its own right, but
required to build `fp_key` (below), so it is cleaned the same way as the
other text fields: trimmed, with a missing value becoming an empty
string. Source B does not populate this field for the overwhelming
majority of its records — another structural, source-level gap distinct
from the `title_missing` flag.

## Fingerprint (`fp_key`)

A composite key over `(source_anonymised, job_title_clean, company_clean,
district_clean)`, stored as its SHA-1 hash (a fixed-length, compact,
deterministic string) rather than the raw concatenated tuple, so the
column stays readable in a spreadsheet. It is computed **only** where
`title_missing = 0` and `is_placeholder = 0` — everywhere else it is null,
by design (see `data_dictionary.md` for why null and not 0/empty).

## Duplicate and persistence detection

Implemented as a two-pass streaming algorithm in `fingerprint.py`:

- **Pass 1** streams every fingerprintable record once and builds, per
  `fp_key`: a bitmask of which week indices (0-31) it was seen in, and a
  count of how many times it appeared within each individual week.
- **Pass 2** streams the records a second time and looks each `fp_key` up
  in the Pass 1 structures to emit `weeks_observed`, `duplicate_flag`
  (within-week duplication), and `persistence_flag`.

This two-pass split exists because persistence detection needs to know
which weeks a fingerprint appears in *before* any single row belonging to
it can be labelled — a single streaming pass cannot answer "how many
weeks has this posting been seen in?" while only partway through the
32-week observation window.

**Persistence threshold rationale.** `persistence_flag = 1` when
`weeks_observed > 4` — strictly greater than, so a fingerprint seen in
exactly 4 weeks is not flagged. The threshold is 4, not 1, because the
weeks-observed distribution in this dataset (Figure 12) is concentrated at
multiples of four: postings on both sources appear to be refreshed or
renewed in roughly 4-week batches. A `> 1` threshold would flag almost
every fingerprintable record and would carry no discriminating
information — it would not distinguish an unusually long-running posting
from an ordinary one. **This is a practical, data-driven cut chosen to
produce a discriminating signal, not a confirmed reposting policy from
either source** — neither source publishes how long a posting is
guaranteed to stay listed, and the threshold should be read as an
analytical choice, not a verified business rule.

## Resumability

Both passes are designed to be safely re-run as Texterous adds new weekly
files:

- Pass 1's state (the fingerprint bitmasks and within-week counts) is
  checkpointed to disk periodically, along with the set of source files
  already folded into it. A run that starts again with the same raw data
  on disk skips files it has already processed.
- Pass 2 only commits a file's labelled rows to the cleaned CSV once every
  chunk of that file has been processed, and records the file as done in
  a small progress file — so an interrupted run never leaves partial rows
  behind for the next run to duplicate.

New weekly files are always appended chronologically after the existing
ones, so the week index assigned to already-processed weeks stays stable
as the corpus grows.
