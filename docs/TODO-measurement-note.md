# Note and MES reference on a measurement (built, tested by the user 2026-11-19: OK)

Status: built locally on 2026-11-13, tests pass; tested by the user in the browser 2026-11-19: OK.
Deployed to production as misure:1.4 on 2026-11-19.
Translations and help texts are still missing (done together with phase 6 of
`docs/TODO-nominal-values.md`). `deploy/sql/02_schema.sql` regenerated on 2026-12-17.

## Agreed and built

- Two columns on `measurement` (migration `measurements 0006_note_and_mes_reference`, applied locally only):
  `note` varchar(200) and `mes_reference` varchar(100), both NOT NULL with an empty string when there
  is no value (the user asked about NOT NULL; an empty string is allowed).
- **Note**: one per measurement, typed by hand.
  - Entry page: a field under the elements. Tab never lands on it (`tabindex="-1"`); F4 or a click goes
    there, Enter / Tab / Esc goes back to the element the employee was at. Emptied after every save.
  - Shown in the confirm dialog, in today's measurements (column only when a measurement has a note), in
    the measurement list (column), on the details page and in both exports.
  - The admin can correct it on the details page; a changed note counts as a correction.
  - A note alone is not a measurement (at least one value is still required). Longer than 200
    characters: refused with a message, values are kept. Repeated spaces are collapsed.
- **MES reference**: nothing fills it yet. Shown read-only on the details page when it has a value, and
  as a column in both exports. Not in the list.
- Export columns after the elements: Note, MES reference, Entered by, Edited by, Edited at.

## Still open

- What exactly the MES will write into `mes_reference` (order, operation...): asked 2026-11-13, not
  answered; the name was accepted as proposed. Filling it belongs to `docs/TODO-mes-launch.md`.
