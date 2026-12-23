"""色の付け方の仕様。実行: python3 test_diff_pdf.py"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# スキルのフォルダは dotfiles の管理下なので、__pycache__ を作らせない
sys.dont_write_bytecode = True
import diff_pdf  # noqa: E402


def wrap(text):
    return f"<mark>{text}</mark>" if text else text


def run(old, new):
    lines, report = diff_pdf.mark_document(old.split("\n"), new.split("\n"), wrap)
    return "\n".join(lines), report


class 追加した行(unittest.TestCase):
    def test_行ごと塗る(self):
        text, report = run("最初の段落です。", "最初の段落です。\n\n新しく足した段落です。")
        self.assertEqual(text, "最初の段落です。\n\n<mark>新しく足した段落です。</mark>")
        self.assertEqual(report["added"], 1)

    def test_リストや見出しや引用の記号は色の外に残す(self):
        added = [
            ("- 箇条書き", "- <mark>箇条書き</mark>"),
            ("  - 入れ子の箇条書き", "  - <mark>入れ子の箇条書き</mark>"),
            ("1. 番号つき", "1. <mark>番号つき</mark>"),
            ("- [ ] やること", "- [ ] <mark>やること</mark>"),
            ("### 見出し", "### <mark>見出し</mark>"),
            ("> 引用", "> <mark>引用</mark>"),
        ]
        for line, expected in added:
            with self.subTest(line=line):
                text, _ = run("前からある行", f"前からある行\n{line}")
                self.assertEqual(text.split("\n")[1], expected)

    def test_行末の改行指定は色の外に残す(self):
        text, _ = run("前からある行", "前からある行\n1行目  \n2行目\\")
        self.assertEqual(text.split("\n")[1:], ["<mark>1行目</mark>  ", "<mark>2行目</mark>\\"])


class 一部を変えた行(unittest.TestCase):
    def test_変わった部分だけ塗る(self):
        old = "- Swift Concurrencyは、iOSDC Japan 2024に登壇して解説しました"
        new = "- Swift Concurrencyは、iOSDC Japan 2024に登壇してクイズ形式で解説しました"
        text, report = run(old, new)
        self.assertEqual(
            text, "- Swift Concurrencyは、iOSDC Japan 2024に登壇して<mark>クイズ形式で</mark>解説しました"
        )
        self.assertEqual((report["added"], report["changed"]), (0, 1))

    def test_英数字の単語は途中で切らずに単語ごと塗る(self):
        old = "- モック生成ツールmockoloの出力が実行ごとに変わることを原因として特定した"
        new = "- モック生成ツールMockoloの出力が実行ごとに変わることを原因として特定した"
        text, _ = run(old, new)
        self.assertEqual(
            text, "- モック生成ツール<mark>Mockolo</mark>の出力が実行ごとに変わることを原因として特定した"
        )

    def test_短い行は行ごと塗る(self):
        text, _ = run("2026年12月20日現在", "2026年12月23日現在")
        self.assertEqual(text, "<mark>2026年12月23日現在</mark>")

    def test_リンクは途中で切らずにリンクごと塗る(self):
        old = "- [大規模トラフィックを支えるAPIの負荷対策について](https://example.com/entry-12)"
        new = "- [大規模トラフィックを支えるAPIの負荷対策について](https://example.com/entry-13)"
        text, _ = run(old, new)
        self.assertEqual(
            text,
            "- <mark>[大規模トラフィックを支えるAPIの負荷対策について](https://example.com/entry-13)</mark>",
        )

    def test_インラインコードや強調は途中で切らない(self):
        old = "設定の `timeoutInterval` と **重要な注意点** を説明する文章がここに続きます"
        new = "設定の `retryInterval` と **重要な変更点** を説明する文章がここに続きます"
        text, _ = run(old, new)
        self.assertIn("<mark>`retryInterval`</mark>", text)
        self.assertIn("<mark>**重要な変更点**</mark>", text)

    def test_字下げだけ変えた行は行ごと塗る(self):
        text, report = run("- 親\n- 子にしたい項目", "- 親\n  - 子にしたい項目")
        self.assertEqual(text, "- 親\n  - <mark>子にしたい項目</mark>")
        self.assertEqual(report["changed"], 1)


class 表(unittest.TestCase):
    OLD = "| 項目名 | 内容 |\n| --- | --- |\n| 居住地 | 東京都 |"

    def test_変えたセルだけ塗る(self):
        text, report = run(self.OLD, "| 項目名 | 内容 |\n| --- | --- |\n| 居住地 | 埼玉県 |")
        self.assertEqual(text.split("\n")[2], "| 居住地 | <mark>埼玉県</mark> |")
        self.assertEqual(report["changed"], 1)

    def test_足した行はセルごとに塗り区切りは残す(self):
        text, report = run(self.OLD, self.OLD + "\n| 資格 | 認定スクラムマスター |")
        self.assertEqual(
            text.split("\n")[3], "| <mark>資格</mark> | <mark>認定スクラムマスター</mark> |"
        )
        self.assertEqual(report["added"], 1)

    def test_区切りの行は塗らない(self):
        text, report = run(self.OLD, self.OLD.replace("| --- | --- |", "| :-- | --: |"))
        self.assertNotIn("<mark>", text)
        self.assertEqual(report["skipped"], [])


class 色で表せない変更は報告する(unittest.TestCase):
    def test_消した行(self):
        text, report = run("- 残す行\n- 消す行", "- 残す行")
        self.assertNotIn("<mark>", text)
        self.assertEqual(report["deleted"], ["- 消す行"])

    def test_大きく書き換えた行の元の文は消した行と分ける(self):
        old = "- 残す行\n- ユニットテストを日常的に実装"
        new = "- 残す行\n- XCTestとSwift Testingによるユニットテストを日常的に実装し、スナップショットテストやUIテストにも取り組んだ"
        text, report = run(old, new)
        self.assertIn("- <mark>XCTestとSwift Testingによる", text)
        self.assertEqual(report["added"], 1)
        self.assertEqual(report["replaced"], ["- ユニットテストを日常的に実装"])
        self.assertEqual(report["deleted"], [])

    def test_文字を削っただけの行(self):
        old = "- 利用者が必ず目にする画面の作り込みからAPIの負荷対策までを担当"
        new = "- 画面の作り込みからAPIの負荷対策までを担当"
        text, report = run(old, new)
        self.assertEqual(text, new)
        self.assertEqual(report["trimmed"], [(1, old, new)])

    def test_コードブロックの中(self):
        old = "説明\n\n```swift\nlet a = 1\n```"
        new = "説明\n\n```swift\nlet a = 2\n```"
        text, report = run(old, new)
        self.assertEqual(text, new)
        self.assertEqual(report["skipped"], [(4, "コードブロック", "let a = 2")])

    def test_front_matter(self):
        old = "---\ntitle: 前\n---\n\n本文"
        new = "---\ntitle: 後\n---\n\n本文"
        text, report = run(old, new)
        self.assertEqual(text, new)
        self.assertEqual(report["skipped"], [(2, "front matter", "title: 後")])

    def test_HTMLと区切り線(self):
        text, report = run("本文", "本文\n\n---\n\n<div>囲み</div>")
        self.assertNotIn("<mark>", text)
        self.assertEqual([reason for _, reason, _ in report["skipped"]], ["区切り線", "HTML"])


class 変更なし(unittest.TestCase):
    def test_何も塗らない(self):
        doc = "# 題名\n\n- 項目\n\n| a | b |\n| - | - |\n| 1 | 2 |"
        text, report = run(doc, doc)
        self.assertEqual(text, doc)
        self.assertEqual((report["added"], report["changed"]), (0, 0))


if __name__ == "__main__":
    unittest.main()
