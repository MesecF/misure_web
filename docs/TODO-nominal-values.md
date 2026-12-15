# TODO: nominal values and tolerances per article element (in progress)

Status: design agreed. **Phase 1 done 2026-11-13** (models `catalog.ArticleElement` and snapshot columns
on `MeasurementValue`, migrations `catalog 0009_article_element` and `measurements
0005_value_nominal_snapshot`, applied locally only, read-only in Django admin).
**Phase 2 done 2026-11-13, awaiting the user's test**: Administration > Nominal values
(`/catalog/nominal-values/`, list of article-colours; `/catalog/nominal-values/edit/?code=&color=&category=`,
manual entry). Code in `catalog/nominal.py`, views in `catalog/views.py`, templates
`templates/catalog/nominal_list.html` and `nominal_edit.html`, tests `NominalValueTests`. An
article-colour is code + colour **within one category**. New texts are English only (translations and
help in phase 6).
**Phase 3 done 2026-11-13, awaiting the user's test**: import on the same list page (tick
article-colours or "all found", choose the file, Import -> report page). Code in
`catalog/nominal_import.py`, view `NominalValueImportView` (`/catalog/nominal-values/import/`),
`static/js/nominal_import.js`, `templates/catalog/nominal_import_result.html`, tests `NominalImportTests`.
Not asked, decided by me: file limit 5 MB; a row without any nominal value is reported as rejected.
Changed later on the user's request (2026-11-13): the list searches by article code only, shows the
sizes of each article-colour in a column, and the "all found (all pages)" option was removed (only the
rows selected on the page are imported). The article list got colour and size filters (whole value).
**Phase 4 done 2026-11-13, awaiting the user's test**: entry page shows the nominal value and the
tolerance in two rows above each field (only when the article has any nominal value), the field turns
green/red when the cursor leaves it (`static/js/measurement_entry.js`, classes `in-tolerance` /
`out-of-tolerance` in `static/css/app.css`), saving copies the snapshot (`measurements/entry.py`:
`Tolerance`, `tolerances_for`, `MeasurementValue.copy_tolerance`). The colouring itself is JavaScript and
is not covered by tests: the user checks it in the browser.
Also done on the user's request: on the nominal values list a click anywhere on a row selects it and
Shift + click selects the range (`static/js/nominal_import.js`).
**Phase 5 done 2026-11-13, awaiting the user's test**: the colouring moved to the shared
`static/js/tolerance.js` (any `[data-tolerance-fields]` block, inputs with `data-low`/`data-high`);
green/red also in the confirm dialog, in today's measurements and on the measurement detail page
(read-only view with nominal value and tolerance columns; admin's correction form with the saved
tolerance and colouring). `Tolerance` now lives in `measurements/models.py`;
`MeasurementValue.tolerance` / `tolerance_status`; `entry.correction_tolerances`: a corrected value
keeps its saved tolerance, a value added in a correction gets the article's current one, a value
measured without a nominal value stays without it. Tests `SavedToleranceTests`.
Phase 6: translations and help done (see below); only the schema SQL is still open.
2026-11-13: the user tested phases 2-5 and the later changes in the browser: all OK.
Translations (user's choice): hr "Nominal value" = **"Zadana vrijednost"**, "Tolerance" = "Tolerancija".
**2026-11-16: UI translations done** (hr, it, fr, ar; .po filled and .mo compiled, also for the note /
MES reference / out-of-tolerance texts). My choices for the other languages: it "Valore nominale",
"Tolleranza", "articolo-colore", "in tensione"; fr "Valeur nominale", "Tolérance", "article-couleur";
ar "القيمة الاسمية", "السماحية".
**2026-11-16: help pages done** (5 languages): new section `#nominal` (manual entry, import and file
format), entry (nominal value and tolerance, colours, one decimal, note and F4), list (filter and
column "out of tolerance", colours, note, first-column button), export (columns, xlsx colours),
correction, article filters. "?" links on the nominal value pages lead to `#nominal`.
Still open in phase 6: regenerating `deploy/sql/02_schema.sql`.
**2026-11-19: deployed to production as misure:1.4** (together with the note / MES reference).
Not done yet: `deploy/sql/02_schema.sql` must be regenerated (pg_dump of a freshly migrated database).
**2026-12-15: Excel export of the list built, awaiting the user's test** (see below).
Last updated: 2026-12-15.

## Goal

For each element of an article the admin can enter a nominal ("default") value and a tolerance.
During measurement entry the worker sees them and the entered value is coloured as inside or outside
the tolerance.

## Agreed (2026-11-13)

- **Level**: per article + element, each pair separately (no default on the element or category).
- **New table `article_element`**: `article_id`, `element_id`, `nominal_value`, `tolerance_minus`,
  `tolerance_plus`, tenant and audit fields, unique (article, element). A row exists only where something
  is entered; elements without a row behave as today.
- **Tolerance**: separate minus and plus, absolute, in the element's unit (no percentages).
- **Decimals**: nominal value and tolerances limited to at most 1 decimal place (as measured values).
- **The nominal value is a reference, not a prefilled input.** Inputs stay empty.
- **Entry page**: above each element input one row with the nominal value and a separate row with the
  tolerance. When the cursor leaves the input, the cell is coloured green (inside tolerance) or red
  (outside). Nothing entered -> no colour.
- **Out of tolerance does not block saving** and needs no extra confirmation; colour only.
- **Snapshot**: `measurement_value` gets nullable `nominal_value`, `tolerance_minus`, `tolerance_plus`,
  copied when the measurement is saved. Later changes of nominal values do not alter history; "out of
  tolerance" is always calculated from the snapshot. Old measurements have no snapshot and no marking.
- **Visibility**: nominal values are maintained by the admin only; the worker sees them only on the entry page.
- **Entering nominal values**: a separate administration option (next to articles, categories and
  elements). **The user will explain how it works separately; do not design it yet.**
- **Edge cases**: element removed from the category or article moved to another category -> rows stay but
  are not used; hard delete of an article or element deletes its rows.
- Existing article CSV import stays unchanged.

## Measurement list and export (built 2026-11-13 on the user's request, awaiting test)

- List: checkbox "Out of tolerance" (only measurements with at least one value outside its saved
  tolerance; the export follows it); column "Out of tol." right after Category = number of elements out
  of tolerance (red badge), 0 (green badge), empty when no value was measured against a nominal value;
  value cells coloured green/red as in today's measurements.
- Export: column "Out of tolerance" after Category (same number / empty). xlsx: value cells green =
  within, red = outside, no colour = measured without a nominal value (`config.exports.Coloured`). CSV:
  no colours. Nominal values and tolerances themselves are NOT exported (not wanted).
- Code: `measurements/listing.py` (`out_of_tolerance_values`, `attach_values`), `measurements/export.py`,
  tests `OutOfToleranceListTests`.

## Remembered for later (not part of the first build unless the user says so)
- Import of nominal values: should an empty row/value delete an existing nominal value, or be skipped?
- Do nominal values differ by colour (import by code + size for all colours)? Depends on how entry of
  nominal values will work.

## Details agreed (2026-11-13)

- An entered `0` is a measured value: coloured and saved. Only an empty input is not coloured.
- With a nominal value **both tolerances are required**; each may be `0` (value must then match exactly
  on that side). No one-sided or "no limit" tolerance.
- Tolerance row on the entry page shows the deviation: `−1,0 / +2,0` (not the allowed range).
- Colouring also in the confirm dialog, in "Today's measurements of this article" and on the measurement
  detail page (which also shows the nominal value and tolerance from the snapshot).
- Admin correction that adds a value for an element that had none (no snapshot): the nominal value and
  tolerance current at the time of the correction are copied.
- Limits are inclusive: a value exactly at `nominal − minus` or `nominal + plus` is green.
- Element without a nominal value: the rows above the input stay empty, no colouring.
- Enter in the confirm dialog still saves at once, also when something is red.
- The snapshot is taken when saving (a nominal value changed while the article is open: the new one counts).
- Invalid input (e.g. letters) keeps the existing error marking, no green/red.

## Import of nominal values (described by the user 2026-11-13)

- Separate administration page. It lists all articles as **article-colour** (code + colour, all sizes
  together), with search. The admin selects the article-colours and uploads a **csv or xlsx** file; its
  content is applied to all selected article-colours.
- Example file: `misc/nominal_values_example.xlsx` (two sheets, `CL169t` and `UML228K`).
- File format: row 1 is the header. Column **D** = element code, **G** = tolerance minus, **H** =
  tolerance plus, from column **K** on = nominal values for the size written in the header.
- The sizes appear **twice**: the first set (from K) are values without tension, the second set values
  in tension. As a rule an element has values in only one of the two sets.
- Seen in the example: sizes as text (`S`, `M`, `L`) and as numbers (`46`..`58`); other columns
  (A `Ord`, B `Fl.`, C, E `Descrizione`, F `Note`, I `Kg in Tensione`, J `Ced.`); a row with nominal
  values but no tolerances (`CL169t`, `JH`); a row with values in both sets (`UML228K`, `JI`).

### Import rules agreed (2026-11-13)

- Only the **first sheet** of an xlsx file is imported.
- Row with values in **both** sets (with and without tension): the row is rejected and reported.
- Tension is **ignored for now**: it is not saved or shown; the set only tells where the values are.
- **Empty tolerance cell = 0.**
- Element in the file that is not paired with the article's category: **ignored** for that article.
- **Merge**: elements that already have nominal values and are not in the file keep them.
- A nominal value for a size **must not be an empty cell**: error.
- Size in the file that the article-colour does not have, or size of the article-colour missing in the
  file: reported only, the rest is imported.
- As in the article import: valid rows are imported, rejected rows are shown with the reason.
  Rejected: unknown element code, the same code twice, negative value or more than 1 decimal place.
- Sizes are compared as text, case-insensitively (`46` from Excel = size `46`). Columns other than D, G,
  H and the sizes are ignored. CSV: same column layout, `;` delimiter, decimal comma or point.
- Inactive articles of a selected article-colour also get the values.

### Manual entry (agreed 2026-11-13)

- For a chosen article-colour the admin sees **all its sizes from the database** and can enter and
  correct nominal values and tolerances by hand (elements of the category x sizes).

- Screen layout: rows = elements of the category, columns = tolerance minus, tolerance plus, then the
  sizes. **One tolerance per element for all sizes** (as in the file); it is saved to every size of that
  element. In the database it stays per article + element.
- Empty tolerance = 0 here too.
- Clearing a nominal value cell deletes the nominal value of that size; partly filled rows are allowed.
- Order of sizes: numeric by value (46, 48, 50...), letter sizes in the usual order (XS, S, M, L, XL,
  XXL...), everything else alphabetically at the end.
- Opened from the list of article-colours on the same administration page ("Edit" per row).

### Import details agreed later (2026-11-13)

- **Empty nominal cell for a size: that size is simply skipped** (no error; an existing value stays).
  This replaces the earlier "must not be empty: error".
- Ignored elements (not in the article's category) are listed in the report as "skipped".
- Importing over existing values overwrites them without asking; the report says how many were new and
  how many changed.
- Selected article-colours of different categories: an element is applied where the category has it and
  skipped elsewhere.

### Import change (user's request 2026-11-19, done, tested by the user 2026-11-19: OK)

Replaces "unknown element code: rejected" and "ignored elements listed as skipped" above.
- A row whose element is not in the category of **any** selected article-colour (also an unknown or
  empty element code) is ignored silently: no error, not in the report, even if the row has other errors.
  Mixed categories: an element is imported where the category has it and silently skipped elsewhere.
- For each article-colour the report lists in red the **elements of its category that get no value from
  the file** (no row, or values only for sizes the article-colour does not have). Report only: the rest
  is imported. An element whose row was rejected is shown only among the rejected rows, not as missing.
- Code: `catalog/nominal_import.py` (`ColourReport.missing_elements`), report template, tests
  `NominalImportTests`, translations (hr, it, fr, ar) and help `#nominal` (5 languages).

## Copying nominal values (user's request 2026-11-23, built 2026-11-23, tested by the user 2026-11-23: OK)

Image `misure:1.5` built 2026-11-23 (`misure-1.5.tar`); no new migrations compared to 1.4. **Deployed to
production 2026-11-23** (misure:1.5 running, checked by the user).

Copy the nominal values of one article-colour (source) to other selected article-colours (targets).
No database changes.

Agreed with the user:
- The report after copying is shown on screen only (like the import report); no log table. Who changed
  a value last is in `updated_by` / `updated_at` as usual.
- On the preview the admin chooses: **overwrite** existing different values (needs a confirmation tick)
  or **fill** (keep existing values, copy only where there is none).
- The admin chooses which elements are copied (all ticked by default; only elements that have a value on
  the source are offered).
- Copying between different categories is allowed (the user wrote "different elements"; understood as
  categories): elements not in the target's category are skipped and reported.
- Decided by me (the user left it to me): the copy is opened from the list ("Copy…" per row, disabled
  without values) and from the edit page ("Copy to other article-colours…", only when something is saved).

Rules (same spirit as the import):
- Each saved value of the source (nominal + both tolerances, as saved for that size) goes to the target's
  size with the same name (text, case-insensitive) and the same element.
- Merge: nothing is deleted; target values the source does not have stay.
- An existing equal value is not a conflict ("unchanged"); only different values need the confirmation.
- Sizes of the source the target lacks, target sizes without source values, skipped elements: reported.
- Inactive target articles also get the values. The source can never be a target.
- The preview's plan has a fingerprint; if the data changed before "Copy", nothing is copied and the
  preview is shown again.

Pages: `/catalog/nominal-values/copy/` (choice of elements and targets: search by code, category filter
defaulting to the source's category, selection kept across searches and pages as hidden inputs and shown
as removable chips, "Select all other colours of <code>", column "Common sizes": rows without any are
disabled), `/copy/preview/` (GET, saves nothing: counts new / existing different / equal per target, list
of differing values old -> new), `/copy/run/` (POST, then the report page).
Code: `catalog/nominal_copy.py`, `colour_keys` in `catalog/nominal.py`, views `NominalCopy*View`,
templates `nominal_copy*.html` and `partials/nominal_copy_notes.html`, `static/js/nominal_copy.js`,
`static/js/nominal_copy_preview.js`; the row selection moved from `nominal_import.js` to the shared
`static/js/row_selection.js`. Tests `NominalCopyTests`. Translations hr/it/fr/ar, help section
`#nominal-copy` in 5 languages.

## Excel export of the list (user's request 2026-12-15, built 2026-12-15, awaiting the user's test)

Button "Export to Excel" on the nominal values list (`/catalog/nominal-values/export/`). No database changes.
Agreed with the user:
- The list's columns only, one row per article-colour: code, colour, category, sizes (one cell, usual
  order, comma-separated), nominal values as text ("None" / "All sizes" / "2 of 3 sizes").
  The nominal values and tolerances themselves are not exported.
- Always all article-colours: search, category filter and ticked rows are ignored.
- Excel only (no CSV). File name `zadane_vrijednosti_<date>.xlsx`.
- Inactive articles (sizes) are left out, also from the size counts; an article-colour with only inactive
  sizes is not exported (so the export may differ from the screen, which shows them).
Code: `article_colours(..., active_only=True)` in `catalog/nominal.py`, `nominal_header` / `nominal_rows` in
`catalog/export.py`, view `NominalValueExportView`, test `test_export_lists_all_active_article_colours`.
Tooltip translated (hr, it, fr, ar; .mo compiled with polib because Docker was not running), help `#nominal`
in 5 languages.

## Working rule for this feature

Before every change, show the user the database modifications it makes and wait for confirmation.

## Open questions

None.

## Build phases (stop after each for the user's test)

1. ~~Models and both migrations, locally.~~ Done.
2. ~~Administration page: list of article-colours with search, manual entry.~~ Done, awaiting test.
3. ~~Import of xlsx/csv with a report.~~ Done, awaiting test.
4. ~~Entry page: rows with nominal value and tolerance above the inputs, colouring in
   `static/js/measurement_entry.js`, snapshot when saving in `measurements/entry.py`.~~ Done, awaiting test.
5. ~~Colouring in the confirm dialog, today's measurements and measurement details; admin
   correction.~~ Done, awaiting test.
6. Deletion rules in `catalog/deletion.py`, translations (en/hr/it/fr/ar), help pages, tests,
   regenerate `deploy/sql/02_schema.sql`.
7. ~~Deploy as a new image version (see README "Production").~~ **Done 2026-11-19: misure:1.4 is in
   production** (migrations catalog 0009, measurements 0005 and 0006 applied by the container on start;
   the user skipped the DB backup). Rolling back to 1.3 needs `migrate measurements 0004` and
   `migrate catalog 0008` with the 1.4 image first.
