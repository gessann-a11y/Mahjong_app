import inspect
import random
import re

import pandas as pd
import streamlit as st

UNSELECTED_SESSION_LABEL = "— 対局日を選択してください —"
UNSELECTED_TABLE_LABEL = "— 卓を選択してください —"


def _safe_key(text: str) -> str:
    return re.sub(r"[^0-9A-Za-z_\u3040-\u30ff\u4e00-\u9fff]", "_", str(text))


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


def _invoke_player_ai_analyzer(
    analyze_fn,
    target_player: str,
    summary_rows: list[dict],
    extra_context: dict,
) -> str:
    sig = inspect.signature(analyze_fn)
    params = sig.parameters
    has_var_kw = any(
        p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
    )

    scope_label = f"{target_player}（個人成績）"
    attempts: list[tuple[tuple, dict]] = []

    kw_candidate: dict = {}
    for key, val in [
        ("player", target_player),
        ("player_name", target_player),
        ("target_player", target_player),
        ("summary_rows", summary_rows),
        ("rows", summary_rows),
        ("stats_rows", summary_rows),
        ("data", summary_rows),
        ("scope_label", scope_label),
        ("period_label", scope_label),
        ("title", f"個人成績分析（{target_player}）"),
        ("mode", "player_review"),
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


def render_pregame_highlight_section(
    ctx: dict,
    selected_players: list[str],
    scope_label: str = "今日の対局",
    section_key: str = "default",
):
    valid_players = [
        str(p).strip() for p in (selected_players or []) if str(p).strip()
    ]
    if len(valid_players) < 2:
        return

    all_data = ctx["all_data"]
    parse_players_fn = ctx.get("parse_players")
    players = (
        [str(p).strip() for p in parse_players_fn(all_data) if str(p).strip()]
        if callable(parse_players_fn)
        else list(valid_players)
    )
    analyze_fn = ctx.get("analyze_play_style_with_ai")
    build_preview_fn = ctx.get("build_pregame_preview_payload")
    build_style_fn = ctx.get("build_style_win_summary")

    if not callable(analyze_fn):
        return

    st.divider()
    st.subheader("✨ 今日の勝負の見どころ・ポイント")
    st.caption(
        f"メンバー（{'・'.join(valid_players)}）の過去戦績・打ち方傾向・相性をもとに見どころをまとめます。"
    )

    member_sig = _safe_key("_".join(valid_players))
    cache_key = f"pregame_preview_{_safe_key(section_key)}_{member_sig}"

    if st.button(
        "🔮 今日の見どころをAI分析",
        type="primary",
        width="stretch",
        key=f"btn_pregame_preview_{_safe_key(section_key)}_{member_sig}",
    ):
        if callable(build_preview_fn):
            preview_rows, preview_extra = build_preview_fn(
                all_data,
                players,
                valid_players,
                include_daily_summary=True,
            )
        elif callable(build_style_fn):
            preview_rows = [
                r
                for r in build_style_fn(
                    all_data, players, include_daily_summary=True
                )
                if r.get("プレイヤー") in set(valid_players)
            ]
            preview_extra = {"参加メンバー": valid_players}
        else:
            preview_rows = [{"プレイヤー": p} for p in valid_players]
            preview_extra = {"参加メンバー": valid_players}

        gemini_key = st.secrets.get("GEMINI_API_KEY", "")
        with st.spinner("今日の勝負の見どころを分析中..."):
            raw_res = analyze_fn(
                preview_rows,
                scope_label=f"{scope_label}（{'・'.join(valid_players)}）",
                api_key=gemini_key,
                mode="pregame_preview",
                extra_context=preview_extra,
            )
            if isinstance(raw_res, tuple):
                md_text = _format_ai_comment_text(raw_res[0])
                used_ai = bool(raw_res[1]) if len(raw_res) > 1 else True
            else:
                md_text = _format_ai_comment_text(raw_res)
                used_ai = True
            st.session_state[cache_key] = (md_text, used_ai)

    if cache_key in st.session_state:
        saved_md, saved_used_ai = st.session_state[cache_key]
        if saved_used_ai:
            st.success("今日の見どころ分析が完了しました")
        with st.container(border=True):
            st.markdown(saved_md)


def render_latest_data_sync_bar(ctx: dict, key_suffix: str):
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
                key=f"sync_latest_{_safe_key(key_suffix)}",
            ):
                force_refresh_fn(ctx["active_book"])
                if callable(set_flash):
                    set_flash("info", "最新データを読み込みました")
                st.rerun()


def _collect_player_win_and_yaku_data(
    all_data: dict, target_player: str
) -> dict:
    win_events_rows = all_data.get("win_events", [])[1:]
    win_yaku_rows = all_data.get("win_yaku", [])[1:]

    player_win_ids: set[str] = set()
    tsumo_cnt = 0
    ron_cnt = 0
    deal_in_cnt = 0
    han_list: list[float] = []
    fu_list: list[float] = []
    menzen_cnt = 0
    naki_cnt = 0

    for row in win_events_rows:
        if len(row) >= 5:
            wid = str(row[0]).strip()
            w_player = str(row[1]).strip()
            w_type = str(row[3]).strip()
            loser = str(row[4]).strip()
            hand_t = str(row[6]).strip() if len(row) >= 7 else ""
            fu_raw = (
                pd.to_numeric(row[7], errors="coerce") if len(row) >= 8 else None
            )
            han_raw = (
                pd.to_numeric(row[8], errors="coerce") if len(row) >= 9 else None
            )

            if w_player == target_player:
                if wid:
                    player_win_ids.add(wid)
                if w_type == "ツモ":
                    tsumo_cnt += 1
                elif w_type == "ロン":
                    ron_cnt += 1
                if hand_t == "門前":
                    menzen_cnt += 1
                elif hand_t == "鳴き":
                    naki_cnt += 1
                if fu_raw is not None and pd.notna(fu_raw):
                    fu_list.append(float(fu_raw))
                if han_raw is not None and pd.notna(han_raw):
                    han_list.append(float(han_raw))

            if loser == target_player:
                deal_in_cnt += 1

    total_wins = (
        len(player_win_ids) if player_win_ids else (tsumo_cnt + ron_cnt)
    )
    avg_han = (sum(han_list) / len(han_list)) if han_list else None
    avg_fu = (sum(fu_list) / len(fu_list)) if fu_list else None

    yaku_counts: dict[str, int] = {}
    for row in win_yaku_rows:
        if len(row) >= 2:
            wid = str(row[0]).strip()
            y_name = str(row[1]).strip()
            if not wid or not y_name or wid not in player_win_ids:
                continue
            if y_name in {"赤ドラ", "裏ドラ"}:
                y_name = "ドラ"
            cnt_val = (
                pd.to_numeric(row[2], errors="coerce") if len(row) >= 3 else 1
            )
            cnt_i = (
                int(cnt_val) if pd.notna(cnt_val) and int(cnt_val) > 0 else 1
            )
            yaku_counts[y_name] = yaku_counts.get(y_name, 0) + cnt_i

    y_sorted = sorted(yaku_counts.items(), key=lambda x: x[1], reverse=True)

    return {
        "total_wins": total_wins,
        "tsumo_cnt": tsumo_cnt,
        "ron_cnt": ron_cnt,
        "deal_in_cnt": deal_in_cnt,
        "avg_han": avg_han,
        "avg_fu": avg_fu,
        "menzen_cnt": menzen_cnt,
        "naki_cnt": naki_cnt,
        "yaku_sorted": y_sorted,
    }


def _render_player_win_and_yaku_summary(
    ctx: dict, target_player: str, win_summary: dict
):
    all_data = ctx["all_data"]
    parse_win_detail_stats = ctx.get("parse_win_detail_stats")
    parse_yaku_stats = ctx.get("parse_yaku_stats")

    st.markdown("**和了傾向・役一覧**")

    total_wins = win_summary["total_wins"]
    tsumo_cnt = win_summary["tsumo_cnt"]
    ron_cnt = win_summary["ron_cnt"]
    deal_in_cnt = win_summary["deal_in_cnt"]
    avg_han = win_summary["avg_han"]
    y_sorted = win_summary["yaku_sorted"]

    if total_wins > 0 or deal_in_cnt > 0:
        w1, w2, w3, w4 = st.columns(4)
        w1.metric("和了回数", f"{total_wins}")
        w2.metric("ツモ / ロン", f"{tsumo_cnt} / {ron_cnt}")
        w3.metric("放銃回数", f"{deal_in_cnt}")
        w4.metric(
            "平均翻数", f"{avg_han:.1f}翻" if avg_han is not None else "—"
        )

    if y_sorted:
        y_df = pd.DataFrame(
            [{"役名": k, "回数": v} for k, v in y_sorted],
        )
        st.dataframe(y_df, hide_index=True, width="stretch")
    else:
        rendered_any = False
        if callable(parse_win_detail_stats):
            try:
                w_stats = parse_win_detail_stats(all_data)
                if isinstance(w_stats, dict) and target_player in w_stats:
                    st.json(w_stats[target_player])
                    rendered_any = True
            except Exception:
                pass

        if callable(parse_yaku_stats):
            try:
                y_stats = parse_yaku_stats(all_data, player=target_player)
                if isinstance(y_stats, pd.DataFrame) and not y_stats.empty:
                    st.dataframe(
                        y_stats.head(15), hide_index=True, width="stretch"
                    )
                    rendered_any = True
            except Exception:
                pass

        if not rendered_any and total_wins == 0:
            st.caption("まだ和了・役データがありません。")


def _render_player_ai_analysis(
    ctx: dict,
    target_player: str,
    base_metrics: dict,
    win_summary: dict,
):
    analyze_fn = ctx.get("analyze_play_style_with_ai")
    active_book = ctx.get("active_book", "")

    st.divider()
    st.markdown("**AIによる個人成績分析**")

    if not callable(analyze_fn):
        st.caption("AI分析機能が利用できません。")
        return

    ai_state_key = "player_personal_ai_analysis"
    current_scope_key = f"{active_book}::{target_player}"
    stored_ai = st.session_state.get(ai_state_key)
    if stored_ai and stored_ai.get("scope_key") != current_scope_key:
        st.session_state.pop(ai_state_key, None)
        stored_ai = None

    if st.button(
        f"{target_player} の個人成績をAIで分析",
        type="primary",
        width="stretch",
        key=f"btn_player_ai_{_safe_key(target_player)}",
    ):
        yaku_top = [
            {"役名": name, "回数": cnt}
            for name, cnt in win_summary.get("yaku_sorted", [])[:15]
        ]
        summary_rows = [
            {
                "プレイヤー": target_player,
                "累計pt": base_metrics.get("total_pt", 0.0),
                "半荘数": base_metrics.get("games", 0),
                "平均順位": base_metrics.get("avg_rank"),
                "1着率(%)": base_metrics.get("first_rate"),
                "和了回数": win_summary.get("total_wins", 0),
                "ツモ回数": win_summary.get("tsumo_cnt", 0),
                "ロン回数": win_summary.get("ron_cnt", 0),
                "放銃回数": win_summary.get("deal_in_cnt", 0),
                "平均翻数": (
                    round(win_summary["avg_han"], 2)
                    if win_summary.get("avg_han") is not None
                    else None
                ),
                "平均符数": (
                    round(win_summary["avg_fu"], 1)
                    if win_summary.get("avg_fu") is not None
                    else None
                ),
                "門前和了": win_summary.get("menzen_cnt", 0),
                "鳴き和了": win_summary.get("naki_cnt", 0),
            }
        ]
        extra_context = {
            "対象プレイヤー": target_player,
            "個人成績サマリー": summary_rows[0],
            "役別回数上位": yaku_top,
            "詳細指標": base_metrics.get("extra_items", {}),
        }

        with st.spinner(f"AIが {target_player} の個人成績を分析中..."):
            try:
                ai_text = _invoke_player_ai_analyzer(
                    analyze_fn,
                    target_player=target_player,
                    summary_rows=summary_rows,
                    extra_context=extra_context,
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


def _render_player_personal_stats(ctx: dict, target_player: str):
    all_data = ctx["all_data"]
    parse_all_player_stats_extended = ctx.get("parse_all_player_stats_extended")

    st.divider()
    hdr_col, close_col = st.columns([3, 1])
    with hdr_col:
        st.subheader(f"📊 {target_player} の個人成績")
    with close_col:
        if st.button(
            "選択解除",
            key="clear_selected_player_btn",
            width="stretch",
        ):
            st.session_state["reset_player_selector_flag"] = True
            st.session_state["selected_player_detail"] = None
            st.session_state.pop("player_personal_ai_analysis", None)
            st.rerun()

    ext_stats = None
    if callable(parse_all_player_stats_extended):
        try:
            ext_stats = parse_all_player_stats_extended(all_data)
        except Exception:
            ext_stats = None

    player_row = None
    if isinstance(ext_stats, pd.DataFrame) and not ext_stats.empty:
        name_col = (
            "プレイヤー"
            if "プレイヤー" in ext_stats.columns
            else ("player" if "player" in ext_stats.columns else None)
        )
        if name_col:
            matched = ext_stats[
                ext_stats[name_col].astype(str).str.strip() == target_player
            ]
            if not matched.empty:
                player_row = matched.iloc[0].to_dict()

    base_metrics = {
        "total_pt": 0.0,
        "games": 0,
        "avg_rank": None,
        "first_rate": None,
        "extra_items": {},
    }

    if player_row:
        pt_val = pd.to_numeric(
            player_row.get("累計pt", player_row.get("total_pt", 0)),
            errors="coerce",
        )
        games_val = pd.to_numeric(
            player_row.get("半荘数", player_row.get("games", 0)),
            errors="coerce",
        )
        avg_rank_val = pd.to_numeric(
            player_row.get("平均順位", player_row.get("avg_rank", 0)),
            errors="coerce",
        )
        first_rate_val = pd.to_numeric(
            player_row.get("1着率(%)", player_row.get("top_rate", 0)),
            errors="coerce",
        )

        base_metrics["total_pt"] = (
            round(float(pt_val), 1) if pd.notna(pt_val) else 0.0
        )
        base_metrics["games"] = int(games_val) if pd.notna(games_val) else 0
        base_metrics["avg_rank"] = (
            round(float(avg_rank_val), 2)
            if pd.notna(avg_rank_val) and float(avg_rank_val) > 0
            else None
        )
        base_metrics["first_rate"] = (
            round(float(first_rate_val), 1)
            if pd.notna(first_rate_val)
            else None
        )

        m1, m2, m3, m4 = st.columns(4)
        m1.metric(
            "累計pt",
            f"{float(pt_val):+.1f}" if pd.notna(pt_val) else "0.0",
        )
        m2.metric(
            "半荘数",
            f"{int(games_val)}" if pd.notna(games_val) else "0",
        )
        m3.metric(
            "平均順位",
            f"{float(avg_rank_val):.2f}"
            if pd.notna(avg_rank_val) and float(avg_rank_val) > 0
            else "—",
        )
        m4.metric(
            "1着率",
            f"{float(first_rate_val):.1f}%"
            if pd.notna(first_rate_val)
            else "—",
        )

        extra_items = {
            k: v
            for k, v in player_row.items()
            if k
            not in {
                "プレイヤー",
                "player",
                "累計pt",
                "total_pt",
                "半荘数",
                "games",
                "平均順位",
                "avg_rank",
                "1着率(%)",
                "top_rate",
            }
            and pd.notna(v)
        }
        base_metrics["extra_items"] = extra_items
        if extra_items:
            with st.expander("詳細指標一覧", expanded=False):
                detail_df = pd.DataFrame(
                    [{"項目": k, "値": v} for k, v in extra_items.items()]
                )
                st.dataframe(detail_df, hide_index=True, width="stretch")
    else:
        p_records = []
        for row in all_data.get("game_results", [])[1:]:
            if len(row) >= 5 and str(row[1]).strip() == target_player:
                sc = pd.to_numeric(row[2], errors="coerce")
                rk = pd.to_numeric(row[3], errors="coerce")
                pt = pd.to_numeric(row[4], errors="coerce")
                p_records.append(
                    {
                        "score": int(sc) if pd.notna(sc) else 0,
                        "rank": int(rk) if pd.notna(rk) else 0,
                        "pt": float(pt) if pd.notna(pt) else 0.0,
                    }
                )
        if p_records:
            tot_pt = sum(x["pt"] for x in p_records)
            g_cnt = len(p_records)
            ranks = [x["rank"] for x in p_records if x["rank"] > 0]
            avg_r = sum(ranks) / len(ranks) if ranks else 0.0
            first_cnt = sum(1 for r in ranks if r == 1)
            f_rate = (first_cnt / len(ranks) * 100) if ranks else None

            base_metrics["total_pt"] = round(tot_pt, 1)
            base_metrics["games"] = g_cnt
            base_metrics["avg_rank"] = round(avg_r, 2) if ranks else None
            base_metrics["first_rate"] = (
                round(f_rate, 1) if f_rate is not None else None
            )

            m1, m2, m3, m4 = st.columns(4)
            m1.metric("累計pt", f"{tot_pt:+.1f}")
            m2.metric("半荘数", f"{g_cnt}")
            m3.metric("平均順位", f"{avg_r:.2f}" if ranks else "—")
            m4.metric(
                "1着率",
                f"{f_rate:.1f}%" if f_rate is not None else "—",
            )
        else:
            st.caption("まだ半荘成績データがありません。")

    win_summary = _collect_player_win_and_yaku_data(all_data, target_player)
    _render_player_win_and_yaku_summary(ctx, target_player, win_summary)
    _render_player_ai_analysis(ctx, target_player, base_metrics, win_summary)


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

    st.subheader("登録済みプレイヤー（タップ／クリックで個人成績を表示）")
    players = [
        str(p).strip() for p in parse_players(all_data) if str(p).strip()
    ]

    if players:
        if st.session_state.pop("reset_player_selector_flag", False):
            st.session_state["player_manage_selector"] = None
        elif (
            "player_manage_selector" in st.session_state
            and st.session_state["player_manage_selector"] not in players
        ):
            st.session_state["player_manage_selector"] = None

        picked_player = st.segmented_control(
            "プレイヤーを選択",
            players,
            selection_mode="single",
            default=None,
            label_visibility="collapsed",
            key="player_manage_selector",
        )
        st.session_state["selected_player_detail"] = picked_player

        if picked_player:
            _render_player_personal_stats(ctx, picked_player)
        else:
            st.caption("プレイヤーをタップすると個人成績一覧が表示されます。")
    else:
        st.caption("まだプレイヤーが登録されていません。")


def _render_multi_table_editor(
    session_id: int,
    members: list[str],
    table_assignments: dict[str, list[str]],
    get_next_table_name_fn,
) -> dict[str, list[str]]:
    st.markdown("**卓分け設定（A卓・B卓…）**")
    st.caption(
        "他の卓で選ばれた人は候補から外れるため、残った人から選べます。8人ならA卓4人を選ぶとB卓に残り4人が自動で入ります。"
    )

    extra_tables_key = f"extra_tables_{session_id}"
    extra_tables: list[str] = list(
        st.session_state.get(extra_tables_key, [])
    )

    base_names = ["A卓", "B卓"]
    for t_key in table_assignments.keys():
        if t_key not in base_names and t_key not in extra_tables:
            extra_tables.append(t_key)

    active_table_names = base_names + extra_tables
    auto_applied_key = f"auto_split_applied_{session_id}"

    add_col, reset_col = st.columns([1.8, 1.2])
    with add_col:
        if st.button(
            "＋ 卓を追加（C卓〜）",
            key=f"add_table_btn_{session_id}",
            width="stretch",
        ):
            next_t = (
                get_next_table_name_fn(active_table_names)
                if callable(get_next_table_name_fn)
                else f"{len(active_table_names) + 1}卓"
            )
            extra_tables.append(next_t)
            st.session_state[extra_tables_key] = extra_tables
            st.rerun()
    with reset_col:
        if st.button(
            "4人ずつ自動振り分け",
            key=f"auto_split_tables_btn_{session_id}",
            width="stretch",
        ):
            shuffled_members = random.sample(members, len(members))
            auto_map: dict[str, list[str]] = {t: [] for t in active_table_names}
            for idx, m_name in enumerate(shuffled_members):
                t_idx = min(idx // 4, len(active_table_names) - 1)
                auto_map[active_table_names[t_idx]].append(m_name)
            for t_name in active_table_names:
                st.session_state[
                    f"table_assign_{session_id}_{_safe_key(t_name)}"
                ] = auto_map[t_name]
            st.session_state[auto_applied_key] = True
            st.rerun()

    just_auto_split = bool(st.session_state.pop(auto_applied_key, False))

    current_values: dict[str, list[str]] = {}
    used_so_far: set[str] = set()

    for t_name in active_table_names:
        widget_key = f"table_assign_{session_id}_{_safe_key(t_name)}"
        if widget_key in st.session_state:
            raw_vals = [
                m for m in st.session_state[widget_key] if m in members
            ]
        else:
            raw_vals = [
                m for m in table_assignments.get(t_name, []) if m in members
            ]

        dedup_vals: list[str] = []
        for m in raw_vals:
            if m not in used_so_far:
                dedup_vals.append(m)
                used_so_far.add(m)
        current_values[t_name] = dedup_vals

    # 2卓構成で、1卓目（A卓）に4人選ばれているときは、2卓目（B卓）に残りを自動セットする
    # （直前に「4人ずつ自動振り分け」を押したターンはシャッフル結果をそのまま維持する）
    if not just_auto_split and len(active_table_names) == 2:
        t1, t2 = active_table_names
        if len(current_values[t1]) == 4:
            rem_for_t2 = [m for m in members if m not in current_values[t1]]
            current_values[t2] = rem_for_t2
            st.session_state[f"table_assign_{session_id}_{_safe_key(t2)}"] = (
                rem_for_t2
            )

    updated_map: dict[str, list[str]] = {}
    seen_in_tables: dict[str, list[str]] = {}

    for idx_t, t_name in enumerate(active_table_names):
        widget_key = f"table_assign_{session_id}_{_safe_key(t_name)}"
        other_assigned = {
            m
            for other_t, m_list in current_values.items()
            if other_t != t_name
            for m in m_list
        }
        available_options = [
            m
            for m in members
            if (m not in other_assigned or m in current_values[t_name])
        ]
        valid_current = [
            m for m in current_values[t_name] if m in available_options
        ]
        st.session_state[widget_key] = valid_current

        rem_count = len([m for m in members if m not in other_assigned])
        label_suffix = f"（残り {rem_count} 人から選択）" if idx_t > 0 else ""

        chosen = st.multiselect(
            f"{t_name} の参加者{label_suffix}",
            available_options,
            key=widget_key,
        )
        current_values[t_name] = chosen
        updated_map[t_name] = chosen
        for m_name in chosen:
            seen_in_tables.setdefault(m_name, []).append(t_name)

        if len(chosen) < 4:
            st.caption(
                f"{t_name}: {len(chosen)} 人選択中（半荘登録は4人以上推奨）"
            )
        elif len(chosen) > 4:
            st.caption(
                f"{t_name}: {len(chosen)} 人選択中（半荘登録で4人を選んで打ちます）"
            )
        else:
            st.caption(f"{t_name}: 4人確定")

    unassigned = [m for m in members if m not in seen_in_tables]
    if unassigned:
        st.caption(f"未割り当て参加者: {'、'.join(unassigned)}")

    return updated_map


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
    get_next_table_name_fn = ctx.get("get_next_table_name")
    get_table_assignments_fn = ctx.get("get_session_table_assignments")
    set_table_assignments_fn = ctx.get("set_session_table_assignments")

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
        option_labels = [UNSELECTED_SESSION_LABEL] + list(session_options.keys())

        keep_unselected = bool(
            st.session_state.get("session_manager_keep_unselected", False)
        )
        st.session_state.pop("session_manager_cleared_by_end_day", None)

        if keep_unselected:
            cur_val = st.session_state.get("session_manager_select")
            if cur_val in session_options:
                st.session_state["session_manager_keep_unselected"] = False
                select_idx = option_labels.index(cur_val)
            else:
                st.session_state["session_manager_select"] = (
                    UNSELECTED_SESSION_LABEL
                )
                select_idx = 0
        elif "session_manager_select" in st.session_state:
            cur_val = st.session_state["session_manager_select"]
            if cur_val in option_labels:
                select_idx = option_labels.index(cur_val)
            else:
                st.session_state["session_manager_select"] = (
                    UNSELECTED_SESSION_LABEL
                )
                select_idx = 0
        else:
            select_idx = (
                option_labels.index(default_session_label)
                if default_session_label in option_labels
                else 0
            )

        selected_label = st.selectbox(
            "対局日を選択",
            option_labels,
            index=select_idx,
            key="session_manager_select",
        )

        if selected_label and selected_label in session_options:
            st.session_state["session_manager_keep_unselected"] = False

        if not selected_label or selected_label == UNSELECTED_SESSION_LABEL:
            st.caption(
                "現在、対局日は未選択状態です。「今日の対局日を作成 / 更新」または上の欄から対局日を選んでください。"
            )
        else:
            session_id = session_options[selected_label]
            players = parse_players(all_data)
            cleared_flag = st.session_state.pop(
                f"cleared_session_members_{session_id}", False
            )
            current_members = (
                []
                if cleared_flag
                else parse_session_players(all_data, session_id)
            )
            members_key = f"session_members_{session_id}"
            if members_key not in st.session_state:
                st.session_state[members_key] = [
                    m for m in current_members if m in players
                ]

            if not players:
                st.warning("先に「プレイヤー管理」からプレイヤーを登録してください")
            else:
                members = st.multiselect(
                    "その日の参加者（4人 / 8人 / 12人など全員選択可）",
                    players,
                    key=members_key,
                )
                if len(members) < 4:
                    st.caption(
                        f"現在 {len(members)} 人選択中（半荘登録には4人以上必要です）"
                    )
                elif len(members) == 4:
                    st.caption("現在 4 人選択中（通常1卓で進行できます）")
                else:
                    st.caption(
                        f"現在 {len(members)} 人選択中（A卓・B卓など卓分けが可能です）"
                    )

                updated_tables: dict[str, list[str]] = {}
                if len(members) >= 5:
                    existing_tables = (
                        get_table_assignments_fn(all_data, session_id)
                        if callable(get_table_assignments_fn)
                        else {}
                    )
                    updated_tables = _render_multi_table_editor(
                        session_id=session_id,
                        members=members,
                        table_assignments=existing_tables,
                        get_next_table_name_fn=get_next_table_name_fn,
                    )

                if len(members) >= 2:
                    render_pregame_highlight_section(
                        ctx=ctx,
                        selected_players=members,
                        scope_label=selected_label,
                        section_key=f"session_{session_id}",
                    )

                if st.button(
                    "参加者を保存", type="primary", width="stretch"
                ):
                    add_session_players(
                        session_id, members, book_target=active_book
                    )
                    if callable(set_table_assignments_fn):
                        if len(members) >= 5 and updated_tables:
                            set_table_assignments_fn(
                                session_id, updated_tables
                            )
                        else:
                            set_table_assignments_fn(session_id, {})

                    for k_del in list(st.session_state.keys()):
                        if k_del.startswith(
                            f"table_players_{session_id}"
                        ) or k_del.startswith(f"applied_table_{session_id}"):
                            st.session_state.pop(k_del, None)
                    try:
                        clear_all_caches()
                    except Exception:
                        pass
                    set_flash(
                        "success",
                        "参加者と卓割り当てをスプレッドシートに保存しました",
                    )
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
    get_table_assignments_fn = ctx.get("get_session_table_assignments")
    bind_game_to_table_fn = ctx.get("bind_game_to_table")
    get_game_table_map_fn = ctx.get("get_game_table_map")

    # スマホ幅でも2x2（2列×2行）を維持しやすくするCSS
    st.markdown(
        """
        <style>
        @media (max-width: 640px) {
            div[data-testid="stHorizontalBlock"]:has(.force-2x2-row) {
                display: flex !important;
                flex-direction: row !important;
                flex-wrap: nowrap !important;
                align-items: stretch !important;
                gap: 0.35rem !important;
            }
            div[data-testid="stHorizontalBlock"]:has(.force-2x2-row) > div[data-testid="stColumn"] {
                flex: 1 1 0 !important;
                min-width: 0 !important;
                max-width: 50% !important;
                width: 50% !important;
            }
            div[data-testid="stHorizontalBlock"]:has(.force-2x2-row) div[data-testid="stNumberInput"] label p {
                font-size: 0.78rem !important;
                white-space: nowrap !important;
                overflow: hidden !important;
                text-overflow: ellipsis !important;
            }
            div[data-testid="stHorizontalBlock"]:has(.force-2x2-row) div[data-testid="stNumberInput"] input {
                font-size: 0.92rem !important;
                padding-left: 0.4rem !important;
                padding-right: 0.4rem !important;
                min-width: 0 !important;
            }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    if st.session_state.pop("end_day_game_reset_flag", False):
        game_prefixes = (
            "table_players_",
            "applied_table_",
            "reset_scores_",
            "saving_game_",
            "score_100_",
            "pt_manual_",
            "pt_override_",
            "pick_four_",
            "tobi_attacker_",
            "tobi_no_award_",
            "tie_order_",
            "auto_last_",
            "del_game_select_",
            "hanchou_table_select_",
            "roster_sig_",
        )
        for k in list(st.session_state.keys()):
            if any(k.startswith(pfx) for pfx in game_prefixes):
                st.session_state.pop(k, None)
        st.session_state.pop("confirm_delete_game", None)
        st.session_state["hanchou_session_select"] = UNSELECTED_SESSION_LABEL
        st.session_state["hanchou_session_keep_unselected"] = True

    render_latest_data_sync_bar(ctx, "game_page")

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
    labels = [UNSELECTED_SESSION_LABEL] + list(session_options.keys())

    keep_unselected = bool(
        st.session_state.get("hanchou_session_keep_unselected", False)
    )
    st.session_state.pop("hanchou_session_cleared_by_end_day", None)

    if keep_unselected:
        cur_val = st.session_state.get("hanchou_session_select")
        if cur_val in session_options:
            st.session_state["hanchou_session_keep_unselected"] = False
            select_idx = labels.index(cur_val)
        else:
            st.session_state["hanchou_session_select"] = UNSELECTED_SESSION_LABEL
            select_idx = 0
    elif "hanchou_session_select" in st.session_state:
        cur_val = st.session_state["hanchou_session_select"]
        if cur_val in labels:
            select_idx = labels.index(cur_val)
        else:
            st.session_state["hanchou_session_select"] = UNSELECTED_SESSION_LABEL
            select_idx = 0
    else:
        select_idx = (
            labels.index(default_session_label)
            if default_session_label in labels
            else 0
        )

    selected_label = st.selectbox(
        "対局日",
        labels,
        index=select_idx,
        key="hanchou_session_select",
    )

    if selected_label and selected_label in session_options:
        st.session_state["hanchou_session_keep_unselected"] = False

    if not selected_label or selected_label == UNSELECTED_SESSION_LABEL:
        st.caption(
            "現在、対局日は未選択状態です。上の欄から対局日を選択してください。"
        )
        st.stop()

    session_id = session_options[selected_label]

    session_members = parse_session_players(all_data, session_id)
    all_registered = parse_players(all_data)
    base_pool = session_members if session_members else all_registered

    table_assignments = (
        get_table_assignments_fn(all_data, session_id)
        if callable(get_table_assignments_fn)
        else {}
    )
    active_table_name: str | None = None

    if table_assignments:
        t_names = list(table_assignments.keys())
        t_choices = [UNSELECTED_TABLE_LABEL] + t_names
        t_sel = st.selectbox(
            "卓を選択（A卓・B卓…）",
            t_choices,
            key=f"hanchou_table_select_{session_id}",
        )
        if not t_sel or t_sel == UNSELECTED_TABLE_LABEL:
            st.caption(
                "現在、卓は未選択状態です。「A卓」「B卓」などから打つ卓を選んでください。"
            )
            st.stop()
        active_table_name = t_sel
        pool = [
            m
            for m in table_assignments.get(active_table_name, [])
            if m in all_registered
        ] or base_pool
    else:
        pool = base_pool

    if len(pool) < 4:
        st.warning("「対局日管理」で参加者を4人以上登録してください")
        st.stop()

    scope_tag = (
        f"{session_id}__table__{_safe_key(active_table_name)}"
        if active_table_name
        else f"{session_id}"
    )
    table_key = f"table_players_{scope_tag}"
    last_applied_key = f"applied_table_{scope_tag}"
    reset_scores_flag_key = f"reset_scores_{scope_tag}"
    saving_game_key = f"saving_game_{scope_tag}"
    roster_sig_key = f"roster_sig_{scope_tag}"

    current_roster_sig = tuple(pool)
    if st.session_state.get(roster_sig_key) != current_roster_sig:
        st.session_state[roster_sig_key] = current_roster_sig
        st.session_state.pop(table_key, None)
        st.session_state[last_applied_key] = None
        st.session_state[reset_scores_flag_key] = True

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
            key=f"pick_four_{scope_tag}",
        )
        if len(chosen_four) >= 2:
            preview_scope = (
                f"{selected_label} {active_table_name}"
                if active_table_name
                else selected_label
            )
            render_pregame_highlight_section(
                ctx=ctx,
                selected_players=chosen_four,
                scope_label=preview_scope,
                section_key=f"game_pick_{scope_tag}",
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
    preview_scope = (
        f"{selected_label} {active_table_name}"
        if active_table_name
        else selected_label
    )
    render_pregame_highlight_section(
        ctx=ctx,
        selected_players=players,
        scope_label=preview_scope,
        section_key=f"game_active_{scope_tag}",
    )

    should_reset_scores = st.session_state.pop(reset_scores_flag_key, False)
    if should_reset_scores or st.session_state.get(last_applied_key) != tuple(
        players
    ):
        for p in players:
            st.session_state[f"score_100_{scope_tag}_{p}"] = 250
        st.session_state[last_applied_key] = tuple(players)

    top_info_col, top_btn_col, reset_btn_col = st.columns([3, 1, 1])
    with top_info_col:
        卓prefix = f"【{active_table_name}】" if active_table_name else ""
        st.markdown(f"**{卓prefix}現在の卓（4人）：** {' ／ '.join(players)}")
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

    st.caption(
        f"100点単位（250＝25,000点、合計1000）／ ウマ:{default_uma} ／ 返し:{return_score} ／ 飛び:±{tobi_penalty}pt"
    )

    auto_last = st.checkbox(
        "最後の1人を合計1000になるよう自動計算する",
        value=True,
        key=f"auto_last_{scope_tag}",
    )

    for p in players:
        key = f"score_100_{scope_tag}_{p}"
        if key not in st.session_state:
            st.session_state[key] = 250

    # 2行×2列（2x2）で確実に配置
    scores_100: dict[str, int] = {}
    grid_row_1 = st.columns(2, gap="small")
    with grid_row_1[0]:
        st.markdown('<span class="force-2x2-row"></span>', unsafe_allow_html=True)
    grid_row_2 = st.columns(2, gap="small")
    with grid_row_2[0]:
        st.markdown('<span class="force-2x2-row"></span>', unsafe_allow_html=True)

    grid_cells = [
        grid_row_1[0],
        grid_row_1[1],
        grid_row_2[0],
        grid_row_2[1],
    ]

    if auto_last:
        first_three = players[:3]
        last_one = players[3]
        for idx, p in enumerate(first_three):
            with grid_cells[idx]:
                val = st.number_input(
                    p,
                    min_value=-200,
                    max_value=2000,
                    step=1,
                    key=f"score_100_{scope_tag}_{p}",
                )
                scores_100[p] = int(val)

        rem_100 = int(1000 - sum(scores_100.values()))
        scores_100[last_one] = rem_100
        with grid_cells[3]:
            st.markdown(
                f"""
                <div style="border: 1px solid rgba(49, 51, 63, 0.2); border-radius: 0.5rem; padding: 0.45rem 0.65rem; background-color: #f8fafc; margin-bottom: 0.35rem;">
                    <div style="font-size: 0.78rem; color: #475569; margin-bottom: 0.15rem; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">{last_one}（自動）</div>
                    <div style="font-size: 1.05rem; font-weight: 700; color: #0f172a; line-height: 1.25;">{rem_100}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )

        if rem_100 < -100 or rem_100 > 1200:
            st.warning(
                f"{last_one} の自動計算値が {rem_100}（{rem_100 * 100:,}点）です。入力値を確認してください。"
            )
    else:
        for idx, p in enumerate(players):
            with grid_cells[idx]:
                val = st.number_input(
                    p,
                    min_value=-200,
                    max_value=2000,
                    step=1,
                    key=f"score_100_{scope_tag}_{p}",
                )
                scores_100[p] = int(val)

    scores = {p: int(v) * 100 for p, v in scores_100.items()}
    total_100 = sum(scores_100.values())
    diff_100 = 1000 - total_100

    if total_100 == 1000:
        st.success(f"合計：{total_100}（100,000点 OK）")
    else:
        st.error(f"合計：{total_100}（1000まであと {diff_100:+d}）")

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
                key=f"tobi_attacker_{scope_tag}",
            )
            no_award_players = st.multiselect(
                "飛び賞がつかない箱下（ノーテン飛びなど）",
                tobi_players,
                default=[],
                key=f"tobi_no_award_{scope_tag}",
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
                key=f"tie_order_{scope_tag}_{s}",
            )
            ordered_group = chosen_order + [
                m for m in members if m not in chosen_order
            ]
            indices = sorted(rank_order.index(m) for m in members)
            for idx, m in zip(indices, ordered_group):
                rank_order[idx] = m

    computed_results: list[dict] = []
    final_results: list[dict] = []
    preview_rows: list[dict] = []
    is_valid_100k = sum(scores.values()) == 100000

    if is_valid_100k:
        computed_results = calc_points(
            scores,
            rank_order,
            attacker,
            tobi_awarded_count=tobi_awarded_count,
        )

        manual_pt_mode = st.checkbox(
            "ptを手入力で修正する",
            value=False,
            key=f"pt_manual_mode_{scope_tag}",
        )

        if manual_pt_mode:
            st.caption("各プレイヤーのptを直接入力できます")
            m_row_1 = st.columns(2, gap="small")
            with m_row_1[0]:
                st.markdown('<span class="force-2x2-row"></span>', unsafe_allow_html=True)
            m_row_2 = st.columns(2, gap="small")
            with m_row_2[0]:
                st.markdown('<span class="force-2x2-row"></span>', unsafe_allow_html=True)
            m_cells = [m_row_1[0], m_row_1[1], m_row_2[0], m_row_2[1]]

            override_map: dict[str, int] = {}
            for idx, r in enumerate(computed_results):
                p_name = r["player"]
                auto_pt = int(r["point"])
                ov_key = f"pt_override_{scope_tag}_{p_name}"
                if ov_key not in st.session_state:
                    st.session_state[ov_key] = auto_pt
                with m_cells[idx % 4]:
                    ov_val = st.number_input(
                        f"{p_name} pt",
                        min_value=-999,
                        max_value=999,
                        step=1,
                        key=ov_key,
                    )
                    override_map[p_name] = int(ov_val)

            pt_sum = sum(override_map.values())
            if pt_sum != 0:
                st.warning(f"手入力ptの合計が {pt_sum:+d} です。")

            for r in computed_results:
                p_name = r["player"]
                final_results.append(
                    {
                        **r,
                        "point": int(override_map.get(p_name, r["point"])),
                    }
                )
        else:
            final_results = computed_results

        preview_rows = [
            {
                "順位": r["rank"],
                "プレイヤー": r["player"],
                "素点": f"{r['score']:,}",
                "pt": f"{int(r['point']):+d}",
            }
            for r in final_results
        ]
    else:
        for idx, p_name in enumerate(rank_order, start=1):
            sc_val = int(scores[p_name])
            preview_rows.append(
                {
                    "順位": idx,
                    "プレイヤー": p_name,
                    "素点": f"{sc_val:,}",
                    "pt": "—",
                }
            )

    st.markdown("**計算プレビュー（順位・pt）**")
    if not is_valid_100k:
        st.caption(
            f"現在の入力値（合計 {total_100} / 1000）を反映中。合計1000になるとptを計算します。"
        )
    st.dataframe(pd.DataFrame(preview_rows), hide_index=True, width="stretch")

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
            results = (
                final_results
                if final_results
                else calc_points(
                    scores,
                    rank_order,
                    attacker,
                    tobi_awarded_count=tobi_awarded_count,
                )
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
                if callable(bind_game_to_table_fn) and active_table_name:
                    bind_game_to_table_fn(
                        session_id, game_id, active_table_name
                    )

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
                            "table_name": active_table_name,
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
            for p_name in players:
                st.session_state.pop(f"pt_override_{scope_tag}_{p_name}", None)
            if wrote_ok:
                try:
                    clear_all_caches()
                except Exception:
                    pass
                卓txt = f"（{active_table_name}）" if active_table_name else ""
                set_flash(
                    "success",
                    f"{卓txt}{round_label_num}回戦をスプレッドシートに記録しました！",
                )
                st.rerun()

    # 成績表の直上に「本日の対局は終了する」ボタン（赤以外の落ち着いた色）
    st.divider()
    st.markdown(
        """
        <style>
        div[data-testid="stElementContainer"]:has(#end-today-game-btn-marker) + div[data-testid="stElementContainer"] button {
            background-color: #eef4fb !important;
            color: #1e3a5f !important;
            border: 1px solid #93b5d9 !important;
        }
        div[data-testid="stElementContainer"]:has(#end-today-game-btn-marker) + div[data-testid="stElementContainer"] button:hover {
            background-color: #dce8f7 !important;
            color: #152a45 !important;
            border-color: #6f9bc9 !important;
        }
        </style>
        <div id="end-today-game-btn-marker"></div>
        """,
        unsafe_allow_html=True,
    )
    if st.button(
        "本日の対局は終了する",
        type="secondary",
        width="stretch",
        key=f"end_today_session_{session_id}",
    ):
        st.session_state["end_day_reset_requested"] = True
        set_flash(
            "info",
            "本日の対局を終了し、各種設定と対局日選択をリセットしました",
        )
        st.rerun()

    st.subheader("成績表")

    try:
        g_table_map = (
            get_game_table_map_fn(all_data, session_id)
            if callable(get_game_table_map_fn)
            else {}
        )
        games_list = parse_games(all_data, session_id)

        table_round_counters: dict[str, int] = {}
        game_order_map: dict[str, str] = {}
        allowed_r_nos: set[str] = set()

        for gid, r_no in games_list:
            gid_str = str(gid)
            r_no_str = str(r_no)
            t_name = g_table_map.get(gid_str, "")

            if t_name:
                table_round_counters[t_name] = (
                    table_round_counters.get(t_name, 0) + 1
                )
                local_round = table_round_counters[t_name]
                # 「A卓」→「A1」、「B卓」→「B1」にする（末尾の「卓」を外した表記）
                prefix = re.sub(r"卓$", "", str(t_name).strip())
                disp_round = f"{prefix}{local_round}"
            else:
                disp_round = f"{r_no_str}回戦"

            if not active_table_name or t_name == active_table_name:
                game_order_map[r_no_str] = disp_round
                allowed_r_nos.add(r_no_str)

        rows = parse_session_results(all_data, session_id)
        if rows:
            df = pd.DataFrame(rows, columns=["回戦", "プレイヤー", "pt"])
            if active_table_name and g_table_map:
                df = df[df["回戦"].astype(str).isin(allowed_r_nos)].copy()
            if game_order_map:
                df["回戦"] = (
                    df["回戦"].astype(str).map(game_order_map).fillna(df["回戦"])
                )
            if not df.empty:
                order_labels = list(dict.fromkeys(game_order_map.values()))
                table = df.pivot(
                    index="回戦", columns="プレイヤー", values="pt"
                ).fillna(0)
                table = table.astype(int)
                existing_idx = [lbl for lbl in order_labels if lbl in table.index]
                extra_idx = [lbl for lbl in table.index if lbl not in existing_idx]
                table = table.reindex(existing_idx + extra_idx)
                table.loc["合計"] = table.sum()
                st.dataframe(table, width="stretch")
            else:
                st.caption("この卓の半荘結果はまだありません。")
        else:
            st.caption("まだ半荘結果がありません。")

        st.subheader("この対局日のトータル")
        totals = parse_daily_total(all_data, session_id)
        if totals:
            cols = st.columns(len(totals))
            for col, (player, pt) in zip(cols, totals):
                col.metric(player, f"{pt:+.0f}pt")
    except Exception as e:
        st.caption(
            f"成績表の表示をスキップしました（スプレッドシート記録には影響しません: {e}）"
        )

    st.divider()
    st.subheader("半荘削除")
    try:
        games = parse_games(all_data, session_id)
        if games:
            g_table_map = (
                get_game_table_map_fn(all_data, session_id)
                if callable(get_game_table_map_fn)
                else {}
            )
            game_dict = {}
            for gid, round_no in games:
                t_lbl = g_table_map.get(str(gid), "")
                disp = (
                    f"[{t_lbl}] {round_no}回戦"
                    if t_lbl
                    else f"{round_no}回戦"
                )
                game_dict[disp] = gid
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