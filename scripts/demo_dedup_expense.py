"""验证重复记账判重。"""

import asyncio
import logging

from my_first_api.services.agent import add_expense_tool

logging.basicConfig(level=logging.WARNING, format="%(message)s")
logging.getLogger("my_first_api.services.agent").setLevel(logging.INFO)


async def main():
    print("第 1 次:", await add_expense_tool(3, "2026-12-05", 30, "餐饮", "午饭"))
    print(
        "第 2 次（完全相同）:",
        await add_expense_tool(3, "2026-12-05", 30, "餐饮", "午饭"),
    )
    print(
        "第 3 次（金额不同）:",
        await add_expense_tool(3, "2026-12-05", 25, "餐饮", "午饭"),
    )
    print(
        "第 4 次（类别不同）:",
        await add_expense_tool(3, "2026-12-05", 30, "交通", "打车"),
    )


if __name__ == "__main__":
    asyncio.run(main())
