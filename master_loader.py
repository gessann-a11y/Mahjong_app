import streamlit as st
import pandas as pd

@st.cache_data
def load_yaku_master():

    df = pd.read_csv(
        "master/yaku_table.csv",
        encoding="utf-8"
    )

    required = [
        "カテゴリ",
        "役名"
    ]

    for col in required:
        if col not in df.columns:
            raise ValueError(
                f"{col}列がありません"
            )

    return df