# ✓ Co-Do

**A lightweight, self-hosted task manager for personal and shared to-do lists.**

Co-Do helps individuals and small groups organize tasks, collaborate on shared lists, and keep track of what needs to be done. It runs as a web application with a Python backend and SQLite database and is designed for desktop and mobile browsers.

**Current documented release:** v2.7.7

## Features

### Tasks and lists

- Create, rename, share, reorder, and manage task lists.
- Add tasks with titles, notes, due dates, importance, assignments, and subtasks.
- Mark tasks and subtasks complete or reopen them.
- Smart views for **My Day**, **Assigned**, **Important**, **Planned**, **All Tasks**, and **Completed**.
- Sort tasks by date, title, completion date, or manual drag-and-drop order.
- Select multiple tasks to complete, reopen, copy, move, or send to the trash.
- Restore deleted tasks and eligible lists from the trash.
- Import tasks from a plain-text file; export a list as text or export data as JSON.

### Collaboration

- Share lists with other Co-Do users.
- List permissions: **owner**, **member**, and **reader**.
- Assign tasks to members of a shared list.
- View list activity.
- Receive automatic updates from other users through **Server-Sent Events (SSE)**. Browsers refresh their authorized task data when changes are detected; availability and latency depend on the deployment and network.

### Personalization and accessibility

- Dutch interface by default, with English and German translations.
- Administrators can import additional JSON language packs; missing translations fall back to Dutch where supported.
- Language selection is stored per user.
- Users can enable or disable autocorrect for task and list-title entry.
- Responsive layout with a task-entry bar at the bottom of the list and a collapsible mobile sidebar.
- Browser favicon and installable-app assets, when the corresponding static files are included.

### Accounts and administration

- Local user accounts, administrator controls, and password changes.
- One-time password recovery codes.
- Passwords hashed using PBKDF2-HMAC-SHA256.
- Server-side sessions and CSRF checks for modifying requests.
- Download a consistent SQLite database backup from the application.

## Technology

| Component | Technology |
| --- | --- |
| Backend | Python standard library HTTP server |
| Database | SQLite (WAL mode) |
| Frontend | HTML, CSS, vanilla JavaScript |
| Live updates | Server-Sent Events (SSE) and SQLite change revisions |
| Deployment | Docker Compose |
| Localization | JSON dictionaries and browser-side translation module |

## Getting started

### Prerequisites

- Docker Engine and Docker Compose
- A host with a persistent directory or Docker volume for application data
- A browser on the same network, or a properly secured HTTPS reverse proxy

### Project layout

```text
co-do/
├── app.py
├── Dockerfile
├── docker-compose.yml
├── .env-example
├── DEVELOPER.md
└── static/
    ├── index.html
    ├── app.js
    ├── i18n.js
    ├── style.css
    ├── en.json
    ├── de.json
    ├── manifest.json
    └── favicon.ico
```

Some installations also contain PWA icons, a service worker, and a translation template. Keep the files supplied with your release together.

### Configure

Create `.env` in the project root:

```dotenv
CODO_DB=/data/codo.db
CODO_PORT=8080
CODO_ADMIN_USER=admin
CODO_ADMIN_PASSWORD=REPLACE_WITH_A_LONG_RANDOM_PASSWORD
```
The included Compose configuration is expected to map host port **18080** to container port **8080** and mount a named volume at `/data`. Check your actual `docker-compose.yml` before deployment.

### Run

```bash
docker compose up -d --build
```

Then open:

```text
http://YOUR-SERVER-IP:18080
```

Sign in with the administrator credentials configured in `.env`. Change the password and generate a recovery code after first login.

### Upgrade

1. Back up the SQLite data volume **and** the application source directory.
2. Preserve `.env` and the existing data volume.
3. Replace the application files with the new release files.
4. Rebuild and restart:

```bash
docker compose down
docker compose up -d --build --force-recreate
```

**Never use `docker compose down -v` during an upgrade:** it can remove the named database volume.

## Backups

Use **Admin options → Database backup** for an application-generated SQLite database backup. Also keep regular host/NAS backups of the persistent volume and the source/configuration files. Test restoring backups before relying on them.

## Language packs

Administrators can import a JSON file using the language-management screen. Example structure:

```json
{
  "language": "fr",
  "name": "Français",
  "translations": {
    "Mijn dag": "Ma journée",
    "Belangrijk": "Important",
    "Taak toevoegen": "Ajouter une tâche"
  }
}
```

Use the application's translation template to obtain the full set of interface keys. Imported translations affect UI labels, not user-authored task titles or notes.

## Development and validation

```bash
python -m py_compile app.py
node --check static/app.js
node --check static/i18n.js
```

See [DEVELOPER.md](DEVELOPER.md) for the architecture, authentication flow, permissions, database change notifications, and translation engine.

For a practical regression check, test login, task CRUD, sharing permissions, language switching, mobile navigation, and live updates using two signed-in browsers. Syntax checks alone are not a complete end-to-end test.

## Deployment notes and limitations

- SQLite is suitable for a modest self-hosted installation, but this project is not presented as a large-scale multi-node service.
- SSE requires a reverse proxy that supports long-lived, unbuffered `text/event-stream` responses.
- Live updates should not overwrite an active editor; simultaneous edits may still require coordination between users.
- For access outside your trusted network, configure HTTPS and appropriate access controls at the reverse proxy.
- The Python standard-library server is a simple deployment architecture; assess hardening, monitoring, and backup requirements before public internet exposure.

## Contributing

Bug reports, feature suggestions, documentation improvements, and pull requests are welcome if the repository owner enables contributions. Please describe the affected version, steps to reproduce, expected behavior, and relevant browser or Docker logs. Remove credentials and personal data from reports.

## License

**No license is declared in this README.** Add a `LICENSE` file and update this section if you intend to grant public reuse or modification rights. A public GitHub repository does not automatically mean its contents are open source.
