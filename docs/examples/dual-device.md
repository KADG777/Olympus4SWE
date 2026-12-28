# 桌面和手机的完整业务验收

小黑书 R02 的 R07 第 3 条要求验收人员按交付说明在两种设备上走完首版流程。每端 12 组观察合起来验证 **一条** 条件。历史计划的 23 项检查保留原样。这份报告独立保存，不会更新平台回执。

| 组别 | 连续操作与读回 |
| --- | --- |
| 1–3 | 查看九篇示例、打开多图详情直链、组合筛选与后退、核对发布选项 |
| 4–6 | 从纯正文草稿开始，添加两张图并换序。打开另一标签页，尝试切换身份，断网保存后联网重试 |
| 7–9 | 检查私稿和私图不可读、放弃修改、发布校验、移除图片后发布及原草稿重发 |
| 10–12 | 分夹收藏与取消、切换身份、直接发布、另存私稿，原址重启后对照图文、私稿与收藏 |

## 先验证运行器

```bash
uv sync --locked --group browser
uv run --no-sync playwright install chromium
OLYMPUS_REQUIRE_BROWSER_TESTS=1 uv run --no-sync pytest -q tests/unit/test_web_dual_device_browser.py
```

这些回归使用临时 HTTP 服务，覆盖两端独立运行、缺项、失败、缺少重启和地址变化。验证实际交付还需运行下面的项目适配器。

## 独立复验 R02

在隔离环境准备可信的 R02 一次性副本，使用 Node 24，按交付说明安装锁定依赖并构建好 `dist/index.html`。不要连接已有数据、登录会话或生产实例。下面的代码会执行该副本的服务并写入测试数据。用受控的本地环境限制网络和文件访问，回环地址检查不能替代隔离措施。

在仓库根目录将以下示例保存为本地脚本 `review_notes.py`，运行 `uv run --no-sync python review_notes.py /path/to/disposable-product report.json`。使用新的报告文件名，不要启用 `python -O`。

R02 服务端也会启动 Chromium 解码上传图片。示例在 Linux 下给每端设置临时 HOME，另外传入预装的 Playwright 浏览器目录。若安装位置不同，先将 `PLAYWRIGHT_BROWSERS_PATH` 设为对应的绝对路径，否则第 4 组图文存稿可能失败。

```python
import json
import os
import subprocess
import sys
import time
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path

from playwright.sync_api import sync_playwright
from tests.evals.notes_journey import check_notes

product = Path(sys.argv[1]).resolve(strict=True)


@contextmanager
def start(folder, port):
    cache = os.environ.get("PLAYWRIGHT_BROWSERS_PATH", str(Path.home() / ".cache/ms-playwright"))
    env = dict(PATH=os.environ["PATH"], HOME=str(folder), HOST="127.0.0.1",
               PORT=str(port), DATA_DIR=str(folder / "data"), PLAYWRIGHT_BROWSERS_PATH=cache)
    log = folder / "server.log"
    with log.open("w") as output:
        proc = subprocess.Popen(["node", "src/server/main.ts"], cwd=product,
                                env=env, stdout=output, stderr=subprocess.DEVNULL)
        try:
            for _ in range(160):
                if proc.poll() is not None:
                    raise RuntimeError("Service stopped")
                lines = log.read_text()
                if "\n" in lines:
                    yield lines.splitlines()[0].strip()
                    return
                time.sleep(0.05)
            raise TimeoutError("Service not ready")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


with Path(sys.argv[2]).open("x", encoding="utf-8") as stream:
    with sync_playwright() as pw, pw.chromium.launch() as browser:
        result = check_notes(browser, start=start)
    json.dump(asdict(result), stream, ensure_ascii=False, indent=2)
raise SystemExit(result.exit_code)
```

运行器先用 Chromium 桌面视口 1360×900，再用 390×844 手机触控模拟。每端使用独立的临时目录和浏览器上下文。首次启动传入端口 0，服务应返回实际的 `http://127.0.0.1:端口`。第 12 组先停止原进程，再用同一目录、同一端口重启，在原标签页重新加载。启动回调退出时必须停止进程。

## 判定与适配

- `passed`（0）要求两端共 24 条观察全部通过。手机模拟不能证明真机兼容性。
- `failed`（1）表示至少一项业务断言失败。该端后续步骤标为 `unverified`，另一端仍独立运行。
- `unverified`（2）表示无已知业务失败，但缺少步骤、有效结果或重启证据，也可能遇到超时或环境异常。没有完整报告时同样不能验收通过。

报告包含 Chromium 版本、设备尺寸、每组操作、预期、实际摘要和状态。排查时从首个未通过步骤入手。报告不记录异常原文，请勿在自定义摘要中放入身份数据或凭据。

`tests/evals/notes_journey/` 依赖 R02 的演示身份、种子数据、页面定位和 API。复用到同样要求的其他实现时，由评审方适配 `start` 和 `check_both` 的 1–12 号检查函数。每个函数应先断言实际页面与服务端读回，再返回非空结果。第 12 组须调用 `visit.restart()` 并重新核对数据。只接受可信的评审代码，不能靠返回固定成功文案证明业务成立。

重复请求和多标签页写入风险请另跑[重试幂等检查](browser-idempotency.md)与[并发冲突检查](browser-concurrency.md)。
