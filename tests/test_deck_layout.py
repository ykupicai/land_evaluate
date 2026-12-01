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


# ── 總表新格式（2026-12-01：引擎與 skill 2026-08-07 定案同步）────────────
def test_summary_legacy_doubt_row_param_is_rejected(tmp_path):
    deck.init(str(tmp_path), 'old.pptx')
    with pytest.raises(SystemExit, match='執行疑義'):
        deck.sum_page(8, '總表', [deck.SUM_HDR_1SITE, ['a', 'b', 'c', 'd', '○']], doubt_row=1)


@pytest.mark.parametrize('rows', [
    [['評估事項', '相關法規', '法規要求', '基地情形', '翻轉條件／須辦事項', '判定'],
     ['面積', '§1', '要求', '情形', '出路', '○']],                          # 舊六欄表頭
    [deck.SUM_HDR_1SITE, ['執行疑義', '整案結論…', '', '', '╳']],           # 舊執行疑義列
])
def test_summary_legacy_format_blocks_save(tmp_path, rows):
    """錯法鎖：照抄 08-07 前舊案範本產出的總表，存檔前一律擋下（左鎮案實錯）。"""
    deck.init(str(tmp_path), 'legacy.pptx')
    deck.sum_page(8, '總表', rows)
    with pytest.raises(SystemExit, match='舊格式'):
        deck.save()
    assert not (tmp_path / 'legacy.pptx').exists()


def test_summary_five_columns_merge_and_footer_conclusion(tmp_path):
    deck.init(str(tmp_path), 'new.pptx')
    deck.new()                                     # 封面
    rows = [deck.SUM_HDR_1SITE,
            ['禁止設置地區', '自治條例§19①', '不得設置於活動斷層…', '涉山崩與地滑', '╳'],
            ['', '自治條例§19②', '不得設置於水庫集水區…', '', ''],
            ['聯絡道路', '自治條例§18①2', '連接已開闢寬8公尺以上…', '臨台20線', '○']]
    deck.sum_page(2, '總表', rows, colw=deck.SUM_COLW_1SITE, merge=[(1, 2)],
                  conclusion=['全區位於水庫集水區，不具可行性。', '建議另覓基地。'])
    deck.save()
    slide = Presentation(tmp_path / 'new.pptx').slides[1]
    tbl = next(sh for sh in slide.shapes if sh.has_table).table
    assert len(tbl.columns) == 5
    assert [c.text for c in tbl.rows[0].cells] == deck.SUM_HDR_1SITE
    for ci in (0, 3, 4):                       # 評估事項、基地情形、判定跨列合併
        assert tbl.cell(1, ci).is_merge_origin and tbl.cell(2, ci).is_spanned
    for ci in (1, 2):                          # 相關法規、法規要求逐列
        assert not tbl.cell(2, ci).is_spanned
    texts = [sh.text_frame.text for sh in slide.shapes if sh.has_text_frame]
    assert any('全區位於水庫集水區' in t and '建議另覓基地' in t for t in texts)
    assert all('－ 非此法規' not in t for t in texts)


def test_summary_bad_merge_range_rejected(tmp_path):
    deck.init(str(tmp_path), 'merge.pptx')
    with pytest.raises(SystemExit, match='merge 範圍'):
        deck.sum_page(8, '總表', [deck.SUM_HDR_1SITE, ['a', 'b', 'c', 'd', '○']], merge=[(0, 1)])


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
    deck.new()                                     # 封面
    for i, main in enumerate(['基地區位', '基地現況', '基地現況', '環境敏感地區'], 2):
        deck.header(deck.new(), main, '副標', i)
    deck.sum_page(6, '總表', [['a', 'b']], colw=[1, 1])
    deck.save()
    assert _chapters_on_disk(tmp_path / 'auto.pptx') == [None, '壹', '貳', '貳', '參', '肆']


def test_explicit_chapters_still_work(tmp_path):
    deck.init(str(tmp_path), 'manual.pptx')
    deck.new()                                     # 封面
    deck.header(deck.new(), '基地區位', '', 2, chapter='壹')
    deck.header(deck.new(), '基地現況', '', 3, chapter='貳')
    deck.header(deck.new(), '臨路條件', '', 4)          # 接在手寫之後自動續編
    deck.save()
    assert _chapters_on_disk(tmp_path / 'manual.pptx') == [None, '壹', '貳', '參']


@pytest.mark.parametrize('pages, msg', [
    ([('基地區位', '壹'), ('基地現況', '參')], '跳號'),                     # 刪整章後沒重編
    ([('基地區位', '貳')], '應為壹'),                                        # 刪了章首頁
    ([('基地現況', '壹'), ('基地現況', '貳')], '同一主標'),                 # 續頁換了字
    ([('基地區位', '壹'), ('基地現況', '壹')], '沒有進位'),                 # 新主標沒進位
])
def test_bad_chapter_sequence_blocks_save(tmp_path, pages, msg):
    deck.init(str(tmp_path), 'bad.pptx')
    deck.new()                                     # 封面
    for i, (main, ch) in enumerate(pages, 2):
        deck.header(deck.new(), main, '', i, chapter=ch)
    with pytest.raises(SystemExit, match='章節字'):
        deck.save()
    assert not (tmp_path / 'bad.pptx').exists()
    assert msg in ''.join(deck._check_chapters())


def test_chapter_false_opts_out_without_breaking_sequence(tmp_path):
    deck.init(str(tmp_path), 'optout.pptx')
    deck.new()                                     # 封面
    deck.header(deck.new(), '基地區位', '', 2)
    deck.header(deck.new(), '附錄', '', 3, chapter=False)
    deck.header(deck.new(), '基地現況', '', 4)
    deck.save()
    assert _chapters_on_disk(tmp_path / 'optout.pptx') == [None, '壹', None, '貳']

# ── 頁碼／交互參照／簡稱檢查（2026-12-01）──────────────────────────
def test_page_number_mismatch_blocks_save(tmp_path):
    """錯法鎖：調整頁序後頁首頁碼沒跟著改（左鎮案實錯）。"""
    deck.init(str(tmp_path), 'pg.pptx')
    deck.new()
    deck.header(deck.new(), '基礎資料', '', 2)
    deck.header(deck.new(), '環境敏感地區', '', 6)
    with pytest.raises(SystemExit, match='頁碼'):
        deck.save()
    assert not (tmp_path / 'pg.pptx').exists()


def test_cross_reference_out_of_range_blocks_save(tmp_path):
    deck.init(str(tmp_path), 'xref.pptx')
    deck.new()
    s = deck.new(); deck.header(s, '綜合說明', '', 2)
    deck.tb(s, 0, Inches(2), Inches(5), Inches(1), '短期暫置路線另於第10、11頁評估。')
    with pytest.raises(SystemExit, match='交互參照'):
        deck.save()


def test_abbreviation_warnings(tmp_path, capsys):
    deck.init(str(tmp_path), 'abbr.pptx')
    deck.new()
    s = deck.new(); deck.header(s, '基礎資料', '', 2)
    deck.tb(s, 0, Inches(2), Inches(5), Inches(1), '依自治條例§19辦理。')
    deck.tb(s, 0, Inches(3), Inches(5), Inches(1),
            '適用「臺南市某某自治條例」（簡稱自治條例）；另依「某某作業規範」（簡稱作業規範）。')
    deck.save()                                  # 只提醒、不擋
    out = capsys.readouterr().out
    assert '簡稱「自治條例」在第2頁才定義，但第2頁已先使用' in out
    assert '簡稱「作業規範」' in out and '未再使用' in out