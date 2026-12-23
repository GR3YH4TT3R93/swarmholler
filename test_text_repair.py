import unittest

from text_repair import repair


def damage(text, encoding):
    return text.encode(encoding).decode("latin-1")


class TextRepair(unittest.TestCase):
    def test_reported_records(self):
        for text in (
            "Лига перепуганных мужчин",
            "Стаут Рекс",
            "День Астарты",
            "Розов Александр Александрович",
            "Контрольное вторжение",
            "Михаил",
            "Просто любовь",
            "Веббер Таммара",
        ):
            self.assertEqual(repair(damage(text, "cp1251")), text)

    def test_chinese_and_utf8(self):
        for text in ("莎士比亚", "列宁全集（２８）", "PDF压缩器"):
            self.assertEqual(repair(damage(text, "gb2312")), text)
        for text in ("Aslı Demirgüç-Kunt", "Trilogía de la Luna", "Éboli"):
            self.assertEqual(repair(damage(text, "utf-8")), text)

    def test_good_text_is_unchanged(self):
        for text in (
            None,
            "",
            "INTRODUÇÃO AO VERBO",
            "APLICAÇÕES DE VISUALIZAÇÃO",
            "Íñigo Pirfano [Pirfano, Íñigo]",
            "Küçük Özgür Adamlar",
            "Die Schafgäääng",
            "Literära silhouetter. A.U. Bååth",
            "¡¡¡ Tienes un mensaje !!!",
            "«Il peso della libertà»",
            "Jääskeläinen",
            "День Астарты",
            "莎士比亚",
            damage("שלום עולם", "cp1255"),
        ):
            self.assertEqual(repair(text), text)


if __name__ == "__main__":
    unittest.main()
