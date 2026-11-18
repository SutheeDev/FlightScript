# Flight Tracker

![Flight Tracker](https://res.cloudinary.com/dnc7potxo/image/upload/v1779843119/Flight%20Tracker/Example_ghhs3y.png)

A weekly Python script that emails the cheapest round-trip flights from New York to 8 international destinations, 10 months out.

## Table of contents

- [Why I built this](#why-i-built-this)
- [How it works](#how-it-works)
- [Sample email output](#sample-email-output)
- [Date-window logic](#date-window-logic)
- [API quota math](#api-quota-math)
- [Project structure](#project-structure)
- [Tech stack](#tech-stack)
- [Setup](#setup)
- [Running locally](#running-locally)
- [Deployment](#deployment)

## Why I built this

Manually checking flight prices across many destinations every week is tedious, and the cheapest fares for international trips tend to show up roughly 10 months before departure. This script automates the boring part: every Wednesday it searches a rolling 7-day outbound window centered 10 months from today, finds the cheapest round-trip option per destination, and emails a single consolidated report.

## How it works

Each weekly run does the following:

1. Builds a 7-day outbound window starting 10 months from today.
2. For each of the 7 outbound dates, fans out 8 SerpApi (Google Flights) calls in parallel, one per destination.
3. Picks the single cheapest priced option from each response.
4. Tags each result with SerpApi's price-level signal (low, typical, high) so genuinely good deals are easy to spot.
5. Sends one HTML email summarizing all results, sorted cheapest first, with a "Best Deals" section pulled out at the top.

If any individual search fails, it does not break the run. Errors are collected, grouped by message, and shown in a yellow callout at the top of the email so quota issues or auth problems are immediately visible.

## Sample email output

**Subject:** `Flight Report - week of Mar 25, 2027`

**Layout:**

- Header with the outbound date range and origin (`NYC (JFK/EWR/LGA) round trip, 7-day trip`).
- Optional yellow error callout if any searches failed, with counts grouped by error message.
- **Best Deals** section: one green callout card per destination, shown only if that destination's cheapest result is in the LOW price level. Each card shows the price, destination, outbound and return dates, airlines, stops, duration, and a link back to Google Flights.
- **All results** table sorted by price ascending. Columns: Destination, Outbound, Return, Price, Airlines, Stops, Duration, Price Level (color-coded green / grey / red), Link.

A plain-text fallback is included for clients that strip HTML.

## Date-window logic

Each Wednesday run searches a 7-day outbound window starting at `today + 10 months`.

- **Window start:** add 10 calendar months to today. If today's day-of-month does not exist in the target month (for example, Apr 30 + 10 months would be Feb 30), snap to the last valid day of that month.
- **Window:** 7 consecutive dates from the start through start + 6 days.

Because the window is 7 consecutive calendar dates and runs are 7 days apart, every date in the rolling 10-month-ahead range gets covered exactly once, with no gaps and no overlap.

## API quota math

- 7 outbound dates per run x 8 destinations = **56 SerpApi calls per run**
- 4 runs per month = **224 calls per month**
- SerpApi free tier: 250 calls per month (about 26 calls of buffer)

The destination list size and trip length are deliberately picked to fit inside the free tier.

## Project structure

```
flight-tracker/
├── main.py           # entry point, date logic + orchestration
├── flights.py        # SerpApi calls, parallel fetch, cheapest-option extraction
├── email_sender.py   # Brevo API send, HTML + plain text email formatting
├── requirements.txt
└── .env              # local-only, holds the 4 credentials
```

## Tech stack

- **Python 3.14**
- **SerpApi** for Google Flights data
- **Brevo** transactional email API for sending the report (HTTPS, send-only API key)
- **Render** as the cron host

## Setup

1. Clone the repo and `cd` into the project directory.

2. Create and activate a virtual environment:
   ```
   python3 -m venv .venv
   source .venv/bin/activate
   ```

3. Install dependencies:
   ```
   pip install -r requirements.txt
   ```

4. Create a `.env` file in the project root with these 4 variables:
   ```
   SERPAPI_KEY=your_serpapi_key
   GMAIL_ADDRESS=you@gmail.com
   BREVO_API_KEY=your_brevo_api_key
   EMAIL_RECIPIENT=where_to_send_the_report@example.com
   ```

   - **SERPAPI_KEY:** sign up at serpapi.com and copy the key from your dashboard. Free tier covers this script's monthly usage.
   - **BREVO_API_KEY:** sign up at brevo.com, verify `GMAIL_ADDRESS` as a sender, then create a Restricted API key with Transactional emails set to All and every other module set to None. Free tier covers this script's usage.
   - **GMAIL_ADDRESS:** the verified sender address the report is sent from. It no longer needs an app password, only Brevo sender verification.
   - **EMAIL_RECIPIENT:** can be the same as `GMAIL_ADDRESS` if you want to email yourself.

## Running locally

From the project directory:

```
.venv/bin/python main.py --dry-run     # prints the 7-day target window, no API calls, no email
.venv/bin/python main.py               # FULL RUN: 56 SerpApi calls + 1 real email
.venv/bin/python flights.py            # smoke test: real SerpApi search for one date, burns 8 calls
.venv/bin/python email_sender.py       # smoke test: sends a real email with fake data, 0 API calls
```

Start with `--dry-run` to confirm the date window looks right before spending API calls.

## Deployment

Runs on Render as a weekly cron job, scheduled for Wednesdays. The same 4 environment variables from `.env` are set in the Render dashboard rather than committed to the repo.

### Why Brevo instead of Gmail SMTP

The job originally sent through Gmail SMTP on port 587. From Aug 26 2026 onward every weekly run failed on Render with `SMTPServerDisconnected: Connection unexpectedly closed` during `smtp.login`. The same credentials logged in fine from a laptop, so the app password was valid. Google was dropping the connection based on Render's shared outbound IP reputation, which is not fixable from this end.

Brevo sends over HTTPS on port 443, which cloud hosts do not block, and uses an API key that does not get silently revoked the way a Gmail app password does.
