"""贅詞偵測：從逐字稿找出「然後」、「就是」、「那個」、「嗯」。"""

import re
from collections import Counter

# 排除「這就是」、「也就是」、「那個人」這類正常用法。
_FILLERS = re.compile(r"然後|(?<![這那也不正都只才])就是|那個(?!人|時候|年代)|[嗯呃]+")


def find_fillers(text: str) -> list[tuple[int, int]]:
    """回傳每個贅詞在逐字稿中的 (開始, 結束) 位置。"""
    return [match.span() for match in _FILLERS.finditer(text)]


def count_fillers(text: str) -> dict[str, int]:
    """各贅詞的次數，由多到少。連續的「嗯嗯」算一次。"""
    words = (text[start:end] for start, end in find_fillers(text))
    return dict(Counter("嗯" if word[0] in "嗯呃" else word for word in words).most_common())
