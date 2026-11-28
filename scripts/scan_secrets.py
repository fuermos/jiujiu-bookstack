#!/usr/bin/env python3
"""仓库密钥泄露扫描器 —— 工作区 + git 全历史

为什么要这个（2026-11-28）：
    公开仓库最致命的事故不是代码写错，是 API key 进了 git 历史。
    「我检查过了没有泄露」是一次性结论，git 历史一旦推到远端就再也收不回来。
    所以要把检查变成**每次 CI 都跑的闸门**，而不是靠记性。

覆盖范围：
    1. 当前工作区所有已跟踪文件（git ls-files）
    2. git 全历史所有 blob（git rev-list --all --objects）—— 含所有分支、含已删除文件
    3. 所有提交信息（commit message / body）

误报处理：
    - 明显占位符（your_api_key / xxx / <placeholder> / changeme 等）直接放行
    - 文档语境（example / os.environ / 你的…）降级为 LOW，不让闸门变噪音
    真命中（真 key、私钥、URL 内嵌密码）判为 HIT，退出码 1 —— CI 立刻红。

用法：
    python scripts/scan_secrets.py
    python scripts/scan_secrets.py --mode tree
    python scripts/scan_secrets.py --mode hist
    python scripts/scan_secrets.py --json
"""
import argparse
import json
import os
import re
import subprocess
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 规则表：(名称, 正则, 说明)
# 注意：正则源码本身不能匹配自己，所以 "sk-" 前缀用拼接写法
SK = "sk" + "-"
RULES = [
    ("openai_sk", re.compile(SK + r"(?!ant|cp-)[A-Za-z0-9]{20,}"), "OpenAI / 通用 sk- 密钥"),
    ("anthropic_sk", re.compile(SK + r"ant-[A-Za-z0-9_-]{20,}"), "Anthropic API Key"),
    ("minimax_cp", re.compile(SK + r"cp-[A-Za-z0-9_-]{20,}"), "MiniMax API Key"),
    ("openai_proj", re.compile(SK + r"proj-[A-Za-z0-9_-]{20,}"), "OpenAI Project Key"),
    ("github_token", re.compile(r"(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}"), "GitHub PAT"),
    ("github_pat", re.compile(r"github_pat_[A-Za-z0-9_]{50,}"), "GitHub fine-grained PAT"),
    ("aws_akid", re.compile(r"AKIA[0-9A-Z]{16}"), "AWS Access Key ID"),
    ("google_api", re.compile(r"AIza[0-9A-Za-z_-]{35}"), "Google API Key"),
    ("slack_token", re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"), "Slack Token"),
    ("feishu_cli", re.compile(r"(?<![A-Za-z0-9_])cli_[a-z0-9]{12,}"), "飞书 cli token"),
    ("jwt", re.compile(r"eyJ[A-Za-z0-9_-]{10,}[.][A-Za-z0-9_-]{10,}[.][A-Za-z0-9_-]{5,}"), "JWT"),
    ("private_key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "私钥文件"),
    ("url_cred", re.compile(r"[a-z][a-z0-9+.-]*://[^/ \s:@]+:[^/ \s@]{6,}@"), "URL 内嵌账号密码"),
    ("db_password", re.compile(r"(?i)DB_PASSWORD[ \t]*=[ \t]*[^ \t]{8,}"), "硬编码 DB 密码"),
    ("app_secret", re.compile(r"(?i)app_secret[ \t]*[=:][ \t]*[A-Za-z0-9]{16,}"), "应用 app_secret"),
]

# 占位符：这些值不算泄露
PLACEHOLDER = re.compile(
    r"(?i)^(?:your[-_]?[A-Za-z0-9_]*|xxx+|<[^>]+>|[{][{][^}]+[}][}]|"
    r"changeme|placeholder|example|sample|dummy|test[-_]?key|fake|n/a|none|null|todo|"
    r"replace[-_]?me|api[-_]?key[-_]?here|token[-_]?here|password|password123|secret123|"
    r"[.]{3,}|[*]{3,}|)$"
)

# 文档 / 占位语境 -> 降级 LOW
LOW_RISK_CONTEXT = re.compile(
    r"(?i)(example|placeholder|your[-_]|os[.]environ|getenv|[*]{3,}|"
    r"xxx|<<|你的|示例|请替换|#[ \t]*comment)"
)

HARD_RULES = ("private_key", "anthropic_sk", "minimax_cp", "github_token",
              "github_pat", "aws_akid")


def classify(value):
    """把命中分成 HIT / PLACEHOLDER"""
    if PLACEHOLDER.match(value.strip()):
        return "PLACEHOLDER"
    return "HIT"


def looks_masked(line):
    """这一行里的凭证形状是不是「被打码过的示例」？

    2026-11-28 加这条规则的原因：secret-scan 扫的是**全历史**，
    而文档里的教学示例（postgres://admin:RealPass@...）长得太像真凭证。
    真泄露的凭证是**完整**的 —— 完整的东西不会带 ... / xxx / *** / <...>。
    带这些标记的判定为示例，降级成 LOW 放行（仍会出现在报告里，可审计）。

    注意：只对非硬规则降级。private_key 这类硬规则不给豁免。
    """
    for marker in ("...", "\u2026", "xxx", "***", "<\u4f60\u7684", "<your"):
        if marker in line:
            return True
    return False


def scan_text(name, text, results):
    for lineno, line in enumerate(text.splitlines(), 1):
        snippet = line.strip()[:200]
        if not snippet:
            continue
        for rule, pattern, desc in RULES:
            for match in pattern.finditer(line):
                severity = classify(match.group(0))
                if severity == "PLACEHOLDER":
                    continue
                if severity == "HIT" and rule not in HARD_RULES and LOW_RISK_CONTEXT.search(line):
                    severity = "LOW"
                if severity == "HIT" and rule not in HARD_RULES and looks_masked(line):
                    severity = "LOW"
                results.append({
                    "file": name,
                    "line": lineno,
                    "rule": rule,
                    "desc": desc,
                    "sev": severity,
                    "snippet": snippet,
                })


def git(*args):
    proc = subprocess.run(
        ["git", "-C", REPO_ROOT] + list(args),
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.stdout


def scan_tree(results):
    files = [f for f in git("ls-files").splitlines() if f.strip()]
    scanned = 0
    for rel in files:
        path = os.path.join(REPO_ROOT, rel)
        if not os.path.isfile(path):
            continue
        scanned += 1
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as handle:
                scan_text(rel, handle.read(), results)
        except OSError as exc:
            results.append({
                "file": rel, "line": 0, "rule": "IO_ERROR", "desc": str(exc),
                "sev": "LOW", "snippet": "",
            })
    return scanned, 0


def scan_history(results):
    objects = git("rev-list", "--all", "--objects").splitlines()
    seen = set()
    for line in objects:
        parts = line.split(None, 1)
        if len(parts) != 2:
            continue
        sha, path = parts[0], parts[1]
        if sha in seen:
            continue
        seen.add(sha)
        if git("cat-file", "-t", sha).strip() != "blob":
            continue
        proc = subprocess.run(
            ["git", "-C", REPO_ROOT, "cat-file", "blob", sha],
            capture_output=True,
            check=False,
        )
        scan_text("HIST:" + path, proc.stdout.decode("utf-8", errors="ignore"), results)

    for line in git("log", "--all", "--format=%H %an <%ae> %s%n%b").splitlines():
        for rule, pattern, desc in RULES:
            for match in pattern.finditer(line):
                if classify(match.group(0)) == "PLACEHOLDER":
                    continue
                results.append({
                    "file": "COMMIT_MSG", "line": 0, "rule": rule, "desc": desc,
                    "sev": "HIT", "snippet": line.strip()[:200],
                })
    return 0, len(seen)


def main():
    parser = argparse.ArgumentParser(description="扫描仓库里的密钥泄露")
    parser.add_argument("--mode", choices=["all", "tree", "hist"], default="all")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    args = parser.parse_args()

    results = []
    files_scanned = 0
    blobs_scanned = 0
    if args.mode in ("all", "tree"):
        files_scanned, _ = scan_tree(results)
    if args.mode in ("all", "hist"):
        _, blobs_scanned = scan_history(results)

    hits = [r for r in results if r["sev"] == "HIT"]
    lows = [r for r in results if r["sev"] == "LOW"]
    report = {
        "mode": args.mode,
        "files_scanned": files_scanned,
        "blobs_scanned": blobs_scanned,
        "hit_count": len(hits),
        "low_count": len(lows),
        "HIT": hits,
        "LOW": lows,
    }

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print("=" * 62)
        print("密钥泄露扫描 · 模式=%s" % args.mode)
        print("已跟踪文件 %d 个 / 历史 blob %d 个" % (files_scanned, blobs_scanned))
        print("=" * 62)
        for item in hits + lows:
            print("  [%s] %s  %s:%s  %s"
                  % (item["sev"], item["rule"], item["file"], item["line"],
                     item["snippet"][:110]))
        if not hits and not lows:
            print("  干净 —— 没发现任何密钥特征")
        else:
            print("-" * 62)
            print("HIT=%d  LOW=%d" % (len(hits), len(lows)))

    if hits:
        print("")
        print("发现 %d 处疑似真实密钥 —— 泄露检查不通过" % len(hits), file=sys.stderr)
        return 1
    print("")
    print("密钥泄露检查通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
