#!/usr/bin/env python3
"""tests/conftest.py — 共享 fixture（v24 · 2026-11-28 修「CI 长期红」）

新增 require_real_books 的原因：
    CI 的 pgvector 容器是**空库** —— config/init_db.sql 只有 CREATE，0 条 INSERT/COPY。
    而 tests 里有一批集成测试断言真实书籍数据，比如：
        「book 27 应该至少有 40 个 chunk」
        「库里至少要有一本有 summary + script 的书」
    → 空库必然断言失败 → test job exit 1 → CI 从 2026-08-22 起一直红着，
      而没人去修（因为「测试失败」看起来像是代码坏了，其实是环境没数据）。

    现在这些测试显式依赖 require_real_books：
        库里有书 → 真跑，断言照旧生效
        库是空的 → skip（不算失败），并在报告里说清楚为什么跳过
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
for _p in (ROOT / "scripts", ROOT / "web"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))


@pytest.fixture(scope="session")
def db_pool():
    """共享 DB 连接池（各测试模块里同名的 fixture 会覆盖这个兜底版）"""
    from config_loader import load_config
    import db as db_mod
    cfg = load_config(str(ROOT / "config" / "config.yaml"))
    db_mod.init_pool(cfg["database"])
    return db_mod


@pytest.fixture(scope="session")
def require_real_books(db_pool):
    """库里必须有书数据，否则跳过依赖真实数据的集成测试

    注意：db_pool 依赖的是 config/config.yaml，而那个文件在 .gitignore 里（带真实密钥），
    CI 里没有 —— 但 load_config 会自动 fallback 到 config.example.yaml，
    再由 DB_* 环境变量覆盖成 CI 的 pgvector 服务，所以连接本身是通的。
    """
    import db
    with db.get_cursor() as cur:
        cur.execute("SELECT COUNT(*) AS n FROM books")
        row = cur.fetchone()
        n = row["n"] if isinstance(row, dict) else (row[0] if row else 0)
    if not n:
        pytest.skip(
            "库里没有书数据（CI 用的是 init_db.sql 建的空库，只建表不灌数据），"
            "跳过依赖真实数据的集成测试"
        )
    return db_pool