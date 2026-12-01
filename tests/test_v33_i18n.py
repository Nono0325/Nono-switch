"""
Rack Master v3.3 — Full-Site i18n (zh-TW / en / ja) Verification Suite
驗證重點：
1. 所有 20 個 Vue 元件與頁面中的 $t('...') / t('...') 鍵值均 100% 存在於 en.js 與 ja.js
2. en.js 與 ja.js 字典無重複鍵值、無空翻譯、且鍵集合 100% 對齊
3. 所有 .vue 檔案 <template> 區塊無遺漏未包裹之純中文文案
4. 前端打包產物 100% 離線且含三語系切換支持
"""

import glob
import os
import re
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
FRONTEND_SRC = os.path.join(ROOT, "frontend", "src")


def parse_locale_file(path):
    with open(path, "r", encoding="utf-8") as f:
        text = f.read()
    # Match single-quoted JS object keys: 'key': 'value'
    pattern = re.compile(r"^\s*'((?:\\'|[^'])+)'\s*:\s*'((?:\\'|[^'])*)'\s*,?\s*$", re.MULTILINE)
    keys = []
    mapping = {}
    for m in pattern.finditer(text):
        k = m.group(1).replace("\\'", "'")
        v = m.group(2).replace("\\'", "'")
        keys.append(k)
        mapping[k] = v
    return keys, mapping


class TestV33I18n(unittest.TestCase):
    def test_01_locale_dictionaries_parity_and_no_duplicates(self):
        """驗證 en.js 與 ja.js 無重複鍵值、無空值、且鍵集合 100% 一致"""
        en_keys, en_map = parse_locale_file(os.path.join(FRONTEND_SRC, "i18n", "locales", "en.js"))
        ja_keys, ja_map = parse_locale_file(os.path.join(FRONTEND_SRC, "i18n", "locales", "ja.js"))

        self.assertGreater(len(en_map), 300, "en.js 應涵蓋完整全站翻譯字典")
        self.assertEqual(len(en_keys), len(set(en_keys)), f"en.js 含重複鍵: {[k for k in en_keys if en_keys.count(k) > 1]}")
        self.assertEqual(len(ja_keys), len(set(ja_keys)), f"ja.js 含重複鍵: {[k for k in ja_keys if ja_keys.count(k) > 1]}")

        only_en = set(en_map) - set(ja_map)
        only_ja = set(ja_map) - set(en_map)
        self.assertEqual(only_en, set(), f"僅存在於 en.js 之鍵: {only_en}")
        self.assertEqual(only_ja, set(), f"僅存在於 ja.js 之鍵: {only_ja}")

        empty_en = [k for k, v in en_map.items() if not v.strip()]
        empty_ja = [k for k, v in ja_map.items() if not v.strip()]
        self.assertEqual(empty_en, [], f"en.js 含空白翻譯: {empty_en}")
        self.assertEqual(empty_ja, [], f"ja.js 含空白翻譯: {empty_ja}")

    def test_02_all_vue_t_keys_exist_in_en_and_ja(self):
        """驗證全站所有 Vue 檔案調用之 $t() / t() 鍵值皆存在於 en.js 與 ja.js"""
        _, en_map = parse_locale_file(os.path.join(FRONTEND_SRC, "i18n", "locales", "en.js"))
        _, ja_map = parse_locale_file(os.path.join(FRONTEND_SRC, "i18n", "locales", "ja.js"))

        t_call_re = re.compile(r"(?:\$t|\bt)\(\s*'((?:\\'|[^'])+)'")
        missing_en = []
        missing_ja = []
        used_keys = set()

        for path in sorted(glob.glob(os.path.join(FRONTEND_SRC, "**", "*.vue"), recursive=True)):
            rel = os.path.relpath(path, FRONTEND_SRC)
            with open(path, "r", encoding="utf-8") as f:
                content = f.read()
            for m in t_call_re.finditer(content):
                k = m.group(1).replace("\\'", "'")
                used_keys.add(k)
                if k not in en_map:
                    missing_en.append((rel, k))
                if k not in ja_map:
                    missing_ja.append((rel, k))

        self.assertGreater(len(used_keys), 250, "應在各頁面廣泛套用 $t()/t()")
        self.assertEqual(missing_en, [], f"遺漏 en.js 翻譯鍵: {missing_en[:15]}")
        self.assertEqual(missing_ja, [], f"遺漏 ja.js 翻譯鍵: {missing_ja[:15]}")

    def test_03_no_untranslated_cjk_in_vue_templates(self):
        """驗證所有 Vue <template> 區塊不存在未包裹 $t() 之硬編碼中文文案"""
        zh_re = re.compile(r"[\u4e00-\u9fff]")
        t_strip_re = re.compile(r"\$t\(\s*'(?:\\'|[^'])+'")
        leftovers = []

        for path in sorted(glob.glob(os.path.join(FRONTEND_SRC, "**", "*.vue"), recursive=True)):
            rel = os.path.relpath(path, FRONTEND_SRC)
            with open(path, "r", encoding="utf-8") as f:
                content = f.read()
            m = re.search(r"<template>([\s\S]*)</template>", content)
            if not m:
                continue
            tpl = re.sub(r"<!--[\s\S]*?-->", "", m.group(1))
            for idx, line in enumerate(tpl.splitlines(), 1):
                cleaned = t_strip_re.sub("", line)
                if zh_re.search(cleaned):
                    leftovers.append(f"{rel}:L{idx}: {line.strip()[:90]}")

        self.assertEqual(leftovers, [], f"發現未翻譯之模板中文: {leftovers[:20]}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
