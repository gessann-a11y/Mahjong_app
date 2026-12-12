from pathlib import Path
import pandas as pd

BASE_DIR = Path(__file__).resolve().parent
YAKU_CSV_PATH = BASE_DIR / "master" / "yaku_table.csv"


def load_yaku_master() -> pd.DataFrame:
    if not YAKU_CSV_PATH.exists():
        return pd.DataFrame(columns=["役名", "カテゴリ", "門前", "鳴き"])

    for enc in ("utf-8-sig", "utf-8", "cp932", "shift_jis"):
        try:
            df = pd.read_csv(YAKU_CSV_PATH, encoding=enc)
            if df is not None and not df.empty:
                return df
        except UnicodeDecodeError:
            continue
        except pd.errors.EmptyDataError:
            return pd.DataFrame(columns=["役名", "カテゴリ", "門前", "鳴き"])
        except Exception:
            continue

    return pd.DataFrame(columns=["役名", "カテゴリ", "門前", "鳴き"])