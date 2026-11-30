"""簡報產出防線：缺圖、markdown、手改鎖與正常存檔。只寫 tmp_path。"""
from pathlib import Path
import sys

import pytest
from PIL import Image
from pptx import Presentation
from pptx.util import Inches

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import deck_layout as deck


def test_missing_picture_blocks_save(tmp_path):
    deck.init(str(tmp_path), 'test.pptx')
    deck.pic(deck.new(), 'missing.png', 0, 0, Inches(1))
    with pytest.raises(SystemExit, match='簡報缺'):
        deck.save()
    assert not (tmp_path / 'test.pptx').exists()


@pytest.mark.parametrize('text', ['**粗體**', '## 標題', '`程式`'])
@pytest.mark.parametrize('in_table', [False, True])
def test_markdown_blocks_save(tmp_path, text, in_table):
    deck.init(str(tmp_path), 'test.pptx')
    slide = deck.new()
    if in_table:
        deck.table(slide, 0, 0, Inches(5), [[text]])
    else:
        deck.tb(slide, 0, 0, Inches(5), Inches(1), text)
    with pytest.raises(SystemExit, match='markdown'):
        deck.save()
    assert not (tmp_path / 'test.pptx').exists()


def test_picture_success_resets_missing_state_and_protects_manual_edits(tmp_path):
    deck.init(str(tmp_path), 'unused.pptx')
    deck.pic(deck.new(), 'missing.png', 0, 0, Inches(1))
    deck.init(str(tmp_path), 'test.pptx')
    Image.new('RGB', (40, 20), 'green').save(tmp_path / 'map.png')
    slide = deck.new()
    deck.pic(slide, 'map.png', 0, 0, Inches(1))
    deck.tb(slide, 0, Inches(2), Inches(5), Inches(1), '正常文字')
    deck.save()
    assert (tmp_path / 'test.pptx.dump.txt').is_file()
    prs = Presentation(tmp_path / 'test.pptx')
    assert len(prs.slides) == 1
    prs.slides[0].shapes[-1].text = '人工修改'
    prs.save(tmp_path / 'test.pptx')
    with pytest.raises(SystemExit, match='手改'):
        deck.init(str(tmp_path), 'test.pptx')


# ── 章節字自動編號與檢查（2026-11-30）────────────────────────
def _chapters_on_disk(path):
    """讀回每頁左上角章節字（頁首第一個文字框且字在 NUMERALS 內）。"""
    out = []
    for s in Presentation(path).slides:
        txt = [sh.text_frame.text for sh in s.shapes if sh.has_text_frame]
        out.append(next((t for t in txt if t in deck.NUMERALS), None))
    return out


def test_chapters_auto_numbered_and_continuation_pages_repeat(tmp_path):
    deck.init(str(tmp_path), 'auto.pptx')
    for i, main in enumerate(['基地區位', '基地現況', '基地現況', '環境敏感地區'], 2):
        deck.header(deck.new(), main, '副標', i)
    deck.sum_page(6, '總表', [['a', 'b']], colw=[1, 1])
    deck.save()
    assert _chapters_on_disk(tmp_path / 'auto.pptx') == ['壹', '貳', '貳', '參', '肆']


def test_explicit_chapters_still_work(tmp_path):
    deck.init(str(tmp_path), 'manual.pptx')
    deck.header(deck.new(), '基地區位', '', 2, chapter='壹')
    deck.header(deck.new(), '基地現況', '', 3, chapter='貳')
    deck.header(deck.new(), '臨路條件', '', 4)          # 接在手寫之後自動續編
    deck.save()
    assert _chapters_on_disk(tmp_path / 'manual.pptx') == ['壹', '貳', '參']


@pytest.mark.parametrize('pages, msg', [
    ([('基地區位', '壹'), ('基地現況', '參')], '跳號'),                     # 刪整章後沒重編
    ([('基地區位', '貳')], '應為壹'),                                        # 刪了章首頁
    ([('基地現況', '壹'), ('基地現況', '貳')], '同一主標'),                 # 續頁換了字
    ([('基地區位', '壹'), ('基地現況', '壹')], '沒有進位'),                 # 新主標沒進位
])
def test_bad_chapter_sequence_blocks_save(tmp_path, pages, msg):
    deck.init(str(tmp_path), 'bad.pptx')
    for i, (main, ch) in enumerate(pages, 2):
        deck.header(deck.new(), main, '', i, chapter=ch)
    with pytest.raises(SystemExit, match='章節字'):
        deck.save()
    assert not (tmp_path / 'bad.pptx').exists()
    assert msg in ''.join(deck._check_chapters())


def test_chapter_false_opts_out_without_breaking_sequence(tmp_path):
    deck.init(str(tmp_path), 'optout.pptx')
    deck.header(deck.new(), '基地區位', '', 2)
    deck.header(deck.new(), '附錄', '', 3, chapter=False)
    deck.header(deck.new(), '基地現況', '', 4)
    deck.save()
    assert _chapters_on_disk(tmp_path / 'optout.pptx') == ['壹', None, '貳']