# Document Library — Complete Guide

Document Library is a small, self-hosted web app for keeping PDF and Markdown documents in one
place: manuals, guides, setup notes, receipts, anything. You upload files through your browser,
organize them with folders and tags, search inside them, read them, and export them whenever you
need them.

It runs **completely offline**. It never contacts the internet, has no tracking, and loads no
outside fonts or scripts. Your files never leave your own computer or server.

> Tip: this guide is a Markdown file, so you can upload it into Document Library and read it there.

## Contents

1. [What you need](#1-what-you-need)
2. [Installing Docker](#2-installing-docker)
3. [Installing Document Library](#3-installing-document-library)
4. [Username and password](#4-username-and-password)
5. [Using Document Library](#5-using-document-library)
6. [Settings reference](#6-settings-reference)
7. [Your data: backup, restore and moving](#7-your-data-backup-restore-and-moving)
8. [Updating](#8-updating)
9. [Security and remote access](#9-security-and-remote-access)
10. [Limits and good to know](#10-limits-and-good-to-know)
11. [Troubleshooting](#11-troubleshooting)
12. [FAQ](#12-faq)
13. [Uninstalling](#13-uninstalling)

---

## 1. What you need

**A computer or server to run it on.** Any of these work:

- A Linux PC, server or virtual machine (Ubuntu, Debian, Fedora and so on)
- A Windows 10/11 or Mac computer with Docker Desktop
- A Raspberry Pi 4 or 5 (64-bit OS)
- A NAS that runs containers (Synology, QNAP, Unraid, TrueNAS)

**Hardware.** It's light. Around 100–200 MB of memory and very little CPU when idle. Processing a
large PDF after upload uses one CPU core for a few seconds. Disk space is roughly the size of your
documents plus a few percent for previews and the search index.

**Software.**
- Docker, with Docker Compose (included in all current Docker installs). See section 2.
- A modern web browser (Chrome, Edge, Firefox, Safari) on any device that can reach the server.

**Network.** One free port on the server, `8090` by default. No internet connection is needed once
the image has been downloaded.

**Images available.** `linux/amd64` (regular PCs and servers) and `linux/arm64` (Raspberry Pi and
most ARM-based NAS units). 32-bit ARM is not supported.

---

## 2. Installing Docker

Skip this if `docker compose version` already prints a version number.

### Linux (Ubuntu, Debian, Raspberry Pi OS 64-bit, Fedora…)

```bash
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER     # lets you run docker without sudo
```

Log out and back in, then check:

```bash
docker compose version
```

### Windows 10/11 and Mac

1. Download and install **Docker Desktop** from <https://www.docker.com/products/docker-desktop/>.
2. Start Docker Desktop and wait until it says it's running.
3. Open PowerShell (Windows) or Terminal (Mac) and run `docker compose version` to check.

### Synology NAS

Install **Container Manager** from Package Center. You'll create the app as a "Project" in
section 3.

### Unraid, TrueNAS, Portainer

These have their own container tools. Use the `docker-compose.yml` from section 3 as a "stack" or
"compose" app, and point the `data` volume at a share of your choice.

---

## 3. Installing Document Library

### Option A: Docker Compose (recommended)

**1. Make a folder for the app.**

Linux / Mac:
```bash
mkdir -p ~/doclibrary && cd ~/doclibrary
```
Windows (PowerShell):
```powershell
mkdir C:\doclibrary; cd C:\doclibrary
```

**2. Get the two setup files.** Download `docker-compose.yml` and `.env.example` from the GitHub
repository into that folder:

```bash
curl -O https://raw.githubusercontent.com/maddempsey/doc-library/main/docker-compose.yml
curl -O https://raw.githubusercontent.com/maddempsey/doc-library/main/.env.example
```

(You can also open each file on GitHub, click **Raw**, and save it.)

**3. Create your settings file** by copying `.env.example` to `.env`:

```bash
cp .env.example .env
```
Windows: `copy .env.example .env`

**4. Set your username and password** in `.env`. See section 4.

**5. Start it.**

```bash
docker compose up -d
```

The first start downloads the image (about 200 MB). After that it starts in a few seconds.

**6. Open it** in your browser:

- On the same computer: <http://localhost:8090>
- From another device: `http://<server-ip>:8090` (for example `http://192.168.1.50:8090`)

To find the server's IP address: on Linux run `hostname -I`; on Windows run `ipconfig` and look
for "IPv4 Address".

A `data` folder appears next to `docker-compose.yml`. **That's where your whole library lives.**

### Option B: a single `docker run` command

```bash
docker run -d --name doclibrary \
  -p 8090:8080 \
  -e APP_USERNAME=yourname \
  -e APP_PASSWORD='a-long-password' \
  -v ./data:/data/documents \
  --restart unless-stopped \
  ghcr.io/maddempsey/doc-library:latest
```

Compose is easier to manage later, because your settings are saved in files.

### Option C: Synology Container Manager

1. In File Station, create a folder such as `/docker/doclibrary`.
2. Container Manager → **Project** → **Create**. Name it `doclibrary` and choose that folder.
3. Choose "Create docker-compose.yml" and paste the contents of `docker-compose.yml`.
4. Since you can't easily make a `.env` file here, replace the two login lines with your values:
   ```yaml
         - APP_USERNAME=yourname
         - APP_PASSWORD=a-long-password
   ```
5. Click **Next**, then **Done**. Open `http://<nas-ip>:8090`.

If the app can't write to its data folder on a NAS, see "Permission denied" in section 11.

### Using a different port

If 8090 is taken, change the **first** number in `docker-compose.yml`, for example
`"9000:8080"`, then run `docker compose up -d`. Leave the second number (`8080`) alone.

### Building the image yourself (optional)

If you'd rather not download the prebuilt image, clone the repository and build it:

```bash
git clone https://github.com/maddempsey/doc-library.git
cd doc-library
docker build -t doc-library .
```

Then change `image:` in `docker-compose.yml` to `doc-library`, or replace that line with `build: .`.

---

## 4. Username and password

### Turning on the login

Open `.env` in a text editor (Notepad, nano, TextEdit) and fill in **both** lines:

```
APP_USERNAME=yourname
APP_PASSWORD=a-long-password
```

Then apply it:

```bash
docker compose up -d
```

Next time you open the site, you'll see a sign-in page. Tick **Keep me signed in** to stay
signed in for 30 days on that browser. Without it, you're signed out when you close the browser.

**Password tips**
- Use something long: a phrase of 4–5 words is strong and easy to type.
- If your password contains a `$`, wrap it in single quotes in `.env`:
  `APP_PASSWORD='pa$$phrase'`. Otherwise Docker Compose treats `$` specially.
- There's one account. Everyone who uses the library shares it.

### Changing the username or password

Edit `.env`, then run `docker compose up -d`. The new details work right away.
Browsers that are already signed in **stay signed in**. To sign everyone out, see the next part.

### Signing out every device

Stop the app, delete the file `data/.secret_key`, and start it again:

```bash
docker compose down
rm data/.secret_key
docker compose up -d
```

A new key is created, and every existing sign-in stops working.

### Forgot the password?

There's nothing to recover. Open `.env` on the server, set a new password, and run
`docker compose up -d`.

### Turning the login off

Leave both lines blank and run `docker compose up -d`. **Anyone who can reach the site can then
read and delete every document.** Only do this on a network you fully trust. The app's log shows
a warning when it runs without a login.

### Too many wrong passwords

After 10 wrong passwords from one address within 15 minutes, that address is paused for 15
minutes and sees "Too many failed attempts". Wait, or restart the app to clear it
(`docker compose restart`).

---

## 5. Using Document Library

### The screen

- **Sidebar (left):**
  - **All documents**: everything except the trash.
  - **Unfiled**: documents that aren't in a folder.
  - **Folders**: your folders, with a count of documents in each. Click **+** to make one.
  - **Tags**: every tag in use, with counts.
  - **Trash**: deleted documents.
  - At the bottom: how many documents you have and how much space they use.
- **Top bar:** search box, sort menu, grid/list buttons, **Export** and **Upload**.
- **Main area:** your documents.

On a phone or a narrow window, the sidebar is hidden. Tap the **menu** button (☰) to open it.

### Uploading documents

You can upload **PDF** files (`.pdf`) and **Markdown** files (`.md`, `.markdown`).

Ways to upload:
- Click **Upload** and choose one or more files.
- **Drag files from your computer** anywhere onto the page.
- Drag files onto a **folder** in the sidebar to upload them straight into that folder.
- Drag files onto a **tag** in the sidebar to upload them with that tag.
- When you're viewing a folder, files you upload go into that folder.

A progress bar shows while files upload. Afterwards you'll see how many were added, and any that
were skipped:
- **Duplicates**: a file with exactly the same contents is already in the library. It's skipped, and
  the message tells you which document it matches.
- **Not supported**: the file isn't a real PDF or Markdown file.

After upload, each document is processed in the background: page count, a preview of the first
page, and its text for searching. "Processing…" shows at the bottom of the sidebar while this
happens. Large PDFs take a few seconds each.

The title is taken from the file name, without the extension. You can rename it later.

### Viewing documents

Click a document to open it.
- **PDFs** open in your browser's built-in PDF viewer, which has its own zoom, page and print
  controls.
- **Markdown** files are shown as a formatted page with headings, lists, tables and code blocks.

In the viewer:
- **←** / **→** buttons (or arrow keys) move to the previous or next document in the current list.
- **Open in new tab** shows the document full-screen in its own browser tab.
- **Export** downloads this document with its title as the file name.
- The back button (or **Esc**) returns to the list.

### The details panel

Beside the viewer is the details panel:
- **Title**: click it and type to rename. Press **Enter** to save or **Esc** to cancel.
- **Folder**: choose a folder from the list to move the document.
- **Tags**: type a tag and press **Enter** or **,** to add it. Existing tags are suggested as you
  type. Click the **×** on a tag to remove it, or press **Backspace** in an empty tag box to remove
  the last one.
- **Notes**: write anything you like. Notes save automatically when you click away, and they're
  searchable.
- **Information**: type, pages, size, when it was added and changed, and its original file name.

### Folders

- **Create:** click **+** next to *Folders*, type a name, press Enter.
- **Rename or delete:** hover over a folder in the sidebar and use its buttons.
- **Deleting a folder that has documents in it** asks what to do with them:
  - **Keep documents (move to Unfiled)**: the folder goes, the documents stay.
  - **Move documents to trash**: the folder and its documents are deleted (restorable from Trash).
- **Move documents into a folder:** drag them onto it in the sidebar, choose it in the details
  panel, or select several and click **Move to…**.

Folders are one level deep, with no folders inside folders. Use tags for extra grouping.

### Tags

Tags are labels you can put on any number of documents. A document can have many tags.
- Add them in the details panel, or select several documents and click **Add tag**.
- Click a tag in the sidebar to see every document with it.
- While viewing a tag, select documents and click **Remove "tag"** to take it off them.
- Rename or delete a tag by hovering over it in the sidebar. Renaming a tag to the name of
  another tag merges the two.
- Tags that are no longer on any document disappear on their own.

### Searching

Type in the search box (or press **/** to jump to it). Results update as you type.

Search looks in:
- titles
- tags
- notes
- **the text inside your PDFs and Markdown files**

Matching words are highlighted in a short snippet under each result. Search matches the start of
words: `inst` finds "install" and "installation". If you type several words, a document must
contain all of them. Accents are ignored (`cafe` finds "café").

Search covers the section you're in. In a folder, it searches only that folder; in **All
documents**, it searches everything. Click **×** in the search box or press **Esc** to clear it.

> Scanned PDFs that are only pictures of pages contain no text, so only their title, tags and
> notes can be searched. If you need those to be searchable, run them through an OCR tool first
> (many scanners and PDF apps can "make searchable PDF").

### Views and sorting

- **Grid view** shows a preview of each document's first page (or the start of a Markdown file).
- **List view** shows a compact table with folder, pages, size and date.
- Your choice is remembered in that browser.

Sort with the menu in the top bar: **Newest first**, **Oldest first**, **Name A–Z**, **Name Z–A**,
**Recently changed**, **Largest** or **Most pages**.

### Selecting several documents

- Tick the checkbox on a document's card or row.
- **Ctrl-click** (**⌘-click** on Mac) to add or remove single documents.
- **Shift-click** to select everything between the last one and this one.
- **Ctrl+A** (**⌘+A**) selects every document in the current view.

When documents are selected, a bar appears with:
**Select all / Deselect all**, **Move to…**, **Add tag**, **Remove "tag"** (when viewing a tag),
**Export**, and **Delete**. Press **Esc** or click **×** to clear the selection.

You can also **drag** selected documents onto a folder, a tag, or the Trash in the sidebar.

### Deleting and the trash

- **Delete** moves documents to the **Trash**. Right after deleting, an **Undo** button appears for
  a few seconds.
- In the Trash, select documents and click **Restore** to put them back where they were, or
  **Delete forever** to remove them for good.
- **Empty trash** permanently deletes everything in it.
- Documents left in the trash are permanently deleted after 30 days (change this with
  `TRASH_RETENTION_DAYS`; `0` keeps them forever). This cleanup runs when the app starts, so
  it happens at the first restart after the 30 days are up.

**"Delete forever" can't be undone.** The file is removed from the server.

### Exporting

Click **Export** in the top bar. Depending on what you're looking at, you can export:
- **The current folder, tag or Unfiled** as a ZIP
- **Your search results** as a ZIP
- **The selected documents** as a ZIP
- **The entire library** as a ZIP

ZIPs that cover more than one folder **keep your folder structure** inside the ZIP, and files are
named after their titles. To export a single document, open it and click **Export**.

Exporting is also the easiest way to take a copy of your documents with their real names. The files
in the `data` folder on the server are stored under internal ID numbers (see section 7).

### Keyboard shortcuts

| Key | What it does |
|---|---|
| `/` | Jump to the search box |
| `Esc` | Close the viewer, close a menu, clear the selection, or leave the search box |
| `←` / `→` | Previous / next document, while viewing |
| `Ctrl+A` / `⌘+A` | Select all documents in the current view |
| `Delete` or `Backspace` | Delete the selected documents (in the Trash: delete forever, after asking) |
| `Enter` | Save a rename, add a tag, or confirm a dialog |

### Signing out

Click the sign-out button. It's only shown when the login is turned on.

---

## 6. Settings reference

All settings go in `.env` (or the `environment:` section of `docker-compose.yml`). After changing
one, run `docker compose up -d`.

| Setting | Default | What it does |
|---|---|---|
| `APP_USERNAME` | blank | Sign-in username. Set both this and `APP_PASSWORD` to require a login. |
| `APP_PASSWORD` | blank | Sign-in password. |
| `MAX_UPLOAD_MB` | `200` | The most you can upload **at one time**, in MB (all files in one upload combined). |
| `TRASH_RETENTION_DAYS` | `30` | Days before trashed documents are permanently deleted. `0` = never. |
| `SESSION_COOKIE_SECURE` | `false` | Set to `true` when you reach the site over **https://**. Leave `false` for plain http. |
| `TRUSTED_PROXIES` | `0` | Number of reverse proxies in front of the app (usually `1` if you use one). |
| `PUID` / `PGID` | `1000` | The user and group IDs the app runs as and that own the `data` folder. |
| `SECRET_KEY` | generated | Key that signs sign-ins. Created automatically and saved as `data/.secret_key`. |

---

## 7. Your data: backup, restore and moving

Everything is in the `data` folder next to `docker-compose.yml`:

| Item | What it is |
|---|---|
| `files/` | Your documents, stored under internal ID names (e.g. `3f9a…c1.pdf`) |
| `thumbs/` | First-page previews |
| `library.db` (and `library.db-wal`, `library.db-shm`) | Titles, folders, tags, notes and the search index |
| `.secret_key` | The sign-in key |

The container itself holds nothing you need. You can delete and recreate it at any time without
losing anything, as long as the `data` folder stays.

### Backing up

Stop the app briefly so the database is copied in a consistent state:

```bash
docker compose stop
tar czf doclibrary-backup-$(date +%F).tar.gz data
docker compose start
```

On Windows you can stop it, copy the `data` folder anywhere, and start it again.

Keep backups on a different disk or computer. As a simple extra safeguard, **Export → Export entire
library** gives you a ZIP of every document with its real name, readable without this app.

### Restoring

```bash
docker compose down
rm -rf data                 # or rename it, to be safe
tar xzf doclibrary-backup-YYYY-MM-DD.tar.gz
docker compose up -d
```

### Moving to another server

Copy the whole app folder (`docker-compose.yml`, `.env` and `data`) to the new server, then run
`docker compose up -d` there.

### Bringing in a lot of existing PDFs (bulk import)

For a few dozen files, just drag them onto the page, keeping each batch under the `MAX_UPLOAD_MB`
limit.

For hundreds of PDFs there's a faster way. When the app starts, it imports any PDFs it finds
**directly in the `data` folder**, plus **one level of subfolders**. Each subfolder becomes a folder
in the library:

```
data/
├── Manual A.pdf            → goes to Unfiled
├── Car/                    → becomes the folder "Car"
│   ├── Owners manual.pdf
│   └── Service record.pdf
└── Router/                 → becomes the folder "Router"
    └── Setup guide.pdf
```

1. Copy your PDFs (and subfolders of PDFs) into `data/`. Don't put them in `data/files` or
   `data/thumbs`.
2. Restart the app: `docker compose restart`.
3. The PDFs are **moved** into the library and processed in the background.

Duplicates of documents already in the library are moved to `data/_duplicates` instead. Only PDFs
are imported this way, and only one subfolder level; deeper folders are ignored. Markdown files
need to be uploaded through the page.

---

## 8. Updating

```bash
docker compose pull
docker compose up -d
```

Your library is untouched. Back up first if you want to be extra careful. To stay on a specific
version instead of `latest`, change the image tag, for example
`ghcr.io/maddempsey/doc-library:1.0.0`.

To clean up old image versions afterwards: `docker image prune`.

---

## 9. Security and remote access

**Recommended:** keep it on your home or office network with the login turned on.

**Don't forward a port on your router straight to this app.** If you want to reach it from
outside, use one of these instead:

### A VPN (easiest and safest)

Install **Tailscale** (<https://tailscale.com>) or **WireGuard** on the server and on your phone or
laptop. You can then open `http://<server-vpn-ip>:8090` from anywhere, and nobody else can see it.
No changes to the app are needed.

### A reverse proxy with HTTPS

If you already run a reverse proxy (Caddy, Nginx Proxy Manager, Traefik, nginx):

1. Point it at `http://<server-ip>:8090`.
2. Set these in `.env`, then run `docker compose up -d`:
   ```
   SESSION_COOKIE_SECURE=true
   TRUSTED_PROXIES=1
   ```
3. **Raise the proxy's upload limit**, or large uploads fail. In nginx, add
   `client_max_body_size 200M;` (match `MAX_UPLOAD_MB`). Nginx Proxy Manager: add it under
   *Advanced*.

Caddy example (`Caddyfile`):
```
docs.example.com {
    reverse_proxy 192.168.1.50:8090
}
```

### What the app does to protect you

- Optional login, with a pause after repeated wrong passwords.
- Blocks other websites from making changes through your browser while you're signed in.
- Markdown files are shown in a locked-down page: any scripts inside them never run.
- Runs as a normal user inside the container, not as root.
- No outside connections at all: no analytics, fonts or update checks.

---

## 10. Limits and good to know

- **File types:** PDF and Markdown only. Convert Word or other files to PDF first ("Print → Save as
  PDF" works).
- **No OCR:** scanned image-only PDFs aren't searchable by their contents.
- **One user account**, shared by everyone who uses it.
- **Folders are one level deep.** Use tags for more grouping.
- **Search indexing** reads up to about 2,000 pages or 3 million characters per document. Beyond
  that, the rest of the text isn't searchable (the document still opens normally).
- **Encrypted or damaged PDFs** are kept and can still be opened if your browser can, but they get
  no preview or search text.
- **Markdown images:** images linked from the internet show only when that device is online.
  Images stored next to the Markdown file on your computer aren't uploaded with it, so they won't
  show.
- **Duplicate detection** compares the exact file contents. The same document saved twice with
  tiny differences counts as two documents.
- **Browser PDF viewer:** how PDFs look (zoom, printing, dark mode) depends on your browser.

---

## 11. Troubleshooting

First, look at the app's log. It usually says what's wrong:

```bash
docker compose logs --tail 50
```

**The page won't open**
- Check that it's running: `docker compose ps` should show `doclibrary` as "Up" or "healthy".
- Use the server's IP and the right port: `http://<server-ip>:8090`.
- A firewall may be blocking the port. On Ubuntu: `sudo ufw allow 8090/tcp`.

**"port is already allocated" when starting**
Another program is using 8090. Change the first number of the port (section 3) and start again.

**I set a password but there's no sign-in page**
Both `APP_USERNAME` and `APP_PASSWORD` must be filled in, `.env` must be in the same folder as
`docker-compose.yml`, and you must run `docker compose up -d` afterwards. The log line
"Document Library ready … (login on)" confirms it.

**My password doesn't work**
If it contains `$`, put it in single quotes in `.env` (section 4). Check for spaces at the end of
the line. Then run `docker compose up -d`.

**"Too many failed attempts"**
Wait 15 minutes, or run `docker compose restart`.

**I can't stay signed in / I'm signed out right after signing in**
If you use plain `http://`, make sure `SESSION_COOKIE_SECURE` is `false`.

**Upload fails or says it's over the limit**
- Upload fewer files at a time, or raise `MAX_UPLOAD_MB`.
- Behind a reverse proxy, raise the proxy's upload limit too (section 9).

**A file was skipped as a duplicate**
That exact file is already in the library; the message names it. If it's in the Trash, restore it
or empty the trash first.

**No preview / "processing" never finishes / search doesn't find text**
The PDF may be encrypted, damaged, or a scan with no text. It can still be opened. The log shows
"processing failed for doc …" for problem files.

**"Permission denied" in the log, or the app keeps restarting (common on NAS)**
The app runs as user ID 1000 by default. Set `PUID` and `PGID` in `.env` to the IDs that own your
data folder (run `id` on Linux to see yours), then `docker compose up -d`.

**I deleted something by mistake**
Look in **Trash** and click **Restore**. Documents deleted with "Delete forever" or "Empty trash"
can only come back from a backup.

**Starting completely fresh**
Stop the app and move the `data` folder somewhere else. When the app starts again it creates an
empty library.

---

## 12. FAQ

**Does it need the internet?**
Only to download the image the first time. After that it works fully offline.

**Can I just copy PDFs into the data folder?**
Yes. Put them directly in `data/` (or in subfolders of it) and restart the app; see "Bulk import"
in section 7. Don't put them in `data/files`; files placed there by hand are ignored.

**Where are my files on the server, and why do they have strange names?**
In `data/files`, named by internal ID so titles can be renamed safely. Use Export to get them back
with their real names.

**Can several people use it?**
Yes, from any number of browsers at the same time, all sharing one account and one library.

**Does it work on a phone or tablet?**
Yes. The layout adapts to small screens; open the sidebar with the ☰ button.

**Can I print a document?**
Open it, click **Open in new tab**, and print from your browser's PDF viewer.

**How is this different from Paperless-ngx?**
Paperless-ngx is a much bigger system with OCR, automatic tagging and email import, and it needs
several containers. Document Library is deliberately small: one container, no setup beyond a
password, and a quick way to keep and read a shelf of documents.

**Is my data sent anywhere?**
No. The app makes no outside connections.

---

## 13. Uninstalling

In the app folder:

```bash
docker compose down
docker image rm ghcr.io/maddempsey/doc-library:latest
```

Your documents are still in the `data` folder. Export or copy anything you want to keep, then
delete the app folder.
