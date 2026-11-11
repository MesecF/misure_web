# TODO: opening measurement entry from the MES (not started)

Status: agreed design, open questions below. **Do not start building until the user says so.**
Last updated: 2026-11-05.

## Goal

The company's own MES **web** application opens Misure on the same device (Windows PC or Android
tablet). The worker must not do anything: Misure opens already logged in to the right company, on
"New measurement", with the employee number filled in and the article loaded.

## Agreed

- Only from the MES **web** application (not the OpenEdge desktop client) for now.
- **One-time launch token through an API** (option "A"):
  1. MES server: `POST https://misure-flc.tubla.hr/api/launch` with the company's **API key** (header) and
     employee number, barcode, **M** (number of measurements required), **N** (milliseconds).
  2. Misure answers with a one-time URL, valid for a short time.
  3. The MES page opens that URL with `window.open(...)` (needed so that Misure may close the window).
- Opening the URL logs in the company's **"user"** account. If someone of the **same** company is already
  logged in on that browser, they stay logged in; if another company is logged in, it is switched.
- After **M** saved measurements: message **"Spremljeno."** (translated), then the window closes after
  **N** ms and the worker is back in the MES.
- **API key per company**: created, replaced and revoked by the superadmin in Django admin.
- **No feedback to the MES** for now. Later possibly: MES sends a reference (order/operation id), saved with
  the measurement; MES reads results with `GET /api/measurements?ref=...` (preferred) or a webhook.

## Technical notes for the MES side

- `window.close()` works only for windows opened by script, so the MES must use `window.open`, not navigate
  its own tab.
- Popup blockers: `window.open` after an asynchronous call to the MES server may be blocked. Either open
  `about:blank` synchronously on the click and set `w.location = url` when the URL arrives, or allow popups for
  the MES domain by browser policy (Chrome/Edge `PopupsAllowedForUrls`, MDM on tablets). The policy is required
  if Misure is opened automatically without a click.
- The API key stays on the MES server; it never goes to the browser or into a URL.

## Open questions (asked 2026-11-05, not answered yet)

1. Is Misure opened on the worker's click in the MES, or automatically (then popup policy is required)?
2. In this mode, are the employee number and article locked (recommended; "New article" / "Change employee"
   hidden)?
3. Show progress, e.g. "Measurement 2 of 5"? (recommended)
4. If the worker closes the window before M measurements, the saved ones stay and the rest are not made. OK?
5. Language: does the MES send the language (en/hr/it/fr/ar), or keep the language last chosen on the device?
6. Limits: proposed M 1–50, N 0–60000 ms, N default 2000 ms.
7. Link validity: proposed 2 minutes, single use.

## Next steps once started

1. Write the API specification (request, response, errors) and an example of the MES page JavaScript.
2. Build: API key model + admin, `/api/launch`, launch view (login + prefilled entry), M/N handling in
   `static/js/measurement_entry.js`, translations, help, tests.
3. Deploy as a new image version (see README "Production").
