"""下载 Pyodide 运行时与所需 Python 包，放到 web-static/vendor/pyodide/。

作者: @德德Dellyla

用法:
    python vendor_pyodide.py
"""

import json
import sys
import urllib.request
from pathlib import Path

BASE_URL = "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/"
OUT_DIR = Path(__file__).resolve().parent / "web-static" / "vendor" / "pyodide"
PACKAGES = ["numpy", "pandas", "scipy"]

RUNTIME_FILES = [
    "pyodide.asm.mjs",
    "pyodide.asm.wasm",
    "python_stdlib.zip",
    "pyodide-lock.json",
]


def fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "wow-gear-solver-vendor"})
    with urllib.request.urlopen(request, timeout=120) as response:
        return response.read()


def download(name: str, url: str) -> int:
    target = OUT_DIR / name
    data = fetch(url)
    tmp = target.with_suffix(target.suffix + ".part")
    tmp.write_bytes(data)
    tmp.replace(target)
    print(f"  {name:<70} {len(data) / 1048576:6.1f} MB")
    return len(data)


def collect_packages(lock: dict) -> list[str]:
    packages = lock.get("packages", {})
    needed: set[str] = set()
    stack = list(PACKAGES)
    while stack:
        name = stack.pop()
        if name in needed:
            continue
        info = packages.get(name)
        if not info:
            raise SystemExit(f"Pyodide 包不存在: {name}")
        needed.add(name)
        stack.extend(info.get("depends") or [])
    return sorted(needed)


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    print(f"目标目录: {OUT_DIR}")
    print("读取 pyodide-lock.json…")
    lock_bytes = fetch(BASE_URL + "pyodide-lock.json")
    lock = json.loads(lock_bytes.decode("utf-8"))

    total = 0
    print("下载运行时…")
    for name in RUNTIME_FILES:
        total += download(name, BASE_URL + name)

    print("下载 Python 包…")
    for name in collect_packages(lock):
        info = lock["packages"][name]
        total += download(info["file_name"], BASE_URL + info["file_name"])

    print(f"\n完成：{total / 1048576:.1f} MB -> {OUT_DIR}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001
        print(f"下载失败: {exc}", file=sys.stderr)
        raise
