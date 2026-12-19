import math
import pandas as pd
import streamlit as st

FU_LIST = [20, 25, 30, 40, 50, 60, 70, 80, 90, 100]
HAN_LIST = [1, 2, 3, 4]


def _round_up_100(val: float) -> int:
    return int(math.ceil(val / 100.0) * 100)


def _format_limit_label(han: int, is_oya: bool, is_tsumo: bool) -> str:
    if han >= 13:
        name = "役満"
        ko_ron, ko_ko, ko_oya = 32000, 8000, 16000
        oya_ron, oya_all = 48000, 16000
    elif han >= 11:
        name = "三倍満"
        ko_ron, ko_ko, ko_oya = 24000, 6000, 12000
        oya_ron, oya_all = 36000, 12000
    elif han >= 8:
        name = "倍満"
        ko_ron, ko_ko, ko_oya = 16000, 4000, 8000
        oya_ron, oya_all = 24000, 8000
    elif han >= 6:
        name = "跳満"
        ko_ron, ko_ko, ko_oya = 12000, 3000, 6000
        oya_ron, oya_all = 18000, 6000
    else:
        name = "満貫"
        ko_ron, ko_ko, ko_oya = 8000, 2000, 4000
        oya_ron, oya_all = 12000, 4000

    if is_oya:
        if is_tsumo:
            return f"{name}({oya_all:,}オール)"
        return f"{name}({oya_ron:,})"
    if is_tsumo:
        return f"{name}({ko_ko:,}/{ko_oya:,})"
    return f"{name}({ko_ron:,})"


def _calc_cell(fu: int, han: int, is_oya: bool, is_tsumo: bool) -> str:
    if fu == 20 and han == 1:
        return "—"
    if fu == 20 and han == 2 and not is_tsumo:
        return "—"
    if fu == 25 and han == 1:
        return "—"

    if han >= 5:
        return _format_limit_label(han, is_oya, is_tsumo)

    base = fu * (2 ** (han + 2))
    if base >= 2000:
        return _format_limit_label(5, is_oya, is_tsumo)

    if is_oya:
        if is_tsumo:
            pt = _round_up_100(base * 2)
            return f"{pt:,}オール"
        return f"{_round_up_100(base * 6):,}"

    if is_tsumo:
        ko_pt = _round_up_100(base)
        oya_pt = _round_up_100(base * 2)
        return f"{ko_pt:,}/{oya_pt:,}"
    return f"{_round_up_100(base * 4):,}"


def _build_score_df(is_oya: bool, is_tsumo: bool) -> pd.DataFrame:
    rows = []
    for fu in FU_LIST:
        row = {"符": f"{fu}符"}
        for han in HAN_LIST:
            row[f"{han}翻"] = _calc_cell(fu, han, is_oya, is_tsumo)
        rows.append(row)
    return pd.DataFrame(rows)


def render_score_table_page(ctx: dict):
    st.header("点数早見表")
    st.caption("複数人で入力中は最新データを反映すると安心です")

    if st.button("最新データ更新", width="stretch", key="score_table_refresh_btn"):
        clear_all_caches = ctx.get("clear_all_caches")
        if callable(clear_all_caches):
            clear_all_caches()
        st.rerun()

    st.caption("4人麻雀（アリアリ・切り上げ満貫なし・100符まで）の基本点数表です。")

    st.markdown(
        """
        <style>
        .score-table-spacer {
            height: 2.25rem;
        }
        div[data-testid="stDataFrame"] {
            margin-top: 0.5rem;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    tabs = st.tabs(
        ["子・ロン", "子・ツモ", "親・ロン", "親・ツモ", "5翻以上"]
    )

    tab_specs = [
        (False, False),
        (False, True),
        (True, False),
        (True, True),
    ]

    for tab, (is_oya, is_tsumo) in zip(tabs[:4], tab_specs):
        with tab:
            st.markdown('<div class="score-table-spacer"></div>', unsafe_allow_html=True)
            df = _build_score_df(is_oya=is_oya, is_tsumo=is_tsumo)
            st.dataframe(df, hide_index=True, use_container_width=True)

    with tabs[4]:
        st.markdown('<div class="score-table-spacer"></div>', unsafe_allow_html=True)
        limit_rows = [
            {
                "区分": "満貫（5翻 / 4翻30符〜）",
                "子・ロン": "8,000",
                "子・ツモ": "2,000/4,000",
                "親・ロン": "12,000",
                "親・ツモ": "4,000オール",
            },
            {
                "区分": "跳満（6〜7翻）",
                "子・ロン": "12,000",
                "子・ツモ": "3,000/6,000",
                "親・ロン": "18,000",
                "親・ツモ": "6,000オール",
            },
            {
                "区分": "倍満（8〜10翻）",
                "子・ロン": "16,000",
                "子・ツモ": "4,000/8,000",
                "親・ロン": "24,000",
                "親・ツモ": "8,000オール",
            },
            {
                "区分": "三倍満（11〜12翻）",
                "子・ロン": "24,000",
                "子・ツモ": "6,000/12,000",
                "親・ロン": "36,000",
                "親・ツモ": "12,000オール",
            },
            {
                "区分": "役満（13翻〜）",
                "子・ロン": "32,000",
                "子・ツモ": "8,000/16,000",
                "親・ロン": "48,000",
                "親・ツモ": "16,000オール",
            },
        ]
        st.dataframe(
            pd.DataFrame(limit_rows),
            hide_index=True,
            use_container_width=True,
        )