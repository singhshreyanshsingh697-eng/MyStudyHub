# My Study Hub — B.Sc. Semester 1

A Flask-based online notes library with this hierarchy:

**Subject → Unit → Chapter → PDF Notes**

Subjects included: Chemistry, Botany and Zoology.

## Requirements

- Python 3.10 or newer
- VS Code
- Internet connection for Google Fonts (optional; the site has system font fallbacks)

## Run locally on Windows

1. Extract the ZIP file.
2. Open the `MyStudyHub` folder in VS Code.
3. Open **Terminal → New Terminal**.
4. Create and activate a virtual environment:

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
```

If PowerShell blocks activation, use Command Prompt terminal instead:

```bat
.venv\Scripts\activate.bat
```

5. Install dependencies:

```bash
python -m pip install -r requirements.txt
```

6. Create your administrator account:

```bash
flask --app app create-admin
```

Choose a username and a strong password of at least 12 characters. The password is stored as a hash, not plain text.

7. Start the website:

```bash
python app.py
```

8. Open `http://127.0.0.1:5000` in your browser.
9. Select **Admin login** to add units, chapters and PDFs.

## Suggested content workflow

1. Open Admin login.
2. Add a unit under Chemistry, Botany or Zoology.
3. Add chapters under that unit.
4. Upload PDF notes into the relevant chapter.
5. Visit the homepage and browse the library.

The initial database is empty intentionally. Add the exact unit and chapter names from your own university syllabus rather than relying on example chapter names.

## Deploy online using Render

This project includes `render.yaml` for a Render web service with a persistent disk mounted at `/var/data`.

1. Create a GitHub account if you do not already have one.
2. Create a new GitHub repository and upload the project files (do not upload `.venv`).
3. In Render, choose **New → Blueprint** and connect the repository.
4. Review the service and persistent disk settings, then deploy.
5. After deployment, open the Render service Shell and run:

```bash
flask --app app create-admin
```

6. Set a strong administrator password and open the public website URL.

**Important hosting note:** Render persistent disks are generally a paid feature. The included configuration uses a 1 GB disk so the SQLite database and uploaded PDFs persist across deployments. A free ephemeral hosting service can lose uploaded files and database changes when the instance restarts or is redeployed. Check the provider's current pricing and limits before deploying.

## Security and maintenance notes

- Change `SECRET_KEY` to a long random secret in production. Render's `generateValue: true` creates one for the service.
- Keep the administrator password private.
- Only PDF uploads are accepted, with a 25 MB request limit.
- This is a starter project. Before inviting other people to use it, add CSRF protection, rate limiting, stronger upload scanning/validation, backups, and a more complete admin interface.
- The current app supports adding units, chapters and PDF notes. It does not yet provide edit/delete controls for units and chapters.
- Back up both `studyhub.db` and the `uploads` folder regularly.
