import pandas as pd

try:
    from google import genai
except Exception:
    genai = None

DEFAULT_MODEL_NAME = "gemini-2.5-flash"


def _build_rule_based_fallback(summary_rows: list[dict], scope_label: str) -> str:
    """APIキー未設定や呼び出し失敗時でも使える統計ベースの簡易コメント"""
    if not summary_rows:
        return "分析対象となるプレイヤーデータがありません。"

    df = pd.DataFrame(summary_rows)
    lines = [
        f"### 簡易スタイル整理（{scope_label}）",
        "※ `GEMINI_API_KEY` 未設定または外部APIエラーのため、集計値ベースの簡易コメントを表示しています。",
        "",
    ]

    active_df = df[(df["半荘数"] > 0) | (df["和了数"] > 0)]
    if active_df.empty:
        lines.append("まだ半荘または和了のデータが少ないため、記録が増えると傾向が見えやすくなります。")
        return "\n".join(lines)

    for _, row in active_df.iterrows():
        p = row["プレイヤー"]
        furo_rate = float(row.get("鳴き率%", 0.0))
        tsumo_rate = float(row.get("ツモ率%", 0.0))
        avg_dora = float(row.get("平均ドラ枚数", 0.0))
        first_rate = float(row.get("1着率%", 0.0))
        avg_rank = float(row.get("平均順位", 0.0))
        total_pt = int(row.get("累計pt", 0))

        style_tags = []
        if furo_rate >= 45.0:
            style_tags.append("鳴き仕掛け多め・回転重視")
        elif row.get("和了数", 0) > 0:
            style_tags.append("門前主体・手役/リーチ重視")

        if avg_dora >= 1.5:
            style_tags.append("ドラ絡みの打点意識高め")
        elif row.get("和了数", 0) > 0:
            style_tags.append("手役・速度ベース")

        if tsumo_rate >= 55.0 and row.get("和了数", 0) > 0:
            style_tags.append("ツモ比率高め")

        style_desc = "／".join(style_tags) if style_tags else "記録蓄積中"
        lines.append(
            f"- **{p}**：{style_desc}（累計 `{total_pt:+d}pt`、1着率 `{first_rate:.1f}%`、平均順位 `{avg_rank:.2f}`、鳴き率 `{furo_rate:.1f}%`、平均ドラ `{avg_dora:.2f}`枚）"
        )

    return "\n".join(lines)


def analyze_play_style_with_ai(
    summary_rows: list[dict],
    scope_label: str = "全期間",
    api_key: str | None = None,
    model_name: str = DEFAULT_MODEL_NAME,
) -> tuple[str, bool]:
    """
    打ち方指標と成績サマリをもとに、AIで打ち方・勝率の傾向や相関考察を生成する。

    Returns:
        (analysis_markdown, used_ai): 生成テキストと、実際にGemini APIを使ったかどうかの真偽値
    """
    if not summary_rows:
        return "分析対象となるデータがありません。", False

    clean_key = (api_key or "").strip()
    if not clean_key or genai is None:
        return _build_rule_based_fallback(summary_rows, scope_label), False

    summary_table_text = pd.DataFrame(summary_rows).to_string(index=False)

    prompt = f"""
あなたは麻雀の戦績・打ち方分析アシスタントです。
以下の集計データ（集計対象: {scope_label}）をもとに、「打ち方の傾向（門前/鳴き、ツモ/ロン、ドラ・役による打点傾向）」と「勝率・順位・累計ptとの関係（相関・傾向）」を分析してください。

【分析の視点】
- 鳴き率が高いプレイヤー・門前率が高いプレイヤーで、1着率や平均順位、累計ptにどのような違いが出ているか
- 平均ドラ枚数や主な役から見た「高打点狙い／手役・速度重視」の傾向と成績の結びつき
- サンプル数（半荘数・和了数）が少ない場合は、偶然の偏り可能性があることも率直に補足する

【出力構成】
1. **打ち方と勝率・収支の全体傾向**
2. **プレイヤー別の打ち方タイプとポイント・順位への影響**
3. **次の対局での注目ポイント**

【集計データ】
{summary_table_text}
""".strip()

    try:
        client = genai.Client(api_key=clean_key)
        response = client.models.generate_content(
            model=model_name,
            contents=prompt,
        )
        text = (response.text or "").strip()
        if not text:
            return _build_rule_based_fallback(summary_rows, scope_label), False
        return text, True
    except Exception as e:
        fallback_text = _build_rule_based_fallback(summary_rows, scope_label)
        return (
            f"{fallback_text}\n\n> ⚠️ AI分析の呼び出し中にエラーが発生したため簡易表示に切り替えました: `{e}`",
            False,
        )