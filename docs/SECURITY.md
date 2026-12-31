# Security

Housestaff Hub is meant to face the internet while holding staff names, schedules
and unpublished project notes. It must not hold
[patient information](#patient-information).

## Patient information

This app is not built or approved for protected health information (PHI). The rule
is simple: nothing about a patient goes in, not even "de-identified" case details
in a note. There is no case log or procedure log, on purpose.

As a safety net, the server refuses text that contains:

- anywhere: Social Security numbers, "MRN" or "medical record" with digits, a
  patient, chart or account number, "DOB" with a date, and labels such as
  "patient name:"
- in notes, projects, tasks, events, announcements, requests, CSV files and upload
  file names, also: phone numbers, bare 7 to 10 digit numbers, a patient's age
  ("54 yo M", "54 yo GI bleed"), full dates before 2000, bed numbers, and "pt Smith"

**The check has limits.** It matches patterns, so it misses a plain name, an
unusual format, or a story that identifies someone without any number. In PDFs it
reads all text, also hidden layers, comments, form fields and properties. It refuses
password-protected PDFs, PDFs with attached files (other than the print settings some
publishers leave in), and pages that are only a scan, but it cannot read text
inside a figure. It can also refuse harmless text.

**On the Documents page the check warns instead of refusing.** The chief confirms that
a file has no protected information, then the app searches its name and text for the
first group above (phone numbers are fine). If it finds something, the file stays
hidden until the chief chooses "Cancel" or "Upload anyway"; the change log keeps both
the confirmation and the choice.

| | |
| --- | --- |
| Text is searched | PDF, Word, Excel, PowerPoint (`.docx`, `.xlsx`, `.pptx`), OpenDocument, RTF, HTML, CSV, text files |
| Searched only roughly | old Office files (`.doc`, `.xls`, `.ppt`) |
| Cannot be checked | pictures, scans, anything inside an archive, files with a password, video, other types |

A file that could not be checked, or only partly, is uploaded and marked "Not checked"
or "Partly checked" for the chief.

If patient information gets in, deleting the item is not enough: the change log
and backups still hold it. Follow
[Erase something completely](#erase-something-completely) and tell
your privacy office.

## What protects it

- **Sign-in for everything.** Every API route needs a session except sign-in and
  sign-out, first-run setup with its list of specialties, one-time codes and the calendar
  feed. The web page itself and `/health` are public and contain no data. Fellows can
  change only what `api/services/access_policy.py` lists; settings and the change log are for the chief alone. On a conference, two
  switches decide whether they may edit topic and materials, and whether they may
  schedule presenters and dates. Shifts in a month that
  is not published are left out of everything a fellow or the calendar feed can read.
- **Own logins** are optional, beside the two shared ones. The chief creates one and
  hands over a code that works once, for 7 days; only its hash is stored. The person
  chooses the password. A trainee with an own login can file, cancel and edit only
  their own requests, swaps, rather-not dates and the conference sessions they
  present, and the change log shows their name. Resetting, switching off or removing
  a login, or making the person inactive, ends its sessions at once.
- **Nobody can lock everybody out:** the shared chief login cannot be switched off,
  and `manage set-password chief` on the server resets its password.
- **Passwords** are stored only as salted Argon2id hashes: 64 MiB of memory, 3 passes, 1
  lane. That is above OWASP's minimum (19 MiB, 2 passes) and uses the memory and passes
  RFC 9106 recommends where memory is short. Nobody can read a password back, and each
  guess at a stolen hash is slow and costly. The server works on two at a time, 128 MB in
  all, so a flood of sign-ins cannot use up its memory. The others wait in line without
  slowing down the rest of the app, and strangers do not hold up visitors whose address
  signed in before. Hashes from earlier versions
  (scrypt) are replaced when that person next signs in.
- **Password rules:** there are no defaults. Passwords are chosen on the setup page of a
  new install (or given in the environment), and must have 12 or more characters and
  differ between the two roles. Easy ones are refused everywhere a password is set:
  common words, the names of the app, the program or the person, keys next to each other,
  repeats and plain numbers.
- **First-run setup** is open to whoever reaches a new install first, but only for an
  hour after the app starts, and never once passwords exist. Set it up as soon as
  you start it. If someone else got there first, the setup page is gone and you
  cannot sign in: delete the data (`docker compose down --volumes`) and start again.
- **Sessions** last 12 hours (chief) or 7 days (fellow), in a cookie that scripts
  cannot read. Over HTTPS it is sent over HTTPS only. Changing a password ends its
  sessions.
- **Guessing is throttled:** 10 failures per address in 5 minutes, 100 in total in
  10 minutes, for shared passwords, own logins and one-time codes together.
  Addresses that signed in before are counted apart, so a flood of wrong passwords
  from elsewhere does not lock them out. An own password can be changed 10 times an
  hour, because the refusal of a shared password would confirm a guess. This is
  counted in memory, so the app runs as one process, and a restart forgets it.
- **One login cannot use up the server:** fellows' changes are limited to 300 a
  minute and 30 uploads per 10 minutes, for each own login and, behind the shared
  one, for each address. Texts are limited to 20,000 characters, and uploads in size
  and in total to what the chief set in Settings. Where a conference lets fellows
  schedule, they can add 20 dates at a time, up to 1,000 in all. With under 500 MB of
  free disk, only the chief can make changes and nobody can upload.
- **Browser rules:** a strict content security policy, no framing, no third-party
  requests, and a required header on every change (against cross-site requests).
- **Uploads** are size-limited, stored under random names and served to signed-in users
  only. A separate process with its own memory and time limits, and without the app's
  secrets, reads them. The library takes only PDFs; one that never becomes part of an
  article is deleted after a day.
- **Documents** can be of any type. Only a chief can upload them, unless the chief lets
  trainees do so too (see below). They are always
  sent as a download of unknown type, so a web page or script among them never runs
  inside the app. Only PDFs can be shown in the browser. A file the
  patient-information check has flagged is invisible to everyone but chiefs and cannot
  be downloaded by anybody until a chief decides; without a decision it is deleted
  after a day. The warning, the change log and the server never repeat what was found.
- **Uploads by trainees** to Documents are off until a chief switches them on in Settings,
  Documents. Trainees can then add files, but not make folders, rename, move or delete.
  They cannot override a warning: a flagged file waits up to 14 days for a chief, and
  other trainees cannot tell that it exists. All trainees together can use half of the
  total storage, 5,000 files and 20 places for flagged files. The chief sees who uploaded
  a file, behind the shared login only that it was a trainee.
- **The AI Assist key** can be entered by a chief and is never shown again. It is kept
  in `ai_key.json` in the data folder, readable by the app only, and is not in the
  database, backups, change log or error messages. The file names the address the key
  was entered for, and it is sent nowhere else: another provider or address needs the
  key again, and redirects are not followed.
- **AI requests** all go through `api/services/ai_client.py`: http and https only, never
  to link-local or cloud-metadata addresses, with limits on time and size. A chief can
  point them at a server on your own network on purpose, so whoever has the chief
  password can find out which addresses and ports there answer. Trainees can ask for 10
  summaries in ten minutes, and 100 a day together; a chief can switch that off. Their
  changes to articles can cause 200 requests for labels a day; after that, keywords are used.
- **Demo Mode** has a database and folders of its own, in `demo/` in the data folder.
  Which of the two a session sees is part of its signed cookie, counts for chiefs only,
  and is decided once per request before anything is read. Signing in, sessions and the
  calendar feed always use the real data. Accounts, passwords, the calendar feed, AI
  settings and requests, and upload limits cannot be changed or used in the demo. A demo
  is deleted on exit, and otherwise within about a day or at the next start. It is not in
  backups.
- **Download backup** hands a chief the whole database, so it asks for the password again;
  wrong ones count like failed sign-ins and are in the change log, as is every download.
  The address of the file works once, for a minute, and only for the login that asked. One
  download runs at a time. The archive is never stored; the copy of the database it needs
  is deleted when the download ends, breaks off or stands still, and at the next start
  after a crash. It is refused in Demo Mode.
- **Container:** it starts as root only to give the data folder to an unprivileged
  user, then runs the app as that user, which cannot change the app's own files. It only
  does this to a folder that is empty or already holds this app's data.
- **Visitor addresses** are taken from a proxy only when it connects from a private
  address. Someone already on your network could forge one to get round the
  per-address limit; the limit on total failures still applies.
- **Change log:** changes, sign-ins and failed sign-ins are recorded with the role.
  The log is served to the chief alone, and secret-named fields — password hashes,
  feed-token hashes, secret keys — are stripped from what is recorded and served.

## What it does not do

- **Plain `http://` is not encrypted.** The default setup on port 8480 is for a
  trusted network. On the internet, put your own HTTPS proxy or tunnel in front.
- **A shared login identifies nobody.** The change log shows "fellow", not who. Change
  the shared password when someone leaves, also when they had an own login: they may
  know it. As long as the shared fellow login is on, whoever knows its password can
  act for every fellow, own logins or not. The chief can switch it off.
- No two-factor sign-in. For a stricter setup, put the site behind a VPN.
- **Data and backups are not encrypted** by the app. Use disk encryption, and store
  backups somewhere private. A backup, also one from "Download backup", holds all the data
  and the hashed passwords, shared and own, so that nobody needs a new login or password
  after a restore. Whoever has the file can read the data and try guesses at the hashes;
  strong passwords are what stops that. The key that signs sessions is not in it. If one is
  lost, change both shared passwords, have people with an own login change theirs, and
  create a new calendar feed link.
- **Signing out only clears the browser's cookie.** A stolen cookie works until it
  expires. Changing the password ends it at once.
- **Projects and the library belong to everyone.** An own login does not limit who may
  change them.
- **Someone with the fellow password can do damage** within the limits above: change
  articles, delete projects, cancel requests. The change log shows what changed;
  recover from it or from a backup.
- **Every fellow sees every request**, including time off marked "sick" and its note,
  and every rather-not date. The reason and note of a covered shift are for the chief
  only.
- Anyone in charge of the server can read everything.
- The calendar feed link works without signing in and shows names, shifts and event
  titles. Treat it like a password; Settings can revoke it.
- The patient-information check is a pattern match, not a guarantee. It cannot read
  pictures, scans, archives or files with a password.
- **Files are not scanned for viruses.** Whoever downloads a document opens it on their
  own computer. Upload only files you trust.

## What leaves the server

| To | What | When |
| --- | --- | --- |
| Crossref | The DOI | Someone looks up a DOI |
| The AI provider the chief chose | Article title and abstract, and your label names | AI Assist is on, and an article is added or its title or abstract changes |
| The same | Article title, with the abstract or the text of its PDF, and the chief's extra instructions | AI Assist is on, and somebody asks for a summary |
| Whoever has the calendar feed link | Names, shifts, conference titles, times and places | The chief has created the link |

AI Assist is off until it is set up. What a provider does with the text is up to its
terms: on free plans it may be used to improve products or train models. Text with
patient identifiers is not sent, as far as the pattern check can tell.

Concept search runs on the server; its model is part of the image.

## Erase something completely

Deleting an article takes its PDF with it (unless another article still
points at the same file), removes its concept-search rows and AI summaries, and keeps only the
id and title in the change log — the abstract is replaced with `[redacted]` in
every entry for that article. Other items' text still stays in the change log,
and backups keep everything. To erase an item completely:

1. Delete the item in the app. For an article this also removes its uploaded
   PDF and vectors; the change log keeps the id and title only. For a document it
   removes the file; the change log keeps its name and folder.
2. Find its change log entries. Search for one or two words without quotation marks,
   and again for each other text it had. The first column is the ID of the entry; for
   an article with a PDF, the last one may still contain the file name:

   ```bash
   docker compose exec --user app app python -m sqlite3 /data/app.db \
     "SELECT id, entity, action, entity_id, before, after FROM audit_log WHERE coalesce(before,'') || coalesce(after,'') LIKE '%some words from it%'"
   ```

3. Remove every entry found, by the ID in the first column, then the traces in the
   database file. An entry about several items added at once goes as a whole:

   ```bash
   docker compose exec --user app app python -m sqlite3 /data/app.db "DELETE FROM audit_log WHERE id = 'THE-ID'"
   docker compose exec --user app app python -m sqlite3 /data/app.db "VACUUM"
   ```

4. Look in the places that keep a copy of conference text. `presentations` and
   `events` are the tables of the first version. An upgrade copied them and left them
   as they were; the app no longer uses them, so deleting something in the app does
   not remove it there. `conference_pushes` keeps the note and links of a session
   that a "push back" filled:

   ```bash
   docker compose exec --user app app python -m sqlite3 /data/app.db \
     "SELECT 'events', id, title, location, note FROM events WHERE coalesce(title,'') || coalesce(location,'') || coalesce(note,'') LIKE '%some words from it%'"
   docker compose exec --user app app python -m sqlite3 /data/app.db \
     "SELECT 'presentations', id, fellow_name, date FROM presentations WHERE fellow_name LIKE '%some words from it%'"
   docker compose exec --user app app python -m sqlite3 /data/app.db \
     "SELECT 'conference_pushes', id, snapshot_json FROM conference_pushes WHERE snapshot_json LIKE '%some words from it%'"
   ```

   Remove what you find, by the ID in the second column, then compact the file again:

   ```bash
   docker compose exec --user app app python -m sqlite3 /data/app.db "DELETE FROM events WHERE id = 'THE-ID'"
   docker compose exec --user app app python -m sqlite3 /data/app.db "DELETE FROM presentations WHERE id = 'THE-ID'"
   docker compose exec --user app app python -m sqlite3 /data/app.db "DELETE FROM conference_pushes WHERE id = 'THE-ID'"
   docker compose exec --user app app python -m sqlite3 /data/app.db "VACUUM"
   ```

5. Remove the PDF, if one is left — deleting an article only removes its file
   when no other article references it, so check for leftovers:

   ```bash
   docker compose exec --user app app rm /data/uploads/FILE-NAME.pdf
   ```

6. Delete every backup and `pre-restore-...` folder made since it was entered,
   including copies elsewhere, and make a new backup.

If it was patient information, tell your privacy office first; they may need the
record of what happened. With AI Assist on, an article's title and abstract, and the
text of its PDF if somebody asked for a summary, were also sent to the AI provider.

## Known findings

Checked on 2026-12-31: `npm audit` reports nothing, and the [OSV](https://osv.dev) database
lists one finding for the packages in `api/requirements.lock`.

- `pillow` 13.0.0, CVE-2026-137940: a crash in `ImageMath` with a crafted TIFF, with no
  fixed version listed yet. `fastembed` installs Pillow, but the app never opens an image
  with it and never calls `ImageMath`. Update when a fix is released.
- `pypdfium2` 5.16.1 contains a C++ library (PDFium, from Chromium) that `pip-audit` does not
  check. That is one reason why PDFs are read in a separate, limited process. Keep it updated.

## Report a problem

**In your own install,** such as patient information or a lost password: tell the person who
runs your server, privately.

**In the software:** do not describe a security problem in a public issue. On GitHub, open the
repository's **Security** tab and choose **Report a vulnerability**. If that is not offered,
open an issue that only asks for a private contact.

Never include patient information.
