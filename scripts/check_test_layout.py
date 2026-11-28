#!/usr/bin/env python3
"""测试布局闸门 —— 防止「有测试文件，但 CI 根本不跑」

2026-11-28 的发现（这闸门就是为它立的）：
    scripts/test_regression_2026_08_25.py 和 tests/ 那份重名。
    pytest.ini 里的 testpaths = tests 让它**从来没被收集过** ——
    29 个用例躺在仓库里没人跑，而且它还是旧版本（空库下会崩）。
    「有测试」和「测试被跑了」是两件事，后者没人盯着就会静默丢失。

所以这里查两件事：
    1. 仓库里所有 test_*.py / *_test.py 必须在 tests/ 底下
       （在别处 = 不会被 pytest 收集 = 白写）
    2. 每个测试文件至少要有一个 def test_xxx
       （空文件 / 只有 fixture 的文件 = 静默失效）

退出码 1 = 有问题，CI 立刻红。

用法：
    python scripts/check_test_layout.py
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 这些目录不参与扫描
SKIP_DIRS = {
    ".git", "__pycache__", ".pytest_cache", ".ruff_cache", "node_modules",
    ".venv", "venv", "dist", "data", "books", "mindmaps", "tts", "logs",
    "static", "examples",
}

TEST_FILE_RE = re.compile(r"^(test_.*|.*_test)\.py$")
TEST_FUNC_RE = re.compile(r"^\s*(async\s+)?def\s+(test_\w+)", re.M)


def find_test_files():
    found = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            if TEST_FILE_RE.match(name):
                found.append(os.path.join(dirpath, name))
    return sorted(found)


def main():
    files = find_test_files()
    problems = []

    if not files:
        problems.append("一个测试文件都没找到 —— 是不是路径/规则写错了？")

    for path in files:
        rel = os.path.relpath(path, ROOT)
        # 规则 1：必须在 tests/ 下
        if not rel.startswith("tests" + os.sep):
            problems.append(
                "孤儿测试文件（不会被 pytest 收集）：%s —— "
                "要么挪进 tests/，要么删掉" % rel
            )
            continue
        # 规则 2：至少有一个测试函数
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as handle:
                content = handle.read()
        except OSError as exc:
            problems.append("读不了 %s：%s" % (rel, exc))
            continue
        if not TEST_FUNC_RE.search(content):
            problems.append("测试文件里一个 test_ 函数都没有（空壳）：%s" % rel)

    print("=" * 62)
    print("测试布局闸门")
    print("=" * 62)
    print("扫到测试文件 %d 个：" % len(files))
    for path in files:
        print("  %s" % os.path.relpath(path, ROOT))
    if problems:
        print("-" * 62)
        for item in problems:
            print("  [FAIL] %s" % item)
        print("")
        print("发现 %d 个布局问题 —— 闸门不通过" % len(problems), file=sys.stderr)
        return 1
    print("")
    print("布局正常：所有测试文件都在 tests/ 下且都有用例")
    return 0


if __name__ == "__main__":
    sys.exit(main())
