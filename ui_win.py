import html
import inspect
import math
import pandas as pd
import streamlit as st
from ui_game_admin import render_latest_data_sync_bar


EXCLUDED_SINGLE_HONORS = {"白", "發", "発", "中"}
DORA_ALIAS_NAMES = {"ドラ", "赤ドラ", "裏ドラ"}
YAKUHAI_NAMES = {"役牌"}
CHITOITSU_NAMES = {"七対子", "チートイツ"}
TSUMO_YAKU_NAMES = {"ツモ", "門前清自摸和"}
COLLAPSED_CATEGORIES = {"役満", "満貫", "流局"}
RIICHI_PRIORITY_ORDER = [
    "リーチ",
    "立直",
    "ダブルリーチ",
    "ダブリー",
    "ダブル立直",
    "オープンリーチ",
    "プンリー",
]
NAKI_DISABLED_YAKU = set(RIICHI_PRIORITY_ORDER) | TSUMO_YAKU_NAMES | {
    "ピンフ",
    "平和",
    "一発",
    "一盃口",
    "イーペーコー",
    "二盃口",
    "リャンペーコー",
    "七対子",
    "チートイツ",
}

YAKU_ALIAS_TO_CANONICAL = {
    "立直": "リーチ",
    "ダブリー": "ダブルリーチ",
    "ダブル立直": "ダブルリーチ",
    "プンリー": "オープンリーチ",
    "門前清自摸和": "ツモ",
    "平和": "ピンフ",
    "イーペーコー": "一盃口",
    "リャンペーコー": "二盃口",
    "チートイツ": "七対子",
    "混一色": "ホンイツ",
    "清一色": "チンイツ",
}

LOCKED_CONFLICT_GROUPS: list[set[str]] = [
    {"リーチ", "ダブルリーチ", "オープンリーチ"},
    {"七対子", "ピンフ"},
    {"七対子", "一盃口"},
    {"七対子", "二盃口"},
]

SOFT_CONFLICT_PAIRS: list[tuple[set[str], set[str], str]] = [
    (
        {"タンヤオ"},
        {"チャンタ", "純チャン", "混老頭"},
        "タンヤオと么九・字牌系（チャンタ／純チャン／混老頭）が同時選択されています",
    ),
    (
        {"一気通貫"},
        {"三色同順"},
        "一気通貫と三色同順が同時選択されています",
    ),
    (
        {"ピンフ"},
        {"トイトイ"},
        "ピンフとトイトイが同時選択されています",
    ),
    (
        {"ホンイツ"},
        {"チンイツ"},
        "ホンイツとチンイツが同時選択されています",
    ),
    (
        {"大三元"},
        {"小三元"},
        "大三元と小三元が同時選択されています",
    ),
    (
        {"大四喜"},
        {"小四喜", "字一色"},
        "大四喜と小四喜／字一色が同時選択されています",
    ),
    (
        {"四暗刻"},
        {"三暗刻"},
        "四暗刻と三暗刻が同時選択されています",
    ),
    (
        {"四槓子"},
        {"三槓子"},
        "四槓子と三槓子が同時選択されています",
    ),
]

HAN1_TOP_ORDER = [
    "リーチ",
    "ツモ",
    "タンヤオ",
    "ピンフ",
    "一盃口",
    "一発",
    "ハイテイ",
]
HAN1_BOTTOM_ORDER = [
    "嶺上開花",
    "槍槓",
]

HAN2_PRIORITY_ORDER = [
    "オープンリーチ",
    "ダブルリーチ",
    "七対子",
    "三暗刻",
    "三色同順",
    "一気通貫",
    "チャンタ",
    "トイトイ",
    "混老頭",
    "三色同刻",
    "三槓子",
]

HAN3_PLUS_PRIORITY_ORDER = [
    "ホンイツ",
    "混一色",
    "チンイツ",
    "清一色",
    "小三元",
    "二盃口",
    "リャンペーコー",
    "純チャン",
]

PINNED_LAYOUT_YAKU = (
    set(HAN1_TOP_ORDER)
    | set(HAN1_BOTTOM_ORDER)
    | set(HAN2_PRIORITY_ORDER)
    | set(HAN3_PLUS_PRIORITY_ORDER)
)
UNSELECTED_TABLE_LABEL = "— 卓を選択してください —"
UNLINKED_SESSION_LABEL = "対局に紐付けずに記録"


def _canonical_yaku_name(name: str) -> str:
    clean = str(name or "").strip()
    if clean in DORA_ALIAS_NAMES:
        return "ドラ"
    return YAKU_ALIAS_TO_CANONICAL.get(clean, clean)


def _extract_row_han(row: pd.Series, hand_type: str) -> int | None:
    candidates = (
        ["鳴き", "食い下がり", "門前", "翻", "翻数"]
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
    if clean in DORA_ALIAS_NAMES:
        return "ドラ"
    if clean == "平和" and "ピンフ" in existing_names:
        return "ピンフ"
    if clean in {"一盃口", "イーペーコー"} and "一盃口" in existing_names:
        return "一盃口"
    if clean in {"混一色", "ホンイツ"} and "ホンイツ" in existing_names:
        return "ホンイツ"
    if clean in {"清一色", "チンイツ"} and "チンイツ" in existing_names:
        return "チンイツ"
    return clean


def _dedupe_preserve_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        clean = str(item).strip()
        if not clean or clean in seen:
            continue
        seen.add(clean)
        result.append(clean)
    return result


def _collect_currently_checked_canonicals(session_state) -> set[str]:
    checked: set[str] = set()
    for k, v in session_state.items():
        if not v:
            continue
        if k.startswith("quick_chk_"):
            raw = k.removeprefix("quick_chk_")
            checked.add(_canonical_yaku_name(raw))
        elif k.startswith("yaku_chk_"):
            parts = k.removeprefix("yaku_chk_").split("_", 1)
            raw = parts[1] if len(parts) == 2 else parts[0]
            checked.add(_canonical_yaku_name(raw))
    return checked


def _build_disabled_canonical_set(
    hand_type: str,
    win_type: str,
    checked_canonicals: set[str],
) -> set[str]:
    disabled: set[str] = set()

    if win_type == "ロン":
        disabled |= {_canonical_yaku_name(n) for n in TSUMO_YAKU_NAMES}
    if hand_type == "鳴き":
        disabled |= {_canonical_yaku_name(n) for n in NAKI_DISABLED_YAKU}

    for group in LOCKED_CONFLICT_GROUPS:
        canon_group = {_canonical_yaku_name(n) for n in group}
        if checked_canonicals & canon_group:
            disabled |= canon_group

    disabled -= checked_canonicals
    return disabled


def _collect_conflict_warnings(selected_keys: set[str]) -> list[str]:
    canon_selected = {_canonical_yaku_name(k) for k in selected_keys if k}
    warnings: list[str] = []

    for left, right, msg in SOFT_CONFLICT_PAIRS:
        left_c = {_canonical_yaku_name(x) for x in left}
        right_c = {_canonical_yaku_name(x) for x in right}
        if (canon_selected & left_c) and (canon_selected & right_c):
            warnings.append(msg)

    if "国士無双" in canon_selected and len(canon_selected - {"国士無双", "ドラ"}) > 0:
        warnings.append("国士無双と通常役が同時選択されています")

    return warnings


def _is_disabled_for_selection(
    raw_name: str,
    norm_name: str,
    hand_type: str,
    win_type: str,
    disabled_canonicals: set[str] | None = None,
) -> bool:
    names = {str(raw_name).strip(), str(norm_name).strip()}
    if win_type == "ロン" and (names & TSUMO_YAKU_NAMES):
        return True
    if hand_type == "鳴き" and (names & NAKI_DISABLED_YAKU):
        return True
    if disabled_canonicals:
        canon_names = {_canonical_yaku_name(n) for n in names}
        if canon_names & disabled_canonicals:
            return True
    return False


def _fallback_score_summary(han: int, fu: int, win_type: str, hand_type: str) -> str:
    h = max(1, int(han))
    f_raw = max(20, int(fu))
    is_tsumo = str(win_type) == "ツモ"
    is_menzen = str(hand_type) == "門前"

    if f_raw == 20 and h < 2:
        return "20符は2翻以上"
    if f_raw == 20 and h == 2 and not (is_tsumo and is_menzen):
        return "20符2翻は門前ツモのみ"
    if f_raw == 25 and h < 2:
        return "25符は2翻以上"

    def _up100(x: float) -> int:
        return int(math.ceil(x / 100.0) * 100)

    if h >= 13:
        ko_ron, ko_tk, ko_to, oya_ron, oya_ta = 32000, 8000, 16000, 48000, 16000
    elif h >= 11:
        ko_ron, ko_tk, ko_to, oya_ron, oya_ta = 24000, 6000, 12000, 36000, 12000
    elif h >= 8:
        ko_ron, ko_tk, ko_to, oya_ron, oya_ta = 16000, 4000, 8000, 24000, 8000
    elif h >= 6:
        ko_ron, ko_tk, ko_to, oya_ron, oya_ta = 12000, 3000, 6000, 18000, 6000
    elif h == 5:
        ko_ron, ko_tk, ko_to, oya_ron, oya_ta = 8000, 2000, 4000, 12000, 4000
    else:
        eff_fu = 25 if f_raw == 25 else int(math.ceil(f_raw / 10.0) * 10)
        base = eff_fu * (2 ** (h + 2))
        if base >= 2000:
            ko_ron, ko_tk, ko_to, oya_ron, oya_ta = 8000, 2000, 4000, 12000, 4000
        else:
            ko_ron = _up100(base * 4)
            ko_tk = _up100(base)
            ko_to = _up100(base * 2)
            oya_ron = _up100(base * 6)
            oya_ta = _up100(base * 2)

    if is_tsumo:
        return f"子 {ko_tk}/{ko_to} ｜ 親 {oya_ta}オール"
    return f"子 {ko_ron} ｜ 親 {oya_ron}"


def _resolve_target_fu_preset(
    selected: dict[str, int],
    win_type: str,
    hand_type: str,
    available_presets: list[str],
) -> str:
    has_chitoitsu = any(k in CHITOITSU_NAMES for k in selected.keys())
    has_pinfu = "ピンフ" in selected

    if has_chitoitsu and "25" in available_presets:
        return "25"

    if hand_type == "鳴き":
        desired = "30"
    elif has_pinfu and win_type == "ツモ":
        desired = "20"
    elif has_pinfu and win_type == "ロン":
        desired = "30"
    elif win_type == "ツモ":
        desired = "30"
    else:
        desired = "40"

    if desired in available_presets:
        return desired
    for fallback in ("30", "40", "20", "50"):
        if fallback in available_presets:
            return fallback
    return available_presets[0] if available_presets else "30"


def _render_yaku_checkbox(
    target_col,
    name: str,
    hand_type: str,
    win_type: str,
    special_yaku,
    selected: dict[str, int],
    key_prefix: str = "quick",
    disabled_canonicals: set[str] | None = None,
):
    chk_key = f"{key_prefix}_chk_{name}"
    cnt_key = f"{key_prefix}_cnt_{name}"
    is_disabled = _is_disabled_for_selection(
        name, name, hand_type, win_type, disabled_canonicals=disabled_canonicals
    )
    checked = target_col.checkbox(
        name,
        key=chk_key,
        disabled=is_disabled,
    )
    if checked and not is_disabled:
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


def _clear_table_selection_state(session_state) -> None:
    session_state.pop("win_table_name_sticky", None)
    session_state.pop("win_just_saved_keep_table", None)
    for k in list(session_state.keys()):
        if k.startswith("win_table_select_"):
            session_state.pop(k, None)


def _on_win_session_change(label_to_sid: dict[str, object]) -> None:
    picked_label = st.session_state.get("win_session_select")
    new_sid = label_to_sid.get(picked_label)
    old_sid = st.session_state.get("win_session_id_sticky")

    st.session_state["win_session_id_sticky"] = new_sid
    st.session_state["win_session_keep_unselected"] = new_sid is None

    if str(old_sid) != str(new_sid):
        _clear_table_selection_state(st.session_state)
        st.session_state["win_player_seg"] = None
        st.session_state.pop("win_loser_seg", None)
        st.session_state.pop("win_last_candidate_sig", None)


def _reset_win_form_below_winner(session_state) -> None:
    """和了保存後に、対局日・卓を残して「和了者」以下の入力状態だけをリセットする。"""
    static_keys = [
        "win_player_seg",
        "win_type_ctrl",
        "hand_type_ctrl",
        "win_loser_seg",
        "win_fu_preset",
        "win_fu_rule_sig",
        "win_fu_custom",
        "dora_choice_ドラ",
        "dora_custom_ドラ",
        "yakuhai_choice_quick",
        "yakuhai_custom_quick",
        "win_manual_yaku_name",
        "win_manual_yaku_han",
        "pending_win",
        "editing_win_id",
    ]
    for k in static_keys:
        session_state.pop(k, None)

    dynamic_prefixes = (
        "quick_chk_",
        "quick_cnt_",
        "yaku_chk_",
        "yaku_cnt_",
    )
    for k in list(session_state.keys()):
        if k.startswith(dynamic_prefixes):
            session_state.pop(k, None)

    session_state["win_player_seg"] = None
    session_state["win_type_ctrl"] = "ツモ"
    session_state["hand_type_ctrl"] = "門前"
    session_state["dora_choice_ドラ"] = "0"
    session_state["yakuhai_choice_quick"] = "0"
    session_state["win_manual_yaku_han"] = 1


def _load_win_into_form_for_edit(
    w: dict,
    yaku_df: pd.DataFrame,
    all_yaku_names: set[str],
    special_yaku,
    fu_presets: list[str],
    primary_players: list[str],
) -> None:
    """履歴の1件をフォームの session_state に復元し、上書き編集モードにする。"""
    _reset_win_form_below_winner(st.session_state)

    win_id = str(w.get("win_id", "")).strip()
    st.session_state["editing_win_id"] = win_id or None

    w_sid = w.get("session_id")
    if w_sid is not None and str(w_sid).strip() != "":
        try:
            parsed_sid = int(float(str(w_sid).strip()))
        except Exception:
            parsed_sid = str(w_sid).strip()
        if str(st.session_state.get("win_session_id_sticky")) != str(parsed_sid):
            _clear_table_selection_state(st.session_state)
        st.session_state["win_session_id_sticky"] = parsed_sid
        st.session_state["win_session_keep_unselected"] = False
        st.session_state.pop("win_session_select", None)

    player = str(w.get("player", "")).strip()
    if player:
        st.session_state["win_player_seg"] = player

    win_type = str(w.get("win_type", "ツモ") or "ツモ").strip()
    hand_type = str(w.get("hand_type", "門前") or "門前").strip()
    st.session_state["win_type_ctrl"] = win_type if win_type in {"ツモ", "ロン"} else "ツモ"
    st.session_state["hand_type_ctrl"] = hand_type if hand_type in {"門前", "鳴き"} else "門前"

    loser = str(w.get("loser", "") or "").strip()
    if win_type == "ロン" and loser:
        st.session_state["win_loser_seg"] = loser

    fu_raw = w.get("fu")
    if fu_raw is not None and str(fu_raw).strip() != "":
        try:
            fu_int = int(float(str(fu_raw).strip()))
            fu_str = str(fu_int)
            presets = [str(p).strip() for p in fu_presets] + ["25"]
            if fu_str in presets:
                st.session_state["win_fu_preset"] = fu_str
            else:
                st.session_state["win_fu_preset"] = "その他"
                st.session_state["win_fu_custom"] = fu_int
        except Exception:
            pass

    cat_lookup: dict[str, str] = {}
    if yaku_df is not None and not yaku_df.empty and "役名" in yaku_df.columns:
        for _, row in yaku_df.iterrows():
            yn = str(row.get("役名", "")).strip()
            cat = str(row.get("カテゴリ", "")).strip() if "カテゴリ" in row.index else ""
            if yn:
                cat_lookup[yn] = cat
                norm_yn = _normalize_yaku_display_name(yn, all_yaku_names)
                if norm_yn:
                    cat_lookup.setdefault(norm_yn, cat)

    quick_candidates = (
        set(HAN1_TOP_ORDER)
        | set(HAN1_BOTTOM_ORDER)
        | set(HAN2_PRIORITY_ORDER)
        | set(HAN3_PLUS_PRIORITY_ORDER)
    )

    dora_total = 0
    yakuhai_total = 0
    manual_applied = False

    for raw_yn, raw_cnt in (w.get("yaku_list") or []):
        yn = _normalize_yaku_display_name(str(raw_yn).strip(), all_yaku_names)
        if not yn:
            continue
        try:
            cnt = max(1, int(float(str(raw_cnt).strip())))
        except Exception:
            cnt = 1

        if yn == "ドラ":
            dora_total += cnt
            continue
        if yn == "役牌":
            yakuhai_total += cnt
            continue

        if yn in quick_candidates or yn in all_yaku_names:
            cat_name = cat_lookup.get(yn, "")
            if cat_name and cat_name not in COLLAPSED_CATEGORIES and yn not in quick_candidates:
                st.session_state[f"yaku_chk_{cat_name}_{yn}"] = True
                if yn in special_yaku:
                    st.session_state[f"yaku_cnt_{cat_name}_{yn}"] = cnt
            else:
                st.session_state[f"quick_chk_{yn}"] = True
                if yn in special_yaku:
                    st.session_state[f"quick_cnt_{yn}"] = cnt
        elif not manual_applied:
            st.session_state["win_manual_yaku_name"] = yn
            st.session_state["win_manual_yaku_han"] = cnt
            manual_applied = True

    if dora_total > 0:
        if dora_total >= 6:
            st.session_state["dora_choice_ドラ"] = "6〜"
            st.session_state["dora_custom_ドラ"] = dora_total
        else:
            st.session_state["dora_choice_ドラ"] = str(dora_total)

    if yakuhai_total > 0:
        if yakuhai_total >= 4:
            st.session_state["yakuhai_choice_quick"] = "4〜"
            st.session_state["yakuhai_custom_quick"] = yakuhai_total
        else:
            st.session_state["yakuhai_choice_quick"] = str(yakuhai_total)

    st.session_state["win_skip_candidate_reset_once"] = True
    st.session_state["scroll_top_requested"] = True


def _save_win_with_optional_overwrite(
    save_win_fn,
    player,
    selected_dict,
    win_type,
    loser,
    session_id,
    hand_type,
    fu,
    han,
    book_target,
    overwrite_win_id=None,
):
    sig = inspect.signature(save_win_fn)
    if "overwrite_win_id" in sig.parameters:
        return save_win_fn(
            player,
            selected_dict,
            win_type=win_type,
            loser=loser,
            session_id=session_id,
            hand_type=hand_type,
            fu=fu,
            han=han,
            book_target=book_target,
            overwrite_win_id=overwrite_win_id,
        )
    if overwrite_win_id:
        from db_gsheet import delete_win as _db_delete_win
        _db_delete_win(overwrite_win_id, book_target=book_target)
    return save_win_fn(
        player,
        selected_dict,
        win_type=win_type,
        loser=loser,
        session_id=session_id,
        hand_type=hand_type,
        fu=fu,
        han=han,
        book_target=book_target,
    )


def render_win_page(ctx: dict):
    active_book = ctx["active_book"]
    sessions = ctx["sessions"]
    default_session_label = ctx["default_session_label"]
    all_data = ctx["all_data"]
    yaku_df = ctx["yaku_df"]
    special_yaku = ctx["special_yaku"]
    fu_presets = ctx["fu_presets"]
    calc_auto_han_from_master = ctx["calc_auto_han_from_master"]
    calc_score_summary_fn = ctx.get("calculate_mahjong_score_summary")
    run_with_retry = ctx.get("run_with_retry")
    enqueue_failed_write = ctx.get("enqueue_failed_write")
    delete_win = ctx["delete_win"]
    parse_players = ctx["parse_players"]
    parse_session_players = ctx["parse_session_players"]
    parse_recent_wins = ctx["parse_recent_wins"]
    clear_all_caches = ctx["clear_all_caches"]
    set_flash = ctx["set_flash"]
    get_table_assignments_fn = ctx.get("get_session_table_assignments")

    save_win_fn = ctx.get("save_win")
    if not callable(save_win_fn):
        from db_gsheet import save_win as save_win_fn

    dora_names = ["ドラ"]

    st.markdown(
        """
        <style>
        .block-container {
            padding-top: 0.45rem !important;
            padding-bottom: 11.5rem !important;
            padding-left: 0.45rem !important;
            padding-right: 0.45rem !important;
            max-width: 100% !important;
        }
        div[data-testid="stVerticalBlock"] > div {
            gap: 0.08rem !important;
        }
        div[data-testid="stHorizontalBlock"] {
            display: flex !important;
            flex-direction: row !important;
            flex-wrap: nowrap !important;
            align-items: stretch !important;
            gap: 0.35rem !important;
        }
        div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"] {
            flex: 1 1 0 !important;
            min-width: 0 !important;
            width: auto !important;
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
        div[data-testid="stCheckbox"] input:disabled + div,
        div[data-testid="stCheckbox"] label:has(input:disabled) {
            opacity: 0.38 !important;
            color: #9ca3af !important;
            cursor: not-allowed !important;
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
        div[data-testid="stSegmentedControl"] button:disabled {
            opacity: 0.38 !important;
            background-color: #e5e7eb !important;
            color: #6b7280 !important;
            cursor: not-allowed !important;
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
        div[data-testid="stElementContainer"]:has(#sticky-win-submit-anchor) {
            position: fixed !important;
            left: 0 !important;
            right: 0 !important;
            bottom: 3.6rem !important;
            z-index: 999 !important;
            background-color: #ffffff !important;
            padding: 0.35rem 0.65rem 0.35rem 0.65rem !important;
            height: auto !important;
            min-height: 2.5rem !important;
            max-height: none !important;
            overflow: visible !important;
            border-top: 1px solid rgba(49, 51, 63, 0.25);
            box-shadow: 0 -4px 12px rgba(0, 0, 0, 0.08);
        }
        div[data-testid="stElementContainer"]:has(#sticky-win-submit-anchor) > div,
        div[data-testid="stElementContainer"]:has(#sticky-win-submit-anchor) [data-testid="stMarkdownContainer"] {
            background-color: #ffffff !important;
            height: auto !important;
            min-height: 2.1rem !important;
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
            padding: 0.2rem 0.65rem calc(0.35rem + env(safe-area-inset-bottom)) 0.65rem !important;
        }
        .win-live-mini-bar {
            display: block !important;
            font-size: 0.72rem !important;
            line-height: 1.3 !important;
            height: auto !important;
            min-height: 2.0rem !important;
            max-height: none !important;
            color: #111827 !important;
            background-color: #ffffff !important;
            white-space: normal !important;
            overflow-wrap: anywhere !important;
            word-break: break-word !important;
            overflow: visible !important;
        }
        .win-live-notice-line {
            display: block !important;
            margin-bottom: 0.18rem !important;
            padding: 0.12rem 0.35rem !important;
            border-radius: 0.25rem !important;
            background-color: #ecfdf5 !important;
            color: #065f46 !important;
            font-size: 0.72rem !important;
            font-weight: 700 !important;
            border-left: 3px solid #10b981 !important;
        }
        .win-live-score-line {
            display: block !important;
            margin-top: 0.12rem !important;
            font-size: 0.8rem !important;
            font-weight: 700 !important;
            color: #0f172a !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    if st.session_state.pop("win_reset_requested", False):
        _reset_win_form_below_winner(st.session_state)
        st.session_state["win_skip_candidate_reset_once"] = True

    editing_win_id = st.session_state.get("editing_win_id")

    st.subheader("和了登録" + (f"（修正中 ID:{editing_win_id}）" if editing_win_id else ""))
    if editing_win_id:
        c_ed_msg, c_ed_cancel = st.columns([3.5, 1.2])
        with c_ed_msg:
            st.warning(f"履歴 ID:{editing_win_id} を修正中です。変更して「和了を上書き保存」を押すと上書きされます。")
        with c_ed_cancel:
            if st.button("修正キャンセル", key="cancel_edit_win_btn", width="stretch"):
                _reset_win_form_below_winner(st.session_state)
                st.session_state["win_skip_candidate_reset_once"] = True
                st.rerun()

    render_latest_data_sync_bar(ctx, "win_page")

    all_players = parse_players(all_data)
    if not all_players:
        st.warning("先に雀士を登録してください")
        st.stop()

    session_id = None
    session_players = []
    if sessions:
        session_options = {UNLINKED_SESSION_LABEL: None} | {
            f"{d} (ID:{sid})": sid for sid, d in sessions
        }
        labels = list(session_options.keys())
        sid_to_label = {
            str(sid): lbl for lbl, sid in session_options.items() if sid is not None
        }

        if "win_session_id_sticky" not in st.session_state:
            if "win_session_select" in st.session_state:
                st.session_state["win_session_id_sticky"] = session_options.get(
                    st.session_state["win_session_select"]
                )
            elif default_session_label in session_options:
                st.session_state["win_session_id_sticky"] = session_options[
                    default_session_label
                ]
            else:
                st.session_state["win_session_id_sticky"] = None

        sticky_sid = st.session_state.get("win_session_id_sticky")
        if sticky_sid is not None and str(sticky_sid) in sid_to_label:
            desired_ses_label = sid_to_label[str(sticky_sid)]
        elif st.session_state.get("win_session_keep_unselected"):
            desired_ses_label = UNLINKED_SESSION_LABEL
        elif st.session_state.get("win_session_select") in labels:
            desired_ses_label = st.session_state["win_session_select"]
        else:
            desired_ses_label = UNLINKED_SESSION_LABEL

        st.session_state["win_session_select"] = desired_ses_label

        selected_ses_label = st.selectbox(
            "対局日",
            labels,
            label_visibility="collapsed",
            key="win_session_select",
            on_change=_on_win_session_change,
            args=(session_options,),
        )
        session_id = session_options[selected_ses_label]
        st.session_state["win_session_id_sticky"] = session_id
        st.session_state["win_session_keep_unselected"] = session_id is None

        if session_id is not None:
            session_players = parse_session_players(all_data, session_id)
        else:
            st.caption(
                "対局日なしで保存され、個人の通算和了・役データとして記録されます。"
            )

    table_assignments = (
        get_table_assignments_fn(all_data, session_id)
        if (session_id is not None and callable(get_table_assignments_fn))
        else {}
    )

    selected_win_table: str | None = None
    assigned_table_players: list[str] = []
    if table_assignments:
        t_names = list(table_assignments.keys())
        win_table_options = [UNSELECTED_TABLE_LABEL] + t_names
        table_key = f"win_table_select_{session_id}"
        sticky_table = st.session_state.get("win_table_name_sticky")

        if table_key not in st.session_state and sticky_table in t_names:
            st.session_state[table_key] = sticky_table
        elif (
            st.session_state.get(table_key) in (None, UNSELECTED_TABLE_LABEL)
            and sticky_table in t_names
            and st.session_state.get("win_just_saved_keep_table")
        ):
            st.session_state[table_key] = sticky_table

        picked_win_table = st.selectbox(
            "卓を選択（A卓・B卓…）",
            win_table_options,
            key=table_key,
        )
        if picked_win_table and picked_win_table != UNSELECTED_TABLE_LABEL:
            st.session_state["win_table_name_sticky"] = picked_win_table
        else:
            st.session_state.pop("win_table_name_sticky", None)

        st.session_state.pop("win_just_saved_keep_table", None)

        if not picked_win_table or picked_win_table == UNSELECTED_TABLE_LABEL:
            st.caption(
                "現在、卓は未選択状態です。「A卓」「B卓」などから和了があった卓を選択してください。"
            )
            st.stop()
        selected_win_table = picked_win_table
        assigned_table_players = [
            p
            for p in table_assignments.get(selected_win_table, [])
            if p in all_players
        ]

    table_players: list[str] = []
    if assigned_table_players:
        table_players = assigned_table_players[:4]
    elif session_id is not None:
        raw_table = st.session_state.get(f"table_players_{session_id}", [])
        if isinstance(raw_table, (list, tuple)) and len(raw_table) == 4:
            if session_players:
                table_players = [p for p in raw_table if p in session_players]
            else:
                table_players = [p for p in raw_table if p in all_players]
            if len(table_players) != 4:
                table_players = []

    primary_players = (
        table_players
        if table_players
        else (
            session_players
            if (session_id is not None and session_players)
            else all_players
        )
    )
    ctx["default_win_player"] = primary_players[0]

    candidate_sig = (session_id, selected_win_table, tuple(primary_players))
    if st.session_state.pop("win_skip_candidate_reset_once", False):
        st.session_state["win_last_candidate_sig"] = candidate_sig
    elif st.session_state.get("win_last_candidate_sig") != candidate_sig:
        st.session_state["win_last_candidate_sig"] = candidate_sig
        if st.session_state.get("win_player_seg") not in primary_players:
            st.session_state["win_player_seg"] = None

    if "win_player_seg" not in st.session_state:
        st.session_state["win_player_seg"] = None

    st.caption("和了者")
    picked_primary = st.segmented_control(
        "和了者",
        primary_players,
        default=None,
        label_visibility="collapsed",
        key="win_player_seg",
    )
    player: str | None = picked_primary

    if not player:
        st.caption("▲ 和了者を選択してください（未選択）")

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

    if win_type == "ロン":
        for t_name in TSUMO_YAKU_NAMES:
            st.session_state[f"quick_chk_{t_name}"] = False
        for k in list(st.session_state.keys()):
            if k.startswith("yaku_chk_") and any(
                t_name in k for t_name in TSUMO_YAKU_NAMES
            ):
                st.session_state[k] = False

    is_tsumo = win_type == "ツモ"
    st.caption("放銃者（ツモ時は選択不可）" if is_tsumo else "放銃者")
    loser_primary = [p for p in primary_players if p != player]
    loser: str | None = None

    if loser_primary:
        if st.session_state.get("win_loser_seg") not in loser_primary:
            st.session_state["win_loser_seg"] = loser_primary[0]
        picked_loser = st.segmented_control(
            "放銃者",
            loser_primary,
            default=loser_primary[0],
            disabled=is_tsumo,
            label_visibility="collapsed",
            key="win_loser_seg",
        )
        if not is_tsumo:
            loser = picked_loser or loser_primary[0]

    has_chitoitsu = bool(
        st.session_state.get("quick_chk_七対子")
        or st.session_state.get("quick_chk_チートイツ")
        or any(
            k.startswith("yaku_chk_")
            and ("七対子" in k or "チートイツ" in k)
            and st.session_state.get(k)
            for k in st.session_state
        )
    )
    has_pinfu = bool(
        hand_type != "鳴き"
        and (
            st.session_state.get("quick_chk_ピンフ")
            or st.session_state.get("quick_chk_平和")
            or any(
                k.startswith("yaku_chk_")
                and ("ピンフ" in k or "平和" in k)
                and st.session_state.get(k)
                for k in st.session_state
            )
        )
    )
    probe_selected = {}
    if has_chitoitsu:
        probe_selected["七対子"] = 1
    if has_pinfu:
        probe_selected["ピンフ"] = 1

    display_fu_presets: list[str] = []
    for p in fu_presets:
        p_str = str(p).strip()
        if p_str not in display_fu_presets:
            display_fu_presets.append(p_str)
    if "25" not in display_fu_presets:
        if "30" in display_fu_presets:
            display_fu_presets.insert(display_fu_presets.index("30"), "25")
        else:
            display_fu_presets.append("25")

    selectable_fu_presets = [
        p for p in display_fu_presets if (has_chitoitsu or str(p).strip() != "25")
    ]
    if not selectable_fu_presets:
        selectable_fu_presets = list(display_fu_presets)

    auto_fu_target = _resolve_target_fu_preset(
        selected=probe_selected,
        win_type=win_type,
        hand_type=hand_type,
        available_presets=selectable_fu_presets,
    )
    rule_sig = (win_type, hand_type, has_chitoitsu, has_pinfu)
    prev_rule_sig = st.session_state.get("win_fu_rule_sig")
    cur_fu_state = st.session_state.get("win_fu_preset")

    if prev_rule_sig != rule_sig:
        st.session_state["win_fu_rule_sig"] = rule_sig
        if cur_fu_state != "その他":
            st.session_state["win_fu_preset"] = auto_fu_target
    elif (
        not has_chitoitsu
        and cur_fu_state is not None
        and str(cur_fu_state).strip() == "25"
    ):
        st.session_state["win_fu_preset"] = auto_fu_target

    fu_note = "" if has_chitoitsu else "（25符は七対子のみ）"
    st.caption(f"符（自動判定：{auto_fu_target}符）{fu_note}")
    fu_choice = st.segmented_control(
        "符",
        display_fu_presets,
        default=auto_fu_target,
        disabled=False,
        label_visibility="collapsed",
        key="win_fu_preset",
    )
    if not fu_choice or (
        not has_chitoitsu and str(fu_choice).strip() == "25"
    ):
        fu_choice = auto_fu_target
        if st.session_state.get("win_fu_preset") != auto_fu_target:
            st.session_state["win_fu_preset"] = auto_fu_target

    if fu_choice == "その他":
        fu_val = int(
            st.number_input(
                "符（手入力）",
                min_value=20,
                max_value=200,
                value=60,
                step=10,
                key="win_fu_custom",
            )
        )
    else:
        fu_val = int(fu_choice)

    st.divider()

    selected: dict[str, int] = {}

    dora_quick_options = ["0", "1", "2", "3", "4", "5", "6〜"]
    st.caption("ドラ")
    choice_key = "dora_choice_ドラ"
    custom_key = "dora_custom_ドラ"
    d_choice = st.segmented_control(
        "ドラ",
        dora_quick_options,
        default="0",
        label_visibility="collapsed",
        key=choice_key,
    )
    if not d_choice:
        d_choice = "0"

    if d_choice == "6〜":
        d_cnt = int(
            st.number_input(
                "ドラ枚数",
                min_value=6,
                max_value=24,
                value=6,
                step=1,
                label_visibility="collapsed",
                key=custom_key,
            )
        )
    else:
        d_cnt = int(d_choice)

    if d_cnt > 0:
        selected["ドラ"] = d_cnt

    yakuhai_options = ["0", "1", "2", "3", "4〜"]
    st.caption("役牌")
    yh_choice = st.segmented_control(
        "役牌",
        yakuhai_options,
        default="0",
        label_visibility="collapsed",
        key="yakuhai_choice_quick",
    )
    if not yh_choice:
        yh_choice = "0"
    if yh_choice == "4〜":
        yh_cnt = int(
            st.number_input(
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
        selected["役牌"] = yh_cnt

    all_yaku_names = (
        set(yaku_df["役名"].dropna().astype(str).str.strip().tolist())
        if yaku_df is not None and not yaku_df.empty and "役名" in yaku_df.columns
        else set()
    )

    collapsed_yaku_names: set[str] = set()
    if (
        yaku_df is not None
        and not yaku_df.empty
        and "カテゴリ" in yaku_df.columns
        and "役名" in yaku_df.columns
    ):
        for _, row in yaku_df.iterrows():
            cat_str = str(row.get("カテゴリ", "")).strip()
            raw_y = str(row.get("役名", "")).strip()
            if cat_str in COLLAPSED_CATEGORIES and raw_y:
                collapsed_yaku_names.add(raw_y)
                collapsed_yaku_names.add(
                    _normalize_yaku_display_name(raw_y, all_yaku_names)
                )

    checked_canonicals = _collect_currently_checked_canonicals(st.session_state)
    disabled_canonicals = _build_disabled_canonical_set(
        hand_type=hand_type,
        win_type=win_type,
        checked_canonicals=checked_canonicals,
    )

    han1_top_items: list[str] = []
    han1_extra_items: list[str] = []
    han1_bottom_items: list[str] = []
    han2_col_items: list[str] = []
    han3_plus_col_items: list[str] = []

    for p_name in HAN1_TOP_ORDER:
        p_clean = _normalize_yaku_display_name(p_name, all_yaku_names)
        if (
            p_clean in all_yaku_names
            and p_clean not in DORA_ALIAS_NAMES
            and p_clean not in YAKUHAI_NAMES
            and p_clean not in EXCLUDED_SINGLE_HONORS
            and p_clean not in collapsed_yaku_names
        ):
            han1_top_items.append(p_clean)

    for p_name in HAN1_BOTTOM_ORDER:
        p_clean = _normalize_yaku_display_name(p_name, all_yaku_names)
        if (
            p_clean in all_yaku_names
            and p_clean not in DORA_ALIAS_NAMES
            and p_clean not in YAKUHAI_NAMES
            and p_clean not in EXCLUDED_SINGLE_HONORS
            and p_clean not in collapsed_yaku_names
        ):
            han1_bottom_items.append(p_clean)

    for p_name in HAN2_PRIORITY_ORDER:
        p_clean = _normalize_yaku_display_name(p_name, all_yaku_names)
        if (
            p_clean in all_yaku_names
            and p_clean not in DORA_ALIAS_NAMES
            and p_clean not in YAKUHAI_NAMES
            and p_clean not in EXCLUDED_SINGLE_HONORS
            and p_clean not in collapsed_yaku_names
        ):
            han2_col_items.append(p_clean)

    for p_name in HAN3_PLUS_PRIORITY_ORDER:
        p_clean = _normalize_yaku_display_name(p_name, all_yaku_names)
        if (
            p_clean in all_yaku_names
            and p_clean not in DORA_ALIAS_NAMES
            and p_clean not in YAKUHAI_NAMES
            and p_clean not in EXCLUDED_SINGLE_HONORS
            and p_clean not in collapsed_yaku_names
        ):
            han3_plus_col_items.append(p_clean)

    pinned_set = (
        set(han1_top_items)
        | set(han1_bottom_items)
        | set(han2_col_items)
        | set(han3_plus_col_items)
        | {
            _normalize_yaku_display_name(x, all_yaku_names)
            for x in PINNED_LAYOUT_YAKU
        }
    )

    if yaku_df is not None and not yaku_df.empty and "役名" in yaku_df.columns:
        for _, row in yaku_df.iterrows():
            raw_y = str(row.get("役名", "")).strip()
            cat_str = (
                str(row.get("カテゴリ", "")).strip()
                if "カテゴリ" in row.index
                else ""
            )
            if (
                not raw_y
                or cat_str in COLLAPSED_CATEGORIES
                or raw_y in collapsed_yaku_names
                or raw_y in EXCLUDED_SINGLE_HONORS
                or raw_y in DORA_ALIAS_NAMES
                or raw_y in YAKUHAI_NAMES
            ):
                continue
            y_name = _normalize_yaku_display_name(raw_y, all_yaku_names)
            if (
                not y_name
                or y_name in collapsed_yaku_names
                or y_name in DORA_ALIAS_NAMES
                or y_name in YAKUHAI_NAMES
                or y_name in EXCLUDED_SINGLE_HONORS
                or y_name in pinned_set
            ):
                continue

            h_val_row = _extract_row_han(row, hand_type)
            if h_val_row is not None and h_val_row >= 3:
                han3_plus_col_items.append(y_name)
            elif h_val_row == 2:
                han2_col_items.append(y_name)
            else:
                han1_extra_items.append(y_name)
            pinned_set.add(y_name)

    han1_col_items = _dedupe_preserve_order(
        han1_top_items + han1_extra_items + han1_bottom_items
    )
    han2_col_items = _dedupe_preserve_order(han2_col_items)
    han3_plus_col_items = _dedupe_preserve_order(han3_plus_col_items)

    col1, col2, col3 = st.columns(3)
    with col1:
        st.caption("1ハン")
        for name in han1_col_items:
            _render_yaku_checkbox(
                target_col=col1,
                name=name,
                hand_type=hand_type,
                win_type=win_type,
                special_yaku=special_yaku,
                selected=selected,
                key_prefix="quick",
                disabled_canonicals=disabled_canonicals,
            )
    with col2:
        st.caption("2ハン")
        for name in han2_col_items:
            _render_yaku_checkbox(
                target_col=col2,
                name=name,
                hand_type=hand_type,
                win_type=win_type,
                special_yaku=special_yaku,
                selected=selected,
                key_prefix="quick",
                disabled_canonicals=disabled_canonicals,
            )
    with col3:
        st.caption("3ハン以上")
        for name in han3_plus_col_items:
            _render_yaku_checkbox(
                target_col=col3,
                name=name,
                hand_type=hand_type,
                win_type=win_type,
                special_yaku=special_yaku,
                selected=selected,
                key_prefix="quick",
                disabled_canonicals=disabled_canonicals,
            )

    consolidated_names = han1_col_items + han2_col_items + han3_plus_col_items

    if (
        yaku_df is not None
        and not yaku_df.empty
        and "カテゴリ" in yaku_df.columns
    ):
        categories = list(yaku_df["カテゴリ"].dropna().unique())
        excluded_from_cat = (
            set(consolidated_names)
            | DORA_ALIAS_NAMES
            | YAKUHAI_NAMES
            | EXCLUDED_SINGLE_HONORS
            | {"平和", "イーペーコー", "混一色", "清一色"}
        )

        for category in categories:
            cat_name = str(category).strip()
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

            with st.expander(f"{cat_name}（{len(target)}）", expanded=False):
                cat_cols = st.columns(3)
                rendered_in_cat: set[str] = set()
                for i, (_, row) in enumerate(target.iterrows()):
                    raw_name = str(row["役名"]).strip()
                    name = _normalize_yaku_display_name(
                        raw_name, all_yaku_names
                    )
                    if (
                        not name
                        or name in EXCLUDED_SINGLE_HONORS
                        or name in DORA_ALIAS_NAMES
                        or name in YAKUHAI_NAMES
                        or name in selected
                        or name in rendered_in_cat
                    ):
                        continue
                    rendered_in_cat.add(name)
                    target_col = cat_cols[i % 3]
                    chk_key = f"yaku_chk_{cat_name}_{name}"
                    cnt_key = f"yaku_cnt_{cat_name}_{name}"
                    is_disabled = _is_disabled_for_selection(
                        raw_name,
                        name,
                        hand_type,
                        win_type,
                        disabled_canonicals=disabled_canonicals,
                    )
                    checked = target_col.checkbox(
                        name,
                        key=chk_key,
                        disabled=is_disabled,
                    )
                    if checked and not is_disabled:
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
    st.markdown("**手入力**")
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

    base_auto_han = calc_auto_han_from_master(
        yaku_df, selected, hand_type=hand_type
    )
    extra_manual_han = 0

    if manual_yaku_name:
        norm_manual = _normalize_yaku_display_name(
            manual_yaku_name, all_yaku_names
        )
        if _is_disabled_for_selection(
            manual_yaku_name,
            norm_manual,
            hand_type,
            win_type,
            disabled_canonicals=disabled_canonicals,
        ):
            st.caption(f"※ 「{norm_manual}」は現在の条件では選択できません")
        elif norm_manual in selected and norm_manual != "ドラ":
            prev_han_from_master = (
                _extract_row_han(
                    yaku_df[
                        yaku_df["役名"].astype(str).str.strip()
                        == norm_manual
                    ].iloc[0],
                    hand_type,
                )
                if (
                    yaku_df is not None
                    and not yaku_df.empty
                    and "役名" in yaku_df.columns
                    and not yaku_df[
                        yaku_df["役名"].astype(str).str.strip()
                        == norm_manual
                    ].empty
                )
                else 0
            )
            selected[norm_manual] = manual_yaku_han
            extra_manual_han += manual_yaku_han - (prev_han_from_master or 0)
        elif norm_manual == "ドラ":
            selected["ドラ"] = selected.get("ドラ", 0) + manual_yaku_han
            extra_manual_han += manual_yaku_han
        else:
            selected[norm_manual] = manual_yaku_han
            extra_manual_han += manual_yaku_han

    conflict_warnings = _collect_conflict_warnings(set(selected.keys()))
    for w_msg in conflict_warnings:
        st.warning(f"⚠️ {w_msg}")

    has_selected_yaku = bool(selected)
    han_val = max(1, base_auto_han + extra_manual_han)

    if not has_selected_yaku:
        score_text = "ー"
    elif callable(calc_score_summary_fn):
        score_text = calc_score_summary_fn(
            han=han_val,
            fu=fu_val,
            win_type=win_type,
            hand_type=hand_type,
        )
    else:
        score_text = _fallback_score_summary(
            han=han_val,
            fu=fu_val,
            win_type=win_type,
            hand_type=hand_type,
        )

    player_disp = player if player else "未選択"
    table_prefix = f"【{selected_win_table}】" if selected_win_table else ""
    method_label = (
        f"ロン→{loser}" if (win_type == "ロン" and loser) else win_type
    )
    if has_selected_yaku:
        yaku_summary = "、".join(
            f"{k}×{v}" if k in special_yaku else k
            for k, v in selected.items()
        )
        han_fu_label = f"{han_val}翻 {fu_val}符"
    else:
        yaku_summary = "役未選択"
        han_fu_label = "ー翻 ー符"

    edit_prefix = f"[修正中 ID:{editing_win_id}] " if editing_win_id else ""
    meta_line = (
        f"{edit_prefix}{table_prefix}【{player_disp}】{method_label}／{hand_type}｜"
        f"{yaku_summary}（{han_fu_label}）"
    )

    saved_notice = str(st.session_state.get("win_saved_notice") or "").strip()
    notice_html = (
        f'<span class="win-live-notice-line">{html.escape(saved_notice)}</span>'
        if saved_notice
        else ""
    )

    st.markdown(
        f'<div id="sticky-win-submit-anchor" class="win-live-mini-bar">'
        f"{notice_html}"
        f"<span>{html.escape(meta_line)}</span>"
        f'<span class="win-live-score-line">点数：{html.escape(score_text)}</span>'
        f"</div>",
        unsafe_allow_html=True,
    )
    submit_label = "和了を上書き保存" if editing_win_id else "和了を保存"
    if st.button(
        submit_label,
        type="primary",
        width="stretch",
        disabled=bool(st.session_state.get("submitting_win", False)),
    ):
        non_dora_selected = [k for k in selected if k not in dora_names]
        if not player:
            st.error("和了者を選択してください")
        elif not selected:
            st.error("役を選択してください")
        elif not non_dora_selected:
            st.error("ドラ以外の役を1つ以上選択してください")
        elif win_type == "ロン" and not loser:
            st.error("放銃した雀士を選択してください")
        else:
            st.session_state.submitting_win = True
            try:
                if callable(run_with_retry):
                    run_with_retry(
                        _save_win_with_optional_overwrite,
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
                        overwrite_win_id=editing_win_id,
                    )
                else:
                    _save_win_with_optional_overwrite(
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
                        overwrite_win_id=editing_win_id,
                    )

                st.session_state["win_session_id_sticky"] = session_id
                st.session_state["win_session_keep_unselected"] = session_id is None
                if selected_win_table:
                    st.session_state["win_table_name_sticky"] = selected_win_table
                    st.session_state["win_just_saved_keep_table"] = True
                st.session_state["win_reset_requested"] = True
                st.session_state.pending_win = None
                st.session_state["scroll_top_requested"] = True
                try:
                    clear_all_caches()
                except Exception:
                    pass
                saved_msg = (
                    f"{player} の和了（ID:{editing_win_id}）を上書き修正しました！"
                    if editing_win_id
                    else f"{player} の和了をスプレッドシートに記録しました！"
                )
                st.session_state["win_saved_notice"] = saved_msg
                set_flash("success", saved_msg)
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
                            "overwrite_win_id": editing_win_id,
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
    st.subheader("直近の和了履歴（修正・取り消し可）")

    try:
        f_col1, f_col2 = st.columns(2)
        with f_col1:
            hist_player = st.selectbox(
                "履歴絞り込み（雀士）",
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
                    f"{_normalize_yaku_display_name(yn, all_yaku_names)}×{yc}"
                    if _normalize_yaku_display_name(yn, all_yaku_names)
                    in special_yaku
                    else _normalize_yaku_display_name(yn, all_yaku_names)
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

                c1, c2, c3 = st.columns([3.4, 0.9, 0.9])
                with c1:
                    st.write(
                        f"**{w['player']}**（{w['hand_type']}・{method_text}）{fu_han_str} — {y_text}"
                    )
                    st.caption(w["timestamp"])
                with c2:
                    if st.button("修正", key=f"edit_win_{w['win_id']}", width="stretch"):
                        _load_win_into_form_for_edit(
                            w=w,
                            yaku_df=yaku_df,
                            all_yaku_names=all_yaku_names,
                            special_yaku=special_yaku,
                            fu_presets=fu_presets,
                            primary_players=primary_players,
                        )
                        st.rerun()
                with c3:
                    if st.button("取消", key=f"del_win_{w['win_id']}", width="stretch"):
                        delete_win(w["win_id"], book_target=active_book)
                        if str(st.session_state.get("editing_win_id") or "") == str(w["win_id"]):
                            st.session_state.pop("editing_win_id", None)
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