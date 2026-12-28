"""R02 浏览器验收第 9 至 12 项。沿用前八项的页面、会话和数据目录。"""

from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect


def _button(scope, name):
    return scope.get_by_role("button", name=name, exact=True)


def _nav(page, name):
    page.locator("nav").get_by_role("link", name=name, exact=True).click()


def _switch(page, name):
    page.locator("#identity").click()
    _button(page, "切换为 " + name).click()
    expect(page.locator("#identity")).to_contain_text(name)
    expect(page.locator("main h1")).to_have_text("发现")


def _get(s, path):
    assert path.startswith("/api/")
    response = s.page.request.get(s.base_url + path, max_redirects=0)
    assert response.status == 200, "读取验收数据失败"
    return response.json()


def _missing(s, path):
    assert path.startswith("/api/")
    response = s.page.request.get(s.base_url + path, max_redirects=0)
    assert response.status == 404, "资源未按预期返回 404"
    assert response.json()["error"]["code"] == "NOT_FOUND"


def _png(s, path):
    assert path.startswith("/api/images/")
    response = s.page.request.get(s.base_url + path, max_redirects=0)
    assert response.status == 200 and response.headers["content-type"] == "image/png"
    return response.body()


def _images(locator, urls):
    expect(locator).to_have_count(len(urls))
    for index, url in enumerate(urls):
        item = locator.nth(index)
        expect(item).to_be_visible()
        expect(item).to_have_js_property("src", url)
        expect(item).to_have_js_property("complete", True)
        assert item.evaluate("img => img.naturalWidth > 0 && img.naturalHeight > 0"), "图片未解码"


def _note(s, title, body, city, tag, private=False):
    prefix = s.base_url + ("/drafts/" if private else "/notes/")
    assert s.page.url.startswith(prefix)
    note_id = s.page.url[len(prefix) :]
    assert note_id and note_id != "new"
    note = _get(s, "/api/notes/" + note_id)["note"]
    assert note["id"] == note_id and note["author"]["name"] == "林小满"
    assert note["status"] == ("draft" if private else "public")
    assert bool(note["publishedAt"]) == (not private)
    assert note["title"] == title and note["body"].replace("\r\n", "\n") == body.replace(
        "\r\n", "\n"
    )
    assert note["city"] == city and note["tags"] == [tag]
    return note


def _detail(s, note, photos):
    page = s.page
    expect(page).to_have_url(s.base_url + "/notes/" + note["id"])
    expect(page.locator(".detail h1")).to_have_text(note["title"])
    expect(page.locator(".copy p")).to_have_text(note["body"])
    expect(page.locator(".copy .byline")).to_contain_text(note["author"]["name"])
    expect(page.locator(".copy .byline small")).to_have_text(note["city"])
    expect(page.locator(".copy .labels")).to_have_text("#" + note["tags"][0])
    expect(page.locator(".copy time")).to_be_visible()
    assert _get(s, "/api/notes/" + note["id"])["note"] == note
    _images(page.locator(".gallery img"), [s.base_url + img["url"] for img in note["images"]])
    assert [_png(s, img["url"]) for img in note["images"]] == photos, "公开图片内容或图序不符"


def _card(s, note):
    link = s.page.locator('main article a[href="/notes/' + note["id"] + '"]')
    expect(link).to_have_count(1)
    expect(link.locator("h2")).to_have_text(note["title"])
    _images(link.locator("img"), [s.base_url + note["images"][0]["url"]])
    return link


def _empty_drafts(s):
    _nav(s.page, "草稿箱")
    expect(s.page.locator("main p")).to_contain_text("还没有草稿")
    expect(s.page.locator(".draft-row")).to_have_count(0)
    assert _get(s, "/api/drafts")["drafts"] == []


def step9(s):
    page = s.page
    expect(page.locator("#identity")).to_contain_text("林小满")
    expect(page).to_have_url(s.draft_url)
    expect(page.get_by_label("标题", exact=True)).to_have_value(s.title)
    expect(page.get_by_label("正文", exact=True)).to_have_value(s.saved_body)
    s.seed_notes = _get(s, "/api/notes")["notes"]
    assert len(s.seed_notes) == len({n["id"] for n in s.seed_notes}) == 9
    assert len({n["title"] for n in s.seed_notes}) == 9
    _images(page.locator(".draft-photos img"), s.image_urls)
    removed, kept = [urlsplit(url).path for url in s.image_urls]
    s.kept_png = _png(s, kept)
    assert _png(s, removed) != s.kept_png, "验收需要两张可区分的图片"
    _button(page, "移除第 1 张").click()
    _images(page.locator(".draft-photos img"), [s.image_urls[1]])
    _button(page, "发布").click()
    expect(page.locator(".detail h1")).to_have_text(s.title)
    s.published = _note(s, s.title, s.saved_body, "杭州", "步行")
    note_id = s.published["id"]
    assert s.draft_url == s.base_url + "/drafts/" + note_id
    assert [img["url"] for img in s.published["images"]] == [kept]
    s.public_url = page.url
    _detail(s, s.published, [s.kept_png])
    _missing(s, removed)
    _empty_drafts(s)
    page.goto(s.draft_url)
    expect(page.locator("main")).to_have_text("草稿不存在")
    expect(_button(page, "发布")).to_have_count(0)
    replay = page.request.post(
        s.base_url + "/api/drafts/" + note_id + "/publish",
        headers={"Origin": s.base_url},
        max_redirects=0,
        multipart={
            "title": s.title,
            "body": s.saved_body,
            "city": "杭州",
            "tags": '["步行"]',
            "images": s.published["images"][0]["id"],
        },
    )
    assert replay.status == 409 and replay.json()["error"]["code"] == "ALREADY_PUBLISHED"
    _switch(page, "陈一舟")
    search = page.get_by_role("searchbox")
    search.fill(s.title)
    search.press("Enter")
    expect(page.locator("main h1")).to_have_text("筛选结果")
    expect(page.locator("main article")).to_have_count(1)
    _card(s, s.published).click()
    _detail(s, s.published, [s.kept_png])
    page.goto(s.public_url)
    _detail(s, s.published, [s.kept_png])
    _missing(s, removed)
    return "发布保留一图，旧图双方均获 404，草稿清空且重发返回 409，跨身份搜索与详情一致。"


def _folder_link(page, name, count):
    link = page.locator("aside").get_by_role("link", name=f"{name} {count}", exact=True)
    expect(link).to_be_visible()
    return link


def _folder_content(s, name, count):
    page = s.page
    expect(page.locator("main h1")).to_have_text(name)
    expect(page.locator("main .heading small")).to_have_text(f"{count} 篇笔记")
    expect(page.locator("main article")).to_have_count(count)
    expect(_folder_link(page, name, count)).to_have_attribute("aria-current", "page")
    if count:
        _card(s, s.published)
    else:
        expect(page.get_by_text("这个收藏夹还是空的", exact=True)).to_be_visible()


def step10(s):
    page = s.page
    _button(page, "收藏").click()
    dialog = page.locator("dialog.folder-dialog")
    for name in ("河岸", "周末"):
        _button(dialog, "新建收藏夹").click()
        dialog.get_by_label("收藏夹名称").fill(name)
        _button(dialog, "创建").click()
        _button(dialog, name + " 0").click()
        expect(_button(dialog, name + " 1")).to_have_attribute("aria-pressed", "true")
    expect(dialog.locator('.folder-row[aria-pressed="true"]')).to_have_count(2)
    _button(dialog, "完成").click()
    expect(_button(page, "已收藏")).to_be_visible()
    _nav(page, "收藏夹")
    _folder_link(page, "河岸", 1).click()
    _folder_content(s, "河岸", 1)
    _folder_link(page, "周末", 1)
    s.river_url = page.url
    _card(s, s.published).click()
    _detail(s, s.published, [s.kept_png])
    expect(_button(page, "已收藏")).to_be_visible()
    page.go_back()
    expect(page).to_have_url(s.river_url)
    _folder_content(s, "河岸", 1)
    _button(page, "取消收藏").click()
    _folder_content(s, "河岸", 0)
    _folder_link(page, "周末", 1).click()
    _folder_content(s, "周末", 1)
    s.weekend_url = page.url
    assert s.weekend_url.startswith(s.base_url + "/folders/") and s.weekend_url != s.river_url
    s.weekend_api = "/api" + urlsplit(s.weekend_url).path + "/notes"
    assert _get(s, s.weekend_api)["notes"] == [s.published]
    _switch(page, "林小满")
    _nav(page, "收藏夹")
    expect(page.locator("main h1")).to_have_text("还没有收藏夹")
    expect(page.locator(".folder-row, main article")).to_have_count(0)
    assert _get(s, "/api/folders")["folders"] == []
    page.goto(s.weekend_url)
    expect(page.locator("main")).to_have_text("收藏夹不存在")
    expect(page.locator(".folder-row, main article")).to_have_count(0)
    _missing(s, s.weekend_api)
    return (
        "两夹各收藏一篇，从详情后退并取消后河岸归零、周末仍为一篇，切换身份后列表为空且直链不可读。"
    )


def _compose(page, title, body, city, tag, photos):
    _button(page, "发布笔记").click()
    expect(page.locator("main h1")).to_have_text("写笔记")
    page.get_by_label("标题", exact=True).fill(title)
    page.get_by_label("正文", exact=True).fill(body)
    _button(page, city).click()
    _button(page, tag).click()
    page.locator(".composer input[type=file]").set_input_files(photos)
    expect(page.locator(".draft-photos img")).to_have_count(len(photos))


def _private_editor(s):
    page, note = s.page, s.private_note
    expect(page).to_have_url(s.private_url)
    expect(page.locator("main h1")).to_have_text("编辑草稿")
    expect(page.get_by_label("标题", exact=True)).to_have_value(note["title"])
    expect(page.get_by_label("正文", exact=True)).to_have_value(note["body"])
    expect(page.locator('.composer [aria-pressed="true"]')).to_have_text(
        [note["city"], *note["tags"]]
    )
    _images(page.locator(".draft-photos img"), [s.base_url + s.private_image])
    assert _png(s, s.private_image) == s.photo_bytes[0]
    assert _get(s, "/api/drafts")["drafts"] == [note]


def step11(s):
    page = s.page
    s.photo_bytes = [Path(path).read_bytes() for path in s.photos]
    assert len(s.photo_bytes) == 2 and s.photo_bytes[0] != s.photo_bytes[1]
    direct = ("清晨的巷口书店", "沿街走到第二家书店，靠窗有一排座位。", "南京", "自习")
    writes = []

    def record(request):
        if request.method != "GET" and request.url.startswith(s.base_url + "/api/"):
            writes.append((request.method, urlsplit(request.url).path))

    page.on("request", record)
    try:
        _compose(page, *direct, s.photos)
        _button(page, "发布").click()
        expect(page.locator(".detail h1")).to_have_text(direct[0], timeout=15000)
    finally:
        page.remove_listener("request", record)
    assert writes == [("POST", "/api/notes")], "直接发布产生了其他写请求"
    s.direct_note = _note(s, *direct)
    assert s.direct_note["id"] != s.published["id"]
    _detail(s, s.direct_note, s.photo_bytes)
    page.get_by_role("link", name="← 返回发现", exact=True).click()
    _card(s, s.direct_note)
    _empty_drafts(s)
    private = ("下次再去的街角", "等下一场雨停，再补上路口的照片。", "成都", "安静")
    _compose(page, *private, s.photos[:1])
    _button(page, "保存草稿").click()
    expect(page.locator(".composer [role=status]")).to_have_text("草稿已保存", timeout=15000)
    s.private_url = page.url
    s.private_note = _note(s, *private, private=True)
    assert len(s.private_note["images"]) == 1
    s.private_image = s.private_note["images"][0]["url"]
    _private_editor(s)
    return "两图直接发布只产生一次发布请求，发现页可见且草稿箱为空，随后另存一篇带图私稿。"


def step12(s):
    page = s.page
    s.restart()
    expect(page.locator("#identity")).to_contain_text("林小满")
    _private_editor(s)
    _nav(page, "草稿箱")
    expect(page.locator(".draft-row")).to_have_count(1)
    expect(page.locator(".draft-row h2")).to_have_text(s.private_note["title"])
    _images(page.locator(".draft-row img"), [s.base_url + s.private_image])
    page.locator(".draft-row").click()
    _private_editor(s)
    _nav(page, "发现")
    expected = [*s.seed_notes, s.published, s.direct_note]
    expect(page.locator("main article")).to_have_count(len(expected))
    notes = _get(s, "/api/notes")["notes"]
    assert len(notes) == len(expected)
    assert {n["id"]: n for n in notes} == {n["id"]: n for n in expected}, (
        "公开笔记有重复、遗漏或变化"
    )
    assert sorted(page.locator("main article h2").all_text_contents()) == sorted(
        n["title"] for n in expected
    )
    for note, photos in ((s.published, [s.kept_png]), (s.direct_note, s.photo_bytes)):
        _card(s, note).click()
        _detail(s, note, photos)
        _nav(page, "发现")
    _missing(s, urlsplit(s.image_urls[0]).path)
    _missing(s, s.weekend_api)
    _switch(page, "陈一舟")
    _empty_drafts(s)
    _missing(s, "/api/notes/" + s.private_note["id"])
    _missing(s, s.private_image)
    page.goto(s.weekend_url)
    _folder_content(s, "周末", 1)
    _folder_link(page, "河岸", 0)
    assert _get(s, s.weekend_api)["notes"] == [s.published]
    _card(s, s.published).click()
    _detail(s, s.published, [s.kept_png])
    expect(_button(page, "已收藏")).to_be_visible()
    page.goto(s.river_url)
    _folder_content(s, "河岸", 0)
    return "重启后两篇公开图文和一篇私稿一致，私稿与收藏仍隔离，两夹各 0、1 篇，九篇示例无重复。"
