"""Move overdue cards into Risk once, for hosts where cron runs the check.

python -m app.overdue
"""

from app.main import check_overdue_once


def main() -> None:
    moved = check_overdue_once()
    print(
        f"Moved {len(moved)} overdue card(s) into Risk" + (f": {', '.join(moved)}" if moved else "")
    )


if __name__ == "__main__":
    main()
