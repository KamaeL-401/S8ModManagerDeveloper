"""모드매니저 저장소의 문서를 포털 페이지로 만든다.

사용법: python build.py [모드매니저 저장소의 docs 폴더]
변환은 깃허브의 문서 변환 기능을 쓰므로 `gh` 로그인이 필요하다.
"""
import html
import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCE = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT.parent / "S8ModManager" / "docs"
REPO_FILES = "https://github.com/KamaeL-401/S8ModManager/blob/main/"
MAX_OPEN_SUBHEADINGS = 12
MAX_REQUEST_BYTES = 300_000  # 깃허브 변환 기능은 400KB가 넘는 글을 거절한다

# 원본 파일, 페이지 이름, 분류, 제목, 설명
PAGES = [
    ("Mod_Authoring", "mod-authoring", "처음이라면 여기부터", "모드 제작 안내", "Lua와 C# 가운데 무엇으로 만들지 고릅니다"),
    ("Lua_Trait_Effects", "lua-trait-effects", "Lua", "기재 효과 만들기", "설치부터 첫 효과까지"),
    ("Lua_API", "lua-api", "Lua", "API 사전", "쓸 수 있는 모든 이름"),
    ("Lua_Trait_Examples", "lua-trait-examples", "Lua", "기재 효과 예제 모음", "보관 중인 시험용 효과"),
    ("Chronicle_Authoring", "chronicle-authoring", "C#", "연의전 작성", "장면과 선택지 만들기"),
    ("Mod_API_23", "mod-api-23", "C#", "API 전체 사양", "호출 규약 23의 인자와 반환값"),
]
SLUGS = {source: slug for source, slug, *_ in PAGES}

HEADING = re.compile(
    r'<div class="markdown-heading"><(h[1-6]) class="heading-element">(.*?)</\1>'
    r'<a id="user-content-([^"]*)".*?</a></div>', re.S)


def split(text):
    """제목 바로 앞에서만 잘라 표와 코드가 끊기지 않게 한다."""
    parts = [""]
    for section in re.split(r"(?m)^(?=#{2,3} )", text):
        if len((parts[-1] + section).encode()) > MAX_REQUEST_BYTES:
            parts.append("")
        parts[-1] += section
    return parts


def render(source):
    text = (SOURCE / f"{source}.md").read_text(encoding="utf-8")
    pages = []
    for part in split(text):
        request = json.dumps({"text": part, "mode": "markdown"}, ensure_ascii=False).encode()
        result = subprocess.run(["gh", "api", "markdown", "--input", "-"], input=request, capture_output=True)
        if result.returncode:
            sys.exit(f"{source} 변환 실패: {result.stderr.decode(errors='replace')}")
        pages.append(result.stdout.decode("utf-8"))
    return "\n".join(pages)


def fix_link(match):
    url = match.group(1)
    if re.match(r"https?://|#|mailto:", url):
        return match.group(0)
    name, _, anchor = url.partition("#")
    source = name.removesuffix(".md")
    if source in SLUGS:
        return f'href="{SLUGS[source]}.html{"#" + anchor if anchor else ""}"'
    path = (SOURCE / name).resolve().relative_to(SOURCE.resolve().parent)
    return f'href="{REPO_FILES}{path.as_posix()}"'


def label_cells(match):
    """좁은 화면에서는 행을 세로로 쌓으므로 칸마다 열 이름을 붙인다."""
    table = match.group(0)
    names = [html.escape(html.unescape(re.sub(r"<[^>]+>", "", cell)).strip()) for cell in re.findall(r"<th\b[^>]*>(.*?)</th>", table, re.S)]

    def row(cells):
        columns = iter(names)
        return re.sub(r"<td\b", lambda _: f'<td data-label="{next(columns, "")}"', cells.group(0))

    # 긴 이름이 설명 칸을 밀어내지 않도록 점 뒤와 대문자 앞에서 줄을 바꿀 수 있게 한다.
    table = re.sub(r"<code>[^<]*</code>", lambda code: re.sub(r"(?<=[a-z0-9]\.)(?=\w)|(?<=[a-z])(?=[A-Z])", "<wbr>", code.group(0)), table)
    return re.sub(r"<tr>.*?</tr>", row, table, flags=re.S)


def convert(body):
    """본문과 (단계, 주소, 제목) 목록을 돌려준다. 문서 제목과 본문 속 목차는 페이지 틀이 대신한다."""
    headings = []

    def heading(match):
        level, title, anchor = match.groups()
        if level == "h1":
            return ""
        headings.append((level, anchor, re.sub(r"<[^>]+>", "", title)))
        return f'<{level} id="{anchor}"><a href="#{anchor}">{title}</a></{level}>'

    body = re.sub(r'<div class="markdown-heading"><h2 class="heading-element">목차</h2>.*?</ol>\s*(<hr>)?', "", body, flags=re.S)
    body = HEADING.sub(heading, body)
    body = re.sub(r'href="([^"]*)"', fix_link, body)
    body = re.sub(r"<table>.*?</table>", label_cells, body, flags=re.S)
    body = body.replace("<table>", '<div class="table" tabindex="0"><table>').replace("</table>", "</table></div>")
    body = body.replace("<pre>", '<pre tabindex="0">')
    return body, headings


def contents(headings):
    groups = []
    for level, anchor, title in headings:
        link = f'<a href="#{anchor}">{title}</a>'
        if level == "h2":
            groups.append((link, []))
        elif level == "h3" and groups:
            groups[-1][1].append(f"<li>{link}</li>")
    items = []
    for link, children in groups:
        nested = f"<ul>{''.join(children)}</ul>" if children else ""
        if len(children) > MAX_OPEN_SUBHEADINGS:
            nested = f"<details><summary>{len(children)}개 항목 펼치기</summary>{nested}</details>"
        items.append(f"<li>{link}{nested}</li>")
    if not items:
        return ""
    return f'<nav class="contents" aria-label="이 문서의 목차"><ul>{"".join(items)}</ul></nav>'


def build(page):
    source, slug, kind, title, summary = page
    body, headings = convert(render(source))
    links = "\n".join(
        f'      <a href="{other}.html"{" aria-current=page" if other == slug else ""}>{html.escape(name)}</a>'
        for _, other, _, name, _ in PAGES)
    values = {
        "slug": slug, "kind": kind, "title": title, "summary": summary,
        "links": links, "contents": contents(headings), "body": body,
    }
    template = (ROOT / "template.html").read_text(encoding="utf-8")
    page_html = re.sub(r"\{\{(\w+)\}\}", lambda m: values[m.group(1)], template)
    (ROOT / "docs").mkdir(exist_ok=True)
    (ROOT / "docs" / f"{slug}.html").write_text(page_html, encoding="utf-8", newline="\n")
    return f"docs/{slug}.html"


with ThreadPoolExecutor() as pool:
    for path in pool.map(build, PAGES):
        print(path)
