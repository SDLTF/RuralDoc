"""Build a portable, self-contained file:// referral demo using only stdlib."""
from __future__ import annotations

import argparse
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import zipfile

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "app" / "static"
HTML_NAME = "西藏转诊离线Demo.html"
ZIP_NAME = "西藏转诊离线Demo.zip"


class DependencyAudit(HTMLParser):
    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        for key in ("src", "srcset", "poster"):
            if key in attrs and not attrs[key].startswith("data:"):
                raise ValueError(f"External dependency left in {tag}: {key}")
        if tag == "link" and not attrs.get("href", "").startswith("data:"):
            raise ValueError("External link resource left in standalone HTML")


def inline_js(source):
    source = re.sub(r"^//# sourceMappingURL=.*$", "", source, flags=re.MULTILINE)
    return re.sub(r"</script", r"<\\/script", source, flags=re.IGNORECASE)


def build(output: Path) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    catalog = json.loads((ROOT / "data/referral/catalog.json").read_text(encoding="utf-8"))
    boundary = json.loads((STATIC / "tibet-prefectures.geojson").read_text(encoding="utf-8"))
    html = (STATIC / "referral.html").read_text(encoding="utf-8")
    html = html.replace("RuralDoc · 西藏转诊工作台</title>", "西藏转诊离线 Demo · RuralDoc</title>")
    csp = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
           "img-src data: blob:; font-src data:; connect-src 'none'; object-src 'none'; "
           "base-uri 'none'; form-action 'none'")
    html = html.replace('<meta charset="utf-8">', '<meta charset="utf-8">\n'
                        f'  <meta http-equiv="Content-Security-Policy" content="{csp}">\n'
                        '  <meta name="referrer" content="no-referrer">\n'
                        '  <meta name="offline-bundle-version" content="1.0">')
    for href in ("/static/vendor/leaflet.css", "/static/referral.css"):
        css = (STATIC / href.removeprefix("/static/")).read_text(encoding="utf-8")
        # This demo uses DivIcons, never Leaflet's image-based default markers or
        # layer-switcher images. Remove unused relative assets and IE VML behavior.
        css = re.sub(r"url\([^)]*\)", "none", css)
        html = html.replace(f'<link rel="stylesheet" href="{href}">', f"<style>\n{css}\n</style>")
    for source in ("/static/vendor/leaflet.js", "/static/referral.js"):
        html = html.replace(f'<script src="{source}" defer></script>', "")
    html = html.replace('href="/" class="brand"', 'href="#patientHeading" class="brand"')
    html = html.replace('href="/referral" class="rail-item active"', 'href="#mapHeading" class="rail-item active"')
    html = html.replace("DEMO 演示环境", "离线版 · 单文件")
    html = html.replace("<p>从患者需求出发，连接合适的医疗资源。</p>",
                        "<p>断网可用 · 无需安装 · 将这个 HTML 文件直接转发即可</p>")
    html = html.replace("研究演示 · 模拟患者、可解释规则、公开医院资料。", "离线研究演示 · 数据与规则已内置；来源网站原文需联网。")
    payload = json.dumps({"catalog":catalog,"boundary":boundary}, ensure_ascii=False, separators=(",", ":"))
    payload = payload.replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    scripts = [f'<script type="application/json" id="referral-offline-data">{payload}</script>']
    for file in ("vendor/leaflet.js", "referral-engine.js", "referral.js"):
        scripts.append(f"<script>\n{inline_js((STATIC / file).read_text(encoding='utf-8'))}\n</script>")
    license_text = (STATIC / "vendor/LICENSE").read_text(encoding="utf-8")
    html = html.replace("</body>", "\n".join(scripts) + "\n</body>")
    html = html.replace("</html>", f"<!-- Leaflet 1.9.4 license (BSD-2-Clause)\n{license_text.replace('--', '—')}\n-->\n</html>")
    DependencyAudit().feed(html)
    if "/static/" in re.sub(r"<script[\s\S]*?</script>", "", html, flags=re.IGNORECASE):
        raise ValueError("Unbundled static resource found")
    html_path = output / HTML_NAME
    html_path.write_text(html, encoding="utf-8")
    digest = hashlib.sha256(html_path.read_bytes()).hexdigest()
    metadata = {"name":"西藏转诊离线 Demo", "bundle_version":"1.0", "catalog_version":catalog["version"],
                "data_reviewed_at":catalog["reviewed_at"], "hospitals":len(catalog["hospitals"]),
                "scenarios":len(catalog["cases"]), "requires_server":False, "requires_network":False,
                "entry":HTML_NAME, "sha256":digest}
    readme = f"""西藏转诊离线 Demo · 使用说明

一、打开
解压后，双击“{HTML_NAME}”，使用电脑上的现代浏览器打开（推荐 Chrome 或 Edge）。
无需安装软件，无需 Python、Node、服务器、账号或 API 密钥；断网也可以使用。
HTML 是完整的单文件；只发送这个 HTML 文件也可以。

二、转发
可以通过微信、QQ、邮件、U盘等将 HTML 文件或本压缩包作为文件转发。
接收方先下载保存，再用浏览器打开。不要只转发本机的 file:// 或 localhost 地址。
聊天软件内置预览可能无法运行交互，建议在电脑浏览器打开。

三、体验
1. 左侧切换8类病例，或修改患者地区、病情、严重程度和危险表现。
2. 点击“生成转诊建议”，查看首诊与上转候选。
3. 点击地图点位、候选医院，或搜索医院，查看公开资料与来源。
4. “全部医院 / 本次候选”“全区”与地图缩放均可离线使用。
5. 可将方案导出为 JSON，数据保存在自己选择的本机下载位置。

四、离线范围
已内置病例、10家医院档案、地图边界、交互地图库及推荐规则。
程序不发送患者条件，不调用在线模型或医院接口。
资料来源标题、日期与摘要可离线查看；打开来源网站原文需要联网。

五、演示边界
患者全部虚构，规则未经临床验证，不用于实际诊断、接收确认或调度。
地图点位为市/县行政中心示意；连线和直线距离不代表道路、时间或转运路线。
历史床位规模不是空床；专科科室存在不代表当日可以开展具体治疗。
医院数据整理日：{catalog['reviewed_at']}。数据版本：{catalog['version']}。
真实患者由医生和120核实风险、附近机构、接收能力及转运安排。

六、文件
{HTML_NAME}：完整可交互演示（可单独转发）。
使用说明.txt：本说明。
第三方许可.txt：Leaflet许可和地图数据来源。
版本信息.json：版本、数据日期和HTML校验值。
"""
    (output / "使用说明.txt").write_text(readme, encoding="utf-8-sig")
    (output / "第三方许可.txt").write_text(
        "Leaflet 1.9.4 · https://leafletjs.com/\n\n" + license_text
        + "\n地图边界来源：阿里云 DataV 地理数据\nhttps://geo.datav.aliyun.com/areas_v3/bound/540000_full.json\n"
          "本包用于研究演示，医院资料来源及统计时点见应用内索引。\n", encoding="utf-8-sig")
    (output / "版本信息.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    included = [HTML_NAME, "使用说明.txt", "第三方许可.txt", "版本信息.json"]
    with zipfile.ZipFile(output / ZIP_NAME, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in included:
            archive.write(output / name, name)
    with zipfile.ZipFile(output / ZIP_NAME) as archive:
        assert archive.testzip() is None
        assert set(archive.namelist()) == set(included)
        assert hashlib.sha256(archive.read(HTML_NAME)).hexdigest() == digest
    return {"html":str(html_path), "zip":str(output / ZIP_NAME), "html_bytes":html_path.stat().st_size,
            "zip_bytes":(output / ZIP_NAME).stat().st_size, "sha256":digest}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "outputs/referral-offline")
    args = parser.parse_args()
    print(json.dumps(build(args.output.resolve()), ensure_ascii=False, indent=2))
