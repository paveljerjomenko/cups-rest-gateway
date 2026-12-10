import asyncio
import ipaddress
import os
import re
import subprocess
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

import cups
from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile, Depends

API_KEY = os.environ.get("API_KEY", "")
ALLOWED = [ipaddress.ip_network(x.strip(), strict=False) for x in os.environ.get("ALLOWED_PRINTER_CIDRS", "").split(",") if x.strip()]
if not API_KEY or not ALLOWED:
    raise RuntimeError("Set API_KEY and ALLOWED_PRINTER_CIDRS")

lock = asyncio.Lock()


def authorize(x_api_key: str | None = Header(default=None)):
    import hmac
    if not x_api_key or not hmac.compare_digest(x_api_key, API_KEY):
        raise HTTPException(401, "Invalid API key")


def printer_address(raw: str) -> tuple[str, str]:
    try:
        ip = ipaddress.ip_address(raw)
    except ValueError:
        raise HTTPException(400, "printerIp must be an IP address")
    if ip.version != 4 or not any(ip in net for net in ALLOWED):
        raise HTTPException(403, "Printer IP not allowed")
    return str(ip), "printer_" + str(ip).replace(".", "_")


def run(*args: str):
    try:
        return subprocess.run(args, check=True, capture_output=True, text=True, timeout=25)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        detail = getattr(exc, "stderr", "") or str(exc)
        raise HTTPException(502, f"CUPS command failed: {detail[:400]}")


def connection():
    try:
        return cups.Connection()
    except RuntimeError as exc:
        raise HTTPException(503, f"CUPS unavailable: {exc}")


def job_info(job_id: int):
    try:
        attrs = connection().getJobAttributes(job_id)
    except cups.IPPError:
        raise HTTPException(404, "Job not found")
    state = int(attrs.get("job-state", 0))
    names = {3: "pending", 4: "held", 5: "processing", 6: "stopped", 7: "canceled", 8: "aborted", 9: "completed"}
    return {"jobId": job_id, "status": names.get(state, "unknown"),
            "printerUri": attrs.get("job-printer-uri"),
            "jobName": attrs.get("job-name"),
            "stateReasons": attrs.get("job-state-reasons")}

def printer_diagnostics(name: str):
    try:
        attrs = connection().getPrinterAttributes(name=name)

        reasons = attrs.get("printer-state-reasons", [])
        if isinstance(reasons, str):
            reasons = [reasons]

        errors = []
        warnings = []

        for reason in reasons:
            if reason == "none":
                continue

            item = {
                "code": reason,
                "message": reason
            }

            if reason.endswith("-error"):
                errors.append(item)
            elif reason.endswith("-warning"):
                warnings.append(item)

        state = int(attrs.get("printer-state", 0))

        return {
            "state": {
                3: "idle",
                4: "processing",
                5: "stopped"
            }.get(state, "unknown"),
            "isAcceptingJobs": attrs.get(
                "printer-is-accepting-jobs"
            ),
            "errors": errors,
            "warnings": warnings,
            "stateReasons": reasons
        }

    except (cups.IPPError, RuntimeError) as exc:
        return {
            "state": "unknown",
            "isAcceptingJobs": None,
            "errors": [],
            "warnings": [],
            "stateReasons": [],
            "diagnosticsError": str(exc)
        }


app = FastAPI(title="CUPS REST Gateway", version="1.0.0", dependencies=[Depends(authorize)])


@app.get("/health")
def health():
    connection().getPrinters()
    return {"status": "ok"}


@app.post("/api/print", status_code=202)
async def print_pdf(file: UploadFile = File(...), printerIp: str = Form(...), copies: int = Form(1), color: bool = Form(True)):
    ip, name = printer_address(printerIp)
    if not 1 <= copies <= 100:
        raise HTTPException(400, "copies must be 1..100")
    fd, filename = tempfile.mkstemp(suffix=".pdf")
    try:
        with os.fdopen(fd, "wb") as dest:
            total = 0
            while chunk := await file.read(1024 * 1024):
                total += len(chunk)
                if total > 30 * 1024 * 1024:
                    raise HTTPException(413, "PDF exceeds 30 MiB")
                dest.write(chunk)
        with open(filename, "rb") as f:
            if f.read(5) != b"%PDF-":
                raise HTTPException(400, "File is not a PDF")
        async with lock:
            conn = connection()
            printers = conn.getPrinters()
            uri = f"ipp://{ip}:631/ipp/print"
            if name not in printers:
                # Driverless IPP Everywhere. Non-IPP models require a configured driver/backend.
                run("lpadmin", "-p", name, "-E", "-v", uri, "-m", "everywhere")
            else:
                actual = printers[name].get("device-uri", "")
                if actual and actual != uri:
                    raise HTTPException(409, "Existing queue has different destination")
            try:
                options = {
                    "copies": str(copies),
                    "media": "A4",
                    "print-color-mode": "color" if color else "monochrome"
                }

                job_id = connection().printFile(
                    name,
                    filename,
                    file.filename or "document.pdf",
                    options
                )
            except cups.IPPError as exc:
                raise HTTPException(502, f"IPP submission failed: {exc}")
        return {"jobId": job_id, "printerIp": ip, "printer": name, "status": "accepted", "printerStatus": printer_diagnostics(name)}
    finally:
        Path(filename).unlink(missing_ok=True)


@app.get("/api/jobs/{job_id}")
def get_job(job_id: int):
    return job_info(job_id)


@app.delete("/api/jobs/{job_id}")
def cancel_job(job_id: int):
    try:
        connection().cancelJob(job_id)
    except cups.IPPError as exc:
        raise HTTPException(409, f"Unable to cancel job: {exc}")
    return {"jobId": job_id, "status": "cancel_requested"}
