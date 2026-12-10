# CUPS REST Gateway (IPP Everywhere)

A proof-of-concept REST gateway built with FastAPI and CUPS 2.x. Submit a PDF to a printer by its IPv4 address; the gateway registers a CUPS queue on first use and returns the CUPS job ID. Automatically registered printers must support IPP Everywhere at `/ipp/print`. Other printer protocols and drivers require additional configuration or development.

## Run

```sh
cp .env.example .env
# Set API_KEY to a strong random value.
# Set ALLOWED_PRINTER_CIDRS to the IPv4 printer network(s), comma-separated.
docker compose up -d --build
```

By default, Docker Compose publishes the API on `127.0.0.1:8081` on the host. For example:

```sh
curl -H 'X-API-Key: YOUR_SECRET' http://localhost:8081/health
```

All API routes, including `/health`, require the `X-API-Key` header.

## API

### `GET /health`

Checks that the gateway can connect to CUPS and retrieve its printer list.

Success (`200`):

```json
{"status":"ok"}
```

Returns `503` if CUPS is unavailable.

### `POST /api/print`

Submits a PDF as `multipart/form-data`. Required fields:

| Field | Type | Details |
|---|---|---|
| `file` | file | PDF file, maximum size 30 MiB. The content must begin with the PDF signature (`%PDF-`). |
| `printerIp` | string | IPv4 address of the printer. The address must be inside one of the configured `ALLOWED_PRINTER_CIDRS`. The gateway targets `ipp://<printerIp>:631/ipp/print`. |

Optional fields:

| Field | Type | Default | Details |
|---|---|---|---|
| `copies` | integer | `1` | Number of copies, from 1 through 100. |
| `color` | boolean | `true` | `true` requests color; `false` requests monochrome. |

Example:

```sh
curl -X POST http://localhost:8081/api/print \
  -H 'X-API-Key: YOUR_SECRET' \
  -F 'file=@document.pdf;type=application/pdf' \
  -F 'printerIp=192.168.0.103' \
  -F 'copies=1' \
  -F 'color=true'
```

Accepted (`202`) response:

```json
{
  "jobId": 42,
  "printerIp": "192.168.0.103",
  "printer": "printer_192_168_0_103",
  "status": "accepted",
  "printerStatus": {
    "state": "idle",
    "isAcceptingJobs": true,
    "errors": [],
    "warnings": [],
    "stateReasons": []
  }
}
```

`printerStatus.state` can be `idle`, `processing`, `stopped`, or `unknown`. Printer errors and warnings contain `code` and `message` values derived from CUPS state reasons. If printer diagnostics cannot be retrieved, the response includes `diagnosticsError` and reports the state as `unknown`.

The endpoint returns `400` for an invalid IP, a non-PDF upload, or an invalid copy count; `403` if the printer IP is outside the configured networks; `409` if an existing CUPS queue points to a different destination; `413` if the PDF exceeds 30 MiB; and `502` if CUPS/IPP submission fails.

### `GET /api/jobs/{job_id}`

Returns the current CUPS job state for the integer job ID:

```json
{
  "jobId": 42,
  "status": "processing",
  "printerUri": "ipp://printer.example/ipp/print",
  "jobName": "document.pdf",
  "stateReasons": []
}
```

`status` is one of `pending`, `held`, `processing`, `stopped`, `canceled`, `aborted`, `completed`, or `unknown`. Returns `404` if CUPS cannot find the job.

### `DELETE /api/jobs/{job_id}`

Requests cancellation of the job:

```json
{"jobId":42,"status":"cancel_requested"}
```

Returns `409` if CUPS cannot cancel the job. Cancellation is a request to CUPS; it does not guarantee that a job already printed or currently printing can be stopped.

### Authentication and errors

Send the configured API key in `X-API-Key` on every request. A missing or incorrect key returns `401`. Error responses use FastAPI's JSON error format, for example:

```json
{"detail":"Invalid API key"}
```

## Configuration

| Variable | Required | Description |
|---|---|---|
| `API_KEY` | Yes | Shared API key required for all routes. |
| `ALLOWED_PRINTER_CIDRS` | Yes | Comma-separated IPv4 CIDR networks. Only printer IPs inside these networks can be targeted. Example: `192.168.0.0/24`. |

The gateway accepts IPv4 addresses only. Keep the printer network allowlist configured and also restrict network egress as appropriate for your deployment.

## Deployment notes

- The Compose file binds the API to `127.0.0.1:8081` on the Docker host. To allow remote clients, expose it only over a private network or behind an authenticated TLS reverse proxy; do not expose it publicly as-is.
- For Dokploy or another deployment platform, configure the required environment variables and expose the service only through a trusted internal network or proxy.
- CUPS configuration and spool state are persisted in named volumes. Existing queues from another CUPS container are not imported automatically.
- A `completed` CUPS/IPP state does not guarantee physical paper delivery.
- IPP Everywhere requires a compatible printer; devices may use a different IPP resource path than the `/ipp/print` path assumed here.
- This is an untested reference implementation, not a validated production deployment. Verify it with a known-working printer before relying on it.
