#!/usr/bin/env python3
"""Markdown の git 差分（追加・変更した部分）に色を付けた PDF を作る。

使い方:
  python3 diff_pdf.py <Markdown> [--base REV] [--out PDF] [--color '#rrggbb']
                      [--config FILE] [--md-to-pdf PATH] [--compare PDF] [--work DIR]
                      [-- md-to-pdf にそのまま渡す引数...]

終了コード:
  0  作成し、検証も合格
  1  失敗（PDF は作っていない）
  2  色を付ける差分がない（PDF は作っていない）
  3  作成したが、検証が不合格または未実施
"""
import argparse
import datetime
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

DEFAULT_COLOR = "#ffe066"
# これ以上似ている行は「一部を変えた行」とみなし、変わった範囲だけを塗る
SIMILAR = 0.6
# 日付のような短い行は、1文字だけ色が付いても見落とすので行ごと塗る
SHORT = 20
# 1〜2文字だけ一致して色が途切れると読みにくいので、近い範囲はつなげる
GAP = 2
# アンチエイリアスの誤検出を「色が付いたページ」に数えないための下限
MIN_PIXELS = 50

# 引用・リストの記号・見出しの記号は <mark> の外に残さないと、Markdown として解釈されなくなる
PREFIX = re.compile(
    r"^(\s*(?:>\s?)*\s*(?:(?:[-*+]|\d{1,9}[.)])\s+(?:\[[ xX]\]\s+)?)?(?:#{1,6}\s+)?)(.*)$"
)
# 行末の空白2つやバックスラッシュは改行の指定。<mark> の中に入れると改行が消えて改ページがずれる
TRAIL = re.compile(r"(?:\s+|\\)$")
FENCE = re.compile(r"^\s*(?:>\s?)*\s*(`{3,}|~{3,})(.*)$")
TABLE_DELIM = re.compile(r"^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$")
RULE = re.compile(r"^\s*([-*_=])(?:\s*\1){2,}\s*$")
HTML = re.compile(r"^\s*<(?!https?:|mailto:)[/!?A-Za-z]")
REFDEF = re.compile(r"^\s{0,3}\[[^\]]+\]:\s*\S")
CELL_SEP = re.compile(r"(?<!\\)\|")
# 途中に <mark> が入ると記法が壊れる範囲。変更がかかったら範囲ごと塗る
PROTECTED = re.compile(
    r"(`+).+?\1"
    r"|!?\[[^\]]*\]\([^)]*\)"
    r"|!?\[[^\]]*\]\[[^\]]*\]"
    r"|<[^>\s][^>]*>"
    r"|https?://[^\s<>]+"
    r"|(\*\*|__|~~)(?=\S).+?(?<=\S)\2"
    r"|(?<![*\w])([*_])(?=\S)(?:(?!\3).)+?(?<=\S)\3(?![*\w])"
)
# 英数字の単語は、1文字だけ塗られても気づけないので単語ごと塗る（mockolo → Mockolo の M だけ、など）
WORD = re.compile(r"[A-Za-z0-9]+")
# 色を付けられない行。黙って素通りさせると「色がない＝変わっていない」と読まれるので報告する
UNMARKABLE = {
    "frontmatter": "front matter",
    "code": "コードブロック",
    "rule": "区切り線",
    "html": "HTML",
    "refdef": "リンクの定義",
}


MARK_CLASS = "diff-hl"


def wrap(text):
    return f'<mark class="{MARK_CLASS}">{text}</mark>' if text else text


def with_style(marked_text, color):
    # インラインコードなどは自分の背景色を持つので、<mark> の中の要素にも同じ色を当てないと色が隠れる。
    # 先頭に置くと front matter を壊すので末尾に足す。
    style = (
        f"<style>mark.{MARK_CLASS},mark.{MARK_CLASS} *{{background-color:{color} !important;"
        "-webkit-print-color-adjust:exact;print-color-adjust:exact}"
        f"mark.{MARK_CLASS}{{color:inherit}}</style>"
    )
    return marked_text.rstrip("\n") + "\n\n" + style + "\n"


def split_line(line):
    prefix, body = PREFIX.match(line).groups()
    m = TRAIL.search(body)
    if m:
        return prefix, body[: m.start()], body[m.start():]
    return prefix, body, ""


def classify(lines):
    kinds = []
    front_end = -1
    if lines and lines[0].strip() == "---":
        for j in range(1, len(lines)):
            if lines[j].strip() in ("---", "..."):
                front_end = j
                break
    fence = None
    in_table = False
    for i, line in enumerate(lines):
        if i <= front_end:
            kinds.append("frontmatter")
            continue
        m = FENCE.match(line)
        if fence:
            kinds.append("code")
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) and not m.group(2).strip():
                fence = None
            continue
        if m:
            fence = m.group(1)
            in_table = False
            kinds.append("code")
            continue
        if not line.strip():
            in_table = False
            kinds.append("blank")
            continue
        if (
            TABLE_DELIM.match(line)
            and "|" in line
            and i > 0
            and kinds[i - 1] == "text"
            and "|" in lines[i - 1]
        ):
            kinds[i - 1] = "table"
            in_table = True
            kinds.append("tabledelim")
            continue
        if in_table:
            kinds.append("table")
        elif RULE.match(line):
            kinds.append("rule")
        elif HTML.match(line):
            kinds.append("html")
        elif REFDEF.match(line):
            kinds.append("refdef")
        else:
            kinds.append("text")
    return kinds


def changed_ranges(old, new):
    if len(new) <= SHORT:
        return [[0, len(new)]]
    sm = difflib.SequenceMatcher(None, old, new, autojunk=False)
    ranges = [[j1, j2] for tag, _, _, j1, j2 in sm.get_opcodes() if tag in ("insert", "replace")]
    spans = [m.span() for m in PROTECTED.finditer(new)] + [m.span() for m in WORD.finditer(new)]
    for r in ranges:
        # 単語は記法の中にも現れて範囲どうしが重なるので、広がらなくなるまで繰り返す
        grown = True
        while grown:
            grown = False
            for a, b in spans:
                if r[0] < b and a < r[1] and (a < r[0] or r[1] < b):
                    r[0], r[1] = min(r[0], a), max(r[1], b)
                    grown = True
    merged = []
    for r in sorted(ranges):
        if merged and r[0] - merged[-1][1] <= GAP:
            merged[-1][1] = max(merged[-1][1], r[1])
        else:
            merged.append(r)
    return merged


def paint(text, ranges, wrap):
    out, pos = [], 0
    for a, b in ranges:
        out.append(text[pos:a])
        out.append(wrap(text[a:b]))
        pos = b
    out.append(text[pos:])
    return "".join(out)


def mark_text(partner, line, wrap):
    prefix, body, trail = split_line(line)
    if partner is None:
        return prefix + wrap(body) + trail, "added"
    old_prefix, old_body, _ = split_line(partner)
    if old_body == body:
        if old_prefix == prefix:
            return line, None
        return prefix + wrap(body) + trail, "changed"
    ranges = changed_ranges(old_body, body)
    if not ranges:
        return line, "trimmed"
    return prefix + paint(body, ranges, wrap) + trail, "changed"


def mark_row(partner, line, wrap):
    cells = CELL_SEP.split(line)
    old_cells = CELL_SEP.split(partner) if partner is not None else None
    same_shape = old_cells is not None and len(old_cells) == len(cells)
    out, painted, trimmed = [], False, False
    for n, cell in enumerate(cells):
        core = cell.strip()
        if not core:
            out.append(cell)
            continue
        lead = cell[: len(cell) - len(cell.lstrip())]
        tail = cell[len(lead) + len(core):]
        if not same_shape:
            core, painted = wrap(core), True
        elif old_cells[n].strip() != core:
            ranges = changed_ranges(old_cells[n].strip(), core)
            if ranges:
                core, painted = paint(core, ranges, wrap), True
            else:
                trimmed = True
        out.append(lead + core + tail)
    text = "|".join(out)
    if partner is None:
        return text, "added"
    if painted:
        return text, "changed"
    return text, "trimmed" if trimmed else None


def closest(line, candidates):
    body = split_line(line)[1]
    best, best_ratio = None, 0.0
    for k, cand in enumerate(candidates):
        ratio = difflib.SequenceMatcher(None, split_line(cand)[1], body, autojunk=False).ratio()
        if ratio > best_ratio:
            best, best_ratio = k, ratio
    return best if best_ratio >= SIMILAR else None


def mark_document(old, new, wrap):
    """new の各行に色を付けた行のリストと、色で表せなかった変更の報告を返す。"""
    kinds = classify(new)
    out = []
    report = {"added": 0, "changed": 0, "replaced": [], "deleted": [], "trimmed": [], "skipped": []}
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag == "equal":
            out.extend(new[j1:j2])
            continue
        old_block = old[i1:i2]
        used = set()
        added_here = False
        for j in range(j1, j2):
            line, kind = new[j], kinds[j]
            if kind in ("blank", "tabledelim"):
                out.append(line)
                continue
            k = closest(line, old_block)
            if k is not None:
                used.add(k)
            if kind in UNMARKABLE:
                out.append(line)
                report["skipped"].append((j + 1, UNMARKABLE[kind], line.strip()))
                continue
            partner = old_block[k] if k is not None else None
            marked, status = (mark_row if kind == "table" else mark_text)(partner, line, wrap)
            out.append(marked)
            if status == "trimmed":
                report["trimmed"].append((j + 1, partner.strip(), line.strip()))
            elif status:
                report[status] += 1
                added_here |= status == "added"
        # 似ていない文に書き換えた行は、元の行と新しい行の対応が取れない。
        # 「消した行」に混ぜると内容が消えたと読まれるので、同じ場所に追加があれば分けて報告する
        report["replaced" if added_here else "deleted"].extend(
            l.strip() for k, l in enumerate(old_block) if k not in used and l.strip()
        )
    return out, report


def print_report(report):
    print(f"追加した行: {report['added']}")
    print(f"一部を変えた行: {report['changed']}")
    print(f"大きく書き換えた行の元の文（書き換えた後の文は「追加した行」として塗ってある）: {len(report['replaced'])}")
    for text in report["replaced"]:
        print(f"  - {text[:100]}")
    print(f"消した行（PDFに出ない）: {len(report['deleted'])}")
    for text in report["deleted"]:
        print(f"  - {text[:100]}")
    print(f"文字を削っただけの行（色が付かない）: {len(report['trimmed'])}")
    for no, old, new in report["trimmed"]:
        print(f"  - {no}行目")
        print(f"      前: {old[:100]}")
        print(f"      後: {new[:100]}")
    print(f"色を付けられなかった行: {len(report['skipped'])}")
    for no, reason, text in report["skipped"]:
        print(f"  - {no}行目（{reason}）: {text[:80]}")


def fail(message, code=1):
    print(f"エラー: {message}", file=sys.stderr)
    sys.exit(code)


def find_config(dirs):
    """対象に近いフォルダから順に md-to-pdf の設定を探し、(使う設定, 使わなかった .js の設定) を返す。"""
    # .js の設定は md-to-pdf が require して実行する。リポジトリに置いてあるだけのコードを黙って
    # 動かさないよう、自動で使うのは .json だけにする。近くに .js があるのに遠くの .json で代用すると
    # 本物と違う設定の PDF になるので、.js を見つけた所で探すのをやめて呼び出し側に知らせる。
    for d in dirs:
        for name in ("md-to-pdf.config.json", "md-to-pdf.config.js"):
            path = os.path.join(d, name)
            if os.path.isfile(path):
                return (path, None) if name.endswith(".json") else (None, path)
    return None, None


def find_exe(root):
    """PATH から md-to-pdf を探し、(実行ファイル, 使わなかったリポジトリ内の実行ファイル) を返す。"""
    exe = shutil.which("md-to-pdf")
    if exe:
        return exe, None
    # node_modules にあるのは、そのリポジトリが用意した実行ファイル。.js の設定と同じ理由で自動では使わない。
    local = os.path.join(root, "node_modules", ".bin", "md-to-pdf")
    return None, local if os.path.exists(local) else None


def render(md_text, exe, opts, cwd):
    # md-to-pdf は標準入力が閉じるまで待つので、端末なしで開いたままにすると返ってこない。
    # 本文を標準入力で渡せば PDF は標準出力に出るので、作業ツリーに一時ファイルを置かずに済む。
    # cwd を元の Markdown の場所にするのは、画像などの相対パスを同じ基準で解決させるため。
    try:
        r = subprocess.run(
            [exe, *opts], input=md_text.encode("utf-8"), capture_output=True, cwd=cwd, timeout=300
        )
    except subprocess.TimeoutExpired:
        fail("md-to-pdf が300秒たっても終わらなかった")
    if r.returncode != 0 or not r.stdout.startswith(b"%PDF"):
        fail("md-to-pdf が PDF を作れなかった\n" + r.stderr.decode("utf-8", "replace")[-2000:])
    return r.stdout


def page_texts(pages_dir, prefix, count):
    texts = []
    for n in range(1, count + 1):
        with open(os.path.join(pages_dir, f"{prefix}-p{n}.txt"), encoding="utf-8") as f:
            texts.append(f.read())
    return texts


def differing_pages(a, b):
    """文字が違うページ番号を返す。ページ数が違えば None。"""
    if len(a) != len(b):
        return None
    squash = lambda s: re.sub(r"\s+", "", s)
    return [n + 1 for n, (x, y) in enumerate(zip(a, b)) if squash(x) != squash(y)]


def verify(work, out_pdf, plain_pdf, compare_pdf, color):
    """色を付けたことで中身や改ページが変わっていないか、色が実際に出ているかを調べる。

    合格なら True、不合格なら False、調べられなければ None を返す。
    """
    swift = shutil.which("swift")
    if not swift:
        print("検証: 未実施（swift が見つからない）")
        return None
    pages_dir = os.path.join(work, "pages")
    os.makedirs(pages_dir, exist_ok=True)
    probe = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pdf_probe.swift")
    cmd = [swift, probe, color.lstrip("#"), pages_dir, out_pdf, "diff", plain_pdf, "plain"]
    if compare_pdf:
        cmd += [compare_pdf, "compare"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    except subprocess.TimeoutExpired:
        print("検証: 未実施（PDF の読み取りが300秒たっても終わらなかった）")
        return None
    if r.returncode != 0:
        print("検証: 未実施（PDF の読み取りに失敗）\n" + r.stderr[-2000:])
        return None
    data = json.loads(r.stdout)
    diff, plain = data["diff"], data["plain"]
    ok = True

    print("検証")
    same_count = len(diff) == len(plain)
    print(f"  ページ数: 色付き {len(diff)} / 色なし {len(plain)} → {'一致' if same_count else '不一致'}")
    ok &= same_count

    diff_texts = page_texts(pages_dir, "diff", len(diff))
    bad = differing_pages(diff_texts, page_texts(pages_dir, "plain", len(plain)))
    if bad is None:
        print("  文字: ページ数が違うので比べていない")
    elif bad:
        print(f"  文字: {len(bad)} ページで不一致（{', '.join(map(str, bad))}ページ）")
        print(f"        {pages_dir} の diff-pN.txt と plain-pN.txt を比べると原因の行が分かる")
        ok = False
    else:
        print(f"  文字: 全 {len(diff)} ページ一致（色を付けても中身と改ページは変わっていない）")

    base = {p["page"]: p["highlight"] for p in plain}
    colored = [p["page"] for p in diff if p["highlight"] - base.get(p["page"], 0) >= MIN_PIXELS]
    if colored:
        print(f"  色: {len(colored)} ページに出ている（{', '.join(map(str, colored))}ページ）")
        print("  色が付いたページの画像:")
        for n in colored:
            print(f"    {os.path.join(pages_dir, f'diff-p{n}.png')}")
    else:
        print("  色: どのページにも出ていない")
        ok = False

    if compare_pdf:
        name = os.path.basename(compare_pdf)
        bad = differing_pages(diff_texts, page_texts(pages_dir, "compare", len(data["compare"])))
        if bad is None:
            print(f"  {name} との比較: ページ数が違う（{len(data['compare'])} ページ）。今の Markdown から作り直していない可能性がある")
        elif bad:
            print(f"  {name} との比較: {len(bad)} ページで文字が違う（{', '.join(map(str, bad))}ページ）。今の Markdown から作り直していない可能性がある")
        else:
            print(f"  {name} との比較: 全 {len(diff)} ページ一致")
    return ok


def main():
    argv = sys.argv[1:]
    extra = []
    if "--" in argv:
        k = argv.index("--")
        argv, extra = argv[:k], argv[k + 1:]
    parser = argparse.ArgumentParser(description="Markdown の git 差分に色を付けた PDF を作る")
    parser.add_argument("markdown", help="対象の Markdown ファイル")
    parser.add_argument("--base", default="HEAD", help="比べる基準のコミット（既定: HEAD）")
    parser.add_argument("--out", help="出力する PDF（既定: <リポジトリ>/.tokizuoh/YYYYMMDD-<名前>-差分ハイライト.pdf）")
    parser.add_argument("--color", default=DEFAULT_COLOR, help=f"色（既定: {DEFAULT_COLOR}）")
    parser.add_argument("--config", help="md-to-pdf の設定ファイル（既定: md-to-pdf.config.json を探す。.js は渡したときだけ使う）")
    parser.add_argument("--md-to-pdf", dest="exe", help="md-to-pdf の実行ファイル（既定: PATH から探す）")
    parser.add_argument("--compare", help="中身が同じか確かめたい既存の PDF（例: README.pdf）")
    parser.add_argument("--work", help="作業フォルダ（既定: 一時フォルダを作る）")
    args = parser.parse_args(argv)

    if not re.fullmatch(r"#[0-9a-fA-F]{6}", args.color):
        fail("--color は #rrggbb の形で指定する")
    src = os.path.realpath(args.markdown)
    if not os.path.isfile(src):
        fail(f"ファイルがない: {args.markdown}")
    src_dir = os.path.dirname(src)
    if args.compare and not os.path.isfile(args.compare):
        fail(f"比べる PDF がない: {args.compare}")

    r = subprocess.run(["git", "-C", src_dir, "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    if r.returncode != 0:
        fail(f"git のリポジトリの中にない: {src}")
    root = os.path.realpath(r.stdout.strip())
    rel = os.path.relpath(src, root)

    r = subprocess.run(["git", "-C", root, "show", f"{args.base}:{rel}"], capture_output=True, text=True)
    if r.returncode != 0:
        fail(f"基準の {args.base} から {rel} を取り出せなかった\n{r.stderr.strip()}")
    old_text = r.stdout
    with open(src, encoding="utf-8") as f:
        new_text = f.read()

    print(f"対象: {rel}（基準: {args.base}）")
    if old_text == new_text:
        print("差分がない。コミット済みの変更に色を付けるなら --base で基準を指定する")
        sys.exit(2)

    lines, report = mark_document(old_text.split("\n"), new_text.split("\n"), wrap)
    print_report(report)
    if report["added"] + report["changed"] == 0:
        print("色を付ける所がない（消した変更だけ）ので、PDF は作っていない")
        sys.exit(2)

    if args.exe:
        exe = os.path.abspath(args.exe)
        if not os.path.isfile(exe):
            fail(f"md-to-pdf の実行ファイルがない: {args.exe}")
    else:
        exe, unused_exe = find_exe(root)
        if unused_exe:
            fail(
                f"md-to-pdf が PATH にない。リポジトリの {os.path.relpath(unused_exe, root)} は自動では使わない。\n"
                "使うなら --md-to-pdf で渡す"
            )
        if not exe:
            fail("md-to-pdf が見つからない（npm i -g md-to-pdf で入る）")

    config = os.path.abspath(args.config) if args.config else None
    if config and not os.path.isfile(config):
        fail(f"設定ファイルがない: {args.config}")
    if not config:
        config, unused_js = find_config(dict.fromkeys([src_dir, root]))
        if unused_js:
            fail(
                f"{unused_js} は自動では使わない（md-to-pdf が JavaScript として実行するため）。\n"
                "中身を確かめたうえで使うなら --config で渡す"
            )
    opts = (["--config-file", config] if config else []) + extra
    print(f"md-to-pdf の設定: {config or 'なし'}" + (f" / 追加の引数: {' '.join(extra)}" if extra else ""))

    work = os.path.abspath(args.work) if args.work else tempfile.mkdtemp(prefix="diff-highlight-pdf-")
    os.makedirs(work, exist_ok=True)
    marked_text = with_style("\n".join(lines), args.color)
    with open(os.path.join(work, "diff.md"), "w", encoding="utf-8") as f:
        f.write(marked_text)

    stem = os.path.splitext(os.path.basename(src))[0]
    out_pdf = os.path.abspath(args.out) if args.out else os.path.join(
        root, ".tokizuoh", f"{datetime.date.today():%Y%m%d}-{stem}-差分ハイライト.pdf"
    )
    plain_pdf = os.path.join(work, "plain.pdf")
    marked_pdf = render(marked_text, exe, opts, src_dir)
    with open(plain_pdf, "wb") as f:
        f.write(render(new_text, exe, opts, src_dir))
    os.makedirs(os.path.dirname(out_pdf), exist_ok=True)
    with open(out_pdf, "wb") as f:
        f.write(marked_pdf)

    result = verify(work, out_pdf, plain_pdf, os.path.abspath(args.compare) if args.compare else None, args.color)
    print(f"検証結果: {'合格' if result else '未実施' if result is None else '不合格'}")
    print(f"出力: {out_pdf}")
    print(f"作業フォルダ: {work}（色を付けた Markdown は diff.md）")
    sys.exit(0 if result else 3)


if __name__ == "__main__":
    main()
