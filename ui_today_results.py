import inspect
import re
import pandas as pd
import streamlit as st
from ui_game_admin import render_latest_data_sync_bar

UNSELECTED_SESSION_LABEL = "— 対局日を選択してください —"


def _format_ai_comment_text(raw_text) -> str:
    if isinstance(raw_text, tuple):
        raw_text = raw_text[0] if raw_text else ""
    if raw_text is None:
        return ""
    text = str(raw_text)

    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\\r\\n", "\n").replace("\\n", "\n").replace("\\t", " ")

    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(
        r"</(?:p|div|li|ul|ol|h[1-6]|tr|blockquote|section|article)>",
        "\n",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"<li[^>]*>", "- ", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)

    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _invoke_ai_analyzer(
    analyze_fn,
    summary_rows: list[dict],
    extra_context: dict,
    scope_label: str,
) -> str:
    sig = inspect.signature(analyze_fn)
    params = sig.parameters
    has_var_kw = any(
        p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
    )

    attempts: list[tuple[tuple, dict]] = []

    kw_candidate: dict = {}
    for key, val in [
        ("summary_rows", summary_rows),
        ("rows", summary_rows),
        ("stats_rows", summary_rows),
        ("data", summary_rows),
        ("scope_label", scope_label),
        ("period_label", scope_label),
        ("title", f"本日の結果（{scope_label}）"),
        ("mode", "session_review"),
        ("extra_context", extra_context),
        ("context", extra_context),
    ]:
        if has_var_kw or key in params:
            kw_candidate[key] = val
    if kw_candidate:
        attempts.append(((), kw_candidate))

    attempts.append(((summary_rows, extra_context), {}))
    attempts.append(((summary_rows, scope_label), {}))
    attempts.append(((summary_rows,), {}))

    last_err = None
    for args, kwargs in attempts:
        try:
            res = analyze_fn(*args, **kwargs)
            return _format_ai_comment_text(res)
        except TypeError as e:
            last_err = e
            continue

    if last_err is not None:
        raise last_err
    return _format_ai_comment_text(analyze_fn(summary_rows))


def _build_session_standings_and_matrix(
    all_data: dict,
    session_id: int,
    registered_players: list[str],
    session_players: list[str],
    allowed_game_ids: set[str] | None = None,
    game_table_map: dict[str, str] | None = None,
    show_table_prefix: bool = False,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    target_sid = str(session_id).strip()
    t_map = game_table_map or {}

    game_order_list: list[tuple[str, str]] = []
    for idx, row in enumerate(all_data.get("games", [])[1:], start=1):
        if len(row) >= 2:
            gid = str(row[0]).strip()
            sid = str(row[1]).strip()
            if sid == target_sid and gid:
                if len(row) >= 3:
                    r_num = pd.to_numeric(row[2], errors="coerce")
                    base_lbl = (
                        f"{int(r_num)}回戦" if pd.notna(r_num) else f"{idx}回戦"
                    )
                else:
                    base_lbl = f"{idx}回戦"
                t_name = str(t_map.get(gid, "")).strip()
                r_label = (
                    f"[{t_name}] {base_lbl}"
                    if (show_table_prefix and t_name)
                    else base_lbl
                )
                game_order_list.append((gid, r_label))

    valid_gids = {gid for gid, _ in game_order_list}
    if allowed_game_ids is not None:
        allowed_set = {str(x).strip() for x in allowed_game_ids}
        valid_gids = valid_gids & allowed_set
        game_order_list = [
            (gid, lbl) for gid, lbl in game_order_list if gid in valid_gids
        ]

    player_stats: dict[str, dict] = {}

    def _ensure_player(p_name: str):
        if p_name and p_name not in player_stats:
            player_stats[p_name] = {
                "player": p_name,
                "total_pt": 0.0,
                "games": 0,
                "ranks": [],
                "firsts": 0,
                "fourths": 0,
                "by_game": {},
            }

    for p in session_players:
        _ensure_player(p)
    for p in registered_players:
        _ensure_player(p)

    for row in all_data.get("game_results", [])[1:]:
        if len(row) >= 5:
            gid = str(row[0]).strip()
            p_name = str(row[1]).strip()
            if gid in valid_gids and p_name:
                _ensure_player(p_name)
                rk_val = pd.to_numeric(row[3], errors="coerce")
                pt_val = pd.to_numeric(row[4], errors="coerce")
                pt_f = float(pt_val) if pd.notna(pt_val) else 0.0
                rk_i = int(rk_val) if pd.notna(rk_val) else 0

                st_item = player_stats[p_name]
                st_item["total_pt"] += pt_f
                st_item["games"] += 1
                st_item["by_game"][gid] = (
                    st_item["by_game"].get(gid, 0.0) + pt_f
                )
                if rk_i > 0:
                    st_item["ranks"].append(rk_i)
                if rk_i == 1:
                    st_item["firsts"] += 1
                elif rk_i == 4:
                    st_item["fourths"] += 1

    active_players = [
        p
        for p, d in player_stats.items()
        if d["games"] > 0 or p in session_players
    ]
    if not active_players:
        active_players = list(player_stats.keys())

    sorted_players = sorted(
        active_players,
        key=lambda p: (
            -round(player_stats[p]["total_pt"], 1),
            -player_stats[p]["firsts"],
            (
                sum(player_stats[p]["ranks"]) / len(player_stats[p]["ranks"])
                if player_stats[p]["ranks"]
                else 99.0
            ),
            p,
        ),
    )

    standings_rows: list[dict] = []
    prev_rounded_pt = None
    prev_rank_num = 0
    for idx, p in enumerate(sorted_players, start=1):
        d = player_stats[p]
        rounded_pt = round(d["total_pt"], 1)
        if prev_rounded_pt is not None and rounded_pt == prev_rounded_pt:
            rank_disp = f"{prev_rank_num}位タイ"
        else:
            prev_rank_num = idx
            rank_disp = f"{idx}位"
        prev_rounded_pt = rounded_pt

        avg_rank = (
            f"{sum(d['ranks']) / len(d['ranks']):.2f}"
            if d["ranks"]
            else "—"
        )
        pt_disp = (
            f"{int(rounded_pt):+d}"
            if float(rounded_pt).is_integer()
            else f"{rounded_pt:+.1f}"
        )
        standings_rows.append(
            {
                "順位": rank_disp,
                "プレイヤー": p,
                "合計pt": pt_disp,
                "半荘数": d["games"],
                "平均順位": avg_rank,
                "1着": d["firsts"],
                "4着": d["fourths"],
            }
        )

    standings_df = pd.DataFrame(standings_rows)

    matrix_rows: list[dict] = []
    for gid, r_label in game_order_list:
        row_dict: dict[str, str] = {"半荘": r_label}
        for p in sorted_players:
            if gid in player_stats[p]["by_game"]:
                val = round(player_stats[p]["by_game"][gid], 1)
                row_dict[p] = (
                    f"{int(val):+d}"
                    if float(val).is_integer()
                    else f"{val:+.1f}"
                )
            else:
                row_dict[p] = "—"
        matrix_rows.append(row_dict)

    if sorted_players:
        total_row: dict[str, str] = {"半荘": "合計"}
        for p in sorted_players:
            t_val = round(player_stats[p]["total_pt"], 1)
            total_row[p] = (
                f"{int(t_val):+d}"
                if float(t_val).is_integer()
                else f"{t_val:+.1f}"
            )
        matrix_rows.append(total_row)

    matrix_df = pd.DataFrame(matrix_rows)
    return standings_df, matrix_df


def _render_multi_table_overview(
    all_data: dict,
    session_id: int,
    registered_players: list[str],
    table_assignments: dict[str, list[str]],
    game_table_map: dict[str, str],
):
    """複数卓開催時に、各卓の現状（半荘数・首位pt）と全卓合算を一目で把握できる一覧を表示する。"""
    target_sid = str(session_id).strip()
    session_gids = {
        str(r[0]).strip()
        for r in all_data.get("games", [])[1:]
        if len(r) >= 2 and str(r[1]).strip() == target_sid
    }

    overview_rows: list[dict] = []
    for t_name, t_members in table_assignments.items():
        t_gids = {
            gid for gid in session_gids if game_table_map.get(gid) == t_name
        }
        pt_by_p: dict[str, float] = {m: 0.0 for m in t_members}
        for row in all_data.get("game_results", [])[1:]:
            if len(row) >= 5:
                gid = str(row[0]).strip()
                p_nm = str(row[1]).strip()
                if gid in t_gids and p_nm:
                    pt_v = pd.to_numeric(row[4], errors="coerce")
                    pt_by_p[p_nm] = pt_by_p.get(p_nm, 0.0) + (
                        float(pt_v) if pd.notna(pt_v) else 0.0
                    )

        if pt_by_p:
            top_p, top_pt = max(
                pt_by_p.items(), key=lambda item: round(item[1], 1)
            )
            top_txt = f"{top_p} ({round(top_pt, 1):+.1f}pt)"
        else:
            top_txt = "—"

        overview_rows.append(
            {
                "区分": t_name,
                "メンバー": "、".join(t_members) if t_members else "—",
                "半荘数": len(t_gids),
                "首位": top_txt,
            }
        )

    all_pt_by_p: dict[str, float] = {}
    for row in all_data.get("game_results", [])[1:]:
        if len(row) >= 5:
            gid = str(row[0]).strip()
            p_nm = str(row[1]).strip()
            if gid in session_gids and p_nm:
                pt_v = pd.to_numeric(row[4], errors="coerce")
                all_pt_by_p[p_nm] = all_pt_by_p.get(p_nm, 0.0) + (
                    float(pt_v) if pd.notna(pt_v) else 0.0
                )

    if all_pt_by_p:
        all_top_p, all_top_pt = max(
            all_pt_by_p.items(), key=lambda item: round(item[1], 1)
        )
        all_top_txt = f"{all_top_p} ({round(all_top_pt, 1):+.1f}pt)"
    else:
        all_top_txt = "—"

    overview_rows.append(
        {
            "区分": "全卓合算",
            "メンバー": f"計 {len(registered_players)} 名",
            "半荘数": len(session_gids),
            "首位": all_top_txt,
        }
    )

    with st.expander("卓別・全卓合算の進捗サマリー（一望）", expanded=True):
        st.dataframe(
            pd.DataFrame(overview_rows),
            hide_index=True,
            width="stretch",
        )


def render_today_results_page(ctx: dict):
    active_book = ctx["active_book"]
    sessions = ctx["sessions"]
    default_session_label = ctx["default_session_label"]
    unselected_label = ctx.get(
        "unselected_session_label", UNSELECTED_SESSION_LABEL
    )
    today_str = ctx["today_str"]
    all_data = ctx["all_data"]
    parse_players = ctx["parse_players"]
    parse_session_players = ctx["parse_session_players"]
    build_session_review_payload = ctx.get("build_session_review_payload")
    analyze_play_style_with_ai = ctx.get("analyze_play_style_with_ai")
    get_table_assignments_fn = ctx.get("get_session_table_assignments")
    get_game_table_map_fn = ctx.get("get_game_table_map")

    st.subheader("本日の結果")
    render_latest_data_sync_bar(ctx, "today_results")

    if not sessions:
        st.info(
            f"今日の対局日（{today_str}）や過去の対局日がまだありません。「対局日管理」または「半荘登録」から半荘を記録してください。"
        )
        return

    session_options = {f"{d} (ID:{sid})": sid for sid, d in sessions}
    labels = [unselected_label] + list(session_options.keys())

    keep_unselected = bool(
        st.session_state.get("today_results_session_keep_unselected", False)
    )

    if keep_unselected:
        cur_sel = st.session_state.get("today_results_session_select")
        if (
            cur_sel
            and cur_sel != unselected_label
            and cur_sel in session_options
        ):
            st.session_state["today_results_session_keep_unselected"] = False
            default_idx = labels.index(cur_sel)
        else:
            st.session_state["today_results_session_select"] = unselected_label
            default_idx = 0
    elif "today_results_session_select" in st.session_state:
        cur_sel = st.session_state["today_results_session_select"]
        if cur_sel in labels:
            default_idx = labels.index(cur_sel)
        else:
            st.session_state["today_results_session_select"] = unselected_label
            default_idx = 0
    else:
        if (
            default_session_label
            and default_session_label != unselected_label
            and default_session_label in labels
        ):
            default_idx = labels.index(default_session_label)
        else:
            default_idx = 0

    selected_label = st.selectbox(
        "表示する対局日",
        labels,
        index=default_idx,
        key="today_results_session_select",
    )

    if selected_label and selected_label != unselected_label:
        st.session_state["today_results_session_keep_unselected"] = False

    if not selected_label or selected_label == unselected_label:
        st.caption(
            "現在、対局日は未選択状態です。上の欄から表示する対局日を選択してください。"
        )
        return

    session_id = session_options[selected_label]

    registered_players = parse_players(all_data)
    session_players = parse_session_players(all_data, session_id)
    table_assignments = (
        get_table_assignments_fn(all_data, session_id)
        if callable(get_table_assignments_fn)
        else {}
    )
    game_table_map = (
        get_game_table_map_fn(all_data, session_id)
        if callable(get_game_table_map_fn)
        else {}
    )

    result_scope = "全卓合算"
    scoped_session_players = session_players
    allowed_game_ids: set[str] | None = None

    if table_assignments:
        _render_multi_table_overview(
            all_data=all_data,
            session_id=session_id,
            registered_players=session_players or registered_players,
            table_assignments=table_assignments,
            game_table_map=game_table_map,
        )

        scope_options = ["全卓合算"] + list(table_assignments.keys())
        picked_scope = st.segmented_control(
            "詳細表示の対象（卓ごと・全卓合算）",
            scope_options,
            selection_mode="single",
            default="全卓合算",
            key=f"today_result_scope_{session_id}",
        )
        result_scope = picked_scope or "全卓合算"

        if result_scope != "全卓合算":
            scoped_session_players = table_assignments.get(result_scope, [])
            if game_table_map:
                allowed_game_ids = {
                    str(gid)
                    for gid, t_name in game_table_map.items()
                    if str(t_name).strip() == result_scope
                }

    try:
        standings_df, matrix_df = _build_session_standings_and_matrix(
            all_data=all_data,
            session_id=session_id,
            registered_players=(
                scoped_session_players
                if result_scope != "全卓合算"
                else registered_players
            ),
            session_players=scoped_session_players,
            allowed_game_ids=allowed_game_ids,
            game_table_map=game_table_map,
            show_table_prefix=(
                bool(table_assignments) and result_scope == "全卓合算"
            ),
        )
    except Exception as e:
        st.caption(
            f"集計表示をスキップしました（スプレッドシート記録には影響しません: {e}）"
        )
        return

    if standings_df.empty or len(matrix_df) <= 1:
        st.caption(f"「{result_scope}」の半荘結果はまだありません。")
        return

    st.markdown(f"**総合順位・合計pt（{result_scope}）**")
    st.dataframe(standings_df, hide_index=True, width="stretch")

    st.markdown(f"**半荘ごとのpt・合計（{result_scope}）**")
    st.dataframe(matrix_df, hide_index=True, width="stretch")

    scope_display_label = (
        f"{selected_label}（{result_scope}）"
        if table_assignments
        else selected_label
    )

    ai_state_key = "today_results_ai_analysis"
    stored_ai = st.session_state.get(ai_state_key)
    current_scope_key = f"{active_book}::{session_id}::{result_scope}"
    if stored_ai and stored_ai.get("scope_key") != current_scope_key:
        st.session_state.pop(ai_state_key, None)
        stored_ai = None

    st.divider()
    st.markdown(f"**AIによる本日の分析（{result_scope}）**")
    if callable(analyze_play_style_with_ai) and callable(
        build_session_review_payload
    ):
        if st.button(
            "AIによる分析を実行",
            type="primary",
            width="stretch",
            key="btn_today_ai_analyze",
        ):
            target_players = (
                list(dict.fromkeys(scoped_session_players + registered_players))
                if (scoped_session_players or registered_players)
                else standings_df["プレイヤー"].tolist()
            )
            summary_rows, extra_context = build_session_review_payload(
                all_data=all_data,
                players=target_players,
                session_id=session_id,
                scope_label=scope_display_label,
                allowed_game_ids=allowed_game_ids,
            )
            with st.spinner("AIが本日の対局結果を分析中..."):
                try:
                    ai_text = _invoke_ai_analyzer(
                        analyze_play_style_with_ai,
                        summary_rows=summary_rows,
                        extra_context=extra_context,
                        scope_label=scope_display_label,
                    )
                    st.session_state[ai_state_key] = {
                        "scope_key": current_scope_key,
                        "text": ai_text,
                    }
                    stored_ai = st.session_state[ai_state_key]
                except Exception as e:
                    st.error(f"AI分析の実行中にエラーが発生しました: {e}")

        if stored_ai and stored_ai.get("text"):
            formatted_comment = _format_ai_comment_text(stored_ai["text"])
            with st.container(border=True):
                st.markdown(formatted_comment)
    else:
        st.caption("AI分析機能が利用できません。")