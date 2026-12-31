# Install and update

You need a computer or server with [Docker](https://docs.docker.com/get-docker/), including
Docker Compose. If you manage Docker with Portainer, see [Portainer](#portainer) at the end.
Choose one way and stay with it.

It was tested on Linux with a 64-bit Intel or AMD processor. ARM computers, such as a
Raspberry Pi or a Mac with Apple silicon, have not been tested.

## Install

1. Get the files, with Git:

   ```bash
   git clone https://github.com/Zpbfinglstn/housestaff-hub.git
   cd housestaff-hub
   ```

   Without Git, use **Code → Download ZIP** on the GitHub page, unzip it, and open a
   terminal in the folder that holds `docker-compose.yml`.

2. Start the app:

   ```bash
   docker compose up -d
   ```

The first start builds the app, which takes a few minutes. There is nothing to edit first.
If Linux says **permission denied**, put `sudo` in front of the command.

## First visit

Open `http://YOUR-SERVER:8480` (on the same computer, <http://localhost:8480>). Choose what
your trainees are called, the chief and trainee passwords, your time zone and your
specialty, which adds a set of article labels. You can change these later in Settings, and
the labels in the Library.

Passwords need at least 12 characters, and easy ones are refused. Four random words work
well.

The setup page is offered only during the first hour after the app starts, so that a
stranger cannot claim an unfinished install. If you miss it, run `docker compose restart`
and reload the page.

## Choose the data folder

By default Docker keeps the data in a volume named `housestaff-hub_data`. To use a folder
on the server instead, open `docker-compose.yml`, replace `data:/data` with the folder's
full path and delete the `volumes:` block at the bottom:

```yaml
    volumes:
      - /docker/housestaff-hub:/data
```

The folder must be empty, or already be this app's data folder. The app sets the
ownership itself (user and group 10001) and will not start if it finds other files.

Decide this before you enter data. Changing it later does not move anything:
[back up](DEPLOY.md#back-up) first and [restore](DEPLOY.md#restore) afterwards.

## Another port

If 8480 is taken, change the first number in `"8480:8000"` in `docker-compose.yml` and run
`docker compose up -d` again.

## Put it on the internet

Finish the first visit on your own network. Then point your reverse proxy or tunnel
(Nginx Proxy Manager, Cloudflare Tunnel, Traefik, Caddy, a NAS's built-in proxy) at
`http://YOUR-SERVER:8480` and let it handle HTTPS. Nothing in the app needs to change.

- **Do not open port 8480 to the internet.** Over plain `http://`, passwords travel
  unencrypted. Ports published by Docker bypass `ufw`, so use your router's or provider's
  firewall.
- Your proxy may limit the size of uploads. See [upload limits](DEPLOY.md#upload-limits).
- With Traefik's Docker labels, replace the `network_mode: bridge` line with the network
  Traefik uses, and set the service port to 8000.

## Update

1. Sign in as chief and use **Settings → Download backup**. Without this file there is no
   [way back](#go-back-to-the-previous-version).
2. Get the new files. With a Git clone, run `git pull`. Otherwise download the ZIP again and
   copy the new files over the old ones; your data is not in that folder. If you changed
   `docker-compose.yml`, make the same change in the new one.
3. Build and start:

   ```bash
   docker compose build --pull
   docker compose up -d
   ```

`--pull` also fetches security fixes for the base images, so repeat this monthly.

Never run `docker compose down --volumes` on an install you want to keep: it deletes
the data.

**Installs from before 1.0.0:** if there is no Download backup in Settings yet, make the
backup [on the server](DEPLOY.md#on-the-server) and copy it off. If your old
`docker-compose.yml` said `name: fellowship-hub`, put that line back into the new file before
you start it. Otherwise it starts with an empty volume.

### Go back to the previous version

An older version cannot open a database that a newer one has updated. Versions before 1.0.0
also cannot read the way passwords are stored now (Argon2id), so nobody could sign in. To go
back you need the backup from before the update:

1. Put the old files back and run `docker compose build`.
2. [Restore](DEPLOY.md#restore) that backup. What was entered since the update is lost.

## Troubleshooting

| Problem | What to do |
| --- | --- |
| The build fails at once | Check that the server can reach the internet. With Portainer, see [step 1](#1-build-the-image) |
| "port is already allocated" | Choose [another port](#another-port) |
| "The data folder holds other files" | Use an [empty folder](#choose-the-data-folder) |
| The app is empty after an update | The project or stack name changed. Go back to the old name |
| "Setup has closed" | Restart the container, then reload the page |
| "too easy to guess" | Choose a password without common words, names or rows of keys, such as four random words |
| Forgot the trainee password | Sign in as chief and change it in Settings |
| Forgot the chief password | See [Change a password](DEPLOY.md#change-a-password) |
| Tonight's shift is shown as past, or Home shows tomorrow | Check the time zone in Settings |
| "almost out of disk space", "not have enough free disk space" | Delete old backups |
| "The storage for uploads is full" | Delete files, or raise the total in Settings, Storage |
| "too large for the proxy in front of this app" | Raise the [proxy's own limit](DEPLOY.md#upload-limits) |
| "Too many failed attempts" for everyone | See below |

**One person's wrong passwords lock everyone out.** Failed sign-ins are counted per visitor
address. Visitors share one limit when something hides that address: Docker Desktop,
rootless Docker, or a second proxy or CDN that yours does not trust. The lock ends after a
few minutes.

## Portainer

Everything happens in the browser. Building the image this way (step 1) follows Portainer's
documentation but has not been tested; `docker compose` has. Other stack managers work the
same way if they can build an image from a Git address.

### 1. Build the image

1. Open **Images** and press **Build a new image**.
2. Name: `housestaff-hub:latest`
3. Build method: **URL**
4. URL: `https://github.com/Zpbfinglstn/housestaff-hub.git#main`
5. Dockerfile path: `Dockerfile`
6. Press **Build the image** and wait until it is done. This takes a few minutes.

If it fails at once, check the URL, including `.git#main` at the end (without `#main`, Docker
looks for a branch called `master`), that `git` is installed on the server, and that the
server can reach github.com.

### 2. Start it

Open **Stacks → Add stack**, name it `housestaff-hub`, choose **Web editor**, paste the
text below and press **Deploy the stack**.

#### Stack text

```yaml
services:
  app:
    image: housestaff-hub:latest
    pull_policy: never
    restart: unless-stopped
    network_mode: bridge
    ports:
      - "8480:8000"
    volumes:
      - data:/data
    security_opt:
      - no-new-privileges:true

volumes:
  data:
```

This is `docker-compose.yml` without the `build:` line, because the image is already
built. "No such image" or "pull access denied" means that the image name here is not the one
you built.

Next: [first visit](#first-visit). To change the [data folder](#choose-the-data-folder) or
the [port](#another-port), edit this text and deploy the stack again.

### Update with Portainer

Download a backup first, as in [Update](#update). Then:

1. [Build the image](#1-build-the-image) again, with the same name and URL.
2. Under **Containers**, remove the app's container. Your data stays in its volume or
   folder. Do not use **Recreate**: it can keep old settings.
3. Open your stack and press **Update the stack**, with re-pulling the image turned off.

Keep the stack's name. A stack with another name starts with a new, empty volume.

**Older stacks:** if the text says `image: fellowship-hub`, change that line to
`image: housestaff-hub:latest` and leave the volume lines as they are.
