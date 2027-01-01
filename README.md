<img src="public/script-icon-192.png" width="72" alt="SCRIPT logo" />

# SCRIPT — Arabic Subtitle Manager

A self-hosted, AI-powered Arabic subtitle enhancement and management tool for Sonarr, Radarr, and Bazarr, with multi-provider support and spending controls.

SCRIPT enhances Arabic SRT subtitles against the corresponding English dialogue while preserving timing, context and existing subtitle files. It runs as a single Docker service with a web interface and a persistent SQLite database.

## Features

- Discover movies, series, seasons and existing Arabic, English and enhanced subtitles.
- Select compatible sidecars automatically, override a selection or upload an SRT. Extract supported embedded text tracks on demand with FFmpeg and FFprobe.
- Align dialogue across timing drift and different cue boundaries while preserving Arabic cue IDs and timestamps.
- Enhance dialogue into natural cinematic Modern Standard Arabic, preserving accurate existing translations and the intent, emotional register and context of the original dialogue.
- Publish a separate enhanced SRT with a configurable suffix (default: `NOIR`), preserving original sidecar files.
- Recover existing enhanced subtitles and reuse compatible cached translations. If a structured response fails validation after retry, SCRIPT can split the failed batch at safe boundaries within the request and spending limits.
- Process on demand or automatically for newly eligible monitored media.
- Configure per-job and monthly spending limits, review usage and control paid inference.
- Use authenticated English and Arabic (RTL) interfaces, encrypted provider credentials and scheduled encrypted application backups.

The sidebar shows the installed version and checks GitHub for a newer stable release. Checks are cached and updates remain manual.

## How it works

SCRIPT imports media metadata from Sonarr and Radarr and reads subtitle availability from Bazarr and the mounted media library. Bazarr remains responsible for subtitle downloads. SCRIPT validates and aligns local Arabic and English SRT evidence, sends contextual batches to the selected provider, validates structured responses and publishes a separate enhanced subtitle when processing succeeds.

Discovery, browsing, subtitle uploads and recovery of existing outputs are local operations. Paid translation requires both deployment-level inference permission and processing authorization. Completed subtitles are not automatically regenerated.

## Integrations and AI providers

| Integration | Purpose |
| --- | --- |
| Sonarr | Series, seasons and episode catalog |
| Radarr | Movie catalog |
| Bazarr | Subtitle metadata; Bazarr handles downloads |

SCRIPT uses read-only requests to these media services. Configure the service URL, API key and path mappings in the Integrations page. The services must be reachable from SCRIPT's container network.

The implemented AI provider adapters support OpenAI, DeepSeek, Google Gemini, OpenRouter, custom OpenAI-compatible APIs and local Ollama. In the Engine page, configure the provider, model, credentials when required, and endpoint where applicable. Discover available models or test the connection, then configure pricing and select the active model. Provider and model compatibility vary, including structured response support.

Custom endpoints and non-default Ollama addresses require an exact server-authorized base URL. Once the Docker setup below is configured, create a private, ignored `compose.local.yaml` override if needed:

```yaml
services:
  script:
    environment:
      SCRIPT_ALLOWED_ENDPOINTS: "http://192.168.1.10:11434/api"
```

Replace the example with the actual trusted endpoint and use it in Engine. For a registry installation, append `-f compose.local.yaml` after `-f compose.registry.yaml` in the Docker Compose commands below. For a source build, use `-f compose.yaml -f compose.local.yaml`. Include the same file arguments on subsequent updates. Container loopback refers to SCRIPT itself. Ollama requires a literal trusted local IP. Plain HTTP is restricted to approved local addresses and credentials can only travel over HTTP on loopback. Use HTTPS for remote endpoints.

## Install using Docker Compose

### Requirements

- Docker Engine (or Docker Desktop) and Docker Compose v2.
- A Docker bridge network through which SCRIPT can reach the media services.
- A readable and writable host media directory for media and SRT sidecars. An empty directory is sufficient for first-run setup.
- Local persistent storage for the database, encrypted vault and backups.

The public [container image](https://github.com/raedmansour/SCRIPT/pkgs/container/script) is available at `ghcr.io/raedmansour/script:latest` and `ghcr.io/raedmansour/script:1.1.2`. Both can be pulled anonymously. The registry and source-build installations have been verified on Docker Desktop for Windows using Linux x86-64 containers. Other Docker host environments and architectures have not been independently verified. Python and Node.js are included in the source Docker build stages; neither is required on the host.

Clone the public repository:

```sh
git clone https://github.com/raedmansour/SCRIPT.git
cd SCRIPT
```

From the repository directory on Linux or macOS:

```sh
cp .env.example .env
docker network ls
```

On Windows PowerShell:

```powershell
Copy-Item .env.example .env
docker network ls
```

If you do not already have a shared Docker network, create one for SCRIPT and connect your media services to it when you configure them:

```sh
docker network create media-services
```

Use an ordinary bridge network for host browser access. On Docker Desktop, an internal-only network does not publish the localhost port.

Edit `.env` before starting. Set `SCRIPT_MEDIA_NETWORK` to the actual media-service network. Set `SCRIPT_MEDIA_PATH` to an existing host directory using the appropriate path format, for example:

| Host | Example `.env` entry |
| --- | --- |
| Repository-relative folder | `SCRIPT_MEDIA_PATH=./media` |
| Linux host | `SCRIPT_MEDIA_PATH=/srv/media` |
| Windows host | `SCRIPT_MEDIA_PATH=D:/Media` |

For Docker Desktop local HTTP setup, obtain the gateway of the network you selected (substitute its name if different):

```sh
docker network inspect media-services --format '{{(index .IPAM.Config 0).Gateway}}'
```

Set `SCRIPT_LOCAL_PROXY_PEERS` to that exact trusted gateway address if needed to allow local account creation and login. Leave inference disabled during setup.

The supplied [compose.yaml](compose.yaml) and [.env.example](.env.example) define the following configuration.

| Variable | Purpose |
| --- | --- |
| `SCRIPT_PORT` | Host loopback port, defaults to 5151 |
| `SCRIPT_MEDIA_PATH` | Host media directory mounted at `/data/media` |
| `SCRIPT_MEDIA_NETWORK` | Existing external Docker network |
| `SCRIPT_BACKUP_PATH` | Default `script-backups` volume or an absolute writable host folder |
| `SCRIPT_ALLOW_INFERENCE` | Set to `1` to permit authorized inference; default `0` |
| `SCRIPT_LOCAL_PROXY_PEERS` | Exact trusted local proxy peer address(es), if needed |
| `SCRIPT_LOCAL_HTTP_HOSTS` | Optional comma-separated exact LAN hostnames or IP addresses allowed for authenticated HTTP |

### Install from GitHub Container Registry

The supplied [compose.registry.yaml](compose.registry.yaml) override selects the public image while retaining the media mount, persistent volumes, network and environment settings in `compose.yaml`. Pull and start the service:

```sh
docker compose -p script -f compose.yaml -f compose.registry.yaml pull script
docker compose -p script -f compose.yaml -f compose.registry.yaml up -d --no-build --wait
docker compose -p script -f compose.yaml -f compose.registry.yaml ps
```

The override uses `latest` by default. To remain on a specific release, change its image tag to `1.1.2`.

### Alternative: build from source

To build the local `script:1.1.2` image instead, use the base Compose configuration:

```sh
docker compose -p script up -d --build --wait
docker compose -p script ps
```

Open [http://127.0.0.1:5151/](http://127.0.0.1:5151/) (adjust the port if configured differently). SCRIPT binds to host loopback. Use HTTPS and a correctly configured trusted reverse proxy if exposing it beyond the local host.

### Optional access on a trusted local network

Create the owner account through localhost first. For LAN access, change the port binding in `compose.yaml` to `"${SCRIPT_PORT:-5151}:5151"` and set `SCRIPT_LOCAL_HTTP_HOSTS` in the private `.env` to the exact LAN address of the Docker host (for example, `192.168.1.10`). Configure `SCRIPT_LOCAL_PROXY_PEERS` to the exact trusted Docker gateway as described above.

Restrict inbound TCP access to your trusted LAN subnet using the host firewall before recreating SCRIPT. Do not forward the port on your router. Local HTTP is unencrypted, and initial account setup remains limited to localhost. Use the server's LAN IP and configured port in the browser, and use HTTPS for access outside the trusted LAN.

### Persistent storage

| Docker storage | Container path | Contents |
| --- | --- | --- |
| `script_script-data` | `/app-data` | SQLite database, preferences, credentials, vault key, history and caches |
| `script_script-backups` | `/backups` | Encrypted application backups |
| Host media path | `/data/media` | Existing media and subtitle files |

The container runs as UID 1000. Provide appropriate permissions on the media and any external backup directory. Keep both application volumes across updates and container recreation. Use local storage for SQLite, and avoid deleting volumes with `docker compose down -v`. The media directory is separate from application backups.

### Initial setup

1. Create the local owner account and sign in.
2. Configure Sonarr, Radarr and Bazarr in Integrations. Map each service's library paths to the corresponding paths within `/data/media`.
3. Run discovery. Open a movie or episode and use Subtitle Details to inspect the enhanced, Arabic and English subtitle categories.
4. Configure the provider and model in Engine, including pricing and spending limits before permitting paid processing.
5. When ready, set `SCRIPT_ALLOW_INFERENCE=1` in the private `.env` and rerun the start command for your installation method. Retain Manual mode until you explicitly choose automatic processing.

## Subtitle management and processing

In Subtitle Details, select a compatible file, upload an SRT or choose an extractable embedded text track. SCRIPT converts supported tracks such as SubRip, ASS and MOV text to a separate SRT. Compatible external sidecars take priority in automatic selection. SCRIPT validates the subtitle against the media's available evidence and persists the selection. Compatible enhanced files can be discovered after a fresh installation without starting translation.

Manual mode queues processing when the owner requests it. Automatic mode can process newly eligible monitored media after explicit authorization, subject to configured budgets and provider availability. Existing backlog requires separate authorization. Monitoring can be configured at title, season and episode level. Discovery itself does not authorize processing.

For supported models, choose **Reasoning Effort** below the model selector and use **Save changes**. SCRIPT remembers the level per provider and model. Default preserves the provider request used before v1.1.1. OpenAI GPT-6.2 Sol offers Low, Medium and High. DeepSeek Flash and V4 Pro offer Low and High because Medium would select High. Gemini levels depend on the model. OpenRouter and Ollama use model capability metadata from connection testing. Unsupported models hide the control.

Reasoning can consume part of the completion allowance. The usage display reports reasoning tokens separately when available, and the spending guard counts them once in billable output.

AI Engine shows the effective price per million tokens. SCRIPT uses verified standard text prices for listed models and preserves saved overrides. For an unlisted metered model, enter its input and output rates in the budget currency, add cached input and cache write rates where applicable, and select **Save changes**. An unpriced metered model cannot start a job. Estimates reserve the highest configured input rate and the full output allowance for each batch. They exclude retries.

Set per-job and monthly limits in Engine and inspect usage in the web interface. Costs rely on configured model pricing and provider-reported usage where available. Unknown or uncertain usage and unfinished work are tracked by the application. Provider invoices are the authoritative billing record.

## Backup and restore

Automatic encrypted backups are enabled by default, scheduled every seven days with four successful archives retained. Local archives require the original vault key.

Use Settings > Backup & Restore to export a password-encrypted portable backup; keep its password separately. For a fresh destination, create a temporary local owner, sign in, select the portable backup and confirm. After restoration, sign in with the restored account. Active processing must finish before restoration.

Restore retains stricter spending limits and revokes existing sessions. Restoration into a fresh installation enables a billing hold when the current month's complete usage cannot be established. Restored paid work requires authorization.

Back up the media library separately. Application archives do not contain original or enhanced subtitle files, and media rediscovery alone cannot restore owner credentials or usage history.

## Updating

Create and retain a verified backup before updating. Preserve the private `.env` and both persistent volumes.

For a registry installation, pull the configured image tag and recreate the service:

```sh
docker compose -p script -f compose.yaml -f compose.registry.yaml pull script
docker compose -p script -f compose.yaml -f compose.registry.yaml up -d --no-build --wait
docker compose -p script -f compose.yaml -f compose.registry.yaml ps
```

For a source-build installation, obtain the desired source revision and rebuild:

```sh
docker compose -p script up -d --build --wait
docker compose -p script ps
```

For rollback, retain the previous image and check database schema compatibility before starting it. See the [implementation guide](IMPLEMENTATION_GUIDE.md) for release-specific compatibility, restoration and recovery procedures.

## Known limitations

- Translation quality depends on the configured model and surrounding subtitle evidence. Idioms, humor, profanity, sarcasm and register may occasionally require manual judgment.
- SCRIPT publishes SRT sidecars. Embedded image subtitles require an external text source. Incompatible timing or incomplete evidence can require manual selection.
- The deployment has a single local owner account. Remote access requires separate HTTPS configuration.
- Actual provider invoices can differ from calculated usage. Provider access and model availability depend on the configured service.

## Development and testing

Docker builds need no project-local dependency installation. For local Windows development, recreate dependencies from the pinned manifests:

```powershell
npm.cmd ci
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-backend.txt -r requirements-frontend-test.txt
npm.cmd test
npm.cmd run build
```

See [local operation](docs/stage05-frontend.md#local-operation) for backend and Vite startup, and the [implementation guide](IMPLEMENTATION_GUIDE.md) for architecture, regression checks and release notes. Optional historical tests requiring private subtitle fixtures skip when those files are absent.

## License

SCRIPT is available under the [MIT License](LICENSE). Third-party dependencies and media artwork retain their respective rights and licenses.
