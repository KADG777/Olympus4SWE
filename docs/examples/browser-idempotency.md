# 浏览器重试幂等性检查

对保存草稿和直接发布各跑一次。第一次 POST 已写入，但浏览器没有拿到响应。用户重试后，服务端应只保留同一条记录，界面应确认成功。

这是评审方主动运行的 Chromium 测试。它使用 Playwright 的 CDP 会话在响应阶段丢弃首个目标 POST 的回包，保留浏览器原始上传和会话。不加载产品提供的测试代码，不写入历史验收回执，也不改变现有 `OLYMPUS_BROWSER_SUITE` 的格式。

## 运行对照用例

```bash
uv sync --locked --group browser
uv run --no-sync playwright install chromium
OLYMPUS_REQUIRE_BROWSER_TESTS=1 uv run --no-sync pytest -q tests/unit/test_web_idempotency_browser.py
```

用例自带临时 HTTP 服务。它分别模拟正确去重、重复创建、替换 ID、改写内容、只显示成功却没重试等行为。用例通过表示评测器能分辨这些场景。要判断交付产品，还需运行下方的项目适配器。

## 接入项目

在隔离的本机实例中使用临时数据库和专门的测试身份。每个场景使用新上下文，设置 `service_workers="block"` 和有限的页面超时。先填好唯一标题、正文和必填图片等字段。一次只触发一个业务操作，避免自动保存、并发写入和其他网络模拟干扰观察。

下面的函数适用于测试账户初始为空、GET 同一路径可返回该账户完整集合的示例应用。按实际产品替换字段、按钮与读回接口。若接口有分页或预置数据，需要完整遍历并按独立的业务范围取数，保留重复项和错误内容。不要只取首条或按预期正文筛选。

```python
from urllib.parse import urljoin

from playwright.sync_api import expect
from tests.evals.browser_idempotency import Record, check_retry


def probe(page, kind, body):
    endpoint = {"drafts": "/api/drafts", "notes": "/api/notes"}[kind]
    url = urljoin(page.url, endpoint)
    action = "保存草稿" if kind == "drafts" else "发布"
    button = page.get_by_role("button", name=action, exact=True)
    status = page.get_by_role("status")

    def read():
        reply = page.request.get(url, max_redirects=0, timeout=5000)
        try:
            if not reply.ok:
                raise ValueError("readback unavailable")
            return [Record(row["id"], row["body"]) for row in reply.json()[kind]]
        finally:
            reply.dispose()

    def retry():
        expect(status).to_contain_text("重试")
        button.click()

    return check_retry(
        page, endpoint=endpoint, submit=button.click, retry=retry, read=read,
        expected=body, confirm=lambda: expect(status).to_contain_text("成功"),
    )
```

读回发生在浏览器等待响应时。使用 `page.request.get` 或独立的数据库查询，避免在 `read()` 里执行页面脚本发起 fetch，导致拦截回调互相等待。首个 POST 返回非 2xx 或读回出错时，页面收到原响应，检查记为证据不足。

若应用自行重试，传入 `retry=None`。路径须与同源 POST 精确匹配，不含查询参数。适用范围是两次 POST、同步可读的新建操作。ID 应为非空字符串。可将多个业务字段规范化为字符串，作为 `content` 和 `expected`，避免仅比对显示标题。

## 读懂结果

- `passed` 要求初始集合为空，首次成功写入和重试成功后各读回一条，ID 和预期内容一致，同时观察到重试响应与成功反馈。
- `failed` 表示重试收到错误响应，或读回内容、标识、数量不满足约定。
- `unverified` 表示缺少可靠证据，例如首次请求未成功、没观察到真实重试或读回失败。检查适配器、环境与数据隔离后再测。

`posts` 记录观察到的目标 POST 数。查看 `after_loss` 和 `after_retry` 可以发现首次 1 条、重试后 2 条的重复写入。缺少读回时计数为 `None`。只保留状态和计数，勿提交产品内容或凭据。
