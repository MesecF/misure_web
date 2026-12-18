# Opening measurement entry from the MES

Status: **built locally on 2026-12-17** (app `mes`), tests pass on PostgreSQL; translations, help section
("Entering measurements" → "Measurement from the MES") and `deploy/sql/02_schema.sql` done (2026-12-17).
**Deployed to production as misure:1.8 on 2026-12-17**; API key "IntinovaIzvrsenja" added for Intinova d.o.o.
First user: IntinovaIzvrsenja ("Kontrola nakon peglanja",
`src/composable/useMisure.js` there). Last updated: 2026-12-17.

## Agreed and built

- The MES **web** page opens Misure in a window (`window.open`); the worker does not log in or type anything.
- **API key per company** (`api_key` table, Django admin "API keys"): created by the superadmin, the key is shown
  **once** in a message when the record is added (only its SHA-256 hash and an 8-character prefix are stored).
  Replace = add a new one and deactivate the old one; revoke = deactivate. The key stays on the MES server
  (Intinova: IIS adds it to the forwarded request); it never goes to the browser.
- `POST /api/launch`, header `X-API-Key`, JSON body:
  `{"employee_number": 728, "barcode": "8052663018887", "mes_reference": "SF26090000004664"}`
  - `barcode`: EAN-13 or EPC, as on the entry page. The article must exist and be active, otherwise 404 with
    `{"error": "No article with barcode …"}`: the MES skips the measurement.
  - `mes_reference` (optional, max 100): saved in `measurement.mes_reference`. Intinova sends the EPC of the item.
  - Answer: `{"url": "https://…/launch/<token>/"}`. Errors: `{"error": "…"}` with 400 (request), 401 (key),
    404 (article), 409 (company has no active "user" account).
- The link (`launch_token` table, only the hash is stored) is valid **2 minutes, once**. Opening it logs in the
  company's **"user"** account: anyone else logged in on that browser (the company's admin, another company,
  the superadmin) is switched; if the "user" account is already logged in there is no new login (a login changes
  the CSRF token and the other open tabs would become out of date). Changed 2026-12-17 (until then the company's
  admin stayed logged in; found in the user's test). Expired or used link: page "This link has expired…" (410).
- Then "New measurement" in launch mode (`?launch=<id>`, the launch is kept in the session):
  employee and barcode filled in and read-only, article loaded at once, "New article" / "Change employee" and
  F2 / F3 hidden, badge "Measurement from the MES". The server uses the launch's employee and article, not what
  the page sends.
- **One measurement per launch** (no "Measurement 1 of M"). After the save: "Saved.", the window sends
  `postMessage({type: "misure:saved", mes_reference}, "*")` to the MES page and closes after **2000 ms**.
  Saving again in that window is refused ("This measurement window is no longer valid…").
- The entry page and the link answer with `Cross-Origin-Opener-Policy: unsafe-none`: with Django's default
  (`same-origin`) the window would lose `window.opener` and could not tell the MES page.
- The MES page (Intinova) keeps its decision buttons locked until the message arrives; if the window is closed
  without a save, or the browser blocks it, it offers "Ponovi mjerenje" (a new link).
- Language: the one last chosen on the device.

## Still to do

1. ~~Deploy as misure:1.8 and add the API key for Intinova d.o.o.~~ Done 2026-12-17.
   ~~Deploy misure:1.9: the launch switches the company's admin to the "user" account.~~ Deployed 2026-12-17,
   tested by the user: OK.
2. Intinova: the key into the IIS configuration (it adds the `X-API-Key` header to the forwarded request; the key
   never goes to the browser), `useMisure.js` pointed at the production URL.
   2026-12-17: tested by the user from the local dev server (IntinovaIzvrsenja `npm run dev:intinova`, Vite proxy
   adds the key) against production Misure: the window opened and the measurement was saved.
3. Joint test with Intinova: one real measurement from the MES (window opens, values saved, window closes, the MES
   page gets `misure:saved`, the measurement has the MES reference).
