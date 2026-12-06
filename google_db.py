import streamlit as st
import gspread
from oauth2client.service_account import ServiceAccountCredentials

scope = [
    "https://spreadsheets.google.com/feeds",
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive"
]

# google_key.json の代わりに Streamlit の Secrets から読み込む
creds_dict = dict(st.secrets["gcp_service_account"])
creds = ServiceAccountCredentials.from_json_keyfile_dict(creds_dict, scope)

client = gspread.authorize(creds)

sheet = client.open("麻雀戦績DB")

players_sheet = sheet.worksheet("players")

# 動作確認用のコード（本番運用時はコメントアウト推奨）
# players_sheet.append_row(["山田テスト"])
# print(players_sheet.get_all_values())