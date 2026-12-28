"""R02 首版浏览器验收第 1 至 4 步。由外部运行器提供隔离会话和测试数据。"""

import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect

_CITIES = ["北京", "上海", "广州", "成都", "杭州", "南京"]
_TAGS = ["自习", "咖啡店", "周末路线", "安静", "插座", "步行"]
_MATCH = "湖边阅览室，留给自己的两小时"


def _get(s, path, *, binary=False):
    assert path.startswith("/api/")
    response = s.page.request.get(s.base_url + path, max_redirects=0)
    try:
        assert response.status == 200, f"读取验收数据时返回 HTTP {response.status}"
        return response.body() if binary else response.json()
    finally:
        response.dispose()


def _images(images, count):
    expect(images).to_have_count(count)
    sources = images.evaluate_all("""async imgs => Promise.all(imgs.map(async img => {
        try { await img.decode() } catch { return null }
        const rect = img.getBoundingClientRect()
        return img.naturalWidth && img.naturalHeight && rect.width && rect.height &&
            getComputedStyle(img).visibility === 'visible' ? img.src : null
    }))""")
    assert all(sources), "图片未能完整解码或未显示"
    return sources


def _byline_and_tags(container, note):
    expect(container.locator(".byline")).to_contain_text(note["author"]["name"])
    expect(container.locator(".byline small")).to_have_text(note["city"])
    expect(container.locator(".labels")).to_have_text("  ".join("#" + t for t in note["tags"]))


def _check_width(page):
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "页面横向溢出"


def step1(s):
    page = s.page
    expect(page.locator("#identity")).to_contain_text("林小满")
    assert _get(s, "/api/session")["user"]["name"] == "林小满", "首页与初始会话身份不一致"
    notes = _get(s, "/api/notes")["notes"]
    assert len(notes) == len({n["id"] for n in notes}) == 9, "初始公开笔记应为九篇"
    cards = page.locator("main .feed article")
    expect(cards).to_have_count(len(notes))
    expect(cards.locator("h2")).to_have_text([n["title"] for n in notes])
    columns = cards.evaluate_all(
        "items => new Set(items.map(item => Math.round(item.getBoundingClientRect().x))).size"
    )
    assert columns == 2 if s.mobile else columns >= 3, "瀑布流列数不符合当前尺寸"
    page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
    assert page.evaluate("window.scrollY > 0"), "未滚动到瀑布流后部"
    covers = _images(cards.locator("img"), len(notes))
    for i, note in enumerate(notes):
        assert re.search(r"[\u4e00-\u9fff]", note["title"]), "卡片标题缺少中文"
        assert covers[i] == s.base_url + note["images"][0]["url"], "卡片封面不符"
        _byline_and_tags(cards.nth(i), note)
    _check_width(page)

    selected = [n for n in notes if n["title"] == _MATCH]
    assert len(selected) == 1 and len(selected[0]["images"]) == 2, "缺少指定的双图示例"
    note = selected[0]
    assert note["city"] == "杭州" and note["tags"] == ["自习", "安静", "插座"]
    assert "桂花" in note["body"] and note["author"]["name"] == "林小满"
    paths = [s.base_url + image["url"] for image in note["images"]]
    assert len(set(paths)) == 2, "示例图片不可重复"
    cards.get_by_text(_MATCH, exact=True).click()
    expect(page).to_have_url(s.base_url + "/notes/" + note["id"])
    detail_url = page.url
    for direct in (False, True):
        if direct:
            page.goto(detail_url)
        detail = page.locator("main .detail")
        expect(detail.locator("h1")).to_have_text(_MATCH)
        expect(detail.locator(".copy > p")).to_have_text(note["body"])
        _byline_and_tags(detail, note)
        assert _images(detail.locator(".gallery img"), 2) == paths, "详情图片顺序不符"
        _check_width(page)
    assert _get(s, "/api/notes/" + note["id"])["note"] == note, "列表与详情读回不一致"
    return (
        f"九张中文卡片分 {columns} 列显示，滚动无横向溢出，双图详情直链重开后图文、署名及标签一致。"
    )


def _filters(page):
    panel = page.locator("aside details")
    expect(panel.locator("summary")).to_have_text("筛选")
    if not panel.evaluate("el => el.open"):
        panel.locator("summary").click()
    expect(panel.locator("button").first).to_be_visible()
    return panel


def _press(container, label):
    container.get_by_role("button", name=label, exact=True).click()


def _check_results(s, query, titles):
    page = s.page
    expect(page.get_by_role("searchbox")).to_have_value(query)
    if not titles:
        expect(page.get_by_text("没有符合条件的笔记", exact=False)).to_be_visible()
    expect(page.locator(".feed article")).to_have_count(len(titles))
    if titles:
        expect(page.locator(".feed h2")).to_have_text(titles)
    params = urlsplit(page.url).query
    pressed = page.locator("aside [aria-pressed=true]")
    if query:
        assert parse_qs(params) == {"q": [query], "city": ["杭州"], "tag": ["安静", "插座"]}
        expect(pressed).to_have_text(["杭州", "安静", "插座"])
    else:
        assert not params, "清空条件后仍有网址参数"
        expect(pressed).to_have_count(0)
    records = _get(s, "/api/notes?" + params)["notes"]
    assert [n["title"] for n in records] == titles, "页面和独立查询的筛选结果不同"


def step2(s):
    page = s.page
    page.locator(".back").click()
    original = [n["title"] for n in _get(s, "/api/notes")["notes"]]
    expect(page.locator(".feed h2")).to_have_text(original)
    search = page.get_by_role("searchbox")
    panel = _filters(page)
    search.fill("桂花")
    for label in ["杭州", "安静", "插座"]:
        _press(panel, label)
        expect(panel.get_by_role("button", name=label, exact=True)).to_have_attribute(
            "aria-pressed", "true"
        )
    _check_results(s, "桂花", [_MATCH])
    page.reload()
    _filters(page)
    _check_results(s, "桂花", [_MATCH])
    search.fill("桂花拿铁")
    search.press("Enter")
    _check_results(s, "桂花拿铁", [])
    _press(page, "清空条件")
    _check_results(s, "", original)
    page.go_back()
    _check_results(s, "桂花拿铁", [])
    return "组合筛选命中一篇，刷新保留条件。改搜后结果为空，清空恢复九篇，后退恢复空结果和条件。"


def _check_presets(container):
    groups = container.locator(".chips")
    expect(groups).to_have_count(2)
    expect(groups.first.locator("button")).to_have_text(_CITIES)
    expect(groups.last.locator("button")).to_have_text(_TAGS)
    selected = container.locator(".chips [aria-pressed=true]")
    for label, active in [
        ("北京", ["北京"]),
        ("上海", ["上海"]),
        ("自习", ["上海", "自习"]),
        ("安静", ["上海", "自习", "安静"]),
    ]:
        _press(container, label)
        expect(selected).to_have_text(active)


def step3(s):
    page = s.page
    _press(page, "清空条件")
    _check_presets(_filters(page))
    _press(page, "发布笔记")
    editor = page.locator(".composer")
    expect(editor.locator("h1")).to_have_text("写笔记")
    _check_presets(editor)
    for label in ["上海", "自习", "安静"]:
        _press(editor, label)
    expect(editor.locator("[aria-pressed=true]")).to_have_count(0)
    return "筛选和发布均只有规定的六城与六个标签。切换城市只保留一项，两个标签可同时选中。"


def _save(s, method, suffix=""):
    target = s.base_url + "/api/drafts" + suffix
    with s.page.expect_response(
        lambda r: r.url == target and r.request.method == method, timeout=20000
    ) as received:
        _press(s.page, "保存草稿")
    assert received.value.ok, f"草稿保存返回 HTTP {received.value.status}"
    expect(s.page.locator(".composer [role=status]")).to_have_text("草稿已保存")
    drafts = _get(s, "/api/drafts")["drafts"]
    assert len(drafts) == 1 and drafts[0]["status"] == "draft", "保存后应仅有一篇草稿"
    assert received.value.json()["note"] == drafts[0], "保存回执与草稿箱内容不同"
    return drafts[0]


def _resume(s, title, cover=None):
    page = s.page
    page.get_by_role("link", name="草稿箱", exact=True).click()
    row = page.locator("main .draft-row")
    expect(row).to_have_count(1)
    expect(row.locator("h2")).to_have_text(title)
    if cover:
        assert _images(row.locator("img"), 1) == [cover], "草稿封面不是交换后的首图"
    row.click()
    expect(page).to_have_url(s.draft_url)
    expect(page.locator(".composer h1")).to_have_text("编辑草稿")


def step4(s):
    page = s.page
    title = page.get_by_label("标题", exact=True)
    body = page.get_by_label("正文", exact=True)
    images = page.locator(".draft-photos img")
    expect(title).to_have_value("")
    body.fill(s.initial_body)
    draft = _save(s, "POST")
    assert draft["body"] == s.initial_body and not draft["title"] and not draft["city"]
    assert not draft["tags"] and not draft["images"], "只填正文时意外保存了其他选项"
    s.draft_url = s.base_url + "/drafts/" + draft["id"]
    expect(page).to_have_url(s.draft_url)
    _resume(s, s.initial_body.strip()[:60])
    expect(body).to_have_value(s.initial_body)
    expect(title).to_have_value("")
    title.fill(s.title)
    _press(page, "杭州")
    _press(page, "步行")
    files = [Path(path).read_bytes() for path in s.photos]
    assert len(files) == 2 and files[0] != files[1], "需要两张不同的测试图片"
    page.locator(".composer input[type=file]").set_input_files(s.photos)
    original = _images(images, 2)
    _press(page, "前移第 2 张")
    assert _images(images, 2) == original[::-1], "预览图未交换"
    saved = _save(s, "PUT", "/" + draft["id"])
    assert saved["id"] == draft["id"] and saved["title"] == s.title
    assert saved["body"] == s.initial_body and saved["city"] == "杭州" and saved["tags"] == ["步行"]
    paths = [image["url"] for image in saved["images"]]
    assert len(paths) == len(set(paths)) == 2, "应保存两张不同的图片"
    assert [_get(s, path, binary=True) for path in paths] == files[::-1], (
        "持久化图片与交换后顺序不符"
    )
    s.image_urls = [s.base_url + path for path in paths]
    page.reload()
    for resume in (False, True):
        if resume:
            _resume(s, s.title, s.image_urls[0])
        expect(page).to_have_url(s.draft_url)
        expect(title).to_have_value(s.title)
        expect(body).to_have_value(s.initial_body)
        expect(page.locator(".composer [aria-pressed=true]")).to_have_text(["杭州", "步行"])
        assert _images(images, 2) == s.image_urls, "刷新或续编后图片顺序不符"
    assert _get(s, "/api/drafts")["drafts"] == [saved], "刷新后草稿内容或数量变化"
    return (
        "正文单独保存后可续编。两图交换后逐张读回与原文件相符，刷新后顺序和封面正确，草稿箱仅一篇。"
    )
