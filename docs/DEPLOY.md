# Running Housestaff Hub

Installing, updating and troubleshooting are in [Install and update](INSTALL.md).

Run the commands below in the folder that holds `docker-compose.yml`. With Portainer, open
the container, choose **Console**, connect, and type only the part that starts with
`python -m manage`.

## What runs

One container, `app`, on port 8480. It keeps everything in the `data` volume,
mounted at `/data`: `app.db` (the database), `uploads/` (PDFs of articles),
`documents/` (the files of the Documents page, under random names), `secret_key`
(signs sign-in sessions), `ai_key.json` (the key for AI Assist, if one was entered),
`backups/`, and `demo/` while somebody uses Demo Mode. It runs as an unprivileged user.

It used about 400 MB of memory in testing once concept search was loaded.
`SEMANTIC_SEARCH=false` avoids most of that. Checking passwords takes up to 128 MB more
for a moment.

## Optional settings

None are needed. To use one, add it under `environment:` of the `app` service, then run
`docker compose up -d` or update the stack.

| Name | Default | Meaning |
| --- | --- | --- |
| `CHIEF_PASSWORD`, `FELLOW_PASSWORD` | none | Set both to skip the setup page. Used only on a new install |
| `TZ` | `UTC` | Only used until a time zone is chosen in the app |
| `OPENROUTER_API_KEY` | none | The older way to turn on AI Assist, with OpenRouter. Used until a chief saves something in Settings, AI Assist |
| `OPENROUTER_MODEL` | `openrouter/free` | The model for it |
| `MAX_UPLOAD_MB`, `MAX_STORAGE_MB` | `25`, `5000` | Only used until a chief saves [upload limits](#upload-limits) in the app |
| `SEMANTIC_SEARCH` | `true` | Search by concept as well as keyword |
| `SECRET_KEY` | generated | Signs sessions, at least 32 characters; changing it signs everyone out |
| `COOKIE_SECURE` | automatic | `true` forces HTTPS-only sign-in |

### Upload limits

A chief sets the largest file (25 MB at first, 2,000 MB at most) and the total for all
uploads (5,000 MB at first) in Settings, Storage. They apply at once, to the Documents
page and to article PDFs. Whatever is set there:

- Uploads stop when less than 500 MB of the disk would be left.
- Every backup holds a copy of all files, so the disk needs room for several times the
  total. Delete old backups, or keep them elsewhere.
- A proxy in front of the app may have a lower limit. Cloudflare's Free and Pro plans
  refuse uploads above 100 MB; Nginx allows 1 MB unless `client_max_body_size` is set.
- PDFs in the Library can have at most 500 pages.
- Files are not scanned for viruses. Upload only files you trust.

### AI Assist

Off until a chief sets it up in Settings, AI Assist. That page has the steps for each
provider; the default, OpenRouter, has free models. Nothing has to be configured here.

For a model on a computer of your own (Ollama, LM Studio, llama.cpp, vLLM):

- Enter that computer's **network address**, such as `http://192.168.1.50:11434/v1`,
  also when it is the server Housestaff Hub runs on. `localhost` would be the container
  itself. `docker-compose.yml` needs no change.
- The model server must listen on the network, not only on its own computer. For
  Ollama that is `OLLAMA_HOST=0.0.0.0:11434`, for LM Studio "Serve on Local Network",
  for llama.cpp `--host 0.0.0.0`.
- These servers have no password by default. Allow their port only from the Housestaff
  Hub server. On the same machine the requests come from Docker's own network, usually
  `172.17.0.0/16`.

If `OPENROUTER_MODEL` is set to `meta-llama/llama-3.1-8b-instruct:free`, the default of
earlier versions, remove it: OpenRouter no longer has that model. AI requests go out
directly; `HTTPS_PROXY` is not used.

### Time zone

The time zone decides what "today" is: who is on call, which shifts are past or
upcoming, when an announcement expires and when the academic year starts. It is
chosen on the setup page (your browser's zone is filled in) and can be changed by
the chief in Settings. Stored data does not change.

Decide on `SEMANTIC_SEARCH` before filling the library. Articles added while it is
`false` get no concept data, and search misses them once it is turned on. To fill
the gaps afterwards:

```bash
docker compose exec app python -m manage reindex         # only articles without vectors
docker compose exec app python -m manage reindex --all   # rebuild every article
```

The command needs the embedding model available in the image; with
`SEMANTIC_SEARCH=false` it stops with a message and changes nothing.

## Change a password

Sign in as chief and use Settings, or run:

```bash
docker compose exec app python -m manage set-password chief    # or: fellow
```

Everyone signed in with the old password is signed out. The command for `chief` always
gets you back in, whatever happened to people's own logins.

## Back up

The easy way: a chief opens **Settings, Download backup**, enters the password again,
and the browser saves one file with everything. Do it now and then, and before every
update, and keep the file on another device. The app shows when the last one was
downloaded. It makes no backups by itself.

- The file is made while it is sent, so nothing stays on the server. Only a copy of the
  database is there for the duration of the download.
- Only a download that is complete can be restored. If the browser reports a failure, try again.
- Safari may unpack the file by itself and leave a `.tar`, which cannot be restored. Turn
  off "Open safe files after downloading" in its settings first.

> [!IMPORTANT]
> **Store backups somewhere private.** The file is not encrypted. It holds all the data and
> everybody's passwords in scrambled (hashed) form, so that everyone can sign in as before
> after a restore. If one is lost, see [Security](SECURITY.md#what-it-does-not-do).

A backup contains the database, the PDFs and the files of the Documents page. Files
still waiting for the chief's decision after a patient-information warning are left out.
The session key is not included, so that a lost backup cannot be used to sign in. The
AI Assist key is not included either: after a restore on a new server, enter it again.

### On the server

```bash
docker compose exec -T app python -m manage backup
```

This is safe while people use the app. It prints the name of a new file in
`/data/backups`, readable by the app only, with the same contents. These files stay until
you delete them, and each is about as large as all your data.

A backup on the same disk does not survive losing the disk. Copy them off the
server regularly:

```bash
docker compose cp app:/data/backups ./housestaff-hub-backups
```

Backups are **not encrypted**. Store them where only the people who run the app can
read them.

If you want daily backups and have the disk space for 30 of them, add this to
`crontab -e` with your own folder:

```cron
15 2 * * * cd /srv/housestaff-hub && docker compose exec -T app python -m manage backup >/dev/null
45 2 * * * cd /srv/housestaff-hub && docker compose exec -T app find /data/backups -name 'housestaff-hub-backup-*.tar.gz' -mtime +30 -delete
```

## Restore

This replaces all current data. On a new server, start the app first
(`docker compose up -d`); there is no need to complete the setup page.

A file from **Download backup** and one made on the server work the same way. Copy a
downloaded file to the server first, for example with
`scp housestaff-hub-backup-DATE.tar.gz YOUR-SERVER:`, and put its path in the second line:

```bash
docker compose stop app
docker compose run --rm -T app python -m manage restore - < /path/to/housestaff-hub-backup-DATE.tar.gz
docker compose up -d
```

- The archive is checked completely first. If it is damaged or contains anything
  unexpected, nothing is changed.
- The data it replaces is moved to `/data/pre-restore-...`. Delete that folder once
  all is well.
- Everyone has to sign in again.
- Passwords go back to those in use when the backup was made. If one was changed
  because it leaked, change it again now.
- Restore into the version that made the backup, or a newer one. An older version cannot
  use it.
- People's own logins go back too: check for any that were removed or switched off
  since. One-time codes from the backup no longer work; make new ones.

Try a restore on another machine once, before you need it.

## Try it with demo data

**Demo Mode** in the app is the easy way. To see the app as a trainee too, put the same
fictional data into an empty trial install:

```bash
docker compose exec app python -m manage seed-demo
```

To remove the trial **and all its data**: `docker compose down --volumes`.
