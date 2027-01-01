# Deployment

How Türkiye Data Gateway goes onto a server, and how it is run there. Everything
below was rehearsed on a clean Ubuntu 24.04 system.

## What the server needs

| | Minimum | Recommended |
|---|---|---|
| System | Ubuntu 22.04+ or Debian 12+ (others: install Docker first) | Ubuntu 24.04 LTS |
| CPU / memory | 1 core, 1 GB (the installer adds swap below 2 GB) | 2 cores, 4 GB |
| Disk | 5 GB free | 20 GB |
| Access | SSH as root or with `sudo` | |
| Network | Inbound 80 and 443; outbound HTTPS | |

Outbound HTTPS reaches Docker Hub, npm and PyPI for the build, and AFAD, TCMB and
İBB for the data. A domain is optional: without one, Let's Encrypt issues a
certificate for the server's public IP address.

## Installing

```bash
git clone https://github.com/zeynepsonmeez/turkiye-data-gateway.git
cd turkiye-data-gateway
sudo ./deploy/install.sh --domain gateway.example.edu.tr --email you@example.com
```

Without a domain, pass the public IP address instead (`--ip 203.0.113.7`). Without
either option the installer uses the server's own address.

The installer stops at the first problem it finds and says what to fix. It takes about
10 minutes on a 2-core server, most of it building the images. In order, it:

1. **Checks the server:** system, memory, disk, free ports, clock, and that the package
   registries and the three data sources can be reached.
2. **Chooses TLS:** a Let's Encrypt certificate for the domain or public IP. A private
   address cannot get one, so it falls back to a self-signed certificate.
3. **Installs Docker** from Docker's own apt repository, if it is missing.
4. **Writes `.env`** with random passwords (mode 600, never committed). It sets the API
   process count from the CPU count and memory.
5. **Builds and starts the stack,** waits for the database migration, then waits until
   `/health/ready` answers through nginx.
6. **Gets the certificate** through certbot's HTTP-01 challenge; nginx switches to it
   without a restart of the stack.
7. **Loads a year of TCMB exchange rates.** Earthquakes and air quality fill in on
   their own within minutes.
8. **Schedules a nightly database backup** (03:30, the newest 14 kept). It installs and
   enables cron where the server lacks it, and takes a test backup at once, so a broken
   backup shows up now rather than at 03:30.
9. **Runs `deploy/smoke.sh`:** health, the web app, every data endpoint, error format,
   security headers, the host allow-list, that cached answers carry no per-client rate
   limit headers, that a forged `X-Forwarded-For` changes nothing, the HTTP→HTTPS
   redirect, HSTS, that TLS 1.1 is refused, and that the worker and the scheduler are
   running.

### TLS modes

| `--tls` | Certificate | HSTS | Use |
|---|---|---|---|
| `letsencrypt` (default) | Let's Encrypt, for the domain or IP | yes | a server reachable from the internet |
| `selfsigned` | made on the server | no | an internal network; browsers warn once |
| `off` | none, HTTP only | no | behind another TLS proxy |

IP address certificates are short-lived (about six days). The `certbot` service
checks twice a day and renews in time. nginx checks every five minutes for a new
certificate and reloads when it finds one. HSTS is sent only with a trusted
certificate: with a self-signed one it would lock browsers out instead of protecting
them.

## Checking from outside

From any machine, including the instructor's:

```bash
./deploy/smoke.sh https://gateway.example.edu.tr
```

Then open the site, the API reference at `/docs`, and
[SSL Labs](https://www.ssllabs.com/ssltest/) for an independent TLS rating.

## How it was rehearsed

On a clean Ubuntu 24.04 system in a privileged container (Docker inside Docker), with
nothing installed beforehand. This shows the installation works from scratch, but it is not
the production server: that is verified at delivery, with `deploy/smoke.sh` and SSL Labs.
The last full run was on 1 January 2027 at commit `b337dc1`:

| Scenario | Result |
|---|---|
| First install on a bare system | Docker installed from its apt repository; stack built and started; 248 TCMB bulletins loaded; all 17 smoke checks passed |
| Private address, no domain | Detected; fell back to a self-signed certificate without HSTS |
| Rerun as an update | Backup taken first; `.env` unchanged (same checksum); all checks passed |
| Least privilege | nginx master and workers run as `nginx`; the API and the worker connect as `gateway_app` |
| Restore | 4,972 of 5,456 exchange rate rows deleted, restored from the backup, all rows back |
| Let's Encrypt | Issued by [Pebble](https://github.com/letsencrypt/pebble), Let's Encrypt's test CA, through the real HTTP-01 path; the unprivileged nginx switched to it and turned HSTS on without a restart; a forced renewal ran the key-permission hook again and was picked up the same way |

The rehearsals found five bugs, all fixed before this document was written:

- reading `.env` before it existed stopped the script silently;
- an unresolvable domain stopped it silently;
- a server without a default route stopped it silently;
- `API_WORKERS` ignored memory;
- after nginx stopped running as root, an update served the fallback certificate until nginx was restarted.

## Running it

`install.sh` writes `COMPOSE_FILE` into `.env`, so plain `docker compose` commands use
the production overlay as well.

| Task | Command |
|---|---|
| Status | `docker compose ps` |
| Logs | `docker compose logs -f api worker nginx` |
| Update to the latest code | `git pull && sudo ./deploy/install.sh` (backs up first, keeps `.env`) |
| Back up now | `sudo ./deploy/backup.sh` |
| Restore | `sudo ./deploy/restore.sh backups/gateway-<time>.dump` |
| Restart one service | `docker compose restart api` |
| Reload more exchange rate history | `docker compose exec worker python -m app.ingest.backfill tcmb --days 730` |
| Run the test suite on the server | `docker compose --profile test run --rm tests` |

Every service restarts on failure and after a reboot (`restart: always`, with Docker
enabled at boot), even one that was stopped before: a worker left down would let the
data go stale while every page still answers. Logs rotate at 10 MB, five files per
service.

Backups and restores take a shared lock, so the nightly backup never runs during a
restore. A restore that fails halfway still starts the API and the workers again, and it
empties only the response cache: the cache versions, rate limit counters and task queue
are kept.

Copy `backups/` off the server now and then (for example with `scp`). A backup on the
same disk does not survive the loss of that disk.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `port 80 is used by 'apache2'` | Another web server is running: `sudo systemctl disable --now apache2` (or nginx), then rerun. |
| `cannot reach https://registry-1.docker.io/v2/` | No outbound internet, or it needs a proxy. Ask for outbound HTTPS, or configure Docker's proxy. |
| `no certificate yet` | Let's Encrypt could not reach port 80 from the internet. Check the provider's firewall or security group and the DNS record, then rerun the installer. The site keeps working on the temporary certificate. |
| A data source shows as failing on `/v1/meta/sources` | That source is down or blocked from the server. Its circuit breaker retries on its own; the other sources are unaffected. |
| `the API did not become ready` | The installer prints the last log lines. `docker compose logs api migrate` shows the rest. |
| The site is slow right after install | The first requests fill the caches. It is quick after a few seconds. |

## Why it is built this way

- **One script that checks before it changes anything.** The server arrives a day before
  the deadline, so problems must surface as clear messages in the first minute, not as
  a failed build ten minutes in. Rerunning the script is safe, so the same command
  installs and updates.
- **Everything in containers, the web app baked into the nginx image.** The server needs
  only Docker. No Node.js or Python is installed on it, and no file is copied by hand.
- **Only nginx is exposed.** The database, Redis, the API and the workers stay on an
  internal Docker network.
- **Certificates without a domain.** Let's Encrypt issues certificates for IP addresses,
  so HTTPS does not depend on whether a domain is provided.
