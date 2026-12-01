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

# ── Codex 複查修正（2026-12-01）────────────────────────────────
def test_reordered_slides_detected(tmp_path):
    """錯法鎖：頁序調換後頁碼沒改（原本比對的是加頁首當下的頁數，抓不到）。"""
    deck.init(str(tmp_path), 'ro.pptx')
    deck.new()
    deck.header(deck.new(), '甲', '', 2)
    deck.header(deck.new(), '乙', '', 3)
    lst = deck._prs.slides._sldIdLst
    ids = list(lst); lst.remove(ids[2]); lst.insert(1, ids[2])   # 1,3,2
    with pytest.raises(SystemExit, match='頁碼'):
        deck.save()


def test_abbreviation_same_block_and_full_name(tmp_path, capsys):
    deck.init(str(tmp_path), 'ab2.pptx')
    deck.new()
    s = deck.new(); deck.header(s, '基礎資料', '', 2)
    deck.tb(s, 0, Inches(2), Inches(8), Inches(1),
            '依自治條例辦理；「臺南市某某自治條例」（簡稱自治條例）。另見自治條例§19。')
    deck.tb(s, 0, Inches(3), Inches(8), Inches(1),
            '「甲乙丙作業規範」（簡稱作業規範）。依甲乙丙作業規範§14。')
    deck.save()
    out = capsys.readouterr().out
    assert '簡稱「自治條例」在第2頁才定義，但第2頁已先使用' in out      # 同框先用
    assert '「作業規範」' in out and '未再使用' in out                  # 全名內字樣不算使用


def test_hash_detects_font_size_change(tmp_path):
    """錯法鎖：舊指紋只記位置與文字，改字級／高度抓不到；改用完整檔案雜湊。"""
    from pptx.util import Pt
    (tmp_path / 'build_deck.py').write_text('# 內容檔\n', encoding='utf-8')
    deck.init(str(tmp_path), 'h.pptx')
    deck.tb(deck.new(), 0, 0, Inches(5), Inches(1), '封面')
    deck.save()
    p = tmp_path / 'h.pptx'
    assert deck.deck_state(str(p))[0] == '未偵測到變動'
    prs = Presentation(p)
    prs.slides[0].shapes[0].text_frame.paragraphs[0].runs[0].font.size = Pt(40)
    prs.save(p)
    assert deck.deck_state(str(p))[0] == '已修改'
    with pytest.raises(SystemExit, match='手改'):
        deck.init(str(tmp_path), 'h.pptx')


def test_deck_state_without_record_is_unknown(tmp_path):
    p = tmp_path / 'old.pptx'
    Presentation().save(p)
    assert deck.deck_state(str(p))[0] == '無法確認'


def _cz_json(tmp_path):
    import json
    (tmp_path / '禁止事由檢核.json').write_text(json.dumps([
        {'名稱': '軍事禁限建地區', '判定': '須函詢'},
        {'名稱': '營區200公尺', '判定': '須函詢'},
        {'名稱': '面積門檻', '判定': '╳'}], ensure_ascii=False), encoding='utf-8')


def test_pending_reviews_draft_warns_final_blocks(tmp_path, capsys):
    """inquiry 未覆核：初評稿可出（提醒）、定稿不存檔；補齊覆核紀錄後定稿可存。"""
    _cz_json(tmp_path)
    deck.init(str(tmp_path), 'd.pptx')
    deck.tb(deck.new(), 0, 0, Inches(5), Inches(1), '封面')
    deck.save()
    assert '初評稿：2 項待覆核' in capsys.readouterr().out
    assert (tmp_path / '覆核紀錄_待填.yaml').exists()

    deck.init(str(tmp_path), 'f.pptx', final=True)
    deck.tb(deck.new(), 0, 0, Inches(5), Inches(1), '封面')
    with pytest.raises(SystemExit, match='定稿模式'):
        deck.save()
    assert not (tmp_path / 'f.pptx').exists()

    sha = deck._short_sha(str(tmp_path / '禁止事由檢核.json'))
    (tmp_path / '覆核紀錄.yaml').write_text(
        f'軍事禁限建地區:\n  狀態: 已確認\n  確認人: 王\n  日期: 2026-12-01\n  證據: 國防部函○○號\n'
        f'  總表項目: 軍事禁限建\n  採用結論: 經國防部函復不在禁限建範圍\n  檢核檔雜湊: {sha}\n'
        f'營區200公尺:\n  狀態: 不適用\n  確認人: 王\n  日期: 2026-12-01\n  證據: 現勘照片\n'
        f'  總表項目: 營區距離\n  採用結論: 周邊無營區\n  檢核檔雜湊: {sha}\n', encoding='utf-8')

    (tmp_path / '評估範圍.yaml').write_text(
        '方式: 合併\n確認人: 王\n日期: 2026-12-01\n候選基地:\n  S001: [A段1]\n', encoding='utf-8')

    def add_tbl(rows, name):
        s = deck.new()
        gf = s.shapes.add_table(len(rows) + 1, 2, 0, 0, Inches(6), Inches(2))
        gf.name = name
        gf.table.cell(0, 0).text, gf.table.cell(0, 1).text = '評估事項', '基地情形'
        for i, (a, b) in enumerate(rows, 1):
            gf.table.cell(i, 0).text, gf.table.cell(i, 1).text = a, b

    def table_deck(rows, extra=None):
        deck.init(str(tmp_path), 'f.pptx', final=True)
        add_tbl(rows, deck.SUMMARY_NAME)
        if extra:
            add_tbl(extra, '附件表')

    OK = [('軍事禁限建', '經國防部函復不在禁限建範圍'), ('營區距離', '周邊無營區')]
    # 擋：沒有總表；結論寫在別列；「不適用」缺席（R4-2）；附件表正確但總表待查、子字串項目（R5-3）
    for rows, extra in (([], None),
                        ([('軍事禁限建', '待查'), ('其他', '經國防部函復不在禁限建範圍'), ('營區距離', '周邊無營區')], None),
                        ([('軍事禁限建', '經國防部函復不在禁限建範圍')], None),
                        ([('軍事禁限建', '仍待函詢'), ('營區距離', '周邊無營區')], OK),
                        ([('軍事禁限建', '經國防部函復不在禁限建範圍'), ('非營區距離', '周邊無營區')], None)):
        table_deck(rows, extra)
        with pytest.raises(SystemExit, match='總表'):
            deck.save()
    table_deck(OK)
    deck.save()
    assert (tmp_path / 'f.pptx').exists()


def test_review_record_missing_evidence_not_accepted(tmp_path):
    _cz_json(tmp_path)
    (tmp_path / '覆核紀錄.yaml').write_text(
        '軍事禁限建地區:\n  狀態: 已確認\n  確認人: 王\n  日期: 2026-12-01\n  證據: \n', encoding='utf-8')
    assert deck.pending_reviews(str(tmp_path)) == ['軍事禁限建地區', '營區200公尺']


def test_review_bound_to_check_version_and_env_items(tmp_path):
    """N5：缺採用結論、檢核重跑（雜湊變了）都不算完成；環敏對帳的須確認也要覆核；定稿缺檢核檔要擋。"""
    import json
    _cz_json(tmp_path)
    old = deck._short_sha(str(tmp_path / '禁止事由檢核.json'))
    (tmp_path / '覆核紀錄.yaml').write_text(
        f'軍事禁限建地區:\n  狀態: 已確認\n  確認人: 王\n  日期: 2026-12-01\n  證據: 函\n  檢核檔雜湊: {old}\n'
        f'營區200公尺:\n  狀態: 不適用\n  確認人: 王\n  日期: 2026-12-01\n  證據: 照片\n'
        f'  採用結論: 無\n  檢核檔雜湊: {old}\n', encoding='utf-8')
    assert deck.pending_reviews(str(tmp_path)) == ['軍事禁限建地區']           # 缺採用結論
    (tmp_path / '禁止事由檢核.json').write_text(json.dumps(
        [{'名稱': '營區200公尺', '判定': '須函詢'}], ensure_ascii=False), encoding='utf-8')
    assert deck.pending_reviews(str(tmp_path)) == ['營區200公尺']            # 檢核重跑 → 舊簽認失效
    (tmp_path / '環敏對帳.csv').write_text('項目,須確認\n公路兩側禁建限建,是\n淹水潛勢,\n', encoding='utf-8-sig')
    assert '環敏：公路兩側禁建限建' in deck.pending_reviews(str(tmp_path))
    (tmp_path / '禁止事由檢核.json').unlink()
    (tmp_path / '環敏對帳.csv').unlink()
    assert deck.pending_reviews(str(tmp_path)) == []                           # 初評稿不擋
    assert deck.pending_reviews(str(tmp_path), final=True)[0].startswith('（缺 禁止事由檢核.json')


def test_overwrite_guard_independent_of_dump_and_unknown_without_records(tmp_path):
    """N7：.dump.txt 遺失時仍以完整雜湊擋手改；兩種紀錄都沒有也擋。"""
    from pptx.util import Pt
    (tmp_path / 'build_deck.py').write_text('# 內容檔\n', encoding='utf-8')
    deck.init(str(tmp_path), 'g.pptx')
    deck.tb(deck.new(), 0, 0, Inches(5), Inches(1), '封面')
    deck.save()
    p = tmp_path / 'g.pptx'
    (tmp_path / 'g.pptx.dump.txt').unlink()
    deck.init(str(tmp_path), 'g.pptx')                                         # 雜湊相符 → 可重建
    prs = Presentation(p)
    prs.slides[0].shapes[0].text_frame.paragraphs[0].runs[0].font.size = Pt(40)
    prs.save(p)
    with pytest.raises(SystemExit, match='完整檔案雜湊'):
        deck.init(str(tmp_path), 'g.pptx')
    (tmp_path / 'g.pptx.sha256.json').unlink()
    with pytest.raises(SystemExit, match='沒有完整檔案雜湊紀錄'):
        deck.init(str(tmp_path), 'g.pptx')
    deck.init(str(tmp_path), 'g.pptx', force=True)                             # 明示 force 才放行


def test_dump_only_old_deck_is_blocked(tmp_path):
    """R4-5：只剩舊式版面指紋（無完整雜湊）時，改字級比對不出 → 一律擋，要人工確認後 force。"""
    from pptx.util import Pt
    deck.init(str(tmp_path), 'o.pptx')
    deck.tb(deck.new(), 0, 0, Inches(5), Inches(1), '封面')
    deck.save()
    (tmp_path / 'o.pptx.sha256.json').unlink()
    p = tmp_path / 'o.pptx'
    prs = Presentation(p)
    prs.slides[0].shapes[0].text_frame.paragraphs[0].runs[0].font.size = Pt(40)
    prs.save(p)
    assert deck._dump_pptx(str(p)) == (tmp_path / 'o.pptx.dump.txt').read_text(encoding='utf-8')  # 舊指紋比不出
    with pytest.raises(SystemExit, match='只有舊式版面指紋'):
        deck.init(str(tmp_path), 'o.pptx')


def test_deck_state_no_content_baseline_is_unknown(tmp_path):
    """R4-6：產出時沒有 build_deck.py（雜湊為空），之後才出現的內容檔不能宣稱一致。"""
    deck.init(str(tmp_path), 'n.pptx')
    deck.tb(deck.new(), 0, 0, Inches(5), Inches(1), '封面')
    deck.save()
    (tmp_path / 'build_deck.py').write_text('# 後補\n', encoding='utf-8')
    st, why = deck.deck_state(str(tmp_path / 'n.pptx'))
    assert st == '無法確認' and '沒有記錄內容檔雜湊' in why


def test_deck_state_separates_content_file_and_dependencies(tmp_path):
    """N8：內容檔變更不稱為人工改簡報；內容檔遺失＝無法確認；圖檔變更列在建置依賴。"""
    from PIL import Image as _I
    (tmp_path / 'build_deck.py').write_text('# v1\n', encoding='utf-8')
    (tmp_path / '圖檔_maxmap').mkdir()
    _I.new('RGB', (40, 30), 'white').save(tmp_path / '圖檔_maxmap' / 'a.png')
    deck.init(str(tmp_path), 'k.pptx')
    s = deck.new()
    deck.pic(s, 'a.png', 0, 0, Inches(3))
    deck.save()
    p = str(tmp_path / 'k.pptx')
    st, why = deck.deck_state(p)
    assert st == '未偵測到變動' and '引擎與圖檔與產出時相同' in why
    _I.new('RGB', (40, 30), 'black').save(tmp_path / '圖檔_maxmap' / 'a.png')
    assert '圖檔已更新' in deck.deck_state(p)[1]
    (tmp_path / 'build_deck.py').write_text('# v2\n', encoding='utf-8')
    assert deck.deck_state(p)[0] == '內容檔已變更'
    (tmp_path / 'build_deck.py').unlink()
    assert deck.deck_state(p)[0] == '無法確認'

def test_skill_template_passes_all_save_gates(tmp_path):
    """skill 的內容檔範本實際跑一次：頁碼、章節、總表格式、markdown 等存檔檢查全部通過（Codex 複查）。"""
    import os
    import shutil
    import subprocess
    tpl = Path.home() / ".claude" / "skills" / "parcel-briefing-deck" / "references" / "build_deck_範本.py"
    if not tpl.exists():
        pytest.skip("本機沒有 skills repo")
    shutil.copy(tpl, tmp_path / "build_deck.py")
    img = tmp_path / "圖檔_maxmap" / "S001_S001宗基地"
    img.mkdir(parents=True)
    Image.new("RGB", (141, 100), "white").save(img / "正射套疊.png")
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / "scripts"))
    r = subprocess.run([sys.executable, "-X", "utf8", str(tmp_path / "build_deck.py")],
                       cwd=tmp_path, env=env, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stdout + r.stderr
    assert (tmp_path / "日期案名評估簡報.pptx").exists()

def test_bad_sha_record_is_unknown_not_modified(tmp_path):
    """R5-7：雜湊紀錄為 {}、list、無效雜湊時一律無法確認，不說成已修改、不拋例外。"""
    p = tmp_path / 'r.pptx'
    Presentation().save(p)
    for bad in ('{}', '[]', 'null', '{"pptx_sha256": "abc"}'):
        (tmp_path / 'r.pptx.sha256.json').write_text(bad, encoding='utf-8')
        st, why = deck.deck_state(str(p))
        assert st == '無法確認', (bad, st, why)
        with pytest.raises(SystemExit, match='無比對基準|格式不合|讀不出'):
            deck.init(str(tmp_path), 'r.pptx')


def test_save_rechecks_target_after_init(tmp_path):
    """R5-8：init 後目標檔才出現或被修改，save 擋下；force 時放行。"""
    deck.init(str(tmp_path), 's.pptx')
    deck.tb(deck.new(), 0, 0, Inches(5), Inches(1), '封面')
    Presentation().save(tmp_path / 's.pptx')          # init 之後別人建立同名檔
    with pytest.raises(SystemExit, match='init 後出現同名檔'):
        deck.save()
    deck.init(str(tmp_path), 's.pptx', force=True)
    deck.tb(deck.new(), 0, 0, Inches(5), Inches(1), '封面')
    (tmp_path / 's.pptx').write_bytes(b'changed')       # force 模式明示覆寫
    deck.save()
    assert (tmp_path / 's.pptx.sha256.json').exists()


def test_summary_review_keys_split_by_site(tmp_path):
    """R5-3：同名不同案場的須函詢項目分開覆核。"""
    import json
    (tmp_path / '禁止事由檢核.json').write_text(json.dumps(
        [{'名稱': 'x', '案場': 'S1', '判定': '須函詢'}, {'名稱': 'x', '案場': 'S2', '判定': '須函詢'}],
        ensure_ascii=False), encoding='utf-8')
    assert list(deck.review_items(str(tmp_path))) == ['x@S1', 'x@S2']


def test_save_twice_in_same_session_and_external_change(tmp_path):
    """R6-8：同一次產生中編修後再 save 不可誤擋自己；兩次 save 之間被外部改動仍要擋。"""
    deck.init(str(tmp_path), 't.pptx')
    s = deck.new()
    deck.tb(s, 0, 0, Inches(5), Inches(1), '封面')
    deck.save()
    deck.tb(s, 0, Inches(2), Inches(5), Inches(1), '補一段')
    deck.save()                                                   # 第二次存：自己的產出，放行
    (tmp_path / 't.pptx').write_bytes(b'external')                # 外部改動
    with pytest.raises(SystemExit, match='init 後被修改'):
        deck.save()
