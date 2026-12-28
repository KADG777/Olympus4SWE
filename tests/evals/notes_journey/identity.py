"""R02 acceptance steps 5–8. Use one isolated browser session in order."""

import re
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect

OWNER = "林小满"
OTHER = "陈一舟"


def _json(s, path):
    response = s.page.context.request.get(s.base_url + path, max_redirects=0)
    try:
        assert response.status == 200, "同会话独立回读失败"
        return response.json()
    finally:
        response.dispose()


def _identity(page, user):
    expect(page.locator("#identity")).to_contain_text(user)


def _ask_switch(page, user):
    page.locator("#identity").click()
    dialog = page.locator("dialog[open]")
    dialog.get_by_role("button", name="切换为 " + user, exact=True).click()
    return dialog


def _switched(s, user):
    page = s.page
    _identity(page, user)
    expect(page.locator("dialog[open]")).to_have_count(0)
    expect(page.get_by_role("heading", name="发现", exact=True)).to_be_visible()
    assert _json(s, "/api/session")["user"]["name"] == user, "页面身份与会话不一致"


def _editor(s, page, body, *, empty_title=False):
    _identity(page, OWNER)
    expect(page).to_have_url(s.draft_url)
    editor = page.locator(".composer")
    expect(editor.get_by_label("标题", exact=True)).to_have_value("" if empty_title else s.title)
    expect(editor.get_by_label("正文", exact=True)).to_have_value(body)
    expect(editor.locator('[aria-pressed="true"]')).to_have_text(["杭州", "步行"])
    photos = editor.locator(".draft-photos img")
    expect(photos).to_have_count(2)
    assert photos.evaluate_all("imgs => imgs.map(img => img.src)") == s.image_urls, "草稿图序变化"
    for i in range(2):
        img = photos.nth(i)
        expect(img).to_have_js_property("complete", True)
        assert img.evaluate("img => img.naturalWidth > 0 && img.naturalHeight > 0"), "预览未解码"


def _saved(s, body):
    rows = _json(s, "/api/drafts")["drafts"]
    assert len(rows) == 1, "应只有原来的一篇私有草稿"
    draft = rows[0]
    assert draft["id"] == s._draft_id and draft["status"] == "draft", "草稿身份或可见性变化"
    assert draft["title"] == s.title, "已保存标题变化"
    assert draft["body"].replace("\r\n", "\n") == body, "已保存正文与预期不符"
    assert draft["city"] == "杭州" and draft["tags"] == ["步行"], "已保存城市或标签变化"
    assert [s.base_url + image["url"] for image in draft["images"]] == s.image_urls, "存储图序变化"


def _resume(s):
    page = s.page
    page.locator('nav a[href="/drafts"]').click()
    rows = page.locator("a.draft-row")
    expect(rows).to_have_count(1)
    expect(rows).to_have_attribute("href", "/drafts/" + s._draft_id)
    expect(rows.locator("h2")).to_have_text(s.title)
    rows.click()
    _editor(s, page, s.saved_body)
    _saved(s, s.saved_body)


def _search_absent(page, title):
    box = page.get_by_role("searchbox")
    box.fill(title)
    box.press("Enter")
    expect(page.get_by_role("heading", name="筛选结果", exact=True)).to_be_visible()
    assert parse_qs(urlsplit(page.url).query) == {"q": [title]}, "搜索条件不正确"
    expect(page.locator("main")).to_contain_text("没有符合条件的笔记")
    expect(page.locator("main article")).to_have_count(0)


def step5(s):
    page = s.page
    match = re.fullmatch(re.escape(s.base_url) + r"/drafts/([0-9a-f-]{36})", s.draft_url)
    assert match and len(set(s.image_urls)) == 2, "需要一篇已保存的双图草稿"
    s._draft_id = match[1]
    assert s.initial_body != s.saved_body, "新旧正文必须不同"
    _editor(s, page, s.initial_body)
    body = page.get_by_label("正文", exact=True)
    body.fill(s.saved_body)
    dialog = _ask_switch(page, OTHER)
    expect(dialog).to_contain_text("有未保存的修改")
    dialog.get_by_role("button", name="继续编辑", exact=True).click()
    expect(dialog).to_have_count(0)
    _editor(s, page, s.saved_body)
    _saved(s, s.initial_body)

    # Leave a real private editor open to verify cross-tab cleanup in step 6.
    other = s._identity_tab = page.context.new_page()
    other.goto(s.draft_url)
    _editor(s, other, s.initial_body)
    blocked = _ask_switch(other, OTHER)
    expect(blocked.locator("[role=status]")).to_contain_text("其他标签页有未保存的修改")
    blocked.get_by_role("button", name="取消", exact=True).click()
    _editor(s, other, s.initial_body)
    assert _json(s, "/api/session")["user"]["name"] == OWNER, "另一标签页绕过了切换阻止"
    page.bring_to_front()
    _editor(s, page, s.saved_body)
    expect(body).to_be_editable()
    body.fill(s.saved_body + "。")
    expect(body).to_have_value(s.saved_body + "。")
    body.fill(s.saved_body)
    return "继续编辑保留原身份、文字和双图，另一标签页切换被阻止，原页仍可编辑。"


def step6(s):
    page, other = s.page, s._identity_tab
    save_url = s.base_url + "/api/drafts/" + s._draft_id
    switch_url = s.base_url + "/api/session/switch"
    try:
        dialog = _ask_switch(page, OTHER)
        save = dialog.get_by_role("button", name="保存后切换", exact=True)
        expect(save).to_be_enabled()
        page.context.set_offline(True)
        try:
            with page.expect_event(
                "requestfailed", predicate=lambda req: req.method == "PUT" and req.url == save_url
            ):
                save.click()
            expect(dialog.locator("[role=status]")).to_contain_text("保存失败")
            expect(save).to_be_enabled()
            _editor(s, page, s.saved_body)
        finally:
            page.context.set_offline(False)
        _saved(s, s.initial_body)
        assert _json(s, "/api/session")["user"]["name"] == OWNER, "离线失败后会话已切换"
        with (
            page.expect_response(
                lambda res: res.url == switch_url and res.request.method == "POST"
            ) as switched,
            page.expect_response(
                lambda res: res.url == save_url and res.request.method == "PUT"
            ) as saved,
        ):
            save.click()
        assert saved.value.ok and switched.value.ok, "恢复网络后保存或切换失败"
        note = saved.value.json()["note"]
        assert note["id"] == s._draft_id and note["body"].replace("\r\n", "\n") == s.saved_body
        _switched(s, OTHER)
        _identity(other, OTHER)
        expect(other).to_have_url(s.base_url + "/")
        expect(other.get_by_role("heading", name="发现", exact=True)).to_be_visible()
        expect(other.locator(".composer, .draft-photos, .draft-row")).to_have_count(0)
        main = other.locator("main")
        expect(main).not_to_contain_text(s.title)
        remaining = main.locator("img").evaluate_all("imgs => imgs.map(img => img.src)")
        assert set(s.image_urls).isdisjoint(remaining), "另一标签页仍显示原私图"
    finally:
        other.close()
    return "离线保存失败后身份和输入不变，联网重试保存并切换成功，另一页已清除私有内容。"


def step7(s):
    page = s.page
    _identity(page, OTHER)
    page.locator('nav a[href="/drafts"]').click()
    expect(page.locator("main")).to_contain_text("还没有草稿")
    expect(page.locator("a.draft-row")).to_have_count(0)
    assert _json(s, "/api/drafts")["drafts"] == [], "另一身份可列出私有草稿"
    _search_absent(page, s.title)

    note_url = s.base_url + "/api/notes/" + s._draft_id
    with page.expect_response(
        lambda res: res.url == note_url and res.request.method == "GET"
    ) as denied:
        page.goto(s.draft_url)
    assert denied.value.status == 404, "另一身份访问私有草稿未返回 404"
    _identity(page, OTHER)
    expect(page.locator("main")).to_have_text("内容不存在")
    expect(page.locator(".composer")).to_have_count(0)
    for url in s.image_urls:
        assert url.startswith(s.base_url + "/api/images/"), "私图地址不属于本实例"
        response = page.goto(url)
        assert response and response.url == url and response.status == 404, "私图直链未返回 404"
        assert response.json()["error"]["code"] == "NOT_FOUND", "私图未按不可见资源处理"

    page.goto(s.base_url + "/")
    _identity(page, OTHER)
    _ask_switch(page, OWNER)
    _switched(s, OWNER)
    _resume(s)
    body = page.get_by_label("正文", exact=True)
    body.fill(s.saved_body + "仅本次放弃的修改")
    dialog = _ask_switch(page, OTHER)
    dialog.get_by_role("button", name="放弃修改后切换", exact=True).click()
    _switched(s, OTHER)
    _ask_switch(page, OWNER)
    _switched(s, OWNER)
    _resume(s)
    return "另一身份列表及搜索无草稿，原稿和两张私图均返回 404，放弃修改后仍可续编上次保存内容。"


def _reject_publish(page, url):
    with page.expect_response(
        lambda res: res.url == url and res.request.method == "POST"
    ) as attempt:
        page.get_by_role("button", name="发布", exact=True).click()
    assert attempt.value.status == 422, "无效发布未按字段错误拒绝"
    fields = attempt.value.json()["error"]["fields"]
    status = page.locator(".composer [role=status]")
    expect(status).to_contain_text("标题不能为空")
    expect(status).to_contain_text(re.compile("刷新.*丢失"))
    return fields


def step8(s):
    page = s.page
    page.get_by_label("标题", exact=True).fill("")
    fields = _reject_publish(page, s.base_url + "/api/drafts/" + s._draft_id + "/publish")
    assert set(fields) == {"title"}, "原稿应仅缺少标题"
    _editor(s, page, s.saved_body, empty_title=True)
    _saved(s, s.saved_body)
    search = page.context.new_page()
    try:
        search.goto(s.base_url + "/")
        _identity(search, OWNER)
        _search_absent(search, s.title)
    finally:
        search.close()
    page.reload()
    _editor(s, page, s.saved_body)

    page.get_by_role("button", name="发布笔记", exact=True).click()
    expect(page).to_have_url(s.base_url + "/drafts/new")
    body = page.get_by_label("正文", exact=True)
    body.fill("未主动保存的新笔记")
    fields = _reject_publish(page, s.base_url + "/api/notes")
    assert set(fields) == {"title", "city", "tags", "images"}, "新笔记缺项未正确识别"
    expect(body).to_have_value("未主动保存的新笔记")
    page.reload()
    expect(body).to_have_value("")
    _resume(s)
    return "空标题发布被拒并提示刷新风险，搜索无结果，刷新还原图文，新建缺项发布未增加草稿。"
