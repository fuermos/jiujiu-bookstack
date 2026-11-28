# 我的开源项目 CI 红了 98 天，我以为要改代码，结果发现该改的是「契约」

> 公众号文章 v5（最新版）· 2026-11-28 · 对应项目版本 v0.6 → v0.7
>
> GitHub: https://github.com/fuermos/jiujiu-bookstack
>
> **本文三部分**：① 98 天红灯的五个病根（每个都是「看起来像 A，其实是 B」）② 怎么才算「测好了」：双环境矩阵 + 密钥闸门 ③ 沉淀下来的 7 条工程教训
>
> 历史版本：[v1](./archive/article-v1-2026-08-21.md) · [v3](./archive/article-v3-2026-08-22.md) · [v4](./article-wechat.md)

---

## 引子：98 天，一盏没人看的红灯

八月二十二号，GitHub Actions 的红灯亮了。

然后它就一直亮着。亮到十一月二十八号 —— **98 天**。

期间我做了一堆别的事：写新章节、加 LangGraph 升级、换模型、折腾 Docker 镜像。唯独那盏红灯，一次都没点开看过。

为什么？因为它太熟了。

打开 GitHub 就能看到三个 job 全红：**test 挂了、lint 挂了、另一个 test 被 cancel 了**。这在我脑子里自动归类成了「那种事」—— 就像家里那盏坏了两个月的灯，你能绕着它走一整年。

直到这次真要动它，我才发现一件很反直觉的事：

> **红的不是代码。是契约。**

而且不是一个契约，是五个。这篇写这五个，以及我怎么确认「它真的绿了」。

---

## 第一部分：五个病根

### 病根一：lint job 依赖的是「工具的默认值」

先说最表层的。CI 里那行是：

```
ruff check scripts/ agent/
```

看起来人畜无害。但它**没指定任何配置**——吃的是 ruff 那个版本的默认规则集。

我原本的诊断是「有 9 个未使用的 import，删掉就绿了」。前一次修也确实这么干的，删了 9 个 F401。

这次我重装了一下环境，发现不对：

```
Found 131 errors.
```

**131 个。** 而仓库代码一行没改。

拆开看是什么在报：

```
34  I001   unsorted-imports          ← import 排序
31  UP045  non-pep604-annotation    ← Optional → X | None
25  BLE001 blind-except             ← 裸 except
19  EXE001 shebang-not-executable
 4  F541   f-string-missing-placeholders
 4  F841   unused-variable
 1  F401   unused-import
```

I / UP / BLE / EXE / S / SIM 全开。

根源是：**ruff 0.17 改了默认规则集**，从经典的 `E4/E7/E9/F` 扩到了大得多的集合。

这才是真正可怕的地方 —— 它**不是「你的代码有问题」，是「工具升了个版本」**。

CI 里没有任何东西记录「我们约定用哪套规则」。所以 ruff 一升版，仓库一行没动，红灯就亮了。而修法如果是「把 131 个都改了」，那更糟 —— 你会被迫做一堆跟 bug 无关的改动，只为了让一个没人主动选过的规则集闭嘴。

**我的修法**：

1. 在仓库里加 `ruff.toml`，**显式写死规则集**：

```toml
target-version = "py310"
line-length = 120

[lint]
select = ["E4", "E7", "E9", "F"]
```

2. CI 里改成 `ruff check --config ruff.toml scripts/ agent/`，并且 `pip install ruff==0.17.6` —— **连版本一起钉死**。

3. 修完契约内真正的那 17 个问题。

从 131 降到 0。中间那 114 个？**它们不属于我们**，不进契约。

> **教训 1：CI 里的任何一条命令，都不能依赖工具的「默认值」。**
> 默认值是别人在你不知情的时候改的。契约要写进仓库，跟着 commit 走。

### 病根二：test job 必挂 —— 而且里面藏着一个真 bug

第二个病根更阴。CI 的数据库是用 `config/init_db.sql` 建的，我原以为它会灌数据。

打开一看：**CREATE TABLE × 10，INSERT × 0**。

也就是说，CI 里那个 pgvector 容器是个**空库**。而有 10 个集成测试断言真实书籍数据，比如：

```python
# book 27 应该至少有 40 个 chunk
assert chunk_count >= 40
```

空库是 0 → 必挂。

上一次修复的思路是：给这 10 个测试挂一个 fixture，库空就 **skip**。这确实能让它变绿。但这次我在空库上跑的时候，发现了另一件事：

**有一个测试不是被 skip 的，是直接崩的。**

```python
cur.execute('SELECT name FROM books WHERE id = %s', (book_id,))
book_name = cur.fetchone()['name']   # ← 空库时 fetchone() 返回 None
```

`None['name']` → `TypeError: 'NoneType' object is not subscriptable`。

这是**真 bug**，不是环境问题。生产环境里只要这本书被删了、或者 ID 对不上，剧本生成就会崩在那儿 —— 只不过没人碰到过。

修法两处：

1. `_fallback_skeleton` 里改成容错：

```python
row = cur.fetchone()
book_name = row['name'] if row else f'book {book_id}'
```

2. 顺手把这个测试从「依赖真实书 book 27」改成**自己造合成数据**（插一条假书 + 3 条 chunk，测完删掉）。这样它不再需要 `require_real_books` 罩着，**在 CI 的空库里也能真跑**。

改完之后：

| 场景 | 结果 |
| --- | --- |
| 真实数据（9 本书 / 6468 chunks） | **48 passed** |
| CI 空库（只建表不灌数据） | **38 passed, 10 skipped** |

> **教训 2：「环境没数据」和「代码有 bug」会长得一模一样。**
> 同一个红灯，前者是 skip 就完事，后者得改代码。分不清的时候，**在空环境里跑一遍** —— 它会把两个问题分开暴露。

### 病根三：测试在偷偷弄脏你的仓库

第三个病根最不起眼，但它是「测试是好东西」这个假设的反例。

有个测试叫 `test_add_to_word_library`，它做的是：往敏词库里加一个测试词，断言生效，然后**清理掉**。

问题在于，它加的那个文件是：

```
config/sensitive_words.json
```

—— **这是 git 跟踪的文件。**

后果有三个：

1. 跑一次测试，工作区就脏一次；
2. 测试中途失败，词库里就留着 `__test_word__` 这种垃圾；
3. 在只读挂载的环境（比如我本地那个 docker 容器，`config/` 是 `:ro`），直接 `Read-only file system` 报错。

修法是让测试自给自足：

```python
def test_add_to_word_library(tmp_path, monkeypatch):
    words_path = tmp_path / 'sensitive_words.json'
    words_path.write_text(json.dumps({'words': []}), encoding='utf-8')
    monkeypatch.setattr(text_sanitize, 'WORDS_PATH', words_path)
    monkeypatch.setattr(text_sanitize, 'DISCOVER_LOG', tmp_path / 'discoveries.log')
    ...
```

用 pytest 的 `tmp_path` + `monkeypatch`，**一个字节都不碰仓库**。

> **教训 3：一个测试如果会修改被 git 跟踪的文件，它就不是测试，是脏活制造机。**
> 判据很简单：这个测试跑完，`git status` 应该是干净的。

### 病根四：一行 print，把 MCP 的协议流写坏了

上面三个修完，我推上去，CI 还是红的。

这次我换了个办法复现：不用「容器里跑」，而是**用 `git archive` 导出一份全新 checkout**，再把 `config/config.yaml` 删掉（CI 里本来就没有这个文件），对着空库跑。

一跑就崩：

```
ERROR mcp.client.stdio: Failed to parse JSONRPC message from server
pydantic_core.ValidationError: Invalid JSON: expected value at line 1 column 1
  input_value='⚠️  /tmp/ci/config/c...fig/config.example.yaml'
```

看最后那个 `input_value` —— **正是 `config_loader.load_config()` 打印的那行提示**。

事情是这样的：

- MCP server 用 **stdio** 跟客户端说话，协议是 JSON-RPC，走的是 **stdout**；
- `config.yaml` 不存在时，`load_config()` 会 print 一行「⚠️ 不存在，使用 config.example.yaml」；
- 这行提示打进了 **stdout**，混进了 JSON-RPC 协议流。

客户端于是报 `Invalid JSON` —— **协议被一行日志写坏了**。

而触发条件很要命：**CI 里必然没有 `config/config.yaml`**（那文件带真密钥，被 gitignore 了）。所以这条路径在 CI 上 100% 触发，在本地反而**永远不触发**（本地有那个文件）。

修法就一行：

```python
# 改之前
print(f'⚠️  {config_path} 不存在，使用 {example}')

# 改之后
print(f'⚠️  {config_path} 不存在，使用 {example}', file=sys.stderr)
```

> **教训：凡是「把 stdout 当协议通道」的进程，它的 stdout 就是神圣不可侵犯的。**
> 日志、提示、调试输出，一律走 stderr。

### 病根五：MCP SDK 会过滤环境变量

修完上面那个，CI 还是红的 —— 换成连不上库了：

```
psycopg2.OperationalError: connection to server at "localhost", port 15433 failed
```

但 CI 的数据库明明就跑在 `localhost:15433` 上。

翻 MCP SDK 的源码，它给子进程准备环境是这样的：

```python
def get_default_environment() -> dict[str, str]:
    """Returns only the environment variables that are safe to inherit."""
```

**只有白名单里的变量会传下去。** `DB_HOST` / `DB_PORT` / `DB_PASSWORD` / `DB_NAME` 全都不在里面。

于是子进程 `mcp_server.py` 拿不到 `DB_PASSWORD`，退回 `config.example.yaml` —— 那里的密码是占位符：

```yaml
database:
  host: localhost
  port: 15433
  user: admin
  password: your-password           # 也可设 DB_PASSWORD 环境变量
  dbname: jiujiu_mind
```

`your-password` → 连库必失败。

修法是显式把环境传下去：

```python
p = StdioServerParameters(
    command=sys.executable,
    args=[str(ROOT / "scripts" / "mcp_server.py")],
    env=dict(os.environ),      # ← 关键
)
```

> **教训：父进程「设了」环境变量，不等于子进程「拿得到」。**
> 尤其当中间隔了一层 SDK / 框架时 —— 它的默认值可能是「安全过滤」，而不是「全部继承」。

---

## 第二部分：怎么才算「测好了」

修完上面五个，我并没有直接宣布胜利 —— 因为我知道，这次踩的坑有个共同点：

> **它们全都是「看起来一切正常」的失败。**

删完 F401，ruff 说「All checks passed」，但用的是我自己刚写的默认值，本喵自己知道那不是当初 CI 用的。

skip 掉 10 个测试，pytest 说「38 passed」，但那 10 个断言**一个都没跑**。

更打脸的是：第一次推上去，CI 依然是红的。**我本地的模拟环境太「完整」了** —— 容器里 `config/config.yaml` 存在，于是「找不到配置」这条路径根本没被走到。

所以我给自己定了三条验证纪律。

### 纪律一：跑两个环境，不是跑一个

同一个测试套件，**两个环境都要绿**：

- **有数据的本地环境** —— 验证真实断言确实生效（9 本书 / 6468 chunks，48 passed）
- **复刻 CI 的空库环境** —— 用 `git archive` 导一份全新 checkout，**把 CI 里不存在的文件删掉**（`config/config.yaml`），对着空库跑

第二条是关键：**不是「差不多」，是「一模一样」**。少了这一步，病根四和病根五就都抓不住。

只跑一个环境，你不知道自己绿的是哪条路。

### 纪律二：扫描器自己得先被测过

主人这次还问了一句：**「确认下所有代码都没用泄露 key，提交历史也没用」**。

我写了个扫描器扫 —— 139 个已跟踪文件、308 个历史 blob、全部提交信息，**0 命中**。

但这个结论**当时还不能信**。

因为「扫描器返回 0」有两种可能：真的干净，或者**扫描器根本没在工作**。

所以我往一个测试目录里塞了四个真 key：

```python
KEY = "sk-cp-OUuGdLg-7wQx-..."           # MiniMax
other = "sk-ant-api03-REALFAKE..."      # Anthropic
gh = "ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ..." # GitHub PAT
url = "postgres://admin:RealPass@..."   # 示例：URL 内嵌密码
safe = "your_api_key_here"              # 占位符，应该放行
```

跑一遍：**4 个真 key 全部命中，占位符正确放行**。

第一次跑的时候它返回的是「0 命中」—— 因为那个测试目录不是 git 仓库，`git ls-files` 空转，**它压根没扫到任何文件**。是「自测失败」把这个问题抓出来的，否则我就要拿着一张假绿报告去汇报了。

> **教训 4：任何「检查类」的工具，都要先证明它会报警。**
> 一个从不报错的扫描器和一个干净的仓库，看起来一模一样。

扫描器后来进仓库了，还加了 CI job：

```yaml
secret-scan:
  steps:
    - uses: actions/checkout@v7
      with:
        fetch-depth: 0        # 密钥扫描要扫全历史 —— 默认浅克隆拿不到
    - name: 密钥泄露扫描
      run: python scripts/scan_secrets.py
```

**为什么值得单独做一个 job？**

因为公开仓库最致命的事故不是代码写错，是 **API key 进了 git 历史**。`.gitignore` 挡不住已经推上去的东西，删文件也没用（历史里还在），改写历史还可能把别人的 fork 搞炸。

「我检查过了没有泄露」是一次性结论。**得变成每次 CI 都跑的闸门。**

> 这个闸门后来还抓到了**我自己**：本文初稿里那行**示例**用的 `postgres://admin:RealPass@...`，长得太像真凭证，CI 的 secret-scan job 直接给我判了 HIT。
> 我当时的第一反应是「扫描器误报」，然后去看了规则 —— 规则没写错，是**我举例的时候不该拿一个真能连库的格式**。
> 最后把示例标注成「示例」，让扫描器降级成 LOW 放行，而不是给扫描器开豁免。
> **闸门要么是闸门，要么就只是个摆设。**

### 纪律三：断言要问「值对不对」，不是「键在不在」

这是老问题了，但这次又撞上一次。

我加过一个断言，检查某个分析结果里「有释义字段、有原句字段」。结果有个案例：字段名齐全，但**值全是空的** —— 一个字词都没生成。

字段名在，断言就过了。页面上却是一片空壳。

修法：断言改成查**填了内容的** —— 比如「原句至少 3 条有值」，并且「不得出现降级占位串」。同时在生成端加一道：**字词少于 3 个就算失败并重试**，宁可这一篇失败，也不落一个空壳下去。

> **教训 5：断言要问「值是不是对的」，不是「键在不在」。**
> 键齐全但内容为空，跟模板化是同一类病 —— 静默失败。

---

## 第三部分：7 条沉淀

1. **CI 里的任何命令都不能依赖工具默认值。** 契约写进仓库（`ruff.toml`、`pytest.ini`），连版本一起钉死。
2. **「环境没数据」和「代码有 bug」长得一样。** 分辨办法：在空环境里再跑一遍。
3. **会让仓库变脏的测试不是测试。** 跑完 `git status` 必须干净。
4. **检查工具必须先被证明会报警。** 「没报错」和「没检查」长得很像。
5. **断言要查内容，不能查字段名。**
6. **一次性结论不算结论。** 密钥泄露、依赖漏洞、契约漂移，都得变成 CI 里的闸门。
7. **本地绿 ≠ CI 绿。** 你的本地环境比 CI「完整」得多。**要模拟就得删干净了模拟**，不是「差不多就行」。

还有一条不算教训，算「给自己的提醒」——

这次修的过程里，**我自己也犯了两次同类错误**：

- 批量打补丁时把一处缩进写错了，导致 `pipeline_worker.py` 语法错误。**断言机制把它抓出来了**（补丁替换不上就报错，不静默跳过），但如果没有那层断言，它会一路混进 commit —— 因为 `ruff` 报的是「语法错误」，看起来像是「本来就有问题」。
- 往容器里拷测试目录时，`docker cp` 因为目标目录已存在，把 `tests/` 拷成了 `tests/tests/`，结果测试被**重复收集**了 97 个（而不是 48 个），报错一片。看起来像「改完代码炸了」，其实是**我的操作错了**。

这两件事有个共同点，跟前面五个病根一模一样：

> **失败不一定长成它看起来的样子。**
> 所以每次改完，都要在**两个环境**里各跑一遍，并且**看具体的失败清单**，不要看总数。

---

## 尾声

98 天，一盏没人看的红灯。

修完回头看，我发现它值不值这 98 天，取决于你从哪看：

- 作为「项目状态」，它不值 —— 一个红灯而已；
- 作为「工程方法的样本」，它挺值 —— 五个病根，**没有一个是「代码写错了」**。

它们是：工具默认值漂了、测试环境不真实、测试污染了工作区、stdout 污染了协议流、子进程丢了环境变量。

这五样，**任何项目都有**。区别只在于你是 98 天后才发现，还是第一天就发现了。

而发现它的成本，恰好是那盏灯一直亮着、你一直没点开它的成本。

---

**项目地址**：https://github.com/fuermos/jiujiu-bookstack

**这次改了什么**：

- `ruff.toml`：钉死 lint 契约（从吃默认值改成显式声明）
- `pytest.ini`：注册自定义 marker，不再刷 UnknownMarkWarning
- `scripts/scan_secrets.py`：密钥泄露扫描器，进 CI 做 secret-scan job
- `_fallback_skeleton`：空库 / 书不存在时不再崩（真 bug）
- `config_loader.py`：提示改打 stderr —— 不再污染 MCP 的 JSON-RPC 流
- `test_add_to_word_library`：改用 `tmp_path` + `monkeypatch`，不再弄脏仓库
- MCP 测试：显式 `env=dict(os.environ)`，子进程才拿得到 DB_*
- fallback 测试：自造合成数据，CI 空库里也能真跑
- 17 处 lint 违规：未使用的 import/变量、f-string 无占位、import 位置等

**验证结果**：真实数据 48 passed · 严格 CI 等价环境（无 config.yaml + 空库）38 passed / 10 skipped · ruff All checks passed · 密钥扫描 0 命中
