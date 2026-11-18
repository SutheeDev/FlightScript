import html
import os
import time
from datetime import date, datetime, timedelta

import requests
from dotenv import load_dotenv

load_dotenv()

BREVO_URL = "https://api.brevo.com/v3/smtp/email"
SENDER_NAME = "Flight Tracker"


def _format_duration(minutes: int | None) -> str:
    if not minutes:
        return "n/a"
    h, m = divmod(int(minutes), 60)
    if h and m:
        return f"{h}h {m}m"
    if h:
        return f"{h}h"
    return f"{m}m"


def _format_stops(stops: int) -> str:
    if not stops:
        return "Nonstop"
    if stops == 1:
        return "1 stop"
    return f"{stops} stops"


def _price_level(insights: dict | None) -> tuple[str, str]:
    """Return (label, hex color) describing how the price compares to typical."""
    if not insights:
        return ("n/a", "#666666")
    level = (insights.get("price_level") or "").lower()
    typical = insights.get("typical_price_range") or []
    range_str = ""
    if len(typical) == 2 and typical[0] and typical[1]:
        range_str = f" (typical ${typical[0]}-${typical[1]})"
    if level == "low":
        return (f"LOW{range_str}", "#1a7f37")
    if level == "high":
        return (f"HIGH{range_str}", "#cf222e")
    if level == "typical":
        return (f"TYPICAL{range_str}", "#666666")
    return (f"{level.upper() or 'n/a'}{range_str}", "#666666")


def _short_date(iso: str) -> str:
    return datetime.strptime(iso, "%Y-%m-%d").strftime("%b %d")


def _long_date(d: date) -> str:
    return d.strftime("%b %d, %Y")


def _dest_label(r: dict) -> str:
    code = r["destination"]
    label = r.get("destination_label")
    if label and label != code:
        return f"{label} ({code})"
    return code


def _best_deals_by_destination(results: list[dict]) -> list[dict]:
    """For each destination, return its cheapest result, but only if that
    cheapest is in the 'low' price level. Sorted by price ascending."""
    cheapest_per_dest: dict[str, dict] = {}
    for r in results:
        code = r["destination"]
        if code not in cheapest_per_dest or r["price"] < cheapest_per_dest[code]["price"]:
            cheapest_per_dest[code] = r
    deals = [
        r for r in cheapest_per_dest.values()
        if ((r.get("price_insights") or {}).get("price_level") or "").lower() == "low"
    ]
    deals.sort(key=lambda r: r["price"])
    return deals


def _summarize_errors(errors: list[dict]) -> list[tuple[str, int]]:
    """Group errors by message, return [(message, count)] sorted by count desc."""
    counts: dict[str, int] = {}
    for e in errors:
        msg = e.get("error") or "Unknown error"
        counts[msg] = counts.get(msg, 0) + 1
    return sorted(counts.items(), key=lambda x: -x[1])


def _format_body(window: list[date], results: list[dict], errors: list[dict] | None = None) -> str:
    """Plain text fallback body."""
    errors = errors or []
    window_str = f"{_long_date(window[0])} to {_long_date(window[-1])}"
    total_searches = len(results) + len(errors)
    lines = [
        f"Flight Report - week of {_long_date(window[0])}",
        f"Outbound dates: {window_str}",
        "NYC (JFK/EWR/LGA) round trip, 7-day trip",
        "",
    ]

    if errors:
        lines.append(f"NOTE: {len(errors)} of {total_searches} searches failed.")
        lines.append("Unique error messages:")
        for msg, count in _summarize_errors(errors):
            lines.append(f"  - ({count}x) {msg}")
        lines.append("")

    if not results:
        if errors:
            lines.append("No results returned. All searches that ran failed - see errors above.")
        else:
            lines.append("No results found for this window (no errors either - SerpApi returned empty responses).")
        return "\n".join(lines)

    deals = _best_deals_by_destination(results)
    lines.append(f"BEST DEALS (LOW price level only) - {len(deals)} of {len(set(r['destination'] for r in results))} destinations:")
    if not deals:
        lines.append("  No low-priced deals this week. See full results below.")
    else:
        for r in deals:
            label, _ = _price_level(r.get("price_insights"))
            airlines = ", ".join(r.get("airlines") or []) or "n/a"
            lines.append(f"  ${r['price']} {_dest_label(r)}")
            lines.append(f"    Outbound {_short_date(r['outbound_date'])} -> Return {_short_date(r['return_date'])}")
            lines.append(f"    {airlines}, {_format_stops(r.get('stops', 0))}, {_format_duration(r.get('duration_minutes'))}")
            lines.append(f"    Price level: {label}")
            if r.get("search_url"):
                lines.append(f"    {r['search_url']}")
            lines.append("")

    lines.append("All results (cheapest first):")
    sorted_results = sorted(results, key=lambda r: r["price"])
    for r in sorted_results:
        label, _ = _price_level(r.get("price_insights"))
        airlines = ", ".join(r.get("airlines") or []) or "n/a"
        lines.append(
            f"  {_dest_label(r)} | {_short_date(r['outbound_date'])} -> {_short_date(r['return_date'])} | "
            f"${r['price']} | {airlines} | {_format_stops(r.get('stops', 0))} | "
            f"{_format_duration(r.get('duration_minutes'))} | {label}"
        )
        if r.get("search_url"):
            lines.append(f"    {r['search_url']}")
    return "\n".join(lines)


def _format_deal_card_html(r: dict) -> str:
    label, color = _price_level(r.get("price_insights"))
    airlines = html.escape(", ".join(r.get("airlines") or []) or "n/a")
    dest = html.escape(_dest_label(r))
    out_d = html.escape(_short_date(r["outbound_date"]))
    ret_d = html.escape(_short_date(r["return_date"]))
    link_html = ""
    if r.get("search_url"):
        link_html = (
            f'<div style="margin-top: 8px;"><a href="{html.escape(r["search_url"], quote=True)}">'
            "Open in Google Flights</a></div>"
        )
    return (
        '<div style="background: #f6f8fa; border-left: 4px solid #1a7f37; padding: 12px 16px; margin: 12px 0;">'
        '<div style="font-size: 11px; color: #1a7f37; font-weight: 700; letter-spacing: 0.5px;">BEST DEAL</div>'
        f'<div style="font-size: 20px; font-weight: 700; margin: 4px 0;">${r["price"]} - {dest}</div>'
        f'<div style="color: #444; font-size: 14px;">Outbound {out_d} &rarr; Return {ret_d}</div>'
        f'<div style="color: #444; font-size: 14px;">{airlines} | {_format_stops(r.get("stops", 0))} | {_format_duration(r.get("duration_minutes"))}</div>'
        f'<div style="color: {color}; font-size: 13px; margin-top: 4px; font-weight: 600;">Price level: {label}</div>'
        f"{link_html}"
        "</div>"
    )


def _format_error_callout_html(errors: list[dict], total_searches: int) -> str:
    items = "".join(
        f"<li><strong>{count}x</strong> {html.escape(msg)}</li>"
        for msg, count in _summarize_errors(errors)
    )
    return (
        '<div style="background: #fff8e1; border-left: 4px solid #b08800; padding: 12px 16px; margin: 12px 0;">'
        '<div style="font-size: 12px; color: #9a6700; font-weight: 700; letter-spacing: 0.5px;">SEARCH ERRORS</div>'
        f'<div style="margin: 4px 0; color: #1f2328;"><strong>{len(errors)} of {total_searches}</strong> searches failed.</div>'
        f'<ul style="margin: 4px 0 0 16px; padding: 0; color: #444;">{items}</ul>'
        "</div>"
    )


def _format_html_body(window: list[date], results: list[dict], errors: list[dict] | None = None) -> str:
    errors = errors or []
    total_searches = len(results) + len(errors)
    header_title = html.escape(f"Flight Report - week of {_long_date(window[0])}")
    window_str = html.escape(f"{_long_date(window[0])} to {_long_date(window[-1])}")
    error_html = _format_error_callout_html(errors, total_searches) if errors else ""

    if not results:
        if errors:
            empty_msg = "<p>No results returned. All searches that ran failed - see errors above.</p>"
        else:
            empty_msg = "<p>No results found for this window (no errors either - SerpApi returned empty responses).</p>"
        return (
            '<html><body style="font-family: -apple-system, system-ui, sans-serif;">'
            f"<h2>{header_title}</h2>"
            f'<p>Outbound dates: {window_str}</p>'
            f"{error_html}"
            f"{empty_msg}"
            "</body></html>"
        )

    deals = _best_deals_by_destination(results)
    n_destinations = len(set(r["destination"] for r in results))
    if deals:
        deals_html = "".join(_format_deal_card_html(r) for r in deals)
        deals_header_extra = f" ({len(deals)} of {n_destinations} destinations)"
    else:
        deals_html = (
            '<div style="background: #fff8e1; border-left: 4px solid #b08800; padding: 12px 16px; margin: 12px 0; color: #444;">'
            "No low-priced deals this week. See full results below."
            "</div>"
        )
        deals_header_extra = ""

    sorted_results = sorted(results, key=lambda r: r["price"])
    rows = []
    for r in sorted_results:
        label, color = _price_level(r.get("price_insights"))
        airlines = html.escape(", ".join(r.get("airlines") or []) or "n/a")
        dest = html.escape(_dest_label(r))
        out_d = html.escape(_short_date(r["outbound_date"]))
        ret_d = html.escape(_short_date(r["return_date"]))
        link = r.get("search_url")
        link_html = (
            f'<a href="{html.escape(link, quote=True)}">Open</a>' if link else "n/a"
        )
        cell = 'style="padding: 8px; border-bottom: 1px solid #eee; vertical-align: top;"'
        rows.append(
            "<tr>"
            f'<td {cell}><strong>{dest}</strong></td>'
            f'<td {cell}>{out_d}</td>'
            f'<td {cell}>{ret_d}</td>'
            f'<td {cell}><strong>${r["price"]}</strong></td>'
            f'<td {cell}>{airlines}</td>'
            f'<td {cell}>{_format_stops(r.get("stops", 0))}</td>'
            f'<td {cell}>{_format_duration(r.get("duration_minutes"))}</td>'
            f'<td style="padding: 8px; border-bottom: 1px solid #eee; color: {color}; font-weight: 600; vertical-align: top;">{label}</td>'
            f'<td {cell}>{link_html}</td>'
            "</tr>"
        )

    th = 'style="padding: 8px; text-align: left; border-bottom: 2px solid #d0d7de;"'
    return (
        '<html><body style="font-family: -apple-system, system-ui, sans-serif; color: #1f2328;">'
        f'<h2 style="margin-bottom: 4px;">{header_title}</h2>'
        f'<p style="color: #666; margin: 0;">Outbound dates: {window_str}</p>'
        '<p style="color: #666; margin: 0 0 8px 0;">NYC (JFK/EWR/LGA) round trip, 7-day trip</p>'
        f"{error_html}"
        f'<h3 style="margin-bottom: 4px;">Best deals (LOW price only){deals_header_extra}</h3>'
        f"{deals_html}"
        '<h3>All results (cheapest first)</h3>'
        '<table style="border-collapse: collapse; width: 100%; font-size: 14px;">'
        "<thead>"
        '<tr style="background: #f6f8fa;">'
        f"<th {th}>Destination</th>"
        f"<th {th}>Outbound</th>"
        f"<th {th}>Return</th>"
        f"<th {th}>Price</th>"
        f"<th {th}>Airlines</th>"
        f"<th {th}>Stops</th>"
        f"<th {th}>Duration</th>"
        f"<th {th}>Price Level</th>"
        f"<th {th}>Link</th>"
        "</tr>"
        "</thead>"
        f"<tbody>{''.join(rows)}</tbody>"
        "</table>"
        "</body></html>"
    )


def send_email(window: list[date], results: list[dict], errors: list[dict] | None = None) -> None:
    """Send one email summarizing all results across the outbound-date window."""
    sender_address = os.environ.get("GMAIL_ADDRESS")
    api_key = os.environ.get("BREVO_API_KEY")
    recipient = os.environ.get("EMAIL_RECIPIENT")
    missing = [k for k, v in {
        "GMAIL_ADDRESS": sender_address,
        "BREVO_API_KEY": api_key,
        "EMAIL_RECIPIENT": recipient,
    }.items() if not v]
    if missing:
        raise RuntimeError(f"Missing env vars: {', '.join(missing)}")

    to = [{"email": addr.strip()} for addr in recipient.split(",") if addr.strip()]
    if not to:
        raise RuntimeError("EMAIL_RECIPIENT contained no usable addresses")

    payload = {
        "sender": {"email": sender_address, "name": SENDER_NAME},
        "to": to,
        "subject": f"Flight Report - week of {_long_date(window[0])}",
        "textContent": _format_body(window, results, errors),
        "htmlContent": _format_html_body(window, results, errors),
    }
    headers = {"api-key": api_key, "accept": "application/json"}

    last_exc: Exception | None = None
    for attempt in range(2):
        try:
            resp = requests.post(BREVO_URL, json=payload, headers=headers, timeout=30)
            resp.raise_for_status()
            return
        except requests.exceptions.HTTPError as e:
            # 4xx means the request itself is wrong (bad key, unverified sender).
            # Retrying cannot help, so surface it immediately.
            if e.response is not None and e.response.status_code < 500:
                raise RuntimeError(
                    f"Brevo rejected the send ({e.response.status_code}): {e.response.text}"
                ) from e
            last_exc = e
        except requests.exceptions.RequestException as e:
            last_exc = e
        if attempt == 0:
            time.sleep(3)
    raise last_exc


if __name__ == "__main__":
    # Manual smoke test. Sends a real email with fake data. No SerpApi call.
    # 3 outbound dates x 8 destinations = 24 fake rows, with mixed price levels
    # so the best-deal section, the multi-date table, and the price-level
    # coloring all get exercised.
    template = {
        "LHR": ("London, UK", "British Airways", 415),
        "CDG": ("Paris, France", "Air France", 440),
        "FCO": ("Rome, Italy", "ITA Airways", 530),
        "BCN": ("Barcelona, Spain", "Iberia", 445),
        "AMS": ("Amsterdam, Netherlands", "KLM", 460),
        "HND": ("Tokyo, Japan", "ANA", 840),
        "BKK": ("Bangkok, Thailand", "Qatar Airways", 1280),
        "DXB": ("Dubai, UAE", "Emirates", 760),
    }
    typical_ranges = {
        "LHR": [600, 1000], "CDG": [600, 1000], "FCO": [550, 900], "BCN": [650, 950],
        "AMS": [700, 1100], "HND": [1000, 1400], "BKK": [1200, 1800], "DXB": [850, 1300],
    }
    date_prices = {
        0: {"LHR": 746, "CDG": 757, "FCO": 595, "BCN": 579, "AMS": 825, "HND": 1447, "BKK": 1109, "DXB": 756},
        2: {"LHR": 689, "CDG": 712, "FCO": 612, "BCN": 555, "AMS": 798, "HND": 1389, "BKK": 1098, "DXB": 712},
        4: {"LHR": 712, "CDG": 745, "FCO": 631, "BCN": 590, "AMS": 845, "HND": 1502, "BKK": 1145, "DXB": 740},
    }

    base = date(2027, 3, 25)
    window = [base + timedelta(days=i) for i in [0, 2, 4]]
    fake_results: list[dict] = []
    for d in window:
        offset = (d - base).days
        prices = date_prices[offset]
        for code, (city, airline, dur) in template.items():
            price = prices[code]
            lo, hi = typical_ranges[code]
            if price < lo:
                level = "low"
            elif price > hi:
                level = "high"
            else:
                level = "typical"
            fake_results.append({
                "destination": code,
                "destination_label": city,
                "outbound_date": d.isoformat(),
                "return_date": (d + timedelta(days=7)).isoformat(),
                "price": price,
                "airlines": [airline],
                "stops": 0,
                "duration_minutes": dur,
                "search_url": f"https://www.google.com/travel/flights?q=JFK+to+{code}",
                "price_insights": {"price_level": level, "typical_price_range": [lo, hi], "lowest_price": price},
            })
    send_email(window, fake_results)
    print(f"Test email sent ({len(fake_results)} fake rows across {len(window)} dates). Check your inbox.")
