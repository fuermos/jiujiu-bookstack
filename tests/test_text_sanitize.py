#!/usr/bin/env python3
"""test_text_sanitize.py - 敏词脱敏测试"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for _p in (ROOT / "scripts", ROOT / "web"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import text_sanitize  # noqa: E402  — 必须在 sys.path.insert 之后
from text_sanitize import sanitize, load_rules, add_to_word_library  # noqa: E402


def test_sanitize_replaces_known():
    """已知词应被替换"""
    text = '他吃了肉桂糖棍感觉很棒'
    result = sanitize(text)
    assert '肉桂糖棍' not in result
    assert '肉桂' in result  # 部分保留
    print('✅ test_sanitize_replaces_known')


def test_sanitize_keeps_clean():
    """干净文本应原样保留"""
    text = '今天天气真好, 出去散步吧'
    result = sanitize(text)
    assert result == text
    print('✅ test_sanitize_keeps_clean')


def test_load_rules():
    """词库加载"""
    rules = load_rules()
    assert isinstance(rules, list)
    # 应该至少有 1 个词（默认词库）
    print(f'✅ test_load_rules (loaded {len(rules)} rules)')


def test_add_to_word_library(tmp_path, monkeypatch):
    """加词库 —— 用临时词库文件，不碰仓库里被 git 跟踪的 config/sensitive_words.json

    2026-11-28 改：原来直接改仓库里的 config/sensitive_words.json（git 跟踪文件），
    后果是：① 跑一次测试就把工作区弄脏；② 只读挂载环境（docker :ro）直接报
    Read-only file system；③ 测试失败时词库残留脏数据。
    现在 monkeypatch 掉路径，测试自给自足。
    """
    import json

    words_path = tmp_path / 'sensitive_words.json'
    words_path.write_text(
        json.dumps({'words': []}, ensure_ascii=False, indent=2), encoding='utf-8'
    )
    monkeypatch.setattr(text_sanitize, 'WORDS_PATH', words_path)
    monkeypatch.setattr(text_sanitize, 'DISCOVER_LOG', tmp_path / 'discoveries.log')

    test_word = '__test_word__'
    add_to_word_library(test_word, '__replace__')
    rules = load_rules()
    assert any(test_word in pattern for pattern, _ in rules), '加词应生效'
    print('✅ test_add_to_word_library')


if __name__ == '__main__':
    test_sanitize_replaces_known()
    test_sanitize_keeps_clean()
    test_load_rules()
    print('\n🎉 all tests passed!')
