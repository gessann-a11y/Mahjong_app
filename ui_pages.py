import html
import inspect
import re
import pandas as pd
import streamlit as st


EXCLUDED_SINGLE_HONORS = {"白", "發", "発", "中"}
RIICHI_PRIORITY_ORDER = [
    "リーチ",
    "立直",
    "ダブルリーチ",
    "ダブリー",
    "ダブル立直",
    "オープンリーチ",
    "プンリー",
]
TOP_PROMOTED_YAKU = [
    "混一色",
    "ホンイツ",
    "清一色",
    "チンイツ",
]
LOW_FREQ_YAKU_ORDER = [
    "槍槓",
    "嶺上開花",
    "小三元",
    "三槓子",
    "三色同刻",
]


def _extract_row_han(row: pd.Series, hand_type: str) -> int | None:
    candidates = (
        ["鳴き", "食い下がり", "翻", "翻数", "門前"]
        if hand_type == "鳴き"
        else ["門前", "翻", "翻数", "鳴き"]
    )
    for col in candidates:
        if col in row.index:
            num = pd.to_numeric(row.get(col), errors="coerce")
            if pd.notna(num):
                return int(num)
    return None


def _normalize_yaku_display_name(raw_name: str, existing_names: set[str]) -> str:
    clean = str(raw_name).strip()
    if clean == "平和" and "ピンフ" in existing_names:
        return "ピンフ"
    return clean


def _format_ai_comment_text(raw_text: str) -> str:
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


def _find_draw_saver_fn(ctx: dict, fallback_win_fn):
    for key in ("save_draw", "save_ryukyoku", "record_draw", "save_draw_record"):
        fn = ctx.get(key)
        if callable(fn):
            return fn
    try:
        import db_gsheet as _db

        for name in (
            "save_draw",
            "save_ryukyoku",
            "record_draw",
            "save_draw_record",
        ):
            fn = getattr(_db, name, None)
            if callable(fn):
                return fn
    except Exception:
        pass
    return fallback_win_fn


def _invoke_draw_saver(
    saver_fn,
    *,
    player: str,
    yaku_name: str,
    han: int,
    fu: int,
    hand_type: str,
    session_id,
    book_target: str,
    run_with_retry=None,
):
    payload_dict = {
        "kind": "draw",
        "win_type": "流局",
        "player": player,
        "yaku": {yaku_name: han} if yaku_name else {},
        "selected": {yaku_name: han} if yaku_name else {},
        "han": han,
        "fu": fu,
        "hand_type": hand_type,
        "session_id": session_id,
        "book_target": book_target,
    }

    sig = inspect.signature(saver_fn)
    params = sig.parameters
    has_var_kw = any(
        p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
    )

    attempts: list[tuple[tuple, dict]] = []

    kw: dict = {}
    for k, v in [
        ("player", player),
        ("yaku_name", yaku_name),
        ("yaku", {yaku_name: han} if yaku_name else {}),
        ("selected", {yaku_name: han} if yaku_name else {}),
        ("han", han),
        ("fu", fu),
        ("hand_type", hand_type),
        ("win_type", "流局"),
        ("session_id", session_id),
        ("book_target", book_target),
        ("payload", payload_dict),
    ]:
        if has_var_kw or k in params:
            kw[k] = v
    if kw:
        attempts.append(((), kw))

    if yaku_name:
        attempts.append(
            (
                (player, {yaku_name: han}),
                {
                    "win_type": "流局",
                    "session_id": session_id,
                    "hand_type": hand_type,
                    "fu": fu,
                    "han": han,
                    "book_target": book_target,
                },
            )
        )
    attempts.append(((payload_dict,), {}))

    last_err = None
    for args, kwargs in attempts:
        try:
            if callable(run_with_retry):
                return run_with_retry(saver_fn, *args, **kwargs)
            return saver_fn(*args, **kwargs)
        except TypeError as e:
            last_err = e
            continue

    if last_err is not None:
        raise last_err
    return saver_fn(player, {yaku_name: han} if yaku_name else {})


def _render_latest_data_sync_bar(ctx: dict, key_suffix: str):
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
                key=f"sync_latest_{key_suffix}",
            ):
                force_refresh_fn(ctx["active_book"])
                if callable(set_flash):
                    set_flash("info", "最新データを読み込みました")
                st.rerun()


def _build_session_standings_and_matrix(
    all_data: dict,
    session_id: int,
    registered_players: list[str],
    session_players: list[str],
) -> tuple[pd.DataFrame, pd.DataFrame]:
    target_sid = str(session_id).strip()

    game_order_list: list[tuple[str, str]] = []
    for idx, row in enumerate(all_data.get("games", [])[1:], start=1):
        if len(row) >= 2:
            gid = str(row[0]).strip()
            sid = str(row[1]).strip()
            if sid == target_sid and gid:
                if len(row) >= 3:
                    r_num = pd.to_numeric(row[2], errors="coerce")
                    r_label = (
                        f"{int(r_num)}回戦" if pd.notna(r_num) else f"{idx}回戦"
                    )
                else:
                    r_label = f"{idx}回戦"
                game_order_list.append((gid, r_label))

    valid_gids = {gid for gid, _ in game_order_list}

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


def render_today_results_page(ctx: dict):
    active_book = ctx["active_book"]
    sessions = ctx["sessions"]
    default_session_label = ctx["default_session_label"]
    today_str = ctx["today_str"]
    all_data = ctx["all_data"]
    parse_players = ctx["parse_players"]
    parse_session_players = ctx["parse_session_players"]
    build_session_review_payload = ctx.get("build_session_review_payload")
    analyze_play_style_with_ai = ctx.get("analyze_play_style_with_ai")

    st.subheader("本日の結果")
    _render_latest_data_sync_bar(ctx, "today_results")

    if not sessions:
        st.info(
            f"今日の対局日（{today_str}）や過去の対局日がまだありません。「対局日管理」または「半荘登録」から半荘を記録してください。"
        )
        return

    session_options = {f"{d} (ID:{sid})": sid for sid, d in sessions}
    labels = list(session_options.keys())
    default_idx = (
        labels.index(default_session_label)
        if default_session_label in labels
        else 0
    )

    selected_label = st.selectbox(
        "表示する対局日",
        labels,
        index=default_idx,
        key="today_results_session_select",
    )
    session_id = session_options[selected_label]

    registered_players = parse_players(all_data)
    session_players = parse_session_players(all_data, session_id)

    try:
        standings_df, matrix_df = _build_session_standings_and_matrix(
            all_data=all_data,
            session_id=session_id,
            registered_players=registered_players,
            session_players=session_players,
        )
    except Exception as e:
        st.caption(f"集計表示をスキップしました（スプレッドシート記録には影響しません: {e}）")
        return

    if standings_df.empty or len(matrix_df) <= 1:
        st.caption("この対局日の半荘結果はまだありません。")
        return

    st.markdown("**総合順位・合計pt**")
    st.dataframe(standings_df, hide_index=True, width="stretch")

    st.markdown("**半荘ごとのpt・合計**")
    st.dataframe(matrix_df, hide_index=True, width="stretch")

    ai_state_key = "today_results_ai_analysis"
    stored_ai = st.session_state.get(ai_state_key)
    current_scope_key = f"{active_book}::{session_id}"
    if stored_ai and stored_ai.get("scope_key") != current_scope_key:
        st.session_state.pop(ai_state_key, None)
        stored_ai = None

    st.divider()
    st.markdown("**AIによる本日の分析**")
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
                list(dict.fromkeys(session_players + registered_players))
                if (session_players or registered_players)
                else standings_df["プレイヤー"].tolist()
            )
            summary_rows, extra_context = build_session_review_payload(
                all_data=all_data,
                players=target_players,
                session_id=session_id,
                scope_label=selected_label,
            )
            with st.spinner("AIが本日の対局結果を分析中..."):
                try:
                    ai_text = _invoke_ai_analyzer(
                        analyze_play_style_with_ai,
                        summary_rows=summary_rows,
                        extra_context=extra_context,
                        scope_label=selected_label,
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


def render_player_page(ctx: dict):
    active_book = ctx["active_book"]
    all_data = ctx["all_data"]
    add_player = ctx["add_player"]
    parse_players = ctx["parse_players"]
    clear_all_caches = ctx["clear_all_caches"]
    set_flash = ctx["set_flash"]

    st.header("プレイヤー管理")

    with st.form("add_player_form", clear_on_submit=True):
        player_name = st.text_input("プレイヤー名", placeholder="例：田中")
        submitted = st.form_submit_button(
            "追加", type="primary", width="stretch"
        )
        if submitted:
            name_clean = player_name.strip()
            if not name_clean:
                st.error("プレイヤー名を入力してください")
            else:
                add_player(name_clean, book_target=active_book)
                try:
                    clear_all_caches()
                except Exception:
                    pass
                set_flash("success", f"「{name_clean}」を追加しました")
                st.rerun()

    st.subheader("登録済みプレイヤー")
    players = parse_players(all_data)
    if players:
        for idx, p in enumerate(players, start=1):
            st.write(f"{idx}. {p}")
    else:
        st.caption("まだプレイヤーが登録されていません。")


def render_session_page(ctx: dict):
    active_book = ctx["active_book"]
    today_str = ctx["today_str"]
    sessions = ctx["sessions"]
    default_session_label = ctx["default_session_label"]
    all_data = ctx["all_data"]
    create_session = ctx["create_session"]
    add_session_players = ctx["add_session_players"]
    load_all_data_with_fallback = ctx["load_all_data_with_fallback"]
    parse_players = ctx["parse_players"]
    parse_sessions = ctx["parse_sessions"]
    parse_session_players = ctx["parse_session_players"]
    clear_all_caches = ctx["clear_all_caches"]
    set_flash = ctx["set_flash"]

    st.header("対局日管理")

    st.info(f"今日の対局日（JST）: {today_str}")

    if st.button("今日の対局日を作成 / 更新", width="stretch"):
        create_session(today_str, book_target=active_book)
        try:
            clear_all_caches()
            refreshed_data = load_all_data_with_fallback(active_book)
            refreshed_sessions = parse_sessions(refreshed_data)
            today_labels = [
                f"{d} (ID:{sid})"
                for sid, d in refreshed_sessions
                if d == today_str
            ]
            if today_labels:
                st.session_state["pending_session_select"] = today_labels[0]
        except Exception:
            pass
        set_flash("success", f"{today_str} の対局日を用意しました")
        st.rerun()

    if sessions:
        session_options = {f"{d} (ID:{sid})": sid for sid, d in sessions}
        option_labels = list(session_options.keys())

        if (
            "session_manager_select" not in st.session_state
            or st.session_state["session_manager_select"] not in session_options
        ):
            st.session_state["session_manager_select"] = (
                default_session_label or option_labels[0]
            )

        selected_label = st.selectbox(
            "対局日を選択",
            option_labels,
            key="session_manager_select",
        )
        session_id = session_options[selected_label]

        players = parse_players(all_data)
        current_members = parse_session_players(all_data, session_id)

        if not players:
            st.warning("先に「プレイヤー管理」からプレイヤーを登録してください")
        else:
            members = st.multiselect(
                "その日の参加者（4人 / 8人 / 12人など全員選択可）",
                players,
                default=[m for m in current_members if m in players],
                key=f"session_members_{session_id}",
            )
            if len(members) < 4:
                st.caption(
                    f"現在 {len(members)} 人選択中（半荘登録には4人以上必要です）"
                )
            elif len(members) > 4:
                st.caption(
                    f"現在 {len(members)} 人選択中（半荘登録画面で卓ごとの4人を選べます）"
                )

            if st.button(
                "参加者を保存", type="primary", width="stretch"
            ):
                add_session_players(session_id, members, book_target=active_book)
                st.session_state.pop(f"table_players_{session_id}", None)
                st.session_state.pop(f"applied_table_{session_id}", None)
                try:
                    clear_all_caches()
                except Exception:
                    pass
                set_flash("success", "参加者を保存しました")
                st.rerun()
    else:
        st.caption("対局日がまだありません。上のボタンから作成してください。")


def render_game_page(ctx: dict):
    active_book = ctx["active_book"]
    today_str = ctx["today_str"]
    sessions = ctx["sessions"]
    default_session_label = ctx["default_session_label"]
    all_data = ctx["all_data"]
    default_uma = ctx["default_uma"]
    return_score = ctx["return_score"]
    tobi_penalty = ctx["tobi_penalty"]
    create_session = ctx["create_session"]
    create_game = ctx["create_game"]
    create_game_safe = ctx.get("create_game_safe")
    run_with_retry = ctx.get("run_with_retry")
    enqueue_failed_write = ctx.get("enqueue_failed_write")
    calc_points = ctx["calc_points"]
    save_game_results_batch = ctx["save_game_results_batch"]
    delete_game = ctx["delete_game"]
    parse_players = ctx["parse_players"]
    parse_session_players = ctx["parse_session_players"]
    parse_session_results = ctx["parse_session_results"]
    parse_daily_total = ctx["parse_daily_total"]
    parse_games = ctx["parse_games"]
    clear_all_caches = ctx["clear_all_caches"]
    set_flash = ctx["set_flash"]

    _render_latest_data_sync_bar(ctx, "game_page")

    if not sessions:
        st.warning("先に対局日を作成してください")
        if st.button(
            f"今日の対局日（{today_str}）を作成",
            type="primary",
            width="stretch",
        ):
            create_session(today_str, book_target=active_book)
            try:
                clear_all_caches()
            except Exception:
                pass
            set_flash("success", f"{today_str} の対局日を作成しました")
            st.rerun()
        st.stop()

    session_options = {f"{d} (ID:{sid})": sid for sid, d in sessions}
    labels = list(session_options.keys())
    default_idx = (
        labels.index(default_session_label)
        if default_session_label in labels
        else 0
    )

    selected_label = st.selectbox(
        "対局日",
        labels,
        index=default_idx,
        key="hanchou_session_select",
    )
    session_id = session_options[selected_label]

    session_members = parse_session_players(all_data, session_id)
    all_registered = parse_players(all_data)
    pool = session_members if session_members else all_registered

    if len(pool) < 4:
        st.warning("「対局日管理」で参加者を4人以上登録してください")
        st.stop()

    table_key = f"table_players_{session_id}"
    last_applied_key = f"applied_table_{session_id}"
    reset_scores_flag_key = f"reset_scores_{session_id}"
    saving_game_key = f"saving_game_{session_id}"

    if len(pool) == 4:
        st.session_state[table_key] = list(pool)
    elif table_key in st.session_state:
        valid_saved = [p for p in st.session_state[table_key] if p in pool]
        if len(valid_saved) != 4:
            st.session_state.pop(table_key, None)

    if table_key not in st.session_state or len(st.session_state[table_key]) != 4:
        st.subheader("この卓の4人を選択（最初に1回だけ選択）")
        st.caption(
            "選んだ4人は保持され、その後の点数入力・保存はこの4人で進みます。"
        )
        chosen_four = st.multiselect(
            "打つ4人を選択（4人）",
            pool,
            max_selections=4,
            key=f"pick_four_{session_id}",
        )
        if len(chosen_four) == 4:
            if st.button(
                "この4人で開始する", type="primary", width="stretch"
            ):
                st.session_state[table_key] = list(chosen_four)
                st.session_state[last_applied_key] = None
                st.rerun()
        else:
            st.info(f"あと {4 - len(chosen_four)} 人選んでください")
        st.stop()

    players = st.session_state[table_key]

    should_reset_scores = st.session_state.pop(reset_scores_flag_key, False)
    if should_reset_scores or st.session_state.get(last_applied_key) != tuple(players):
        for p in players:
            st.session_state[f"score_100_{session_id}_{p}"] = 250
        st.session_state[last_applied_key] = tuple(players)

    top_info_col, top_btn_col, reset_btn_col = st.columns([3, 1, 1])
    with top_info_col:
        st.markdown(f"**現在の卓（4人）：** {' ／ '.join(players)}")
    with top_btn_col:
        if len(pool) > 4:
            if st.button("4人変更", width="stretch"):
                st.session_state.pop(table_key, None)
                st.session_state[last_applied_key] = None
                st.rerun()
    with reset_btn_col:
        if st.button("250に戻す", width="stretch"):
            st.session_state[reset_scores_flag_key] = True
            st.rerun()

    st.subheader("半荘結果")
    st.caption(
        f"100点単位で入力（250 ＝ 25,000点、合計 1000）／ ウマ: {default_uma} ／ 返し: {return_score} ／ 飛び: ±{tobi_penalty}pt"
    )

    auto_last = st.checkbox(
        "最後の1人を合計1000になるよう自動計算する",
        value=True,
        key=f"auto_last_{session_id}",
    )

    for p in players:
        key = f"score_100_{session_id}_{p}"
        if key not in st.session_state:
            st.session_state[key] = 250

    scores_100 = {}
    if auto_last:
        first_three = players[:3]
        last_one = players[3]
        col1, col2 = st.columns(2)

        for i, p in enumerate(first_three):
            target_col = col1 if i % 2 == 0 else col2
            with target_col:
                val = st.number_input(
                    p,
                    min_value=-200,
                    max_value=2000,
                    step=1,
                    key=f"score_100_{session_id}_{p}",
                )
                scores_100[p] = val

        rem_100 = 1000 - sum(scores_100.values())
        scores_100[last_one] = rem_100

        with col2:
            st.metric(
                label=f"{last_one}（自動計算）",
                value=f"{rem_100}",
                delta=f"{rem_100 * 100:,} 点",
                delta_color="off",
            )

        if rem_100 < -100 or rem_100 > 1200:
            st.warning(
                f"{last_one} の自動計算値が {rem_100}（{rem_100 * 100:,}点）です。入力値を確認してください。"
            )
    else:
        col1, col2 = st.columns(2)
        for i, p in enumerate(players):
            target_col = col1 if i % 2 == 0 else col2
            with target_col:
                val = st.number_input(
                    p,
                    min_value=-200,
                    max_value=2000,
                    step=1,
                    key=f"score_100_{session_id}_{p}",
                )
                scores_100[p] = val

    scores = {p: v * 100 for p, v in scores_100.items()}
    total_100 = sum(scores_100.values())
    diff_100 = 1000 - total_100

    if total_100 == 1000:
        st.success(f"現在合計：{total_100}（100,000点 OK）")
    else:
        st.error(f"現在合計：{total_100}（1000まであと {diff_100:+d}）")

    tobi_players = [p for p, s in scores.items() if s < 0]
    attacker = None
    tobi_awarded_count = 0

    if tobi_players:
        st.warning(
            "、".join(f"{p}（{scores[p]:,}点）" for p in tobi_players)
            + " が箱下です"
        )
        candidates_attacker = [p for p in players if p not in tobi_players]
        if candidates_attacker:
            attacker = st.selectbox(
                "飛ばしたプレイヤー",
                candidates_attacker,
                key=f"tobi_attacker_{session_id}",
            )
            no_award_players = st.multiselect(
                "飛び賞がつかない箱下（ノーテン飛びなど）",
                tobi_players,
                default=[],
                key=f"tobi_no_award_{session_id}",
                help="ノーテンで飛んだ場合など、飛ばした側に飛び賞が入らない箱下を選択してください。",
            )
            tobi_awarded_count = sum(
                1 for p in tobi_players if p not in no_award_players
            )
            st.caption(
                f"飛び賞加算：{attacker} に +{tobi_penalty * tobi_awarded_count}pt（対象 {tobi_awarded_count} / {len(tobi_players)} 人）"
            )

    sorted_players = sorted(scores.items(), key=lambda x: x[1], reverse=True)
    rank_order = [p for p, _ in sorted_players]

    score_groups = {}
    for p, s in scores.items():
        score_groups.setdefault(s, []).append(p)

    for s, members in score_groups.items():
        if len(members) >= 2:
            st.warning(
                f"{s:,}点（{s // 100}）で同点があります。上位から順に選んでください。"
            )
            chosen_order = st.multiselect(
                f"{s:,}点の順位（上から順）",
                members,
                default=members,
                key=f"tie_order_{session_id}_{s}",
            )
            ordered_group = chosen_order + [
                m for m in members if m not in chosen_order
            ]
            indices = sorted(rank_order.index(m) for m in members)
            for idx, m in zip(indices, ordered_group):
                rank_order[idx] = m

    if sum(scores.values()) == 100000:
        preview_rows = calc_points(
            scores,
            rank_order,
            attacker,
            tobi_awarded_count=tobi_awarded_count,
        )
        with st.expander("計算プレビュー（順位・pt）", expanded=False):
            prev_df = pd.DataFrame(
                [
                    {
                        "順位": r["rank"],
                        "プレイヤー": r["player"],
                        "素点": f"{r['score']:,}",
                        "pt": f"{r['point']:+d}",
                    }
                    for r in preview_rows
                ]
            )
            st.dataframe(prev_df, hide_index=True, width="stretch")

    if st.button(
        "半荘を保存",
        type="primary",
        width="stretch",
        disabled=bool(st.session_state.get(saving_game_key, False)),
    ):
        total = sum(scores.values())
        if total != 100000:
            st.error(f"合計点数が {total:,} 点です（100,000点にしてください）")
        else:
            st.session_state[saving_game_key] = True
            results = calc_points(
                scores,
                rank_order,
                attacker,
                tobi_awarded_count=tobi_awarded_count,
            )
            wrote_ok = False
            round_label_num = ""
            try:
                if callable(create_game_safe):
                    game_id, round_no = create_game_safe(
                        session_id, book_target=active_book
                    )
                elif callable(run_with_retry):
                    game_id, round_no = run_with_retry(
                        create_game, session_id, book_target=active_book
                    )
                else:
                    game_id, round_no = create_game(
                        session_id, book_target=active_book
                    )

                round_label_num = str(round_no)

                if callable(run_with_retry):
                    run_with_retry(
                        save_game_results_batch,
                        game_id,
                        results,
                        book_target=active_book,
                    )
                else:
                    save_game_results_batch(
                        game_id, results, book_target=active_book
                    )
                wrote_ok = True
            except Exception as e:
                if callable(enqueue_failed_write):
                    enqueue_failed_write(
                        {
                            "kind": "game",
                            "book_target": active_book,
                            "session_id": session_id,
                            "results": results,
                        }
                    )
                st.session_state[saving_game_key] = False
                st.error(
                    f"スプレッドシートへの保存に失敗したため「未送信控え」に保存しました。再送ボタンを押してください。（詳細: {e}）"
                )
                st.stop()

            st.session_state[saving_game_key] = False
            st.session_state[reset_scores_flag_key] = True
            if wrote_ok:
                try:
                    clear_all_caches()
                except Exception:
                    pass
                set_flash(
                    "success",
                    f"{round_label_num}回戦をスプレッドシートに記録しました！",
                )
                st.rerun()

    st.divider()
    st.subheader("成績表")

    try:
        rows = parse_session_results(all_data, session_id)
        if rows:
            df = pd.DataFrame(rows, columns=["回戦", "プレイヤー", "pt"])
            table = df.pivot(
                index="回戦", columns="プレイヤー", values="pt"
            ).fillna(0)
            table = table.astype(int)
            table.loc["合計"] = table.sum()
            st.dataframe(table, width="stretch")
        else:
            st.caption("まだ半荘結果がありません。")

        st.subheader("この対局日のトータル")
        totals = parse_daily_total(all_data, session_id)
        if totals:
            cols = st.columns(len(totals))
            for col, (player, pt) in zip(cols, totals):
                col.metric(player, f"{pt:+.0f}pt")
    except Exception as e:
        st.caption(f"成績表の表示をスキップしました（スプレッドシート記録には影響しません: {e}）")

    st.divider()
    st.subheader("半荘削除")
    try:
        games = parse_games(all_data, session_id)
        if games:
            game_dict = {f"{round_no}回戦": gid for gid, round_no in games}
            target = st.selectbox(
                "削除する半荘",
                list(game_dict.keys()),
                key=f"del_game_select_{session_id}",
            )
            confirm_del = st.checkbox(
                "削除内容を確認しました", key="confirm_delete_game"
            )
            if st.button("削除実行", disabled=not confirm_del):
                delete_game(game_dict[target], book_target=active_book)
                try:
                    clear_all_caches()
                except Exception:
                    pass
                st.session_state.pop("confirm_delete_game", None)
                set_flash("info", f"{target} を削除しました")
                st.rerun()
    except Exception as e:
        st.caption(f"削除メニューの表示をスキップしました: {e}")


def render_win_page(ctx: dict):
    active_book = ctx["active_book"]
    sessions = ctx["sessions"]
    default_session_label = ctx["default_session_label"]
    all_data = ctx["all_data"]
    yaku_df = ctx["yaku_df"]
    dora_yaku = ctx["dora_yaku"]
    special_yaku = ctx["special_yaku"]
    fu_presets = ctx["fu_presets"]
    quick_yaku_candidates = ctx["quick_yaku_candidates"]
    calc_auto_han_from_master = ctx["calc_auto_han_from_master"]
    run_with_retry = ctx.get("run_with_retry")
    enqueue_failed_write = ctx.get("enqueue_failed_write")
    delete_win = ctx["delete_win"]
    parse_players = ctx["parse_players"]
    parse_session_players = ctx["parse_session_players"]
    parse_recent_wins = ctx["parse_recent_wins"]
    clear_all_caches = ctx["clear_all_caches"]
    set_flash = ctx["set_flash"]

    save_win_fn = ctx.get("save_win")
    if not callable(save_win_fn):
        from db_gsheet import save_win as save_win_fn

    if st.session_state.pop("win_manual_reset_requested", False):
        st.session_state["win_manual_yaku_name"] = ""
        st.session_state["win_manual_yaku_han"] = 1

    st.markdown(
        """
        <style>
        .block-container {
            padding-top: 0.45rem !important;
            padding-bottom: 9.5rem !important;
            padding-left: 0.45rem !important;
            padding-right: 0.45rem !important;
            max-width: 100% !important;
        }
        div[data-testid="stHorizontalBlock"] {
            display: flex !important;
            flex-direction: row !important;
            flex-wrap: nowrap !important;
            align-items: flex-start !important;
            gap: 0.25rem !important;
            width: 100% !important;
        }
        div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"] {
            flex: 1 1 0 !important;
            min-width: 0 !important;
            width: auto !important;
        }
        div[data-testid="stVerticalBlock"] > div {
            gap: 0.08rem !important;
        }
        div[data-testid="stCheckbox"] label,
        div[data-testid="stRadio"] label,
        div[data-testid="stSegmentedControl"] button {
            font-size: 0.74rem !important;
            line-height: 1.1 !important;
        }
        div[data-testid="stCheckbox"] label {
            margin-bottom: 0px !important;
            padding-top: 0px !important;
            padding-bottom: 0px !important;
        }
        div[data-testid="stCheckbox"] label p {
            white-space: nowrap !important;
            overflow: hidden !important;
            text-overflow: ellipsis !important;
            font-size: 0.74rem !important;
        }
        div[data-testid="stSegmentedControl"] {
            min-height: 1.65rem !important;
        }
        div[data-testid="stSegmentedControl"] button {
            padding-top: 0.1rem !important;
            padding-bottom: 0.1rem !important;
            padding-left: 0.22rem !important;
            padding-right: 0.22rem !important;
            min-height: 1.55rem !important;
            min-width: 0 !important;
        }
        div[data-testid="stCheckbox"] {
            min-height: 1.25rem !important;
        }
        div[data-testid="stCaptionContainer"] p {
            margin-top: 0px !important;
            margin-bottom: 0px !important;
            line-height: 1.15 !important;
            font-size: 0.7rem !important;
        }
        hr {
            margin-top: 0.2rem !important;
            margin-bottom: 0.2rem !important;
        }
        h3 {
            margin-top: 0.1rem !important;
            margin-bottom: 0.15rem !important;
            font-size: 0.92rem !important;
        }
        /* サマリーバーが複数行に増えても途中で切れず全文表示できるよう高さ制限を解除 */
        div[data-testid="stElementContainer"]:has(#sticky-win-submit-anchor) {
            position: fixed !important;
            left: 0 !important;
            right: 0 !important;
            bottom: 4.2rem !important;
            z-index: 999 !important;
            background-color: #ffffff !important;
            padding: 0.3rem 0.65rem 0.28rem 0.65rem !important;
            height: auto !important;
            min-height: 2.1rem !important;
            max-height: 45vh !important;
            overflow-y: auto !important;
            border-top: 1px solid rgba(49, 51, 63, 0.2);
            box-shadow: 0 -4px 12px rgba(0, 0, 0, 0.08);
        }
        div[data-testid="stElementContainer"]:has(#sticky-win-submit-anchor) > div,
        div[data-testid="stElementContainer"]:has(#sticky-win-submit-anchor) [data-testid="stMarkdownContainer"] {
            background-color: #ffffff !important;
            height: auto !important;
            min-height: 1.85rem !important;
            max-height: none !important;
            overflow: visible !important;
        }
        div[data-testid="stElementContainer"]:has(#sticky-win-submit-anchor) + div[data-testid="stElementContainer"] {
            position: fixed !important;
            left: 0 !important;
            right: 0 !important;
            bottom: 0 !important;
            z-index: 999 !important;
            background-color: #ffffff !important;
            padding: 0.2rem 0.65rem calc(0.4rem + env(safe-area-inset-bottom)) 0.65rem !important;
        }
        .win-live-mini-bar {
            display: block !important;
            font-size: 0.72rem !important;
            line-height: 1.25 !important;
            height: auto !important;
            min-height: 1.5rem !important;
            max-height: none !important;
            color: #111827 !important;
            background-color: #ffffff !important;
            white-space: normal !important;
            overflow-wrap: anywhere !important;
            word-break: break-word !important;
            overflow: visible !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    st.subheader("和了登録")
    _render_latest_data_sync_bar(ctx, "win_page")

    all_players = parse_players(all_data)
    if not all_players:
        st.warning("先にプレイヤーを登録してください")
        st.stop()

    session_id = None
    session_players = []
    if sessions:
        session_options = {"記録しない（通算扱い）": None} | {
            f"{d} (ID:{sid})": sid for sid, d in sessions
        }
        labels = list(session_options.keys())
        default_idx = (
            labels.index(default_session_label)
            if default_session_label in labels
            else 0
        )
        selected_ses_label = st.selectbox(
            "対局日",
            labels,
            index=default_idx,
            label_visibility="collapsed",
            key="win_session_select",
        )
        session_id = session_options[selected_ses_label]
        if session_id is not None:
            session_players = parse_session_players(all_data, session_id)

    primary_players = (
        session_players
        if (session_id is not None and session_players)
        else all_players
    )
    other_players_pool = [
        p for p in all_players if p not in primary_players
    ]

    picked_primary = st.segmented_control(
        "和了者",
        primary_players,
        default=primary_players[0],
        label_visibility="collapsed",
        key="win_player_seg",
    )
    if not picked_primary:
        picked_primary = primary_players[0]

    exception_candidates = (
        other_players_pool
        if other_players_pool
        else [p for p in all_players if p != picked_primary]
    )
    player = picked_primary
    if exception_candidates:
        other_choice = st.selectbox(
            "その他の人（例外）",
            ["— 並んでいる人から選ぶ —"] + exception_candidates,
            label_visibility="collapsed",
            key="win_player_other_select",
        )
        if other_choice != "— 並んでいる人から選ぶ —":
            player = other_choice

    wt_col, ht_col = st.columns(2)
    with wt_col:
        win_type = st.segmented_control(
            "方法",
            ["ツモ", "ロン"],
            default="ツモ",
            label_visibility="collapsed",
            key="win_type_ctrl",
        )
        if not win_type:
            win_type = "ツモ"
    with ht_col:
        hand_type = st.segmented_control(
            "状態",
            ["門前", "鳴き"],
            default="門前",
            label_visibility="collapsed",
            key="hand_type_ctrl",
        )
        if not hand_type:
            hand_type = "門前"

    loser = None
    if win_type == "ロン":
        loser_primary = [p for p in primary_players if p != player]
        loser_extra = [
            p
            for p in all_players
            if p != player and p not in loser_primary
        ]
        if loser_primary:
            picked_loser = st.segmented_control(
                "放銃者",
                loser_primary,
                default=loser_primary[0],
                label_visibility="collapsed",
                key="win_loser_seg",
            )
            loser = picked_loser or loser_primary[0]
            if loser_extra:
                other_loser = st.selectbox(
                    "放銃者：その他の人（例外）",
                    ["— 並んでいる人から選ぶ —"] + loser_extra,
                    label_visibility="collapsed",
                    key="win_loser_other_select",
                )
                if other_loser != "— 並んでいる人から選ぶ —":
                    loser = other_loser
        elif loser_extra:
            loser = st.selectbox(
                "放銃者",
                loser_extra,
                label_visibility="collapsed",
                key="win_loser_fallback_select",
            )
        else:
            st.error("放銃者を選択できる他のプレイヤーがいません")

    st.divider()
    selected: dict[str, int] = {}
    count_quick_options = ["0", "1", "2", "3", "4〜"]

    d_cols = st.columns(3)
    for col, d_name in zip(d_cols, dora_yaku):
        with col:
            st.caption(d_name)
            choice_key = f"dora_choice_{d_name}"
            custom_key = f"dora_custom_{d_name}"
            d_choice = st.segmented_control(
                d_name,
                count_quick_options,
                default="0",
                label_visibility="collapsed",
                key=choice_key,
            )
            if not d_choice:
                d_choice = "0"

            if d_choice == "4〜":
                d_cnt = int(
                    st.number_input(
                        f"{d_name}枚数",
                        min_value=4,
                        max_value=20,
                        value=4,
                        step=1,
                        label_visibility="collapsed",
                        key=custom_key,
                    )
                )
            else:
                d_cnt = int(d_choice)

            if d_cnt > 0:
                selected[d_name] = d_cnt

    all_yaku_names = (
        set(yaku_df["役名"].dropna().astype(str).str.strip().tolist())
        if yaku_df is not None and not yaku_df.empty and "役名" in yaku_df.columns
        else set()
    )

    riichi_ordered: list[str] = []
    for r_name in RIICHI_PRIORITY_ORDER:
        r_clean = _normalize_yaku_display_name(r_name, all_yaku_names)
        if (
            r_clean in all_yaku_names
            and r_clean not in dora_yaku
            and r_clean not in EXCLUDED_SINGLE_HONORS
            and r_clean not in riichi_ordered
        ):
            riichi_ordered.append(r_clean)

    quick_ordered: list[str] = []
    for q in quick_yaku_candidates:
        q_clean = _normalize_yaku_display_name(q, all_yaku_names)
        if (
            q_clean in all_yaku_names
            and q_clean not in dora_yaku
            and q_clean not in EXCLUDED_SINGLE_HONORS
            and q_clean not in riichi_ordered
            and q_clean not in quick_ordered
        ):
            quick_ordered.append(q_clean)

    promoted_ordered: list[str] = []
    for p_name in TOP_PROMOTED_YAKU:
        p_clean = _normalize_yaku_display_name(p_name, all_yaku_names)
        if (
            p_clean in all_yaku_names
            and p_clean not in dora_yaku
            and p_clean not in EXCLUDED_SINGLE_HONORS
            and p_clean not in riichi_ordered
            and p_clean not in quick_ordered
            and p_clean not in promoted_ordered
        ):
            promoted_ordered.append(p_clean)

    already_picked = set(riichi_ordered) | set(quick_ordered) | set(promoted_ordered)
    low_freq_set = set(LOW_FREQ_YAKU_ORDER)

    han1_names: list[str] = []
    han2_names: list[str] = []
    han3_tail_names: list[str] = []
    low_freq_found: list[str] = []

    if yaku_df is not None and not yaku_df.empty and "役名" in yaku_df.columns:
        for _, row in yaku_df.iterrows():
            raw_y = str(row.get("役名", "")).strip()
            if not raw_y or raw_y in EXCLUDED_SINGLE_HONORS:
                continue
            y_name = _normalize_yaku_display_name(raw_y, all_yaku_names)
            if (
                not y_name
                or y_name in dora_yaku
                or y_name in EXCLUDED_SINGLE_HONORS
                or y_name in already_picked
            ):
                continue
            if raw_y in low_freq_set or y_name in low_freq_set:
                if y_name not in low_freq_found:
                    low_freq_found.append(y_name)
                continue
            han_val_row = _extract_row_han(row, hand_type)
            if han_val_row == 1 and y_name not in han1_names:
                han1_names.append(y_name)
            elif han_val_row == 2 and y_name not in han2_names:
                han2_names.append(y_name)
            elif (
                han_val_row == 3
                and len(han3_tail_names) < 2
                and y_name not in han3_tail_names
            ):
                han3_tail_names.append(y_name)

    low_freq_ordered: list[str] = []
    for lf in LOW_FREQ_YAKU_ORDER:
        lf_clean = _normalize_yaku_display_name(lf, all_yaku_names)
        if lf_clean in low_freq_found and lf_clean not in low_freq_ordered:
            low_freq_ordered.append(lf_clean)
    for lf_rem in low_freq_found:
        if lf_rem not in low_freq_ordered:
            low_freq_ordered.append(lf_rem)

    consolidated_names = (
        riichi_ordered
        + quick_ordered
        + promoted_ordered
        + han1_names
        + han2_names
        + low_freq_ordered
        + han3_tail_names
    )

    if consolidated_names:
        c_cols = st.columns(3)
        for i, name in enumerate(consolidated_names):
            target_col = c_cols[i % 3]
            if name == "役牌":
                target_col.caption(name)
                yh_choice = target_col.segmented_control(
                    name,
                    count_quick_options,
                    default="0",
                    label_visibility="collapsed",
                    key="yakuhai_choice_quick",
                )
                if not yh_choice:
                    yh_choice = "0"
                if yh_choice == "4〜":
                    yh_cnt = int(
                        target_col.number_input(
                            "役牌数",
                            min_value=4,
                            max_value=20,
                            value=4,
                            step=1,
                            label_visibility="collapsed",
                            key="yakuhai_custom_quick",
                        )
                    )
                else:
                    yh_cnt = int(yh_choice)
                if yh_cnt > 0:
                    selected[name] = yh_cnt
            else:
                q_key = f"quick_chk_{name}"
                checked = target_col.checkbox(name, key=q_key)
                if checked:
                    if name in special_yaku:
                        cnt = target_col.number_input(
                            f"{name}数",
                            min_value=1,
                            max_value=20,
                            value=1,
                            step=1,
                            label_visibility="collapsed",
                            key=f"quick_cnt_{name}",
                        )
                        selected[name] = int(cnt)
                    else:
                        selected[name] = 1

    if yaku_df is not None and not yaku_df.empty and "カテゴリ" in yaku_df.columns:
        categories = list(yaku_df["カテゴリ"].dropna().unique())
        excluded_from_cat = (
            set(consolidated_names)
            | set(dora_yaku)
            | EXCLUDED_SINGLE_HONORS
            | {"平和"}
        )

        for category in categories:
            target = yaku_df[
                (yaku_df["カテゴリ"] == category)
                & (
                    ~yaku_df["役名"]
                    .astype(str)
                    .str.strip()
                    .isin(excluded_from_cat)
                )
            ]
            if target.empty:
                continue

            with st.expander(f"{category}（{len(target)}）", expanded=False):
                cat_cols = st.columns(3)
                for i, (_, row) in enumerate(target.iterrows()):
                    raw_name = str(row["役名"]).strip()
                    name = _normalize_yaku_display_name(
                        raw_name, all_yaku_names
                    )
                    if (
                        not name
                        or name in EXCLUDED_SINGLE_HONORS
                        or name in selected
                    ):
                        continue
                    target_col = cat_cols[i % 3]
                    chk_key = f"yaku_chk_{category}_{name}"
                    cnt_key = f"yaku_cnt_{category}_{name}"
                    checked = target_col.checkbox(name, key=chk_key)
                    if checked:
                        if name in special_yaku:
                            cnt = target_col.number_input(
                                f"{name}数",
                                min_value=1,
                                max_value=20,
                                value=1,
                                step=1,
                                label_visibility="collapsed",
                                key=cnt_key,
                            )
                            selected[name] = int(cnt)
                        else:
                            selected[name] = 1

    st.divider()

    fu_choice = st.segmented_control(
        "符",
        fu_presets,
        default="30",
        label_visibility="collapsed",
        key="win_fu_preset",
    )
    if not fu_choice:
        fu_choice = "30"

    if fu_choice == "その他":
        fu_val = int(
            st.number_input(
                "符（手入力）",
                min_value=20,
                max_value=200,
                value=60,
                step=5,
                key="win_fu_custom",
            )
        )
    else:
        fu_val = int(fu_choice)

    def _build_live_summary_text(current_han: int) -> str:
        method_label = (
            f"ロン→{loser}" if (win_type == "ロン" and loser) else win_type
        )
        yaku_text = (
            "、".join(
                f"{k}×{v}" if k in special_yaku else k
                for k, v in selected.items()
            )
            if selected
            else "役未選択"
        )
        return (
            f"【{player}】{method_label}／{hand_type}｜"
            f"{yaku_text}（{current_han}翻 {fu_val}符）"
        )

    base_auto_han = calc_auto_han_from_master(
        yaku_df, selected, hand_type=hand_type
    )
    extra_manual_han = 0
    preview_han_val = base_auto_han + extra_manual_han

    st.markdown(
        f'<div id="sticky-win-submit-anchor" class="win-live-mini-bar">{html.escape(_build_live_summary_text(preview_han_val))}</div>',
        unsafe_allow_html=True,
    )
    if st.button(
        "和了を保存",
        type="primary",
        width="stretch",
        disabled=bool(st.session_state.get("submitting_win", False)),
    ):
        non_dora_selected = [k for k in selected if k not in dora_yaku]
        if not selected:
            st.error("役を選択してください")
        elif not non_dora_selected:
            st.error("ドラ以外の役を1つ以上選択してください")
        elif win_type == "ロン" and not loser:
            st.error("放銃したプレイヤーを選択してください")
        else:
            st.session_state.submitting_win = True
            han_val = preview_han_val
            try:
                if callable(run_with_retry):
                    run_with_retry(
                        save_win_fn,
                        player,
                        dict(selected),
                        win_type=win_type,
                        loser=loser,
                        session_id=session_id,
                        hand_type=hand_type,
                        fu=fu_val,
                        han=han_val,
                        book_target=active_book,
                    )
                else:
                    save_win_fn(
                        player,
                        dict(selected),
                        win_type=win_type,
                        loser=loser,
                        session_id=session_id,
                        hand_type=hand_type,
                        fu=fu_val,
                        han=han_val,
                        book_target=active_book,
                    )

                st.session_state["win_reset_requested"] = True
                st.session_state.pending_win = None
                try:
                    clear_all_caches()
                except Exception:
                    pass
                set_flash(
                    "success", f"{player} の和了をスプレッドシートに記録しました！"
                )
                st.rerun()
            except Exception as e:
                if callable(enqueue_failed_write):
                    enqueue_failed_write(
                        {
                            "kind": "win",
                            "book_target": active_book,
                            "player": player,
                            "selected": dict(selected),
                            "win_type": win_type,
                            "loser": loser,
                            "session_id": session_id,
                            "hand_type": hand_type,
                            "fu": fu_val,
                            "han": han_val,
                        }
                    )
                set_flash(
                    "error",
                    f"スプレッドシートへの和了記録に失敗したため「未送信控え」に保存しました。再送ボタンを押してください。（詳細: {e}）",
                )
                st.rerun()
            finally:
                st.session_state.submitting_win = False

    st.divider()
    st.markdown("**流局**")
    manual_yaku_col, manual_han_col = st.columns([2.2, 1.0])
    with manual_yaku_col:
        manual_yaku_name = st.text_input(
            "役名",
            placeholder="役名",
            label_visibility="collapsed",
            key="win_manual_yaku_name",
        ).strip()
    with manual_han_col:
        manual_yaku_han = int(
            st.number_input(
                "ハン数",
                min_value=1,
                max_value=99,
                value=1,
                step=1,
                label_visibility="collapsed",
                key="win_manual_yaku_han",
            )
        )

    if manual_yaku_name:
        if manual_yaku_name in selected:
            prev_han_from_master = (
                _extract_row_han(
                    yaku_df[
                        yaku_df["役名"].astype(str).str.strip()
                        == manual_yaku_name
                    ].iloc[0],
                    hand_type,
                )
                if (
                    yaku_df is not None
                    and not yaku_df.empty
                    and "役名" in yaku_df.columns
                    and not yaku_df[
                        yaku_df["役名"].astype(str).str.strip()
                        == manual_yaku_name
                    ].empty
                )
                else 0
            )
            selected[manual_yaku_name] = manual_yaku_han
            extra_manual_han += manual_yaku_han - (prev_han_from_master or 0)
        else:
            selected[manual_yaku_name] = manual_yaku_han
            extra_manual_han += manual_yaku_han

        updated_han_val = max(1, base_auto_han + extra_manual_han)
        st.markdown(
            f'<div id="sticky-win-submit-anchor" class="win-live-mini-bar">{html.escape(_build_live_summary_text(updated_han_val))}</div>',
            unsafe_allow_html=True,
        )

    if st.button(
        "流局を保存",
        width="stretch",
        disabled=bool(st.session_state.get("submitting_draw", False)),
        key="btn_save_draw",
    ):
        st.session_state["submitting_draw"] = True
        draw_han = max(1, manual_yaku_han)
        try:
            draw_saver = _find_draw_saver_fn(ctx, save_win_fn)
            _invoke_draw_saver(
                draw_saver,
                player=player,
                yaku_name=manual_yaku_name,
                han=draw_han,
                fu=fu_val,
                hand_type=hand_type,
                session_id=session_id,
                book_target=active_book,
                run_with_retry=run_with_retry,
            )
            st.session_state["win_manual_reset_requested"] = True
            try:
                clear_all_caches()
            except Exception:
                pass
            label_desc = (
                f"{manual_yaku_name}（{draw_han}翻）"
                if manual_yaku_name
                else f"流局（{draw_han}翻）"
            )
            set_flash(
                "success", f"{label_desc}をスプレッドシートに記録しました！"
            )
            st.rerun()
        except Exception as e:
            if callable(enqueue_failed_write):
                enqueue_failed_write(
                    {
                        "kind": "draw",
                        "book_target": active_book,
                        "player": player,
                        "yaku_name": manual_yaku_name,
                        "han": draw_han,
                        "fu": fu_val,
                        "hand_type": hand_type,
                        "session_id": session_id,
                    }
                )
            set_flash(
                "error",
                f"スプレッドシートへの流局記録に失敗したため「未送信控え」に保存しました。（詳細: {e}）",
            )
            st.rerun()
        finally:
            st.session_state["submitting_draw"] = False

    st.divider()
    st.subheader("直近の和了履歴（取り消し可）")

    try:
        f_col1, f_col2 = st.columns(2)
        with f_col1:
            hist_player = st.selectbox(
                "履歴絞り込み（プレイヤー）",
                ["全員"] + all_players,
                key="win_hist_player",
            )
        with f_col2:
            hist_type = st.selectbox(
                "履歴絞り込み（和了方法）",
                ["すべて", "ツモ", "ロン"],
                key="win_hist_type",
            )

        recent_wins = parse_recent_wins(
            all_data,
            limit=15,
            session_id=session_id,
            player=hist_player,
            win_type=hist_type,
        )
        if recent_wins:
            for w in recent_wins:
                y_text = "、".join(
                    f"{yn}×{yc}" if yn in special_yaku else yn
                    for yn, yc in w["yaku_list"]
                )
                method_text = (
                    "ツモ"
                    if w["win_type"] == "ツモ"
                    else f"ロン（放銃：{w['loser']}）"
                )
                fu_han_parts = []
                if w.get("fu") is not None:
                    fu_han_parts.append(f"{w['fu']}符")
                if w.get("han") is not None:
                    fu_han_parts.append(f"{w['han']}翻")
                fu_han_str = (
                    f"（{' / '.join(fu_han_parts)}）" if fu_han_parts else ""
                )

                c1, c2 = st.columns([4, 1])
                with c1:
                    st.write(
                        f"**{w['player']}**（{w['hand_type']}・{method_text}）{fu_han_str} — {y_text}"
                    )
                    st.caption(w["timestamp"])
                with c2:
                    if st.button("取消", key=f"del_win_{w['win_id']}"):
                        delete_win(w["win_id"], book_target=active_book)
                        try:
                            clear_all_caches()
                        except Exception:
                            pass
                        set_flash(
                            "info", f"{w['player']} の和了を取り消しました"
                        )
                        st.rerun()
        else:
            st.caption("該当する和了履歴はありません。")
    except Exception as e:
        st.caption(
            f"履歴表示をスキップしました（スプレッドシート記録には影響しません: {e}）"
        )