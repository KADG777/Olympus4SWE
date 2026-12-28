# 同一草稿的多标签页编辑检查

同一用户在 A、B 两个标签页打开同一条草稿。B 先更新正文并保存。A 可能保留旧数据，因此需要单独验证重进草稿和继续编辑两条路径。每次使用一个临时实例或独立的新草稿。

| 场景 | A 的动作 | 必须观察到的结果 |
| --- | --- | --- |
| 未编辑时重新打开 | 返回草稿箱，再打开同一条草稿 | 编辑器显示 B 的新正文，服务端内容不变 |
| 保存成功 | 只修改标题后保存 | 同一 ID 读回 A 的新标题和 B 的新正文 |
| 返回 409 或 412 | 只修改标题后保存 | 页面明确提示冲突，A 输入的标题仍在，服务端保留 B 保存的完整记录 |

## 运行独立对照

```bash
uv sync --locked --group browser
uv run --no-sync playwright install chromium
OLYMPUS_REQUIRE_BROWSER_TESTS=1 uv run --no-sync pytest -q tests/unit/test_web_concurrency_browser.py
```

这些用例使用本机临时服务和真实 Chromium，检验评测器能否识别旧缓存、丢失更新和虚假成功等情况。要验证交付产品，请另行接入它自己的编辑器和数据读取接口。

## 项目适配

评审方在仓外准备测试。创建同一浏览器上下文的两个独立页面，使用同一身份，等待两页都加载同一版本。使用临时数据库，关闭会干扰测量的额外写入。为页面、网络请求和提示设定有限的等待时间。

以下例子假设草稿有明确的 ID，只有一个保存按钮，详情接口能独立读回该记录。项目可以改用数据库查询或按 ID 查询完整列表。读回发生错误或结果不唯一时应报错，避免将缓存或不完整的数据当作证据。

```python
from urllib.parse import urljoin

from playwright.sync_api import TimeoutError

from tests.evals.browser_concurrency import Draft, check_tabs


def probe(first, second, draft_id, reopen=None):
    endpoint = f"/api/drafts/{draft_id}"
    url = urljoin(first.url, endpoint)

    def read():
        reply = first.request.get(url, timeout=5000, max_redirects=0)
        try:
            if not reply.ok:
                raise ValueError("readback unavailable")
            row = reply.json()["draft"]
            return Draft(row["id"], row["title"], row["body"])
        finally:
            reply.dispose()

    def current(page):
        form = page.locator("form[data-draft-id]")
        return Draft(
            form.get_attribute("data-draft-id"),
            form.get_by_label("标题").input_value(),
            form.get_by_label("正文").input_value(),
        )

    def conflict(page):
        try:
            page.get_by_role("alert").filter(has_text="版本冲突").wait_for(timeout=3000)
            return True
        except TimeoutError:
            return False

    return check_tabs(
        first, second, endpoint=endpoint, method="PUT", current=current, read=read,
        change_body=lambda page, text: page.get_by_label("正文").fill(text),
        change_title=lambda page, text: page.get_by_label("标题").fill(text),
        save=lambda page: page.get_by_role("button", name="保存草稿").click(),
        conflict=conflict, new_body="B 更新的正文", new_title="A 更新的标题",
        reopen=reopen,
    )
```

`reopen` 传入项目的导航函数，执行返回列表、点开原草稿、等待编辑器加载完成。用加载完成信号等待，不要以正文已经正确作为等待条件，否则旧缓存可能被误报为超时。使用全新数据再调用一次，省略 `reopen` 即可测试旧标签页保存。

`writer_status` 和 `editor_status` 分别记录 B、A 的写入响应码，重进场景下 A 无需写入。只有实际观察到约定结果才返回 `passed`。观察到旧内容、写入错误或冲突处理不完整会返回 `failed`。初态不一致、缺少网络响应、读回不可靠等返回 `unverified`。本模板独立运行，不写入历史验收回执。
