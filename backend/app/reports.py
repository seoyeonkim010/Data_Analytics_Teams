import base64
import html
import json
from html.parser import HTMLParser
from urllib.parse import unquote, urlsplit
import bleach
import markdown
from pathlib import Path
from .workspace import safe_file


REPORT_STYLE = """
*{box-sizing:border-box}body{font:16px/1.7 system-ui,sans-serif;color:#243b36;max-width:1040px;margin:60px auto;padding:0 32px;background:#fff}
h1{font-size:40px;line-height:1.16;letter-spacing:-1.2px;margin:24px 0}h2{margin-top:42px;padding-top:14px;border-top:1px solid #dce8e3;font-size:24px;line-height:1.35}h3{font-size:19px;line-height:1.4}
a{color:#067965;overflow-wrap:anywhere}.table-wrap{overflow-x:auto;margin:24px 0}table{border-collapse:collapse;width:100%;font-size:14px;font-variant-numeric:tabular-nums}th,td{padding:12px 14px;border-bottom:1px solid #dce8e3;text-align:left;vertical-align:top;min-width:110px}
th{background:#edf8f2;font-weight:650}tbody tr:nth-child(even){background:#f8faf9}pre{padding:16px;background:#f3f7f5;white-space:pre-wrap;overflow-wrap:anywhere}code{font-size:13px}
img{display:block;max-width:100%;height:auto;margin:24px auto 12px;border:1px solid #e1eae6;border-radius:8px}p:has(>img)+p{font-size:14px;color:#526960}
.badge{background:#e7f7ef;padding:6px 12px;border-radius:20px;font-size:12px;letter-spacing:.6px}.meta{color:#667b74;font-size:13px}.executive-summary{font-size:19px;line-height:1.6;padding:22px 26px;background:#f0f7f3;border-left:4px solid #067965;border-radius:0 8px 8px 0;margin:24px 0 32px}.executive-summary p{margin:0}
blockquote{border-left:3px solid #25a78a;margin-left:0;padding-left:20px}details{margin-top:48px;border-top:1px solid #dce8e3;padding-top:20px}summary{cursor:pointer;font-weight:650}.chart-unavailable{display:block;padding:16px;border:1px solid #dbc9a8;background:#fffaf0;color:#745728;font-size:14px}
@media(max-width:640px){body{margin:28px auto;padding:0 18px}h1{font-size:30px}.executive-summary{font-size:17px;padding:16px}th,td{padding:9px}}
@media print{body{margin:0;max-width:none;padding:0;font-size:11pt}pre,tr,img,.executive-summary{break-inside:avoid}h2,h3{break-after:avoid}.table-wrap{overflow:visible}table{font-size:9pt}a{color:inherit}details> :not(summary){display:block!important}}
"""


class ReportImages(HTMLParser):
    """Embed only bounded raster artifacts, after sanitizing all model-authored HTML."""

    def __init__(self, run_dir: Path, run: dict):
        super().__init__(convert_charrefs=False)
        self.run_dir, self.run = run_dir, run
        self.parts = []
        self.total_bytes = 0

    def image(self, attrs):
        attrs = dict(attrs)
        alt = attrs.get("alt") or "Evidence chart"
        try:
            url = urlsplit(attrs.get("src") or "")
            if url.scheme or url.netloc or url.query or url.fragment:
                raise ValueError("Only local artifact images are supported")
            path = unquote(url.path)
            prefix = f"/api/runs/{self.run['id']}/artifacts/"
            if path.startswith(prefix):
                path = path[len(prefix):]
            elif path.startswith("peer_artifacts/"):
                path = path.removeprefix("peer_artifacts/")
            elif path.startswith("output/"):
                path = "main/" + path
            parts = Path(path).parts
            agents = {"main", *[f"analyst-{i+1}" for i in range(self.run["request"]["analyst_count"])]}
            if len(parts) < 3 or parts[0] not in agents or parts[1] != "output":
                raise ValueError("Image must be an output artifact")
            target = safe_file(self.run_dir / "workspaces", path)
            if target.suffix.lower() not in {".png", ".jpg", ".jpeg"}:
                raise ValueError("Use PNG or JPEG")
            # Bound each file and the total embedded payload. Do not fetch URLs.
            with target.open("rb") as stream:
                data = stream.read(5 * 1024 * 1024 + 1)
            if len(data) > 5 * 1024 * 1024 or self.total_bytes + len(data) > 20 * 1024 * 1024:
                raise ValueError("Chart exceeds the embedding limit")
            if data.startswith(b"\x89PNG\r\n\x1a\n"):
                mime = "image/png"
            elif data.startswith(b"\xff\xd8\xff"):
                mime = "image/jpeg"
            else:
                raise ValueError("Invalid raster image")
            self.total_bytes += len(data)
            encoded = base64.b64encode(data).decode("ascii")
            return f'<img src="data:{mime};base64,{encoded}" alt="{html.escape(alt, quote=True)}">'
        except (ValueError, OSError):
            return f'<span class="chart-unavailable">Chart unavailable: {html.escape(alt)}. See the cited evidence or download link.</span>'

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.parts.append('<div class="table-wrap">')
        self.parts.append(self.image(attrs) if tag == "img" else self.get_starttag_text())

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag != "img":
            self.parts.append(f"</{tag}>")
        if tag == "table":
            self.parts.append("</div>")

    def handle_data(self, data):
        self.parts.append(data)

    def handle_entityref(self, name):
        self.parts.append(f"&{name};")

    def handle_charref(self, name):
        self.parts.append(f"&#{name};")


def render_markdown(document: str, images: ReportImages):
    rendered = markdown.markdown(document, extensions=["tables", "fenced_code"])
    # data: URLs are never accepted from the author. ReportImages creates them
    # only after resolving an image to this run's output files.
    clean = bleach.clean(rendered, tags={"h1", "h2", "h3", "h4", "p", "a", "img", "strong", "em", "blockquote", "code", "pre", "ul", "ol", "li", "table", "thead", "tbody", "tr", "th", "td", "hr", "br"}, attributes={"a": ["href", "title"], "img": ["src", "alt", "title"]}, protocols={"https", "http"}, strip=True)
    images.parts = []
    images.feed(clean)
    images.close()
    return "".join(images.parts)


def write_report(run_dir: Path, run: dict, report: dict, tasks: list[dict]):
    outputs = run_dir / "reports"
    outputs.mkdir(exist_ok=True)
    mode = "DEMO — simulated workflow, not a live analysis" if run["request"]["mode"] == "demo" else "Investigation report"
    appendix = "\n\n## Task and review audit\n\n"
    for task in tasks:
        appendix += f"### {task['title']}\n\nTask `{task['id']}` · {task['kind']} · {task['agent']} · {task['status']}\n\n"
        appendix += "```json\n" + json.dumps(task["result"], indent=2, ensure_ascii=False) + "\n```\n\n"
    document = f"# {report['title']}\n\n> {mode}\n\n{report['summary']}\n\n" + report["markdown"] + appendix
    (outputs / "report.md").write_text(document)
    images = ReportImages(run_dir, run)
    summary = render_markdown(report["summary"], images)
    body = render_markdown(report["markdown"], images)
    audit = render_markdown(appendix, images)
    task_count = f"{len(tasks)} {'task' if len(tasks) == 1 else 'tasks'}"
    page = f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{html.escape(report["title"])}</title><style>{REPORT_STYLE}</style></head><body><span class="badge">Hypothesis Office</span><h1>{html.escape(report["title"])}</h1><p class="meta">{mode}</p><section class="executive-summary" aria-label="Executive summary">{summary}</section>{body}<details><summary>Task and review audit · {task_count}</summary>{audit}</details></body></html>'
    (outputs / "report.html").write_text(page)
    (outputs / "evidence.json").write_text(json.dumps({"run_id": run["id"], "mode": run["request"]["mode"], "tasks": tasks}, indent=2))
