# ZKTeco Access Gateway

Manage ZKTeco C3 door controllers from a web page and Home Assistant, without Windows and without ZKAccess 3.5. It runs as one Docker container on your own network.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/overview-dark.png">
  <img src="docs/overview-light.png" alt="Overview page: four doors with an Unlock button, a chart of door openings and the latest activity">
</picture>

**What do you need?**

| I want to… | Go to |
|---|---|
| install it | [Quick start](#quick-start) |
| fix something that does not work | [Troubleshooting](#troubleshooting) |
| look up a setting | [Settings](#settings) |
| decide who may open which door, and when | [Give people access](#give-people-access) |
| see and open doors in Home Assistant | [Home Assistant and MQTT](#home-assistant-and-mqtt) |
| open a door from a script | [REST API](#rest-api) |
| update, or move to another machine | [Update and back up](#update-and-back-up) |
| change the code | [Develop](#develop) |

## Does it fit?

- **Controllers:** C3-100, C3-200 and C3-400 with a network connection. Tested on a real C3-100. C4 models are untested.
- **It does:** people and cards, a schedule for each person at each door, door settings, holidays, first-card and multi-card rules, activity log, unlocking, controller settings.
- **It does not:** enrol fingerprints or export data.
- **Several controllers:** run one gateway for each. Repeat the [Quick start](#quick-start) in a second folder with another name, and before you start it, in its `docker-compose.yml` change `container_name` and the first port, for example `"8001:8000"`.
- **Speed:** new activity appears within about a minute. [`ZK_SYNC_INTERVAL`](#settings) makes it faster.

## Quick start

You need a machine with [Docker Compose](https://docs.docker.com/compose/install/) and the IP address of your controller. The ready image is [`valentas/zkt-access-gateway`](https://hub.docker.com/r/valentas/zkt-access-gateway), about 1.2 GB.

1. Make a folder and download the two files you need:
   ```bash
   mkdir zkt-gateway && cd zkt-gateway &&
   curl -fO https://raw.githubusercontent.com/vbartusevicius/zkt-access-gateway/main/docker-compose.yml &&
   curl -fo .env https://raw.githubusercontent.com/vbartusevicius/zkt-access-gateway/main/.env.example
   ```
2. Open `.env` in an editor and set these three:

   | Setting | Set it to |
   |---|---|
   | `ZKT_CONNSTR` | Replace the example `ipaddress` with the address of your controller |
   | `TZ` | Your time zone, e.g. `Europe/Vilnius` |
   | `WEB_PASSWORD` | A password for the web page |

3. **Only on ARM, such as a Raspberry Pi:** turn on emulation, the image is made for Intel and AMD.
   ```bash
   docker run --privileged --rm tonistiigi/binfmt --install amd64
   ```
4. Start it. The first start downloads the image:
   ```bash
   docker compose up -d
   ```
5. Open `http://<address of this machine>:8000` and sign in as `admin` with your password.

It works when the page shows **Controller online** at the bottom left, usually within a minute. If it does not, see [Troubleshooting](#troubleshooting).

> [!WARNING]
> **Keep the login on, and protect your MQTT broker.** Without `WEB_USER` and `WEB_PASSWORD`, anyone who can reach port 8000 can open your doors. The login does not cover MQTT: anyone who can publish to your broker can open them too, so require a password there. The page uses plain HTTP. Do not open it to the internet; use a VPN or an HTTPS reverse proxy.

## Give people access

A **schedule** is a weekly timetable, such as "Work hours", Monday to Friday 07:00–18:00. You create it once and pick it for any number of people. (The controller and its manual call it a "time zone", and it holds up to 50.)

1. **Schedules → Add schedule**: give it a name and set the hours.
2. **People → Add person**: enter the name and card number. If the card was just refused at a door, use **Add person with this card** on the Overview.
3. **Door access**: pick a schedule for each door this person may open.
4. **Save to controller**.

| Pick a schedule for each door | Set the hours of a schedule |
|---|---|
| ![People page with the door access of one person](docs/people.png) | ![Schedules page with the hours of each weekday](docs/schedules.png) |

> [!IMPORTANT]
> Edits to people, doors, schedules and controller settings wait until you press **Save to controller**. Everything else acts right away: **Unlock**, **Remove person**, **Delete schedule**, **Set clock**, holidays and the rule tables on the Controller page.

## Home Assistant and MQTT

Set `MQTT_BROKER` in `.env`, plus `MQTT_USER` and `MQTT_PASSWORD` if your broker needs them, then run `docker compose up -d`. If Home Assistant uses the same broker, a controller device and one device per door appear by themselves.

> [!NOTE]
> The **Unlock** button opens the door for 5 seconds. Older versions called it "Door Lock". After the update it is the same button with a new name, so your automations keep working.

- **Each door:** Door (open or closed, needs a door sensor), Last Event, Last User, Last Card, Unlock, Verify Mode, Reader, and Aux Relay if it has one.
- **The controller:** Connection Status, Reboot Controller, Sync Time, Cancel Alarm, Serial Number, IP Address.

### Topics

`<device>` is `zkt_` and the serial number in lower case, for example `zkt_abc123`. `<n>` is the door number.

| The gateway sends | Content |
|---|---|
| `zkt/<device>/availability` | `online` while the gateway is connected to the broker, retained. It says nothing about the controller, and stays `online` after a normal stop |
| `zkt/<device>/status` | Is the controller reachable? `{"status": "Online", "ip": "…", "serial_number": "…"}` or `"Offline"`, sent on every check |
| `zkt/<device>/door_<n>/contact` | `open` or `closed`, retained |
| `zkt/<device>/door_<n>/event` | `{"timestamp": "2026-12-31T22:24:00", "door_id": 1, "card_id": "7741305", "user_name": "Elif Demir", "event_type": 0, "description": "Normal Punch Open"}` |
| `zkt/<device>/door_<n>/state` | `{"verify_mode": "only_card", "reader": "Reader 1"}`, retained |

| You send any text to | What happens |
|---|---|
| `zkt/<device>/relay_<n>/set` | Unlocks door `<n>` for 5 seconds |
| `zkt/<device>/aux_<n>/set` | Turns on the extra output for 5 seconds |
| `zkt/<device>/cancel_alarm/set` | Cancels the alarm |
| `zkt/<device>/sync_time/set` | Copies the gateway's clock to the controller |
| `zkt/<device>/reboot/set` | Restarts the controller |

- **In automations, react to a new `timestamp`.** The latest event of each door is sent again on every check, by default every 60 seconds. If a door was used several times in between, only the last event is sent.
- Commands sent with the retain flag are ignored, so a door does not open again after a reconnect.

## REST API

Sign in once and keep the cookie. It lasts 7 days, or until the gateway restarts.

```bash
curl -c cookies.txt -H 'Content-Type: application/json' \
  -d '{"username": "admin", "password": "your-password"}' \
  http://localhost:8000/api/login
```

Unlock door 1 for 10 seconds (1 to 60, 5 if left out). **Never send 255: it keeps the door unlocked.**

```bash
curl -b cookies.txt -H 'Content-Type: application/json' \
  -d '{"duration": 10}' \
  http://localhost:8000/api/relays/1/trigger
```

> [!IMPORTANT]
> **Check `success` in the answer, not the HTTP status.** If the controller refuses or is offline, the status is still 200: `{"success": false, "detail": "Door 9 out of bounds"}`.

| Request | What it does |
|---|---|
| `GET /api/status` | Connection, serial number, open or closed doors |
| `GET /api/events` | Activity log. Filters: `limit` (up to 1000), `door_id`, `event_type`, `q`, `dt_from`, `dt_to` |
| `GET /api/users` | All people, **including keypad passwords** |
| `POST /api/users` | Adds or replaces a person, see below |
| `DELETE /api/users/{pin}` | Removes a person and their access |
| `POST /api/relays/{door}/trigger` | Unlocks a door |
| `POST /api/aux/{door}/trigger` | Turns on the extra output of a door |
| `GET /api/doors/params`, `GET /api/device/params` | Door and controller settings |
| `GET /api/tables/{table}` | `Timezone` (schedules), `UserAuthorize` (door access), `Holiday`, `FirstCard`, `MultiCard`, `InOutFun` |

Settings and tables come from the gateway's copy. Add `?refresh=1` to read the controller again. `/docs` on your gateway lists every route.

| To change | Send |
|---|---|
| a door setting | `POST /api/doors/{door}/param` with `{"name": "…", "value": "…"}` |
| a controller setting | `POST /api/device/param` with `{"name": "…", "value": "…"}` |
| a row in a table | `POST /api/tables/{table}` with `{"data": {…}}` |

The names of all settings and fields are in `GET /api/schemas`.

<details>
<summary><b>Add a person with the API</b></summary>

```bash
curl -b cookies.txt -H 'Content-Type: application/json' \
  -d '{"pin": "1010", "name": "Nina Berg", "card": "8834121",
       "access": [{"timezone_id": 1, "doors": 1}]}' \
  http://localhost:8000/api/users
```

- `pin` is the person number, 1 to 65534. An existing number is **replaced**: also send `card`, `password`, `group`, `start_time`, `end_time` and `super_authorize`, because values you leave out can be lost.
- `access` is the complete door access: one entry per schedule. `timezone_id` is the schedule number. `doors` is a sum: door 1 = 1, door 2 = 2, door 3 = 4, door 4 = 8, so doors 1 and 3 are 5.
- `"access": []` removes all door access. Without `access` it stays as it is.

</details>

## Settings

Put settings in `.env`, then run `docker compose up -d` to apply them. A value with `$` or `#` needs single quotes: `WEB_PASSWORD='pa$word'`.

| Setting | Default | Meaning |
|---|---|---|
| `ZKT_CONNSTR` | required | How to reach the controller, see below |
| `TZ` | required | Your [time zone](https://en.wikipedia.org/wiki/List_of_tz_database_time_zones), e.g. `Europe/Vilnius`. **Set clock** copies this clock to the controller |
| `WEB_USER`, `WEB_PASSWORD` | empty: **no login** | Login of the web page and the REST API. Set both or neither |
| `MQTT_BROKER` | empty: MQTT off | Address of the broker. Not `localhost`, that is the container itself |
| `MQTT_PORT` | `1883` | |
| `MQTT_USER`, `MQTT_PASSWORD` | empty | |
| `ZK_SYNC_INTERVAL` | `60` | Seconds between checks for new activity |
| `ZK_FULL_SYNC_INTERVAL` | `600` | Seconds between full reads of people, doors and settings |
| `ZK_BRIDGE_TIMEOUT` | `60` | Seconds before one controller command is given up |
| `ZK_RT_POLL_TIMEOUT` | `3` | Seconds one activity check waits for events |
| `ZK_EVENT_SOURCE` | `rt` | `table` reads activity from the controller's stored log instead of its live feed |

`ZKT_CONNSTR` has five parts, separated by commas:

```
protocol=TCP,ipaddress=192.168.1.201,port=4370,timeout=4000,passwd=
```

Change `ipaddress`. `passwd` is the connection password set on the controller, empty if there is none. `timeout` is in milliseconds.

## Update and back up

```bash
docker compose pull
docker compose up -d
```

**Back up the `data/` folder, and keep it private.** It holds the names of people, doors and schedules, which the controller cannot store, and also card numbers and keypad passwords in readable form. Stop the gateway while you copy, or the copy can be incomplete:

```bash
docker compose stop
cp -r data ~/zkt-gateway-backup
docker compose start
```

To move to another machine, copy the whole folder: `data/`, `.env` and `docker-compose.yml`.

- **Stay on one version:** in `docker-compose.yml`, set `image: valentas/zkt-access-gateway:<version>`. Versions are build times in UTC, `yyyy.mm.dd.hhmm`, listed on [Docker Hub](https://hub.docker.com/r/valentas/zkt-access-gateway/tags).
- **Coming from an older version?** Settings used to be in `docker-compose.yml`. Copy yours to a new `.env` file next to it. Add `TZ`, which is now required, and `WEB_USER` and `WEB_PASSWORD`, which are new: without them the page stays open to everyone. Then replace the old file: `curl -fO https://raw.githubusercontent.com/vbartusevicius/zkt-access-gateway/main/docker-compose.yml`.

## Troubleshooting

Start with the log: `docker compose logs --tail 100`

| You see | Why | What to do |
|---|---|---|
| `Set ZKT_CONNSTR in the .env file` or `Set TZ in the .env file` | `.env` is missing, is not next to `docker-compose.yml`, or lacks this line | No `.env` yet: download it as in [Quick start](#quick-start), then fill it in. Otherwise add the line, do not copy over your file |
| `Set both WEB_USER and WEB_PASSWORD, or neither` in the log, and the page does not open | Only one of them is set | Set both |
| `wine: socket : Function not implemented` | Docker 29.4.2 blocks a system call that Wine needs | Update Docker to 29.4.3 or newer |
| `exec format error` | The machine is ARM and emulation is off | Run the command from [Quick start](#quick-start) again, a reboot can turn it off |
| `Controller offline`, `Waiting for the first answer from the controller`, or `SDK error -307: Connection attempt failed` | The gateway cannot reach the controller | Check `ipaddress` in `ZKT_CONNSTR`. From this machine, test `nc -vz <address> 4370` |
| `SDK error -14` in the log | The controller has a connection password, and yours is wrong or missing | Set `passwd=` in `ZKT_CONNSTR` |
| `Connection to ZK device timed out` or `No answer in time` | One command took longer than `ZK_BRIDGE_TIMEOUT` | On a slow machine, such as a Pi, try `180` |
| `Home Assistant (MQTT)`: `Not connected` on the Controller page | The broker setting is empty or wrong, or the controller never answered: MQTT starts after the first good answer | Get **Controller online** first, then check the `MQTT_` settings |
| `No sensor data` at a door | The door has no sensor, or the controller is not told about it | **Doors → Special → Door sensor** |
| A swipe does not show up | Activity is checked every 60 seconds | Wait, or lower `ZK_SYNC_INTERVAL` |
| `Wrong username or password`, but it is right | Docker Compose replaced a `$` in it | Put the password in single quotes in `.env`, then `docker compose up -d` |
| `Login required` in a script | The session ended, or the gateway restarted | Sign in again |
| You forgot the web password | It is in `.env` | Change `WEB_PASSWORD` in `.env`, then `docker compose up -d` |

### Network search

**Find controllers** on the Controller page says `No controller answered`, because Docker's network does not pass on the search. You do not need it if you know the address. To use it on Linux, add `network_mode: host` to the service in `docker-compose.yml` and remove its `ports:` block.

### Still stuck?

[Open an issue](https://github.com/vbartusevicius/zkt-access-gateway/issues) with the controller model and the log. Remove card numbers, names and passwords from the log first.

## How it works

ZKTeco controllers only talk through a Windows library, the PULL SDK. The gateway runs that library in Wine, inside a Linux container:

```mermaid
flowchart LR
    B[Browser] --> G
    H[Home Assistant] <-->|MQTT| G
    G[Gateway<br>FastAPI + SQLite] -->|one short process<br>per command| W[Wine<br>PULL SDK]
    W <-->|TCP 4370| C[C3 controller]
```

Commands run one at a time and take a few seconds each. Pages stay fast because the gateway answers from its own database and asks the controller only when it must.

## Develop

Read [AGENTS.md](AGENTS.md) first. It has the rules that keep the Wine part working, for people as well as coding agents.

| Folder | Content |
|---|---|
| `backend/main.py` | Web server, sync jobs, routes that read the gateway's own database |
| `backend/wine_script/zk_commands/` | Every controller command. This code runs inside Wine with Python 3.8 |
| `backend/mqtt_manager.py` | MQTT and Home Assistant discovery |
| `frontend/src/` | Web page in plain JavaScript, one file per page in `views/` |
| `tests/`, `frontend/test/` | Tests. They need no controller |

**Add a controller command:** write a `ReadCommand` or `WriteCommand` class in `backend/wine_script/zk_commands/`. Its REST route and MQTT topic are generated from it. Do not add them by hand.

**Run your changes** from a clone of this repository. The first time, also `cp .env.example .env` and fill it in:

```bash
docker build --platform linux/amd64 -t valentas/zkt-access-gateway .
docker compose up -d
```

**Work on the web page** with instant reload. A gateway must be running on port 8000 of the same machine:

```bash
cd frontend
npm ci
npm run dev
```

**Run all tests**, the same way as CI:

```bash
docker build --platform linux/amd64 --target test -t zkt-access-gateway:test .
docker run --rm zkt-access-gateway:test
(cd frontend && npm ci && npm test && npm run build)
```

Every push to `main` publishes a new image to Docker Hub.

## License

[MIT](LICENSE)
