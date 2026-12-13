from datetime import datetime
import re
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

JST = ZoneInfo("Asia/Tokyo")
UNSELECTED_SESSION_LABEL = "— 対局日を選択してください —"
UNSELECTED_TABLE_LABEL = "— 卓を選択してください —"


def _safe_key(text: str) -> str:
    return re.sub(r"[^0-9A-Za-z_\u3040-\u30ff\u4e00-\u9fff]", "_", str(text))


def _render_latest_data_sync_bar_win(ctx: dict, key_suffix: str):
    force_refresh_fn = ctx.get("force_refresh_all_data")
    set_flash = ctx.get("set_flash")
    if callable(force_refresh_fn):
        col_note, col_btn = st.columns([2.4, 1.3])
        with col_note:
            st.caption("複数人で入力中は最新データを反映すると安心です")
        with col_btn:
            if st.button(
                "最新データ更新",
                width="stretch",
                key=f"sync_latest_win_{_safe_key(key_suffix)}",
            ):
                force_refresh_fn(ctx["active_book"])
                if callable(set_flash):
                    set_flash("info", "最新データを読み込みました")
                st.rerun()


def _format_selected_yaku_summary(
    selected: dict[str, int], special_yaku: list[str]
) -> str:
    if not selected:
        return "役なし（選択中）"
    parts: list[str] = []
    for name, cnt in selected.items():
        if name in special_yaku and int(cnt) > 1:
            parts.append(f"{name}×{int(cnt)}")
        else:
            parts.append(f"{name}")
    return "、".join(parts)


def _build_current_win_summary(
    player: str | None,
    win_type: str,
    loser: str | None,
    hand_type: str,
    fu: int | None,
    han: int | None,
    selected: dict[str, int],
    special_yaku: list[str],
    score_summary_fn,
    table_name: str | None = None,
) -> str:
    p_txt = player or "未選択"
    if win_type == "ツモ":
        method_txt = f"{hand_type}・ツモ"
    else:
        method_txt = f"{hand_type}・ロン（放銃:{loser or '未選択'}）"

    t_prefix = f"【{table_name}】" if table_name else ""
    yaku_txt = _format_selected_yaku_summary(selected, special_yaku)
    fu_han_txt = (
        f"{int(han)}翻 / {int(fu)}符"
        if (han is not None and fu is not None)
        else (f"{int(han)}翻" if han is not None else "翻数未定")
    )

    score_txt = ""
    if callable(score_summary_fn) and han is not None and fu is not None:
        try:
            score_txt = f" ｜ {score_summary_fn(int(han), int(fu), win_type=win_type, hand_type=hand_type)}"
        except Exception:
            score_txt = ""

    return (
        f"**{t_prefix}和了者:** {p_txt}（{method_txt}） **{fu_han_txt}**{score_txt}\n\n"
        f"**役:** {yaku_txt}"
    )


def render_win_page(ctx: dict):
    active_book = ctx["active_book"]
    sessions = ctx["sessions"]
    default_session_label = ctx["default_session_label"]
    unselected_label = ctx.get(
        "unselected_session_label", UNSELECTED_SESSION_LABEL
    )
    all_data = ctx["all_data"]
    yaku_df = ctx["yaku_df"]
    dora_yaku = ctx["dora_yaku"]
    special_yaku = ctx["special_yaku"]
    fu_presets = ctx["fu_presets"]
    quick_yaku_candidates = ctx["quick_yaku_candidates"]
    calc_auto_han_from_master = ctx["calc_auto_han_from_master"]
    calculate_mahjong_score_summary = ctx.get("calculate_mahjong_score_summary")
    parse_players = ctx["parse_players"]
    parse_session_players = ctx["parse_session_players"]
    parse_session_results = ctx["parse_session_results"]
    parse_recent_wins = ctx["parse_recent_wins"]
    delete_win = ctx["delete_win"]
    clear_all_caches = ctx["clear_all_caches"]
    set_flash = ctx["set_flash"]
    get_table_assignments_fn = ctx.get("get_session_table_assignments")

    st.header("和了登録")

    if st.session_state.get("submitting_win", False):
        st.info("和了を送信中です。しばらくお待ちください...")
        st.stop()

    _render_latest_data_sync_bar_win(ctx, "win_page")

    players = parse_players(all_data)
    if not players:
        st.warning("先に「プレイヤー管理」からプレイヤーを登録してください")
        st.stop()

    session_map = {f"{d} (ID:{sid})": sid for sid, d in sessions}
    session_options = [
        unselected_label,
        "記録しない（通算扱い）",
    ] + list(session_map.keys())

    keep_unselected = bool(
        st.session_state.get("win_session_keep_unselected", False)
    )

    if keep_unselected:
        cur_win_sel = st.session_state.get("win_session_select")
        if (
            cur_win_sel
            and cur_win_sel != unselected_label
            and cur_win_sel in session_options
        ):
            st.session_state["win_session_keep_unselected"] = False
            win_idx = session_options.index(cur_win_sel)
        else:
            st.session_state["win_session_select"] = unselected_label
            win_idx = 0
    elif "win_session_select" in st.session_state:
        cur_win_sel = st.session_state["win_session_select"]
        if cur_win_sel in session_options:
            win_idx = session_options.index(cur_win_sel)
        else:
            st.session_state["win_session_select"] = unselected_label
            win_idx = 0
    else:
        if (
            default_session_label
            and default_session_label != unselected_label
            and default_session_label in session_options
        ):
            win_idx = session_options.index(default_session_label)
        else:
            win_idx = 0

    selected_session_label = st.selectbox(
        "対局日",
        session_options,
        index=win_idx,
        key="win_session_select",
    )

    if selected_session_label and selected_session_label != unselected_label:
        st.session_state["win_session_keep_unselected"] = False

    if (
        not selected_session_label
        or selected_session_label == unselected_label
    ):
        st.caption(
            "現在、対局日は未選択状態です。上の欄から対局日（または「記録しない（通算扱い）」）を選択してください。"
        )
        st.stop()

    session_id = (
        None
        if selected_session_label == "記録しない（通算扱い）"
        else session_map.get(selected_session_label)
    )

    table_assignments = (
        get_table_assignments_fn(all_data, session_id)
        if (session_id is not None and callable(get_table_assignments_fn))
        else {}
    )

    selected_win_table: str | None = None
    if table_assignments:
        t_names = list(table_assignments.keys())
        win_table_options = [
            UNSELECTED_TABLE_LABEL,
            "全卓",
        ] + t_names
        picked_win_table = st.selectbox(
            "卓を選択（A卓・B卓…）",
            win_table_options,
            key=f"win_table_select_{session_id}",
        )
        if not picked_win_table or picked_win_table == UNSELECTED_TABLE_LABEL:
            st.caption(
                "現在、卓は未選択状態です。「A卓」「B卓」などから和了があった卓を選択してください。"
            )
            st.stop()
        if picked_win_table != "全卓":
            selected_win_table = picked_win_table

    session_members = (
        parse_session_players(all_data, session_id)
        if session_id is not None
        else []
    )
    recent_game_players: list[str] = []
    if session_id is not None:
        try:
            s_rows = parse_session_results(all_data, session_id)
            seen_g: list[str] = []
            for _, p_name, _ in reversed(s_rows):
                p_clean = str(p_name).strip()
                if p_clean and p_clean not in seen_g:
                    seen_g.append(p_clean)
            recent_game_players = seen_g[:4]
        except Exception:
            recent_game_players = []

    table_members = (
        table_assignments.get(selected_win_table, [])
        if selected_win_table
        else []
    )

    candidate_players: list[str] = []
    for p in table_members + recent_game_players + session_members + players:
        p_str = str(p).strip()
        if p_str and p_str in players and p_str not in candidate_players:
            candidate_players.append(p_str)

    candidate_sig = (
        str(session_id),
        str(selected_win_table or "ALL"),
        tuple(candidate_players[:6]),
        tuple(players),
    )
    if st.session_state.get("win_last_candidate_sig") != candidate_sig:
        st.session_state["win_last_candidate_sig"] = candidate_sig
        st.session_state["win_player_seg"] = None
        st.session_state["win_player_other_select"] = "— 並んでいる人から選ぶ —"
        st.session_state["win_loser_seg"] = None
        st.session_state["win_loser_other_select"] = "— 並んでいる人から選ぶ —"

    ctx["default_win_player"] = (
        candidate_players[0] if candidate_players else players[0]
    )

    st.subheader("1. 和了した人")
    quick_winners = (
        list(table_members)
        if table_members and len(table_members) <= 6
        else candidate_players[:4]
    )
    other_winners = [p for p in players if p not in quick_winners]

    if quick_winners:
        seg_winner = st.segmented_control(
            "よく選ぶ和了者",
            quick_winners,
            selection_mode="single",
            key="win_player_seg",
            label_visibility="collapsed",
        )
    else:
        seg_winner = None

    other_winner_choices = ["— 並んでいる人から選ぶ —"] + (
        other_winners if other_winners else players
    )
    if (
        st.session_state.get("win_player_other_select")
        not in other_winner_choices
    ):
        st.session_state["win_player_other_select"] = "— 並んでいる人から選ぶ —"

    picked_other_winner = st.selectbox(
        "その他のプレイヤーから和了者を選ぶ",
        other_winner_choices,
        key="win_player_other_select",
        label_visibility="collapsed",
    )

    if seg_winner:
        win_player = seg_winner
    elif (
        picked_other_winner
        and picked_other_winner != "— 並んでいる人から選ぶ —"
    ):
        win_player = picked_other_winner
    else:
        win_player = None

    st.subheader("2. 和了方法・門前／鳴き")
    c_type, c_hand = st.columns(2)
    with c_type:
        win_type = st.segmented_control(
            "和了方法",
            ["ツモ", "ロン"],
            selection_mode="single",
            default="ツモ",
            key="win_type_ctrl",
        )
        if not win_type:
            win_type = "ツモ"
    with c_hand:
        hand_type = st.segmented_control(
            "門前／鳴き",
            ["門前", "鳴き"],
            selection_mode="single",
            default="門前",
            key="hand_type_ctrl",
        )
        if not hand_type:
            hand_type = "門前"

    loser: str | None = None
    if win_type == "ロン":
        st.markdown("**放銃した人（ロン対象）**")
        loser_candidates = [p for p in candidate_players if p != win_player]
        quick_losers = (
            [p for p in table_members if p != win_player][:6]
            if table_members
            else loser_candidates[:4]
        )
        other_losers = [
            p
            for p in players
            if p != win_player and p not in quick_losers
        ]

        if quick_losers:
            if st.session_state.get("win_loser_seg") == win_player:
                st.session_state["win_loser_seg"] = None
            seg_loser = st.segmented_control(
                "よく選ぶ放銃者",
                quick_losers,
                selection_mode="single",
                key="win_loser_seg",
                label_visibility="collapsed",
            )
        else:
            seg_loser = None

        other_loser_choices = ["— 並んでいる人から選ぶ —"] + (
            other_losers
            if other_losers
            else [p for p in players if p != win_player]
        )
        if (
            st.session_state.get("win_loser_other_select")
            not in other_loser_choices
        ):
            st.session_state["win_loser_other_select"] = (
                "— 並んでいる人から選ぶ —"
            )

        picked_other_loser = st.selectbox(
            "その他のプレイヤーから放銃者を選ぶ",
            other_loser_choices,
            key="win_loser_other_select",
            label_visibility="collapsed",
        )

        if seg_loser and seg_loser != win_player:
            loser = seg_loser
        elif (
            picked_other_loser
            and picked_other_loser != "— 並んでいる人から選ぶ —"
            and picked_other_loser != win_player
        ):
            loser = picked_other_loser
        else:
            fallback_losers = [p for p in players if p != win_player]
            if fallback_losers:
                loser = st.selectbox(
                    "放銃者を選択",
                    fallback_losers,
                    key="win_loser_fallback_select",
                )

    st.subheader("3. 役を選択")
    selected: dict[str, int] = {}

    all_yaku_names: list[str] = []
    if yaku_df is not None and not yaku_df.empty and "役名" in yaku_df.columns:
        for raw_name in yaku_df["役名"].dropna().tolist():
            yn = str(raw_name).strip()
            if yn and yn not in all_yaku_names:
                all_yaku_names.append(yn)

    for qy in quick_yaku_candidates:
        if qy not in all_yaku_names and qy not in dora_yaku:
            all_yaku_names.append(qy)

    st.markdown("**よく使う役（クイック選択）**")
    quick_cols = st.columns(3)
    for idx, q_name in enumerate(quick_yaku_candidates):
        col = quick_cols[idx % 3]
        chk_key = f"quick_chk_{_safe_key(q_name)}"
        cnt_key = f"quick_cnt_{_safe_key(q_name)}"
        with col:
            checked = st.checkbox(q_name, key=chk_key)
            if checked:
                if q_name in special_yaku:
                    cnt = st.number_input(
                        f"{q_name}数",
                        min_value=1,
                        max_value=12,
                        step=1,
                        key=cnt_key,
                        label_visibility="collapsed",
                    )
                    selected[q_name] = selected.get(q_name, 0) + int(cnt)
                else:
                    selected[q_name] = max(selected.get(q_name, 0), 1)

    with st.expander("全役一覧から選ぶ", expanded=False):
        if (
            yaku_df is not None
            and not yaku_df.empty
            and "カテゴリ" in yaku_df.columns
            and "役名" in yaku_df.columns
        ):
            categories = [
                str(c).strip()
                for c in yaku_df["カテゴリ"].dropna().unique().tolist()
                if str(c).strip()
            ]
            for cat in categories:
                cat_rows = yaku_df[
                    yaku_df["カテゴリ"].astype(str).str.strip() == cat
                ]
                cat_names = [
                    str(n).strip()
                    for n in cat_rows["役名"].dropna().tolist()
                    if str(n).strip()
                ]
                if not cat_names:
                    continue
                st.markdown(f"**{cat}**")
                c_grid = st.columns(2)
                for i_n, y_n in enumerate(cat_names):
                    with c_grid[i_n % 2]:
                        y_chk_key = f"yaku_chk_{_safe_key(cat)}_{_safe_key(y_n)}"
                        y_cnt_key = f"yaku_cnt_{_safe_key(cat)}_{_safe_key(y_n)}"
                        is_on = st.checkbox(y_n, key=y_chk_key)
                        if is_on:
                            if y_n in special_yaku:
                                y_c = st.number_input(
                                    f"{y_n}数",
                                    min_value=1,
                                    max_value=12,
                                    step=1,
                                    key=y_cnt_key,
                                    label_visibility="collapsed",
                                )
                                selected[y_n] = selected.get(y_n, 0) + int(y_c)
                            else:
                                selected[y_n] = max(selected.get(y_n, 0), 1)
        else:
            c_grid = st.columns(2)
            for i_n, y_n in enumerate(all_yaku_names):
                with c_grid[i_n % 2]:
                    y_chk_key = f"yaku_chk_all_{_safe_key(y_n)}"
                    is_on = st.checkbox(y_n, key=y_chk_key)
                    if is_on:
                        selected[y_n] = max(selected.get(y_n, 0), 1)

    with st.expander("役マスタにない役を手入力で追加", expanded=False):
        m_col1, m_col2 = st.columns([2.2, 1])
        with m_col1:
            manual_yaku_name = st.text_input(
                "役名",
                placeholder="例：ローカル役",
                key="win_manual_yaku_name",
            )
        with m_col2:
            manual_yaku_han = st.number_input(
                "翻数",
                min_value=1,
                max_value=13,
                step=1,
                key="win_manual_yaku_han",
            )

    auto_han = int(
        calc_auto_han_from_master(yaku_df, selected, hand_type=hand_type)
    )
    manual_yaku_clean = str(
        st.session_state.get("win_manual_yaku_name", "")
    ).strip()
    if manual_yaku_clean:
        selected[manual_yaku_clean] = max(selected.get(manual_yaku_clean, 0), 1)
        auto_han += int(st.session_state.get("win_manual_yaku_han", 1))

    st.subheader("4. 符・翻数")
    f_col1, f_col2 = st.columns([1.4, 1.6])
    with f_col1:
        fu_preset = st.selectbox(
            "符",
            fu_presets,
            index=(
                fu_presets.index(st.session_state["win_fu_preset"])
                if st.session_state.get("win_fu_preset") in fu_presets
                else 2
            ),
            key="win_fu_preset",
        )
        if fu_preset == "その他":
            fu_val: int | None = int(
                st.number_input(
                    "符（数値）",
                    min_value=20,
                    max_value=110,
                    value=int(st.session_state.get("win_fu_custom", 30)),
                    step=5,
                    key="win_fu_custom",
                )
            )
        else:
            fu_val = int(fu_preset)

    with f_col2:
        han_manual_override = st.checkbox(
            "翻数を手入力で上書き",
            key="win_han_manual_chk",
        )
        if han_manual_override:
            han_val: int | None = int(
                st.number_input(
                    "翻数",
                    min_value=1,
                    max_value=39,
                    value=max(1, auto_han if auto_han > 0 else 1),
                    step=1,
                    key="win_han_manual_val",
                )
            )
        else:
            han_val = auto_han if auto_han > 0 else 1
            st.metric("自動計算翻数", f"{han_val} 翻")

    st.divider()
    preview_md = _build_current_win_summary(
        player=win_player,
        win_type=win_type,
        loser=loser,
        hand_type=hand_type,
        fu=fu_val,
        han=han_val,
        selected=selected,
        special_yaku=special_yaku,
        score_summary_fn=calculate_mahjong_score_summary,
        table_name=selected_win_table,
    )
    st.markdown(preview_md)

    b_save, b_clear = st.columns([2.2, 1])
    with b_save:
        if st.button(
            "和了を記録する",
            type="primary",
            width="stretch",
            key="win_submit_btn",
        ):
            if not win_player:
                st.error("和了した人を選択してください")
            elif win_type == "ロン" and not loser:
                st.error("放銃した人を選択してください")
            elif win_type == "ロン" and loser == win_player:
                st.error("和了者と放銃者に同じ人は選べません")
            else:
                st.session_state.pending_win = {
                    "player": win_player,
                    "selected": dict(selected),
                    "win_type": win_type,
                    "loser": loser if win_type == "ロン" else None,
                    "session_id": session_id,
                    "hand_type": hand_type,
                    "fu": fu_val,
                    "han": han_val,
                }
                st.session_state["confirm_win_requested"] = True
                st.rerun()

    with b_clear:
        if st.button(
            "入力クリア",
            width="stretch",
            key="win_clear_btn",
        ):
            st.session_state["win_reset_requested"] = True
            st.rerun()

    st.divider()
    st.subheader("最近の和了履歴")
    try:
        recent_wins = parse_recent_wins(all_data, limit=15)
        if recent_wins:
            for item in recent_wins:
                if isinstance(item, dict):
                    wid = str(item.get("win_id", "")).strip()
                    p_n = str(item.get("player", "")).strip()
                    w_t = str(item.get("win_type", "")).strip()
                    l_n = str(item.get("loser", "")).strip()
                    h_n = str(item.get("han", "")).strip()
                    f_n = str(item.get("fu", "")).strip()
                    y_txt = str(item.get("yaku_summary", "")).strip()
                    ts_txt = str(item.get("timestamp", "")).strip()
                    method_s = (
                        f"ロン（放銃:{l_n}）"
                        if w_t == "ロン" and l_n
                        else (w_t or "ツモ")
                    )
                    meta_s = " / ".join(
                        [
                            x
                            for x in [
                                f"{h_n}翻" if h_n else "",
                                f"{f_n}符" if f_n else "",
                                y_txt,
                            ]
                            if x
                        ]
                    )
                    r_col1, r_col2 = st.columns([4, 1])
                    with r_col1:
                        st.markdown(
                            f"**{p_n}**（{method_s}）— {meta_s or '—'}"
                        )
                        if ts_txt:
                            st.caption(ts_txt)
                    with r_col2:
                        if wid and st.button(
                            "削除",
                            key=f"del_win_{_safe_key(wid)}",
                            width="stretch",
                        ):
                            delete_win(wid, book_target=active_book)
                            try:
                                clear_all_caches()
                            except Exception:
                                pass
                            set_flash("info", "和了記録を削除しました")
                            st.rerun()
        else:
            st.caption("まだ和了記録がありません。")
    except Exception as e:
        st.caption(f"和了履歴の表示をスキップしました: {e}")