# Vehicle lookup API

Sits between the voice agent and Encore's `vehicle-info` endpoint.

## Endpoints

`POST /vehicle-info` with `{"license_plate": "123-45-678"}`

| HTTP | `status` | Meaning | What the agent should do |
|---|---|---|---|
| 200 | `found` | Includes manufacturer, model, year, color | Confirm the car with the caller |
| 404 | `not_found` | No such vehicle | Ask the caller to repeat the plate |
| 422 | `invalid_plate` | Not 7 or 8 digits. Includes a `message` | Ask for the digits again |
| 400 | `invalid_plate` | The body is empty or not valid JSON | Fix the request |
| 503 | `unavailable` | Their API failed twice | Apologise and offer to try again |

`GET /vehicle-info?license_plate=12345678` does the same lookup from a browser.

`GET /health` returns `{"ok": true}`.

## What it does beyond forwarding

- Removes spaces, dashes and dots from the plate, and rejects bad input early.
- Translates Hebrew values to English. Unknown values pass through and are logged.
- Times out after 3 seconds and retries once.
- HTML-escapes the text it sends back, to prevent XSS if it is shown on a web page.

## Run and test

    pip install -r requirements.txt pytest
    pytest
    uvicorn main:app --reload
