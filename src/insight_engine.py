from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from data_manager import META_COLS, PROCESSED_DIR, load_master_dataframe

INSIGHTS_FILE = PROCESSED_DIR / "latest_insights.json"


def _is_id_column(col: str) -> bool:
    low = col.lower()
    return low.endswith("id") or low in {"id", "no", "kod"}


def _detect_date_col(df: pd.DataFrame) -> str | None:
    for col in df.columns:
        if col in META_COLS:
            continue
        if "tarih" in col.lower() or "date" in col.lower():
            parsed = pd.to_datetime(df[col], errors="coerce")
            if parsed.notna().mean() > 0.8:
                return col
    return None


def _safe_div(a: float, b: float) -> float | None:
    if b == 0 or pd.isna(b):
        return None
    return round(float(a / b), 4)


def _compute_production_kpis(df: pd.DataFrame) -> dict[str, Any]:
    """Veri setinde üretim sütunları varsa anlamlı türetilmiş KPI'ları hesaplar."""
    cols = set(df.columns)
    kpis: dict[str, Any] = {}

    if {"PlanDakika", "DurusDakika"}.issubset(cols):
        plan = float(df["PlanDakika"].sum())
        durus = float(df["DurusDakika"].sum())
        kpis["toplam_plan_dakika"] = round(plan, 2)
        kpis["toplam_durus_dakika"] = round(durus, 2)
        kpis["durus_orani_yuzde"] = round((durus / plan) * 100, 2) if plan else None
        kpis["kullanilabilirlik_orani_yuzde"] = round(((plan - durus) / plan) * 100, 2) if plan else None

    if {"HedefAdet", "UretimAdet"}.issubset(cols):
        hedef = float(df["HedefAdet"].sum())
        uretim = float(df["UretimAdet"].sum())
        kpis["toplam_hedef_adet"] = round(hedef, 2)
        kpis["toplam_uretim_adet"] = round(uretim, 2)
        kpis["hedef_gerceklesme_yuzde"] = round((uretim / hedef) * 100, 2) if hedef else None

    if {"UretimAdet", "HataliAdet"}.issubset(cols):
        uretim = float(df["UretimAdet"].sum())
        hatali = float(df["HataliAdet"].sum())
        kpis["toplam_hatali_adet"] = round(hatali, 2)
        kpis["hatali_orani_yuzde"] = round((hatali / uretim) * 100, 2) if uretim else None
        kpis["kalite_orani_yuzde"] = round(((uretim - hatali) / uretim) * 100, 2) if uretim else None

    # OEE = Kullanılabilirlik * Performans * Kalite
    if all(
        k in kpis and kpis[k] is not None
        for k in ["kullanilabilirlik_orani_yuzde", "hedef_gerceklesme_yuzde", "kalite_orani_yuzde"]
    ):
        a = kpis["kullanilabilirlik_orani_yuzde"] / 100
        p = kpis["hedef_gerceklesme_yuzde"] / 100
        q = kpis["kalite_orani_yuzde"] / 100
        kpis["oee_tahmini_yuzde"] = round(a * p * q * 100, 2)

    if {"EnerjiKWh", "UretimAdet"}.issubset(cols):
        kpis["birim_enerji_kwh"] = _safe_div(float(df["EnerjiKWh"].sum()), float(df["UretimAdet"].sum()))

    if {"MaliyetTL", "UretimAdet"}.issubset(cols):
        kpis["birim_maliyet_tl"] = _safe_div(float(df["MaliyetTL"].sum()), float(df["UretimAdet"].sum()))

    return kpis


def _find_correlations(df: pd.DataFrame, numeric_cols: list[str]) -> list[dict[str, Any]]:
    if len(numeric_cols) < 2:
        return []
    corr = df[numeric_cols].corr(numeric_only=True)
    pairs: list[dict[str, Any]] = []
    for i in range(len(numeric_cols)):
        for j in range(i + 1, len(numeric_cols)):
            c1, c2 = numeric_cols[i], numeric_cols[j]
            val = corr.loc[c1, c2]
            if pd.notna(val) and abs(val) >= 0.30:
                pairs.append(
                    {
                        "sutun_1": c1,
                        "sutun_2": c2,
                        "korelasyon_r": round(float(val), 3),
                        "yon": "pozitif" if val > 0 else "negatif",
                    }
                )
    pairs.sort(key=lambda x: abs(x["korelasyon_r"]), reverse=True)
    return pairs[:10]


def _find_outliers(df: pd.DataFrame, numeric_cols: list[str]) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for col in numeric_cols:
        series = df[col].dropna()
        if len(series) < 20:
            continue
        q1, q3 = series.quantile(0.25), series.quantile(0.75)
        iqr = q3 - q1
        if iqr == 0:
            continue
        upper = q3 + 1.5 * iqr
        lower = q1 - 1.5 * iqr
        outlier_mask = (series < lower) | (series > upper)
        count = int(outlier_mask.sum())
        if count > 0:
            results.append(
                {
                    "sutun": col,
                    "aykiri_satir_sayisi": count,
                    "aykiri_yuzde": round((count / len(series)) * 100, 2),
                    "normal_aralik": [round(float(lower), 2), round(float(upper), 2)],
                    "min": round(float(series.min()), 2),
                    "max": round(float(series.max()), 2),
                }
            )
    results.sort(key=lambda x: x["aykiri_yuzde"], reverse=True)
    return results


def _compare_periods(
    df: pd.DataFrame,
    date_col: str | None,
    numeric_cols: list[str],
) -> dict[str, Any]:
    """
    2+ yüklenmiş hafta varsa son hafta vs önceki haftalar.
    Tek dosya varsa Tarih sütununda son 7 gün vs önceki günler.
    """
    comparison: dict[str, Any] = {"mod": None, "degisimler": []}

    if "_hafta_no" in df.columns and df["_hafta_no"].nunique() >= 2:
        max_week = df["_hafta_no"].max()
        curr = df[df["_hafta_no"] == max_week]
        prev = df[df["_hafta_no"] < max_week]
        comparison["mod"] = f"hafta_{int(max_week)}_vs_onceki_haftalar"
        comparison["guncel_satir"] = int(len(curr))
        comparison["onceki_satir"] = int(len(prev))
    elif date_col:
        dt = pd.to_datetime(df[date_col], errors="coerce")
        max_dt = dt.max()
        cutoff = max_dt - pd.Timedelta(days=6)
        curr = df[dt >= cutoff]
        prev = df[dt < cutoff]
        if len(curr) == 0 or len(prev) == 0:
            return comparison
        comparison["mod"] = f"son_7_gun ({cutoff.date()} - {max_dt.date()})_vs_onceki_donem"
        comparison["guncel_satir"] = int(len(curr))
        comparison["onceki_satir"] = int(len(prev))
    else:
        return comparison

    for col in numeric_cols:
        curr_mean = float(curr[col].mean())
        prev_mean = float(prev[col].mean())
        if prev_mean == 0 or np.isnan(prev_mean) or np.isnan(curr_mean):
            continue
        pct_change = ((curr_mean - prev_mean) / abs(prev_mean)) * 100
        comparison["degisimler"].append(
            {
                "sutun": col,
                "onceki_ortalama": round(prev_mean, 2),
                "guncel_ortalama": round(curr_mean, 2),
                "degisim_yuzde": round(pct_change, 2),
            }
        )

    comparison["degisimler"].sort(key=lambda x: abs(x["degisim_yuzde"]), reverse=True)
    return comparison


def _category_breakdowns(df: pd.DataFrame, numeric_cols: list[str]) -> dict[str, Any]:
    """Kategorik sütunlarda (MakineID, UrunID, Vardiya vb.) öne çıkan performans farklarını bulur."""
    breakdowns: dict[str, Any] = {}
    cat_cols = [
        c for c in df.columns
        if c not in META_COLS
        and c not in numeric_cols
        and 2 <= df[c].nunique(dropna=True) <= 30
        and c.lower() != "tarih"
    ]

    focus_metrics = [
        m for m in ["DurusDakika", "HataliAdet", "UretimAdet", "EnerjiKWh", "MaliyetTL"]
        if m in numeric_cols
    ] or numeric_cols[:3]

    for cat in cat_cols:
        cat_info: dict[str, Any] = {}
        for metric in focus_metrics:
            grouped = df.groupby(cat, dropna=True)[metric].mean().sort_values(ascending=False)
            if len(grouped) < 2:
                continue
            cat_info[metric] = {
                "en_yuksek": {"kategori": str(grouped.index[0]), "ortalama": round(float(grouped.iloc[0]), 2)},
                "en_dusuk": {"kategori": str(grouped.index[-1]), "ortalama": round(float(grouped.iloc[-1]), 2)},
                "fark_yuzde": round(
                    ((float(grouped.iloc[0]) - float(grouped.iloc[-1])) / abs(float(grouped.iloc[-1]))) * 100, 1
                ) if float(grouped.iloc[-1]) != 0 else None,
            }
        if cat_info:
            breakdowns[cat] = cat_info
    return breakdowns


def generate_insights() -> dict[str, Any]:
    df = load_master_dataframe()
    date_col = _detect_date_col(df)

    numeric_cols = [
        c for c in df.select_dtypes(include=[np.number]).columns
        if c not in META_COLS and not _is_id_column(c)
    ]

    summary: dict[str, Any] = {
        "toplam_satir": int(len(df)),
        "yuklenen_hafta_sayisi": int(df["_hafta_no"].nunique()) if "_hafta_no" in df.columns else 1,
        "tarih_sutunu": date_col,
        "sayisal_sutunlar": numeric_cols,
        "genel_kpi": _compute_production_kpis(df),
        "donem_karsilastirma": _compare_periods(df, date_col, numeric_cols),
        "kategori_karsilastirma": _category_breakdowns(df, numeric_cols),
        "guclu_korelasyonlar": _find_correlations(df, numeric_cols),
        "aykiri_degerler": _find_outliers(df, numeric_cols),
    }

    if date_col:
        dt = pd.to_datetime(df[date_col], errors="coerce")
        summary["tarih_araligi"] = {
            "baslangic": str(dt.min().date()),
            "bitis": str(dt.max().date()),
        }

    INSIGHTS_FILE.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return summary


if __name__ == "__main__":
    result = generate_insights()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print(f"\nKaydedildi: {INSIGHTS_FILE}")