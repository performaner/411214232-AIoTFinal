from fillers import count_fillers, find_fillers


def test_counts_each_filler():
    text = "嗯，然後我們就是做了那個實驗，然後呃結果很好。嗯嗯"
    assert count_fillers(text) == {"嗯": 3, "然後": 2, "就是": 1, "那個": 1}


def test_normal_usage_is_not_counted():
    assert count_fillers("這就是我們的成果，也就是那個時候那個人說的重點") == {}


def test_positions_match_the_text():
    text = "我們然後開始"
    assert [text[a:b] for a, b in find_fillers(text)] == ["然後"]
