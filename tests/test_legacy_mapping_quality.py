import unittest

from hllegacy.verify_handbook import integration_mapping, markdown_lines


class IntegrationMappingQuality(unittest.TestCase):
    source = {'knowledge/storage.md': markdown_lines('# 存储规范\n## 上传\n检查文件格式。')}
    mapping = """| doc/storage.md 二级标题 | 本篇位置 |
| --- | --- |
| 上传 | {position} |"""

    def check_mapping(self, view, position):
        lines = markdown_lines(view.format(mapping=self.mapping.format(position=position)))
        errors, _ = integration_mapping(lines, 'knowledge/exchange.md', self.source)
        return '\n'.join(errors)

    def test_mapping_chapter_is_not_a_destination_by_title_or_number(self):
        view = '# 交换\n## 一、入站\n接受 SQLite 库。\n## 十三、来源映射与差异\n{mapping}'
        for position in ('十三', '十三、来源映射与差异', '一、十三'):
            with self.subTest(position=position):
                self.assertIn('落点', self.check_mapping(view, position))

    def test_total_counts_only_unique_rows_with_all_destinations_valid(self):
        view = '# 交换\n## 一、入站\n接受 SQLite 库。\n## 二、返回\n## 三、来源映射\n'
        for position in ('一、三', '二', '一 |\n| 上传 | 一'):
            with self.subTest(position=position):
                lines = markdown_lines(view + self.mapping.format(position=position))
                errors, totals = integration_mapping(lines, 'knowledge/exchange.md', self.source)
                self.assertTrue(errors)
                self.assertNotIn('漏映射', '\n'.join(errors))
                self.assertEqual(totals, ['knowledge/storage.md 0/1'])

    def test_mapping_descendants_and_ancestors_with_only_mapping_content(self):
        view = '# 来源映射\n## 一、对照\n已登记存储来源。\n{mapping}'
        self.assertIn('落点', self.check_mapping(view, '一'))
        view = '# 交换\n## 一、入站\n### 来源映射\n{mapping}'
        self.assertIn('正文', self.check_mapping(view, '一'))

    def test_business_chapter_needs_content_in_its_own_scope(self):
        for body in ('', '### 收件流程', '<!-- 说明 -->', '---', '1. **待补充**。',
                     '| 方式 | 校验 |\n| --- | --- |\n| TODO | 待填 |'):
            with self.subTest(body=body):
                view = '# 交换\n## 一．入站\n' + body + '\n## 二、出站\n响应带文件名。\n## 来源映射\n{mapping}'
                self.assertIn('正文', self.check_mapping(view, '一'))

    def test_prose_list_or_table_in_nested_business_section_is_content(self):
        for body in ('校验上传格式。', '- 接收 SQLite 文件。', '| 方式 | 校验 |\n| --- | --- |\n| POST | 文件类型 |'):
            with self.subTest(body=body):
                view = '# 交换\n## 一.入站\n### 收件流程\n' + body + '\n### 来源映射\n{mapping}'
                self.assertEqual(self.check_mapping(view, '一'), '')


if __name__ == '__main__':
    unittest.main()
