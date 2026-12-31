# Features

The [README](../README.md) has the short version.

## Schedule

- **Home:** who is on call today and next weekend, your next shifts, the next two weeks of
  conferences and deadlines, today's rotations, announcements, project target dates and
  pending requests.
- **Call & Weekends:** monthly calendar, weighted shift types, US holidays, CSV import and
  export, and an optional backup person for each week. Fellows see nothing of a draft month
  until the chief publishes it.
- **Auto-fill:** proposes a balanced schedule and gives a reason for every shift. The chief
  reviews it before anything is saved, and can undo it afterwards.
- **Call rules:** nothing is preset. In Settings the chief chooses which rotations are
  exempt from weekday or weekend call, which clinics block call on their day, and whether
  missed call is made up later.
- **Groups and shift limits:** for large programs, a shift type can need several people a
  day and be limited to training levels or groups.
- **Equity:** points against each person's fair share, exempt days, weekends, who worked
  each holiday in past years, and scheduling warnings. The warnings are planning aids, not
  duty-hour compliance.
- **Paybacks:** when somebody covers a shift, the app records who owes whom. The chief
  repays it with one of the coverer's later shifts.
- **Rotations:** upload the schedule as a CSV and see each day's morning and afternoon
  assignments. The upload screen explains the format and has an example to fill in.
- **Requests:** time off, shift swaps, shifts to give away, and dates a fellow would rather
  not be on call. The chief decides on time off and swaps, and is warned about a swap that
  gives back-to-back days, call more often than every third day, or consecutive weekends.
- **Calendar feed:** an optional private link that shows the schedule in a calendar app.

## Conferences

Start from journal club, M&M, radiology, pathology, grand rounds, board review, research
meetings, didactics, or a blank one. Each series keeps its own rhythm: every 1 to 12 weeks,
monthly, or dates picked by hand. A session can be moved, cancelled or pushed back. The
chief gets presenter suggestions and can type in guest speakers. Materials are links to
slides, not uploads.

## Library and AI Assist

- **Library:** add articles by PDF, DOI or hand, with labels and a reading list. Search by
  keyword or by concept; the search model runs on your server.
- **Labels:** 145 starter sets, one for every ACGME specialty and subspecialty. The chief can
  remove the labels you do not need.
- **AI Assist** (off at first): labels new articles and writes short summaries of an abstract
  or a whole article. The chief picks the provider in Settings, which explains each one step
  by step: OpenRouter with free models, Gemini, Groq, OpenAI, Anthropic, Mistral, another
  service with an OpenAI-compatible interface, or a
  [model on your own computer](DEPLOY.md#ai-assist).

## Documents

![Documents: shared folders for policies, schedules and teaching files](images/documents.png)

A shared drive with folders for rotation schedules, expectations, policies and other files.
The chief uploads; everyone else browses, looks at PDFs and downloads. In Settings the chief
can let trainees upload too. Each file is
[checked for patient identifiers](SECURITY.md#patient-information), and a trainee's flagged
file waits for the chief.

## Projects and announcements

A board for case reports, studies and QI work, with tasks, contributors, IRB status and
target dates. Announcements and useful links have their own page.

## People and logins

There are two shared passwords:

- **Chief** can change everything.
- **Fellow** can view the schedule, add articles, work on projects and make requests. For
  each conference the chief decides whether trainees may fill in topics and materials, and
  whether they may set dates and presenters.

The app says "resident" or "trainee" instead of "fellow" if you choose that word in Settings.

**Own logins** are optional. The chief hands out a one-time code and the person chooses a
password. A trainee with an own login acts only for themselves, and the change log shows
their name.

People can be added in bulk. Training levels go up by themselves at the start of each
academic year; the chief sets the month in Settings.

## For the chief

- **Demo Mode:** the button at the bottom of the sidebar opens the app with made-up people,
  schedules and files. The real data is neither shown nor changed, and everybody else keeps
  the real app. **Exit demo** leaves nothing behind. Settings can hide the button.
- **Change log:** what changed, who or which role did it, and the exact fields that differ.
- **Download backup:** [everything as one file](DEPLOY.md#back-up); no copy stays on the server.
  It is not encrypted and holds all the data and the scrambled passwords, so store it
  somewhere private.
