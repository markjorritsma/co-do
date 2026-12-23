# Co-Do developer guide (v2.7.7)

## Architecture
- `app.py`: Python standard-library HTTP server, SQLite persistence, authenticated JSON API and Server-Sent Events (SSE).
- `static/app.js`: browser-side state, list/task rendering, CRUD interactions, drag-and-drop, bulk actions, and SSE refresh.
- `static/i18n.js`: single dynamic translation engine, imported language packs and mobile sidebar dismissal.
- `static/style.css`: responsive UI, sticky task entry, dialogs, dark theme and sidebar layering.
- `static/index.html`: existing HTML application shell, supplied by the installation; not modified in this documentation-only patch.

## Data flow
1. The browser authenticates with `/api/login`; server-side sessions are stored in SQLite and a CSRF token protects write requests.
2. `/api/data` returns lists and tasks scoped to the user's list memberships.
3. Changes to shared data increment `change_revision` via SQLite triggers.
4. `/api/events` sends revision-only SSE messages; the client reloads authorized data using `/api/data`.
5. The client avoids replacing the UI while a task is being edited.

## Permissions
`owner` manages list sharing and names; `member` can edit tasks; `reader` is read-only. Server-side authorization is required independently of UI controls.

## Internationalization
Dutch source labels are translated through built-in English/German dictionaries or imported packs. User-authored task and list text is not translated. The translation observer ignores task action icons.

## Maintenance
Keep the existing `.env`, Docker files, database volume, static icons, manifest and translation JSON files. Never run `docker compose down -v` during upgrades. Back up both sources and the database before replacing files.

## Tests
Run `python -m py_compile app.py`, `node --check static/app.js`, and `node --check static/i18n.js`. Test list permissions, shared updates across two browsers, language switching, mobile sidebar dismissal, and task CRUD in a staging installation.

## Scope
This release adds comments and documentation only. It intentionally does not refactor minified JavaScript, change APIs, modify database schema, or claim full browser regression coverage.
