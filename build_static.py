"""把最新的求解器与装备数据同步到 web-static/。

作者: @德德Dellyla

用法:
    python build_static.py
"""

import shutil
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
OUT_DIR = BASE_DIR / "web-static"

FILES = ["solve_gear.py", "solver_items.csv", "solver_sets.csv"]


def main() -> None:
    if not OUT_DIR.exists():
        raise SystemExit(f"找不到静态版目录: {OUT_DIR}")
    for name in FILES:
        src = BASE_DIR / name
        if not src.exists():
            raise SystemExit(f"缺少文件: {src}")
        shutil.copy2(src, OUT_DIR / name)
        print(f"同步 {name} -> web-static/{name}")


if __name__ == "__main__":
    main()
