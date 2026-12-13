import json
import os
from typing import Any


def _mask_api_key(api_key: str) -> str:
    clean = (api_key or "").strip()
    if not clean:
        return "未設定（空）"
    prefix = clean[:4] if len(clean) >= 4 else clean
    return f"{prefix}...（{len(clean)}文字）"


def _safe_num(val: Any, default: float = 0.0) -> float:
    if val is None or val == "":
        return default
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def _build_rule_based_fallback(
    summary_rows: list[dict[str, Any]],
    reason_notice: str,
    mode: str = "style",
    extra_context: dict[str, Any] | None = None,
) -> str:
    """
    APIキー未設定または外部APIエラー時に表示する集計値ベースの簡易コメント。
    """
    lines = [reason_notice, ""]

    if not summary_rows:
        if extra_context:
            lines.append("集計行はありませんが、追加コンテキスト情報を表示します。")
            lines.append(
                f"```json\n{json.dumps(extra_context, ensure_ascii=False, indent=2, default=str)}\n```"
            )
            return "\n\n".join(lines)
        lines.append(
            "まだ半荘または和了のデータが少ないため、記録が増えると傾向が見えやすくなります。"
        )
        return "\n\n".join(lines)

    if mode == "session_review":
        for row in summary_rows:
            player = str(row.get("プレイヤー", "不明") or "不明")
            games = int(_safe_num(row.get("半荘数", 0), 0.0))
            total_pt = row.get("累計pt", 0)
            avg_rank = _safe_num(row.get("平均順位", 0.0), 0.0)
            first_cnt = int(_safe_num(row.get("1着数", 0), 0.0))
            fourth_cnt = int(_safe_num(row.get("4着数", 0), 0.0))
            pt_str = (
                f"{total_pt:+g}pt"
                if isinstance(total_pt, (int, float))
                else f"{total_pt}pt"
            )
            lines.append(
                f"**{player}**：{pt_str}（{games}半荘・平均順位 {avg_rank:.2f}・1着 {first_cnt}回 / 4着 {fourth_cnt}回）"
            )
        return "\n\n".join(lines)

    for row in summary_rows:
        player = str(row.get("プレイヤー", "不明") or "不明")
        games = int(_safe_num(row.get("半荘数", 0), 0.0))
        wins = int(_safe_num(row.get("和了数", 0), 0.0))
        total_pt = row.get("累計pt", 0)
        first_rate = _safe_num(row.get("1着率(%)", row.get("1着率%", 0.0)), 0.0)
        avg_rank = _safe_num(row.get("平均順位", 0.0), 0.0)
        furo_rate = _safe_num(row.get("鳴き率(%)", row.get("鳴き率%", 0.0)), 0.0)
        tsumo_rate = _safe_num(row.get("ツモ率(%)", row.get("ツモ率%", 0.0)), 0.0)
        avg_dora = _safe_num(row.get("平均ドラ枚数", 0.0), 0.0)

        tags: list[str] = []
        if games == 0 and wins == 0:
            tags.append("記録蓄積中")
        else:
            if wins > 0:
                if furo_rate >= 45.0:
                    tags.append("仕掛け多めの鳴き主体")
                elif furo_rate <= 20.0:
                    tags.append("門前主体・手役/リーチ重視")
                else:
                    tags.append("門前・鳴きバランス型")

                if avg_dora >= 1.2:
                    tags.append("ドラ絡みの高打点志向")
                else:
                    tags.append("手役・速度ベース")

                if tsumo_rate >= 45.0:
                    tags.append("ツモ比率高め")
            else:
                tags.append("記録蓄積中")

        style_label = "／".join(tags)
        pt_str = (
            f"{total_pt:+g}pt"
            if isinstance(total_pt, (int, float))
            else f"{total_pt}pt"
        )
        lines.append(
            f"**{player}**：{style_label}"
            f"（累計 {pt_str}、1着率 {first_rate:.1f}%、平均順位 {avg_rank:.2f}、"
            f"鳴き率 {furo_rate:.1f}%、平均ドラ {avg_dora:.2f}枚）"
        )

    return "\n\n".join(lines)


def _build_prompt(
    summary_rows: list[dict[str, Any]],
    scope_label: str,
    mode: str,
    extra_context: dict[str, Any] | None,
) -> str:
    if mode == "session_review":
        payload = {
            "対象対局日": scope_label,
            "プレイヤー別成績": summary_rows,
            "対局日詳細": extra_context or {},
        }
        return f"""あなたは麻雀の対局振り返り・感想戦アシスタントです。
以下は「{scope_label}」の対局結果と和了・放銃・高打点データです。

データ(JSON):
{json.dumps(payload, ensure_ascii=False, indent=2, default=str)}

感想戦やグループ共有で盛り上がるように、日本語でわかりやすく振り返りレポートを作成してください。
1. **今日のハイライト・勝因まとめ**（誰がどう活躍したか、トップや高打点・飛び/飛ばしなどの見どころ）
2. **プレイヤー別の今日の動き**（成績・順位・ツモ/ロン・鳴き/放銃などから見えたポイント）
3. **次回に向けた一言アドバイス**（2〜3点、明るく前向きに）

※ データが少ない項目は無理に断定せず事実ベースでまとめてください。
"""

    if mode == "pregame_preview":
        payload = {
            "対局スコープ": scope_label,
            "参加メンバー成績": summary_rows,
            "追加コンテキスト": extra_context or {},
        }
        return f"""あなたは麻雀の対局プレビュー・見どころ解説アシスタントです。
以下は「{scope_label}」の参加メンバー成績と対戦相性・流れデータです。

データ(JSON):
{json.dumps(payload, ensure_ascii=False, indent=2, default=str)}

これから始まる対局が盛り上がるように、日本語で簡潔に見どころをまとめてください。
1. **今日の注目ポイント・キーマン**（好調な流れ・高打点傾向・飛び率や相性など）
2. **対戦組み合わせの見どころ**（同卓成績やポイント差から見える注目マッチアップ）
3. **序盤〜終盤のチェックポイント**（2〜3点）

※ データにない数値や事実は推測・捏造せず、提供された値ベースでまとめてください。
"""

    payload = {
        "対象期間": scope_label,
        "集計データ": summary_rows,
        "補足データ": extra_context or {},
    }
    return f"""あなたは麻雀の戦績・データ分析アシスタントです。
以下は「{scope_label}」における各プレイヤーの成績および打ち方指標の集計データです。

集計データ(JSON):
{json.dumps(payload, ensure_ascii=False, indent=2, default=str)}

以下の観点で、日本語でわかりやすく分析コメントを作成してください。
1. **打ち方と勝率・収支の全体傾向**（門前/鳴き・ツモ/ロン・ドラ平均と、1着率・平均順位・累計ptの関係）
2. **プレイヤー別の特徴と強み・課題**（データが登録されているプレイヤーを中心に、具体的な数値を交えてコメント）
3. **今後の対局に向けた注目ポイント**（2〜3点）

※ 和了数が0または半荘数が少ないプレイヤーについては、無理に断定せず「データ蓄積中」と補足してください。
"""


def analyze_play_style_with_ai(
    summary_rows: list[dict[str, Any]],
    scope_label: str = "全期間",
    api_key: str = "",
    model_name: str = "gemini-3.5-flash-lite",
    mode: str = "style",
    extra_context: dict[str, Any] | None = None,
) -> tuple[str, bool]:
    """
    集計データから打ち方・勝率の傾向、対局日の振り返り、または対局前プレビューをGemini APIで分析する。
    戻り値: (表示用Markdown文字列, 本番AI分析が成功したかどうかのbool)
    """
    clean_key = (api_key or os.environ.get("GEMINI_API_KEY", "")).strip()

    if not clean_key:
        notice = (
            "※ `GEMINI_API_KEY` が未設定（空）のため、集計値ベースの簡易コメントを表示しています。\n"
            "> **診断情報:** `st.secrets[\"GEMINI_API_KEY\"]` から値が取得できませんでした。"
            "Secrets の保存状態とアプリの再起動を確認してください。"
        )
        return (
            _build_rule_based_fallback(
                summary_rows, notice, mode=mode, extra_context=extra_context
            ),
            False,
        )

    if not summary_rows and not extra_context:
        notice = (
            f"※ 集計対象（{scope_label}）のデータが空のため、簡易表示になっています。\n"
            f"> **診断情報:** APIキー読み込み OK（{_mask_api_key(clean_key)}）"
        )
        return (
            _build_rule_based_fallback(
                summary_rows, notice, mode=mode, extra_context=extra_context
            ),
            False,
        )

    try:
        from google import genai
    except Exception as import_err:
        notice = (
            "※ `google-genai` ライブラリの読み込みに失敗したため、簡易コメントを表示しています。\n"
            f"> **エラー詳細 (`{type(import_err).__name__}`):** {import_err}"
        )
        return (
            _build_rule_based_fallback(
                summary_rows, notice, mode=mode, extra_context=extra_context
            ),
            False,
        )

    prompt = _build_prompt(
        summary_rows=summary_rows,
        scope_label=scope_label,
        mode=mode,
        extra_context=extra_context,
    )

    candidate_models: list[str] = []
    for m in [model_name, "gemini-3.5-flash-lite", "gemini-2.5-flash"]:
        m_clean = (m or "").strip()
        if m_clean and m_clean not in candidate_models:
            candidate_models.append(m_clean)

    last_err: Exception | None = None
    last_tried_model = candidate_models[0] if candidate_models else model_name

    try:
        client = genai.Client(api_key=clean_key)
        for target_model in candidate_models:
            last_tried_model = target_model
            try:
                response = client.models.generate_content(
                    model=target_model,
                    contents=prompt,
                )
                result_text = (getattr(response, "text", None) or "").strip()
                if not result_text:
                    raise ValueError(
                        "Gemini API から空のレスポンスが返されました。"
                    )
                return result_text, True
            except Exception as model_err:
                last_err = model_err
                err_str = str(model_err)
                if (
                    "NOT_FOUND" in err_str
                    or "404" in err_str
                    or "model" in err_str.lower()
                ):
                    continue
                raise

        if last_err is not None:
            raise last_err
        raise RuntimeError("利用可能なモデルが見つかりませんでした。")

    except Exception as api_err:
        err_detail = str(api_err).strip() or repr(api_err)
        notice = (
            "⚠️ **Gemini API の呼び出しでエラーが発生したため、簡易コメントに切り替えました。**\n"
            f"> - **読み込み済みキー:** `{_mask_api_key(clean_key)}`\n"
            f"> - **使用モデル:** `{last_tried_model}`\n"
            f"> - **エラー種別:** `{type(api_err).__name__}`\n"
            f"> - **エラー内容:** `{err_detail}`"
        )
        return (
            _build_rule_based_fallback(
                summary_rows, notice, mode=mode, extra_context=extra_context
            ),
            False,
        )