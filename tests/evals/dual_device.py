"""Independent R07#3 desktop and mobile browser evaluation, run by the reviewer."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager, ExitStack
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Literal
from urllib.parse import urlsplit

if TYPE_CHECKING:
    from playwright.sync_api import Browser, Page


# Keep the required observations independent of an adapter's available actions.
STEPS = (
    ("首页与详情", "卡片与多图顺序完整，页面无横向溢出，详情直链可复现"),
    ("组合筛选", "组合查询命中唯一结果，刷新、空结果、清空和后退行为正确"),
    ("发布预设", "筛选和发布的城市、标签一致，城市单选、标签多选"),
    ("草稿续编", "正文可单独存稿，续编和刷新保留两图顺序与封面"),
    ("跨页切换", "继续编辑保留输入，其他标签页不能绕过未保存提示"),
    ("断网恢复", "离线保存失败保留身份和输入，重试切换后清除其他页私有内容"),
    ("草稿隔离", "另一身份不能读取私稿和私图，放弃修改后仍能恢复已存内容"),
    ("发布校验", "失败提示风险，刷新恢复已存稿，未保存的无效新稿不增加记录"),
    ("草稿发布", "移除的图不可读，原草稿不能再发布，另一身份能找到公开笔记"),
    ("收藏隔离", "分夹计数独立，取消一夹不影响另一夹，跨身份不可见"),
    ("直接发布", "新稿可直接发布，另存一篇私有草稿"),
    ("原址重启", "公开图文、私有草稿和另一身份的收藏保留，示例不重复"),
)
_DEVICES = (("desktop", 1360, 900), ("mobile", 390, 844))
type Status = Literal["passed", "failed", "unverified"]


@dataclass(frozen=True)
class Visit:
    page: Page
    base_url: str
    mobile: bool
    restart: Callable[[], None]


@dataclass(frozen=True)
class Observation:
    step: int
    action: str
    expected: str
    status: Status = "unverified"
    actual: str = "未执行"


@dataclass(frozen=True)
class DeviceReport:
    device: str
    width: int
    height: int
    steps: tuple[Observation, ...]


@dataclass(frozen=True)
class Report:
    status: Status
    devices: tuple[DeviceReport, ...]
    browser_version: str
    criterion: str = "R07#3"

    @property
    def exit_code(self) -> int:
        return {"passed": 0, "failed": 1, "unverified": 2}[self.status]


type Start = Callable[[Path, int], AbstractContextManager[str]]
type Action = Callable[[Visit], str]


def _run_device(
    browser: Browser,
    start: Start,
    steps: Mapping[int, Action],
    device: str,
    width: int,
    height: int,
) -> DeviceReport:
    rows = [Observation(i, name, expected) for i, (name, expected) in enumerate(STEPS, 1)]
    index = 0
    problem = "设备环境或服务不可用"
    try:
        with (
            TemporaryDirectory() as folder,
            ExitStack() as service,
            browser.new_context(
                viewport={"width": width, "height": height},
                is_mobile=device == "mobile",
                has_touch=device == "mobile",
                service_workers="block",
            ) as context,
        ):
            data = Path(folder)
            url = service.enter_context(start(data, 0)).rstrip("/")
            parsed = urlsplit(url)
            port = parsed.port
            if not port or url != f"http://127.0.0.1:{port}":
                raise ValueError("Expected a loopback HTTP origin")
            context.set_default_timeout(8000)
            page = context.new_page()
            response = page.goto(url)
            if not response or not response.ok or not page.url.startswith(url + "/"):
                raise ValueError("Unexpected home page")
            restarted = False

            def restart() -> None:
                nonlocal restarted
                if index != len(STEPS) - 1 or restarted:
                    raise ValueError("Restart only in the last step")
                service.pop_all().close()
                if service.enter_context(start(data, port)).rstrip("/") != url:
                    raise ValueError("Origin changed after restart")
                response = page.reload()
                if not response or not response.ok or not page.url.startswith(url + "/"):
                    raise ValueError("Could not reload the original service")
                restarted = True

            visit = Visit(page, url, device == "mobile", restart)
            for index, row in enumerate(rows):
                problem = "缺少该步骤的检查"
                action = steps[row.step]
                problem = "未能取得可靠的浏览器证据"
                try:
                    actual = action(visit)
                    if not page.url.startswith(url + "/"):
                        raise ValueError("Page left the test origin")
                except AssertionError:
                    rows[index] = replace(row, status="failed", actual="业务断言未通过")
                    break
                if not isinstance(actual, str) or not actual.strip():
                    problem = "没有记录实际结果"
                    raise ValueError(problem)
                if index == len(rows) - 1 and not restarted:
                    problem = "缺少原址重启记录"
                    raise ValueError(problem)
                rows[index] = replace(row, status="passed", actual=actual.strip())
    except Exception:
        # Never include adapter exceptions, page contents or request headers.
        rows[index] = replace(rows[index], status="unverified", actual=problem)
    return DeviceReport(device, width, height, tuple(rows))


def check_both(browser: Browser, *, start: Start, steps: Mapping[int, Action]) -> Report:
    """Run trusted callbacks on two fresh instances. Missing observations never pass."""
    if not __debug__:
        raise RuntimeError("Browser assertions require an interpreter without -O")
    if browser.browser_type.name != "chromium":
        raise ValueError("This template requires Chromium")
    devices = tuple(_run_device(browser, start, dict(steps), *config) for config in _DEVICES)
    states = {row.status for device in devices for row in device.steps}
    status: Status = (
        "failed" if "failed" in states else ("passed" if states == {"passed"} else "unverified")
    )
    return Report(status, devices, browser.version)
