<div align="center">

<img src="docs/images/banner.jpg" alt="Housestaff Hub: call schedules, rotations and conferences for residency and fellowship programs" width="900">

**One place for your residency or fellowship program**

A free, self-hosted web app for chief residents, fellows and program coordinators.
It runs on your own server with Docker.

[![CI](https://github.com/Zpbfinglstn/housestaff-hub/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Zpbfinglstn/housestaff-hub/actions/workflows/ci.yml?query=branch%3Amain)
[![License: MIT](https://img.shields.io/badge/license-MIT-0f766e)](LICENSE)

[Quick start](#quick-start) · [Screenshots](#screenshots) · [All features](docs/FEATURES.md) · [Install guide](docs/INSTALL.md) · [Security](docs/SECURITY.md)

<img src="docs/images/home.png" alt="Home: who is on call today and this weekend, your next shifts, the next two weeks and open requests" width="900">

<sub>The Home page. All screenshots show fictional demo data.</sub>

</div>

Housestaff Hub takes the call spreadsheet, the swap requests in a group message and the
journal club list in somebody's email, and puts them on one website for the whole medical
residency or fellowship program. It works on a computer and on a phone. Every shift is
worth points, so everybody can see whether weekend call is shared fairly.

- **Chief residents and fellows** let auto-fill propose a balanced resident call schedule,
  check it, and publish it when it is ready.
- **Everyone on the schedule** sees their next shifts, asks for time off or a swap, and finds
  the article for the next journal club.
- **Program coordinators**, signed in as chief, keep rotations, conferences, policies and
  announcements where people can find them.

> [!WARNING]
> **No patient information.** Do not enter anything that could identify a patient,
> anywhere in the app. It checks for obvious identifiers but cannot catch everything.
> [What the check covers](docs/SECURITY.md#patient-information)

## See auto-fill at work

An empty month becomes a draft schedule. The chief compares everybody's points with their
fair share first; nothing is saved before **Apply**.

<div align="center">
<img src="docs/images/auto-fill.gif" alt="Recording of auto-fill: the chief opens it on an empty month, checks the proposal with each fellow's points and fair share, applies 39 shifts, and the calendar is filled as a draft" width="900">
</div>

## Features

**Schedule**

- 📅 **Call and weekends:** a monthly calendar with weighted shifts, holidays, and draft
  months that only the chief sees.
- ⚖️ **Auto-fill and equity:** a proposed schedule with a reason for every shift, and
  everybody's points next to their fair share.
- 🔁 **Rotations and requests:** the rotation schedule from a CSV file; time off, swaps, and
  dates people would rather not be on call.

**Teaching and files**

- 🎓 **Conferences:** a conference schedule for journal club, M&M, didactics and more, with
  presenters and links to materials.
- 📚 **Library:** articles with a reading list, search, and starter labels for 145
  specialties and subspecialties.
- 📁 **Documents:** shared folders for schedules and policies. The chief can let trainees
  upload too.
- ✨ **AI Assist** (optional, off at first): labels and summarizes articles.

**For the chief**

- 🧪 **Demo Mode:** try everything on made-up data without touching the real schedule.
- 💾 **Download backup:** people, schedules, articles and documents in one file, to store
  somewhere private.
- 🔑 **Logins:** one shared password for chiefs and one for trainees, or
  [a login for each person](docs/FEATURES.md#people-and-logins).

It does not track duty hours and has no procedure log.

## Screenshots

| | |
| :---: | :---: |
| ![Equity table with points against fair share](docs/images/equity.png)<br>**Equity** | ![Conference calendar for one month](docs/images/conferences.png)<br>**Conferences** |
| ![An article with two AI summaries](docs/images/ai-summary.png)<br>**Library** with AI summaries | ![Documents: shared folders for policies and schedules](docs/images/documents.png)<br>**Documents** |
| ![Home, call and conferences on a phone](docs/images/phone.png)<br>**On a phone** | ![Call calendar in the light theme](docs/images/call-light.png)<br>**Call and weekends**, in the light theme |

## Why self-hosted

- Names, schedules and documents are stored on a server you choose, in one folder.
- It is free, with no subscription and no price per person.
- Little leaves the server, and only when somebody uses it: a DOI you look up goes to
  Crossref, and the optional calendar link shows the schedule to whoever has it. If the
  chief turns on AI Assist with a cloud provider, article text goes to that provider; a
  model on your own computer avoids that.
  [The full list](docs/SECURITY.md#what-leaves-the-server)

## Quick start

You need a computer or server with [Docker](https://docs.docker.com/get-docker/).

1. Get the files. Without Git, use **Code → Download ZIP** at the top of this page, unzip it
   and open a terminal in that folder.

   ```bash
   git clone https://github.com/Zpbfinglstn/housestaff-hub.git
   cd housestaff-hub
   ```

2. Start the app. The first time takes a few minutes.

   ```bash
   docker compose up -d
   ```

3. Open `http://YOUR-SERVER:8480` within an hour (on the same computer,
   <http://localhost:8480>), and choose your passwords, time zone and specialty.

Then press **Demo Mode** at the bottom of the sidebar to look around. Updating, the data
folder and HTTPS are in the [install guide](docs/INSTALL.md).

## Documentation

| Page | What is in it |
| --- | --- |
| [Install and update](docs/INSTALL.md) | Docker Compose, data folder, HTTPS, updating, troubleshooting, Portainer |
| [Features](docs/FEATURES.md) | What each page does, and who can do what |
| [Running it](docs/DEPLOY.md) | Backup and restore, passwords, upload limits, AI Assist, settings |
| [Security](docs/SECURITY.md) | Patient information, what is protected and what is not |
| [Development](docs/DEVELOPMENT.md) | Run it from source, tests, code layout |

Questions and ideas are welcome in
[Discussions](https://github.com/Zpbfinglstn/housestaff-hub/discussions), and problems as an
[issue](https://github.com/Zpbfinglstn/housestaff-hub/issues). Both are public, so leave out
names and anything about patients.

## Portainer

Under **Images → Build a new image**, name it `housestaff-hub:latest`, choose the build
method **URL** and enter `https://github.com/Zpbfinglstn/housestaff-hub.git#main`. Then add
a stack with [this short text](docs/INSTALL.md#stack-text). The
[install guide](docs/INSTALL.md#portainer) has each step.

## License

[MIT](LICENSE). The packages it installs have open-source licenses of their own, listed in
[THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
