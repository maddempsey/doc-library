# Document Library

A simple, self-hosted library for your PDF and Markdown documents, with a dark glass interface.
Drop files in, organize them into folders, search inside them, read them in the browser,
and export them whenever you need them.

It's one small container with no separate database server. A good fit if you want a tidy shelf
of manuals, guides and notes without the setup of a full document-management system.

![Library view](documentation/screenshots/library.png)

| Reading a document | Searching inside documents |
|---|---|
| ![Reader](documentation/screenshots/reader.png) | ![Search](documentation/screenshots/search.png) |

**📖 Full guide:** [documentation/USER-GUIDE.md](documentation/USER-GUIDE.md): installation, login setup, detailed usage, backups, security and troubleshooting.

## Features

- **Upload** by dragging files anywhere onto the page. Duplicates are detected and skipped.
- **PDF and Markdown (.md)**. PDFs open in the browser's viewer; Markdown is rendered as a formatted page.
- **Folders and tags** to organize, with drag-and-drop filing.
- **Full-text search** across titles, tags, notes and the text inside your documents.
- **Reader with details panel**: rename, change folder, edit tags, write notes.
- **Bulk actions**: select several documents to move, tag, export or delete them.
- **Trash with restore**, emptied automatically after 30 days (configurable).
- **Export** one file, a selection, a folder, a tag or the whole library as a ZIP that keeps your folders.
- **Grid view** with page previews, or a sortable **list view**.
- **Optional login**, with protection against password guessing.

Runs completely offline: no internet connection, analytics, outside fonts or update checks.

Scanned PDFs that are only images have no text to search (there is no OCR).

## Quick start

1. Make a folder for the app and put `docker-compose.yml` in it.
2. Copy `.env.example` to `.env` in the same folder and set a username and password:
   ```
   APP_USERNAME=yourname
   APP_PASSWORD=a-long-password
   ```
3. Start it:
   ```
   docker compose up -d
   ```
4. Open `http://<your-server-ip>:8090`.

Or with a single command:

```
docker run -d --name doclibrary -p 8090:8080 \
  -e APP_USERNAME=yourname -e APP_PASSWORD=a-long-password \
  -v ./data:/data/documents --restart unless-stopped \
  ghcr.io/maddempsey/doc-library:latest
```

Images are published for `amd64` (regular PCs and servers) and `arm64` (Raspberry Pi, many NAS boxes).

## Settings

Set these in `.env` (or as environment variables):

| Setting | Default | What it does |
|---|---|---|
| `APP_USERNAME` / `APP_PASSWORD` | blank | Set **both** to require a login. Blank = no login. |
| `MAX_UPLOAD_MB` | 200 | Largest upload allowed at one time. |
| `TRASH_RETENTION_DAYS` | 30 | Days before trashed documents are permanently deleted (0 = never). |
| `SESSION_COOKIE_SECURE` | false | Set to `true` when you serve the site over HTTPS. |
| `TRUSTED_PROXIES` | 0 | Number of reverse proxies in front of the app, so it sees real client addresses. |
| `PUID` / `PGID` | 1000 | User and group the app runs as, and that owns the data folder. |
| `SECRET_KEY` | generated | Signs login sessions. Generated and saved in the data folder if not set. |

To use a different port, change the first number in `"8090:8080"`.

## Security

- **Without a login, anyone who can reach the site can read and delete your documents.**
  Only run it without a login on a network you trust.
- Don't expose it directly to the internet. If you need outside access, put it behind a
  reverse proxy with HTTPS (and set `SESSION_COOKIE_SECURE=true`), or use a VPN such as Tailscale or WireGuard.
- After 10 wrong passwords from one address, logins from that address are paused for 15 minutes.
- The app runs as a normal user inside the container, not as root.

## Your data

Everything lives in the `data` folder you mount at `/data/documents`:

- `files/`: your documents (stored under internal IDs; use Export to get them back with their names)
- `thumbs/`: page previews
- `library.db`: titles, folders, tags and notes

To back up the library, copy the whole `data` folder. To update the app:

```
docker compose pull && docker compose up -d
```

## Building it yourself

```
docker build -t doc-library .
```

## How this was built

I designed and tested this for my own homelab, and the code was written with an AI assistant (Claude) working at my direction. I've reviewed and run it myself, and issues and suggestions are welcome.

## License

MIT. See [LICENSE](LICENSE).
