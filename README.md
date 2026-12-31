# ZKTeco Access Gateway

A Dockerized gateway designed to bridge ZKTeco C3 and C4 Access Controllers to modern integrations (like Home Assistant) over MQTT, featuring a beautiful real-time Web UI.

The Web UI is a full replacement for the ZKAccess 3.5 desktop software: live activity with filters, people and cards with validity dates, a schedule for each person at each door, door settings (how people get in, lock timing, sensors, passwords), holidays, first-card rules, multi-card groups and automatic actions, controller settings (network, watchdog, daylight saving, anti-passback, interlock) and network device discovery. It has a light and a dark theme and works on a phone. Every capability is declared once as a `ReadCommand`/`WriteCommand` in `backend/wine_script/zk_commands/` and automatically gains a REST endpoint and (where applicable) an MQTT command topic.

## Screenshots

![Overview: door states and latest activity](docs/dashboard.png)
![People: a schedule for each door](docs/users.png)
![Doors: settings of one door, dark theme](docs/doors.png)

## Working Principles

ZKTeco C3 and C4 devices use a proprietary Windows "PULL SDK" (`pl*.dll`). This application circumvents compatibility issues, allowing deployment straight to an ARM64 system like a Raspberry Pi:

1. **Dual-Environment Docker**: The Dockerfile builds `linux/amd64` images that run via QEMU cross-platform emulation on ARM. 
2. **Native API**: A lightning-fast Python FastAPI application manages your device state, SQLite cache, and MQTT publishing.
3. **Wine Bridge**: When the device needs to sync, the API spins up a short-lived Wine subprocess. This strictly executes the Windows PULL SDK via `pyzkaccess`, preventing Wine-related long-running memory leaks.

## How to Run

The simplest way is using Docker Compose. Ensure your Pi or server has Docker installed.

1. Create a `.env` file next to `docker-compose.yml`:
```bash
TZ=Europe/Vilnius        # required: your time zone, "Set clock" copies this clock to the controller
WEB_USER=admin           # optional: set both to require a login
WEB_PASSWORD=change-me
```
2. **Configuration**: Edit your `docker-compose.yml` to specify your `ZKT_CONNSTR` (e.g. `protocol=TCP,ipaddress=192.168.1.5,port=4370,timeout=4000,passwd=`) and your MQTT Broker credentials using mapping variables.
3. Build and start the infrastructure:
```bash
docker compose up --build -d
```
4. Access the Control Panel via **http://your-ip:8000** completely through your browser!

### Login

With `WEB_USER` and `WEB_PASSWORD` set, the browser shows a login screen and every API call needs the session cookie. Without them **anyone on your network can open the doors**. The gateway itself speaks plain HTTP; put it behind an HTTPS reverse proxy if the network is not trusted.

Scripts log in the same way and keep the cookie:
```bash
curl -c jar -H 'Content-Type: application/json' -d '{"username":"admin","password":"change-me"}' http://your-ip:8000/api/login
curl -b jar -X POST http://your-ip:8000/api/relays/1/trigger
```
A session lasts 7 days and ends when the gateway restarts.

### Schedules and door access

A schedule is a weekly timetable, such as "Work hours" (Mon–Fri 07:00–18:00). Create it once under **Schedules**, then pick it under **People → Door access** for each door a person may open. One schedule can be used by many people. The controller calls schedules "time zones" and stores up to 50.

Changes are collected in a bar at the bottom of the page and reach the controller when you press **Save to controller**. Names of people, doors and schedules are kept on the gateway, because the controller has no place for them.

### Network search

"Find controllers" (on the Controller page) uses a broadcast, which does not leave Docker's default network. Add `network_mode: host` to the service (Linux only) if you need it.

### Images and versions

CI publishes `valentas/zkt-access-gateway` to Docker Hub (`linux/amd64`), see `.github/workflows/docker.yml`:

* every push to `main` publishes a version named after its build time, `yyyy.mm.dd.hhmm` in UTC (for example `2026.12.31.0945`);
* the same image is also tagged `latest` and `sha-<commit>`.

## How to Develop

The project enforces strict separation of concerns for development ease:

### Frontend
Situated in `/frontend`, plain JavaScript and CSS built with Vite.
* Run `npm install` followed by `npm run dev` to work on the user interface.
* `npm test` checks the schedule and door access logic in `src/model.js`.

### Backend
Situated in `/backend`. Uses `uv` for dependency management.
* Edit `main.py` for API Endpoints.
* Edit `mqtt_manager.py` to change Home Assistant discovery payloads.
* Add a new `ReadCommand`/`WriteCommand` subclass in `/backend/wine_script/zk_commands/` to expose new functionality. The HTTP route and MQTT command topic are generated automatically from the class metadata declared there.
* Run the test suite with `uv sync && uv run pytest`, or in the exact production environment with Docker: `docker build --target test -t zkt-access-gateway:test . && docker run --rm zkt-access-gateway:test`. CI runs the Docker-suite plus the frontend build on every push/PR; the image publish workflow re-runs it as a gate before pushing.
