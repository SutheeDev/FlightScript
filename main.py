import sys
from datetime import date, timedelta
import calendar

from flights import search_cheapest
from email_sender import send_email


def add_months(d: date, months: int) -> date:
    """
    Add calendar months to a date. If the target month doesn't have
    today's day-of-month, snap to the last valid day of that month.
    """
    target_month = d.month + months
    target_year = d.year
    while target_month > 12:
        target_month -= 12
        target_year += 1
    last_day = calendar.monthrange(target_year, target_month)[1]
    target_day = min(d.day, last_day)
    return date(target_year, target_month, target_day)


def get_target_window(today: date) -> list[date]:
    """
    Return the 7-day outbound date window for this week's run.
    Starts at today + 10 months, runs 7 consecutive days.
    """
    start = add_months(today, 10)
    return [start + timedelta(days=i) for i in range(7)]


def run(dry_run: bool = False) -> None:
    today = date.today()
    window = get_target_window(today)
    print(f"Today: {today.isoformat()}")
    print(f"Window: {window[0].isoformat()} to {window[-1].isoformat()}")

    if dry_run:
        print("Dry run - skipping SerpApi calls and email.")
        for d in window:
            print(f"  {d.isoformat()}")
        return

    all_results: list[dict] = []
    all_errors: list[dict] = []
    for i, d in enumerate(window, 1):
        print(f"[{i}/{len(window)}] Outbound {d.isoformat()}...")
        results, errors = search_cheapest(d)
        print(f"  {len(results)} results, {len(errors)} errors")
        all_results.extend(results)
        all_errors.extend(errors)

    print(f"Total: {len(all_results)} results, {len(all_errors)} errors. Sending email...")
    send_email(window, all_results, errors=all_errors)
    print("Done.")


if __name__ == "__main__":
    run(dry_run="--dry-run" in sys.argv)
