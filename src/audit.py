from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent
PROCESSED_DIR = BASE_DIR / "data" / "processed"
HISTORY_FILE = PROCESSED_DIR / "history.json"
TASKS_FILE = PROCESSED_DIR / "latest_tasks.json"
INSIGHTS_FILE = PROCESSED_DIR / "latest_insights.json"
REPORT_AUDIT_FILE = PROCESSED_DIR / "latest_report_audit.json"
AUDIT_MD_FILE = PROCESSED_DIR / "latest_audit_report.md"
URETIM_TMDL = (
    BASE_DIR
    / "pbi_project"
    / "VERİ_ANALİZİ_AI.SemanticModel"
    / "definition"
    / "tables"
    / "Uretim.tmdl"
)


def _load_tmdl_measures() -> set[str]:
    if not URETIM_TMDL.exists():
        return set()
    text = URETIM_TMDL.read_text(encoding="utf-8", errors="ignore")
    # TMDL formatı: measure 'Olcu Adi' = ... veya measure OlcuAdi = ...
    found = set()
    for line in text.splitlines():
        m = re.match(r"^\s*measure\s+(?:'([^']+)'|([^\s=]+))\s*=", line)
        if m:
            found.add((m.group(1) or m.group(2)).strip())
    return found


def _norm(s: str) -> str:
    return (
        s.lower()
        .replace("ı", "i")
        .replace("İ", "i")
        .replace("ş", "s")
        .replace("ğ", "g")
        .replace("ü", "u")
        .replace("ö", "o")
        .replace("ç", "c")
        .strip()
    )


def build_audit_report() -> str:
    lines: list[str] = ["# 📋 Görev Denetim Raporu (Yapılanlar & Kalanlar)", ""]

    # 1. Veri Katmanı
    lines.append("## 1. Veri Katmanı")
    if HISTORY_FILE.exists():
        history = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        last = history[-1] if history else {}
        sync = last.get("pbi_workbook_sync", {})
        lines.append(f"- ✅ İşlenen toplam dosya: **{len(history)}**")
        lines.append(f"- ✅ Güncel master satır sayısı: **{last.get('total_rows_master', '?')}**")
        lines.append(
            f"- {'✅' if sync.get('synced') else '⚠️'} Fabrika_Analiz.xlsx (Uretim) senkronu: "
            f"**{'Başarılı' if sync.get('synced') else sync.get('reason', 'Kontrol edin')}**"
        )
    else:
        lines.append("- ❌ Henüz veri yüklenmedi.")

    if INSIGHTS_FILE.exists():
        ins = json.loads(INSIGHTS_FILE.read_text(encoding="utf-8"))
        kpi = ins.get("genel_kpi", {})
        rng = ins.get("tarih_araligi", {})
        lines.append(f"- ✅ Tarih aralığı: **{rng.get('baslangic', '-')} → {rng.get('bitis', '-')}**")
        lines.append(
            f"- ✅ Gerçek hesaplanan OEE: **%{kpi.get('oee_tahmini_yuzde', '-')}** "
            f"(Hata: %{kpi.get('hatali_orani_yuzde', '-')}, Kullanılabilirlik: %{kpi.get('kullanilabilirlik_orani_yuzde', '-')})"
        )
    lines.append("")

    # 2. Slayttaki DAX / KPI İstekleri (gerçek Uretim.tmdl kontrolü!)
    lines.append("## 2. Slayttaki KPI / DAX Ölçüleri")
    existing_measures = _load_tmdl_measures()
    existing_norm = {_norm(m): m for m in existing_measures}

    tasks: dict[str, Any] = {}
    if TASKS_FILE.exists():
        tasks = json.loads(TASKS_FILE.read_text(encoding="utf-8"))
        for k in tasks.get("istenen_kpi_ve_olculer", []):
            name = str(k.get("ad", "")).strip()
            match = existing_norm.get(_norm(name))
            if match:
                lines.append(f"- ✅ **Eklendi / Mevcut:** `{match}`")
            else:
                lines.append(f"- ❌ **Eksik / Kaydedilmedi:** `{name}` *(agent.py çalıştırıp Power BI'da Ctrl+S yapın)*")
    else:
        lines.append("- ⚠️ Slayt henüz okunmadı.")
    lines.append("")

    # 3. Rapor / Grafik Katmanı
    lines.append("## 3. Oluşturulan Grafikler ve Görseller")
    if REPORT_AUDIT_FILE.exists():
        ra = json.loads(REPORT_AUDIT_FILE.read_text(encoding="utf-8"))
        lines.append(f"- ✅ Sayfa: **{ra.get('display_name', '?')}** ({ra.get('visual_count', 0)} görsel)")
        for v in ra.get("created_visuals", []):
            lines.append(f"  - ✅ {v.get('tur')}: `{v.get('detay')}`")

        manual = ra.get("manual_items", [])
        if manual:
            lines.append("")
            lines.append("### ⚠️ Manuel İnce Ayar Gerekenler (Power BI Arayüzünde)")
            for m in manual:
                lines.append(f"- ⚠️ **{m.get('gorsel')}** — {m.get('sebep')}")

        skipped = ra.get("skipped_visuals", [])
        if skipped:
            lines.append("")
            lines.append("### ❌ Otomatik Eklenemeyen Görseller")
            for s in skipped:
                lines.append(f"- ❌ **{s.get('gorsel_turu')}** ({s.get('kirilim')}) — {s.get('sebep')}")
    else:
        lines.append("- ⚠️ Henüz dinamik sayfa raporu (`report_builder.py`) çalıştırılmadı.")

    md_text = "\n".join(lines).strip() + "\n"
    AUDIT_MD_FILE.write_text(md_text, encoding="utf-8")
    return md_text


if __name__ == "__main__":
    print(build_audit_report())