from __future__ import annotations

import json
import os
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

import openpyxl
import pandas as pd
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

RAW_DIR = BASE_DIR / "data" / "raw"
PROCESSED_DIR = BASE_DIR / "data" / "processed"
MASTER_FILE = PROCESSED_DIR / "master_data.xlsx"
HISTORY_FILE = PROCESSED_DIR / "history.json"
BACKUP_FILE = PROCESSED_DIR / "Fabrika_Analiz_backup.xlsx"

# Power BI Uretim.tmdl dosyasının okuduğu gerçek Excel yolu
DEFAULT_PBI_XLSX = (
    r"C:\Users\Lenovo\OneDrive - ogr.mehmetakif.edu.tr\Masaüstü\Fabrika_Analiz.xlsx"
)
PBI_SHEET_NAME = "Uretim"

META_COLS = ["_hafta_no", "_hafta_dosya", "_eklenme_tarihi"]


def ensure_dirs() -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)


def get_pbi_source_xlsx() -> Path:
    override = os.getenv("PBI_SOURCE_XLSX", "").strip()
    return Path(override) if override else Path(DEFAULT_PBI_XLSX)


def load_table(file_path: Path) -> pd.DataFrame:
    """Excel (.xlsx/.xls) veya CSV (.csv) dosyasını Türkçe karakter uyumlu okur."""
    suffix = file_path.suffix.lower()
    if suffix in {".xlsx", ".xls"}:
        df = pd.read_excel(file_path)
    elif suffix == ".csv":
        try:
            df = pd.read_csv(file_path, encoding="utf-8-sig")
        except UnicodeDecodeError:
            df = pd.read_csv(file_path, encoding="cp1254", sep=None, engine="python")
    else:
        raise ValueError(f"Desteklenmeyen dosya formatı: {suffix}")

    df.columns = [str(c).strip() for c in df.columns]
    df = df.dropna(how="all").reset_index(drop=True)
    return df


def _load_history() -> list[dict[str, Any]]:
    if HISTORY_FILE.exists():
        return json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
    return []


def _save_history(history: list[dict[str, Any]]) -> None:
    HISTORY_FILE.write_text(
        json.dumps(history, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def sync_to_powerbi_workbook(df_master: pd.DataFrame) -> dict[str, Any]:
    """
    Fabrika_Analiz.xlsx içindeki SADECE 'Uretim' sayfasını günceller.
    Makine, Urun, Yeni_Gunler gibi diğer tüm sayfalara dokunmaz.
    """
    xlsx_path = get_pbi_source_xlsx()
    if not xlsx_path.exists():
        return {
            "synced": False,
            "reason": f"Excel kaynağı bulunamadı: {xlsx_path}",
        }

    # İlk seferde orijinal dosyanın güvenli yedeğini al
    if not BACKUP_FILE.exists():
        shutil.copy2(xlsx_path, BACKUP_FILE)

    data_cols = [c for c in df_master.columns if c not in META_COLS]
    clean_df = df_master[data_cols].copy()

    # Tarih sütunu varsa gerçek tarih tipine çevir
    for col in clean_df.columns:
        if "tarih" in col.lower() or "date" in col.lower():
            parsed = pd.to_datetime(clean_df[col], errors="coerce")
            if parsed.notna().mean() > 0.8:
                clean_df[col] = parsed.dt.date

    try:
        wb = openpyxl.load_workbook(xlsx_path)
        if PBI_SHEET_NAME in wb.sheetnames:
            ws = wb[PBI_SHEET_NAME]
            ws.delete_rows(1, ws.max_row)
        else:
            ws = wb.create_sheet(title=PBI_SHEET_NAME)

        # Başlık satırı
        ws.append(data_cols)
        # Veri satırları (NaN -> None)
        for row in clean_df.itertuples(index=False, name=None):
            ws.append([None if pd.isna(v) else v for v in row])

        wb.save(xlsx_path)
        return {
            "synced": True,
            "workbook": str(xlsx_path),
            "sheet": PBI_SHEET_NAME,
            "rows_written": len(clean_df),
        }
    except PermissionError:
        return {
            "synced": False,
            "reason": (
                f"'{xlsx_path.name}' başka bir programda (Excel) açık olduğu için yazılamadı. "
                "Excel'i kapatıp tekrar deneyin."
            ),
        }


def ingest_weekly_file(new_file_path: str | Path, sync_pbi_xlsx: bool = True) -> dict[str, Any]:
    """
    Yeni haftalık veri dosyasını master_data.xlsx üzerine ekler ve
    isteğe bağlı olarak Fabrika_Analiz.xlsx içindeki 'Uretim' sayfasını günceller.
    """
    ensure_dirs()
    file_path = Path(new_file_path)
    if not file_path.exists():
        raise FileNotFoundError(f"Dosya bulunamadı: {file_path}")

    new_df = load_table(file_path)
    incoming_rows = len(new_df)
    data_cols_new = list(new_df.columns)

    null_counts_new = {
        col: int(cnt) for col, cnt in new_df.isna().sum().items() if cnt > 0
    }

    history = _load_history()
    week_no = len(history) + 1
    now_iso = datetime.now().isoformat(timespec="seconds")

    new_df["_hafta_no"] = week_no
    new_df["_hafta_dosya"] = file_path.name
    new_df["_eklenme_tarihi"] = now_iso

    schema_warnings: list[str] = []

    if MASTER_FILE.exists():
        master_df = pd.read_excel(MASTER_FILE)
        master_data_cols = [c for c in master_df.columns if c not in META_COLS]

        missing_in_new = [c for c in master_data_cols if c not in data_cols_new]
        extra_in_new = [c for c in data_cols_new if c not in master_data_cols]

        if missing_in_new:
            schema_warnings.append(f"Yeni dosyada eksik sütunlar: {missing_in_new}")
        if extra_in_new:
            schema_warnings.append(f"Yeni dosyada yeni eklenen sütunlar: {extra_in_new}")

        combined_df = pd.concat([master_df, new_df], ignore_index=True)
        prev_total = len(master_df)
    else:
        combined_df = new_df.copy()
        prev_total = 0

    data_cols_all = [c for c in combined_df.columns if c not in META_COLS]
    before_dedup = len(combined_df)
    combined_df = combined_df.drop_duplicates(subset=data_cols_all, keep="first").reset_index(drop=True)
    duplicates_removed = before_dedup - len(combined_df)
    added_rows = len(combined_df) - prev_total

    combined_df.to_excel(MASTER_FILE, index=False)

    pbi_sync_result = (
        sync_to_powerbi_workbook(combined_df)
        if sync_pbi_xlsx
        else {"synced": False, "reason": "Atlandı"}
    )

    report: dict[str, Any] = {
        "week_no": week_no,
        "source_file": file_path.name,
        "ingested_at": now_iso,
        "incoming_rows": incoming_rows,
        "added_rows": added_rows,
        "duplicates_removed": duplicates_removed,
        "total_rows_master": len(combined_df),
        "columns": data_cols_all,
        "null_counts_new_file": null_counts_new,
        "schema_warnings": schema_warnings,
        "master_file": str(MASTER_FILE),
        "pbi_workbook_sync": pbi_sync_result,
    }

    history.append(report)
    _save_history(history)
    return report


def load_master_dataframe() -> pd.DataFrame:
    if not MASTER_FILE.exists():
        raise FileNotFoundError(
            "Henüz master_data.xlsx oluşmadı. Önce bir haftalık dosya ekleyin."
        )
    return pd.read_excel(MASTER_FILE)


if __name__ == "__main__":
    # Mevcut master_data.xlsx varsa güvenli şekilde Fabrika_Analiz.xlsx senkronunu test eder
    ensure_dirs()
    if MASTER_FILE.exists():
        df = load_master_dataframe()
        print("Mevcut master_data.xlsx satır sayısı:", len(df))
        print(json.dumps(sync_to_powerbi_workbook(df), ensure_ascii=False, indent=2))
    else:
        print("Önce data/raw/ içine bir dosya koyup ingest_weekly_file() çalıştırın.")