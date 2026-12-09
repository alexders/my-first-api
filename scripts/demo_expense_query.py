"""验证支出查询函数。"""

from datetime import date

from my_first_api.db import SessionLocal
from my_first_api.services.expenses import format_expense, query_expense


def main():
    db = SessionLocal()

    try:
        rows = query_expense(
            db,
            conversation_id=3,
            date_from=date(2026, 12, 2),
            date_to=date(2026, 12, 3),
        )
        print(format_expense(rows))
        rows = query_expense(
            db,
            conversation_id=3,
            date_from=date(2026, 12, 2),
            date_to=date(2026, 12, 3),
            category="餐饮",
        )
        print(format_expense(rows))
    finally:
        db.close()


if __name__ == "__main__":
    main()
