"""Vehicle lookup API for the voice agent. It wraps Encore's vehicle-info endpoint.

Every answer has a "status" field the agent can act on:
    found (HTTP 200), invalid_plate (422, or 400 if the body cannot be parsed), not_found (404), unavailable (503)
"""
import html
import logging
import os
import re

import httpx
from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException

UPSTREAM_URL = os.getenv(
    "UPSTREAM_URL",
    "https://insurance-webhook-945894769129.us-central1.run.app/vehicle-info",
)
TIMEOUT_SECONDS = 3  # the caller is waiting on the line
ATTEMPTS = 2
STATUS_CODES = {"found": 200, "not_found": 404, "unavailable": 503}

# Their API answers in Hebrew and the agent speaks English.
# A value that is missing here is passed through as it is, and logged.
ENGLISH = {
    "טויוטה": "Toyota", "הונדה": "Honda", "מאזדה": "Mazda", "יונדאי": "Hyundai",
    "קיה": "Kia", "סקודה": "Skoda", "ניסאן": "Nissan", "מיצובישי": "Mitsubishi",
    "סוזוקי": "Suzuki", "פולקסווגן": "Volkswagen",
    "קורולה": "Corolla", "סיוויק": "Civic",
    "לבן": "White", "שחור": "Black", "כסוף": "Silver", "כסף": "Silver",
    "אפור": "Gray", "אדום": "Red", "כחול": "Blue", "ירוק": "Green",
}

log = logging.getLogger("uvicorn.error")
app = FastAPI(title="Vehicle lookup for the voice agent")


class LookupRequest(BaseModel):
    license_plate: str | int = ""


def to_english(value: str) -> str:
    if value not in ENGLISH and re.search(r"[\u0590-\u05FF]", value):
        log.warning("No English translation for %r", value)
    # Their text is outside input too, so it is escaped like the plate.
    return html.escape(ENGLISH.get(value, value))


def fetch_vehicle(plate: str) -> dict:
    """Ask their API, retrying once on a network error or a server error."""
    for attempt in range(1, ATTEMPTS + 1):
        try:
            reply = httpx.post(
                UPSTREAM_URL, json={"license_plate": plate}, timeout=TIMEOUT_SECONDS
            )
            if reply.status_code == 404:
                return {"status": "not_found", "license_plate": plate}
            reply.raise_for_status()
            car = reply.json()["data"]
            return {
                "status": "found",
                "license_plate": plate,
                "manufacturer": to_english(car["manufacturer"]),
                "model": to_english(car["model"]),
                "year": int(car["year"]),
                "color": to_english(car["color"]),
            }
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
            log.warning("Attempt %d for plate %s failed: %r", attempt, plate, error)
    return {"status": "unavailable", "license_plate": plate}


def invalid_plate(plate: str, status_code: int = 422) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "status": "invalid_plate",
            # The only place the caller's raw text is sent back.
            "license_plate": html.escape(plate),
            "message": "The license plate must be 7 or 8 digits.",
        },
    )


@app.exception_handler(RequestValidationError)
async def unreadable_request(request: Request, error: RequestValidationError):
    """Broken or empty JSON is a 400. A null or a decimal is a bad plate (422)."""
    log.warning("Unreadable request: %s", error.errors())
    unparsable = not await request.body() or any(
        item["type"] == "json_invalid" for item in error.errors()
    )
    return invalid_plate("", 400 if unparsable else 422)


@app.exception_handler(HTTPException)
async def http_error(request: Request, error: HTTPException):
    """FastAPI raises a 400 of its own for a body that is not valid text."""
    if error.status_code == 400:
        log.warning("Unreadable request: %s", error.detail)
        return invalid_plate("", 400)
    return await http_exception_handler(request, error)


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/vehicle-info")
def vehicle_lookup(request: LookupRequest):
    # Speech-to-text often adds spaces, dashes or dots between the digits.
    plate = re.sub(r"[\s.\-]", "", str(request.license_plate))
    if not re.fullmatch(r"[0-9]{7,8}", plate):
        log.info("Lookup %s -> invalid_plate", plate)
        return invalid_plate(plate)
    result = fetch_vehicle(plate)
    log.info("Lookup %s -> %s", plate, result["status"])
    return JSONResponse(result, status_code=STATUS_CODES[result["status"]])


@app.get("/vehicle-info")
def vehicle_lookup_link(license_plate: str = ""):
    """The same lookup as a link, for trying it in a browser."""
    return vehicle_lookup(LookupRequest(license_plate=license_plate))
