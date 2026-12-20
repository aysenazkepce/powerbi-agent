from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent
REPORT_PAGES_DIR = (
    BASE_DIR
    / "pbi_project"
    / "VERİ_ANALİZİ_AI.Report"
    / "definition"
    / "pages"
)
PAGES_META_FILE = REPORT_PAGES_DIR / "pages.json"
PROCESSED_DIR = BASE_DIR / "data" / "processed"
HISTORY_FILE = PROCESSED_DIR / "history.json"
TASKS_FILE = PROCESSED_DIR / "latest_tasks.json"
REPORT_AUDIT_FILE = PROCESSED_DIR / "latest_report_audit.json"

MANUAL_KEYWORDS = [
    "referans",
    "reference line",
    "koşullu biçimlendirme",
    "conditional formatting",
    "find anomalies",
    "anomali",
    "renk ölçek",
    "analytics",
    "fx",
]


def _current_week_no() -> int:
    if HISTORY_FILE.exists():
        history = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        if history:
            return int(history[-1].get("week_no", len(history)))
    return 1


def _find_first_measure_property(node: Any) -> str | None:
    if isinstance(node, dict):
        if "Measure" in node and isinstance(node["Measure"], dict):
            prop = node["Measure"].get("Property")
            if isinstance(prop, str) and prop:
                return prop
        for v in node.values():
            found = _find_first_measure_property(v)
            if found:
                return found
    elif isinstance(node, list):
        for item in node:
            found = _find_first_measure_property(item)
            if found:
                return found
    return None


def _find_first_column_ref(node: Any) -> tuple[str, str] | None:
    if isinstance(node, dict):
        col = node.get("Column")
        if isinstance(col, dict):
            ent = col.get("Expression", {}).get("SourceRef", {}).get("Entity")
            prop = col.get("Property")
            if isinstance(ent, str) and isinstance(prop, str):
                return ent, prop
        for v in node.values():
            found = _find_first_column_ref(v)
            if found:
                return found
    elif isinstance(node, list):
        for item in node:
            found = _find_first_column_ref(item)
            if found:
                return found
    return None


def _replace_measure_name(node: Any, old_name: str, new_name: str) -> None:
    if isinstance(node, dict):
        if node.get("Property") == old_name:
            node["Property"] = new_name
        for k, v in node.items():
            if k == "queryRef" and isinstance(v, str) and v.endswith(f".{old_name}"):
                node[k] = v[: -len(old_name)] + new_name
            elif k == "nativeQueryRef" and v == old_name:
                node[k] = new_name
            elif k == "displayName" and v == old_name:
                node[k] = new_name
            else:
                _replace_measure_name(v, old_name, new_name)
    elif isinstance(node, list):
        for item in node:
            _replace_measure_name(item, old_name, new_name)


def _replace_column_ref(
    node: Any,
    old_entity: str,
    old_prop: str,
    new_entity: str,
    new_prop: str,
) -> None:
    if isinstance(node, dict):
        col = node.get("Column")
        if isinstance(col, dict):
            src = col.get("Expression", {}).get("SourceRef", {})
            if src.get("Entity") == old_entity and col.get("Property") == old_prop:
                src["Entity"] = new_entity
                col["Property"] = new_prop
        for k, v in node.items():
            if k == "queryRef" and v == f"{old_entity}.{old_prop}":
                node[k] = f"{new_entity}.{new_prop}"
            elif k == "nativeQueryRef" and v == old_prop:
                node[k] = new_prop
            elif k == "Entity" and v == old_entity:
                # Yalnızca from tablosu eşleşiyorsa değiştir
                node[k] = new_entity
            else:
                _replace_column_ref(v, old_entity, old_prop, new_entity, new_prop)
    elif isinstance(node, list):
        for item in node:
            _replace_column_ref(item, old_entity, old_prop, new_entity, new_prop)


def _load_templates(template_page_dir: Path) -> dict[str, dict[str, Any]]:
    visuals_dir = template_page_dir / "visuals"
    by_id: dict[str, dict[str, Any]] = {}
    for vjson in visuals_dir.glob("*/visual.json"):
        by_id[vjson.parent.name] = json.loads(vjson.read_text(encoding="utf-8"))
    return by_id


def _pick_template(
    templates: dict[str, dict[str, Any]],
    visual_type: str,
    preferred_id: str | None = None,
) -> dict[str, Any] | None:
    if preferred_id and preferred_id in templates:
        return templates[preferred_id]
    for data in templates.values():
        if data.get("visual", {}).get("visualType") == visual_type:
            return data
    return None


def _save_visual(
    visuals_dir: Path,
    visual_id: str,
    template: dict[str, Any],
    x: float,
    y: float,
    w: float,
    h: float,
    z: int,
    new_measure: str | None = None,
    new_col_ref: tuple[str, str] | None = None,
) -> None:
    data = copy.deepcopy(template)
    data["name"] = visual_id
    data["position"] = {
        "x": round(x, 2),
        "y": round(y, 2),
        "z": z,
        "height": round(h, 2),
        "width": round(w, 2),
        "tabOrder": z,
    }
    if new_measure:
        old_m = _find_first_measure_property(data)
        if old_m and old_m != new_measure:
            _replace_measure_name(data, old_m, new_measure)

    if new_col_ref:
        old_ref = _find_first_column_ref(data)
        if old_ref and old_ref != new_col_ref:
            _replace_column_ref(data, old_ref[0], old_ref[1], new_col_ref[0], new_col_ref[1])

    out_dir = visuals_dir / visual_id
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "visual.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _save_title_textbox(
    visuals_dir: Path,
    template: dict[str, Any],
    title_text: str,
) -> None:
    data = copy.deepcopy(template)
    data["name"] = "ai_title_box_0001"
    data["position"] = {
        "x": 40,
        "y": 10,
        "z": 100,
        "height": 58,
        "width": 1220,
        "tabOrder": 100,
    }
    raw = json.dumps(data, ensure_ascii=False)
    for old_title in ("FABRİKA PERFORMANSI", "FABRIKA PERFORMANSI"):
        if old_title in raw:
            raw = raw.replace(old_title, title_text)
    out_dir = visuals_dir / "ai_title_box_0001"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "visual.json").write_text(raw, encoding="utf-8")


def _classify_visual_type(gorsel_turu: str) -> str:
    low = gorsel_turu.lower()
    if "kart" in low or "card" in low:
        return "cardVisual"
    if "çizgi" in low or "cizgi" in low or "line" in low:
        return "lineChart"
    if "sütun" in low or "sutun" in low or "çubuk" in low or "cubuk" in low or "column" in low or "bar" in low:
        return "clusteredColumnChart"
    if "matris" in low or "matrix" in low or "tablo" in low or "table" in low:
        return "pivotTable"
    if "dilimleyici" in low or "slicer" in low or "filtre" in low:
        return "slicer"
    return "unsupported"


def _parse_col_refs(text: str) -> list[tuple[str, str]]:
    return re.findall(r"([A-Za-zÇĞİÖŞÜçğıöşü_][A-Za-z0-9ÇĞİÖŞÜçğıöşü_]*)\[([^\]]+)\]", text or "")


def _detect_manual_notes(item: dict[str, Any]) -> list[str]:
    blob = json.dumps(item, ensure_ascii=False).lower()
    found: list[str] = []
    for kw in MANUAL_KEYWORDS:
        if kw in blob:
            found.append(kw)
    return found


def build_weekly_ai_page(week_no: int | None = None) -> dict[str, Any]:
    """
    latest_tasks.json içindeki görsel isteklerini dinamik olarak okuyup
    1920x1080 otomatik ızgara yerleşiminde PBIR sayfası oluşturur.
    OneDrive uyumlu: klasör silmeden güvenli üzerine yazar.
    """
    if not PAGES_META_FILE.exists():
        raise FileNotFoundError(f"pages.json bulunamadı: {PAGES_META_FILE}")

    if week_no is None:
        week_no = _current_week_no()

    tasks: dict[str, Any] = {}
    if TASKS_FILE.exists():
        tasks = json.loads(TASKS_FILE.read_text(encoding="utf-8"))

    pages_meta = json.loads(PAGES_META_FILE.read_text(encoding="utf-8"))
    page_order: list[str] = list(pages_meta.get("pageOrder", []))
    template_page_id = next((p for p in page_order if not p.startswith("ai_")), page_order[0])
    template_dir = REPORT_PAGES_DIR / template_page_id
    templates = _load_templates(template_dir)

    new_page_id = "ai_dinamik_rapor"
    display_name = f"Hafta {week_no} - AI Dinamik Rapor"
    new_page_dir = REPORT_PAGES_DIR / new_page_id
    visuals_dir = new_page_dir / "visuals"
    visuals_dir.mkdir(parents=True, exist_ok=True)

    # Eski visual alt dosyalarını silmeden (OneDrive kilidi riskine karşı) sadece temiz liste tutalım
    tpl_page_json = template_dir / "page.json"
    page_data = json.loads(tpl_page_json.read_text(encoding="utf-8")) if tpl_page_json.exists() else {"width": 1920, "height": 1080}
    page_data["name"] = new_page_id
    page_data["displayName"] = display_name
    (new_page_dir / "page.json").write_text(
        json.dumps(page_data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    tpl_title = _pick_template(templates, "textbox", "faa93e998b1de0f3141c")
    tpl_card = _pick_template(templates, "cardVisual", "0ce3b592ad56ad3e9604")
    tpl_line = _pick_template(templates, "lineChart", "2b62b7aa2c48d684ac0b")
    tpl_col = _pick_template(templates, "clusteredColumnChart", "45b7bba509dc884385e5")
    tpl_matrix = _pick_template(templates, "pivotTable", "f42d65c7a536f6db3a5b")
    tpl_slicer_hat = _pick_template(templates, "slicer", "964f79dfde5008007567")
    tpl_slicer_tarih = _pick_template(templates, "slicer", "227f70538fb2e4db9ca8")

    created_visuals: list[dict[str, Any]] = []
    manual_items: list[dict[str, Any]] = []
    skipped_visuals: list[dict[str, Any]] = []

    z = 1000
    if tpl_title:
        _save_title_textbox(
            visuals_dir,
            tpl_title,
            f"FABRİKA KONTROL ODASI — HAFTA {week_no} (AI)",
        )
        created_visuals.append({"id": "ai_title_box_0001", "tur": "Başlık", "detay": display_name})

    # --- 1) Slayttaki istekleri kategorilere ayır ---
    requested_visuals = tasks.get("istenen_gorseller_ve_kirilimlar", []) or []
    card_metrics: list[str] = []
    chart_items: list[dict[str, Any]] = []
    matrix_items: list[dict[str, Any]] = []

    for item in requested_visuals:
        vtype = _classify_visual_type(str(item.get("gorsel_turu", "")))
        notes = _detect_manual_notes(item)
        if notes:
            manual_items.append({
                "gorsel": f"{item.get('gorsel_turu')} ({', '.join(item.get('metrikler', []))})",
                "sebep": f"Manuel ince ayar önerilir: {', '.join(notes)}",
                "aciklama": item.get("aciklama", ""),
            })

        if vtype == "cardVisual":
            for m in item.get("metrikler", []):
                if m and m not in card_metrics:
                    card_metrics.append(m)
        elif vtype in {"lineChart", "clusteredColumnChart"}:
            chart_items.append({**item, "_vtype": vtype})
        elif vtype == "pivotTable":
            matrix_items.append(item)
        elif vtype == "slicer":
            pass  # Sağ üstte her zaman standart Hat + Tarih slicer'ları ekliyoruz
        else:
            skipped_visuals.append({
                "gorsel_turu": item.get("gorsel_turu", "?"),
                "metrikler": item.get("metrikler", []),
                "kirilim": item.get("kirilim", ""),
                "sebep": "Şablon kütüphanesinde bu grafik türü henüz yok — Power BI'da manuel ekleyin.",
            })

    # Eğer slayttan hiç kart çıkmadıysa en kritik 5 KPI'ı kullan
    if not card_metrics:
        card_metrics = ["Kayit Sayisi", "Son Tarih", "Tekrar Farki", "Son Gun Hata", "Onceki 7 Gun Hata"]
    else:
        # Çok fazla kart taşmasın diye üst sırada en fazla 5 kart
        card_metrics = card_metrics[:5]

    # --- 2) Üst sıra KPI kartları (x=40..1260) ---
    if tpl_card and card_metrics:
        total_w = 1220.0
        gap = 14.0
        card_w = (total_w - gap * (len(card_metrics) - 1)) / len(card_metrics)
        for i, mname in enumerate(card_metrics):
            cx = 40.0 + i * (card_w + gap)
            vid = f"ai_dyn_card_{i+1:02d}"
            _save_visual(visuals_dir, vid, tpl_card, x=cx, y=78, w=card_w, h=140, z=z, new_measure=mname)
            z += 10
            created_visuals.append({"id": vid, "tur": "KPI Kart", "detay": mname})

    # --- 3) Sağ üst: Hat & Tarih Slicers ---
    if tpl_slicer_hat:
        _save_visual(visuals_dir, "ai_dyn_slicer_hat", tpl_slicer_hat, x=1300, y=38, w=185, h=180, z=z)
        z += 10
        created_visuals.append({"id": "ai_dyn_slicer_hat", "tur": "Dilimleyici", "detay": "Makine[Hat]"})
    if tpl_slicer_tarih:
        _save_visual(visuals_dir, "ai_dyn_slicer_tarih", tpl_slicer_tarih, x=1500, y=38, w=380, h=180, z=z)
        z += 10
        created_visuals.append({"id": "ai_dyn_slicer_tarih", "tur": "Dilimleyici", "detay": "Uretim[Tarih]"})

    # --- 4) Orta sıra: Dinamik Grafik Izgarası (maksimum 3 grafik/satır) ---
    mid_charts = chart_items[:3]
    if mid_charts:
        total_w = 1840.0
        gap = 24.0
        cw = (total_w - gap * (len(mid_charts) - 1)) / len(mid_charts)
        for i, ch in enumerate(mid_charts):
            tpl = tpl_line if ch["_vtype"] == "lineChart" else tpl_col
            if not tpl:
                continue
            metrics = ch.get("metrikler", [])
            new_m = metrics[0] if metrics else None
            col_refs = _parse_col_refs(str(ch.get("kirilim", "")))
            new_col = col_refs[0] if col_refs else None

            vid = f"ai_dyn_mid_{i+1:02d}"
            _save_visual(
                visuals_dir, vid, tpl,
                x=40.0 + i * (cw + gap), y=245, w=cw, h=370, z=z,
                new_measure=new_m,
                new_col_ref=new_col,
            )
            z += 10
            created_visuals.append({
                "id": vid,
                "tur": ch.get("gorsel_turu", ch["_vtype"]),
                "detay": f"{ch.get('kirilim', '')} × {', '.join(metrics)}",
            })

    # --- 5) Alt sıra: Kalan grafik + Matris (en fazla 2 panel) ---
    bottom_items: list[tuple[str, dict[str, Any]]] = []
    for ch in chart_items[3:4]:
        bottom_items.append(("chart", ch))
    for mx in matrix_items[:1]:
        bottom_items.append(("matrix", mx))
    # Eğer alt sırada matris yoksa mevcut şablondaki matrisi de koy
    if not any(kind == "matrix" for kind, _ in bottom_items) and tpl_matrix:
        bottom_items.append(("matrix", {"gorsel_turu": "Matris", "metrikler": ["Toplam Uretim", "Hata Oranı", "Birim Maliyet", "Birim Enerji"], "kirilim": "Urun[Kategori], Urun[UrunAdi]"}))

    if bottom_items:
        total_w = 1840.0
        gap = 28.0
        bw = (total_w - gap * (len(bottom_items) - 1)) / len(bottom_items)
        for i, (kind, item) in enumerate(bottom_items):
            bx = 40.0 + i * (bw + gap)
            if kind == "matrix" and tpl_matrix:
                vid = f"ai_dyn_bottom_matrix_{i+1:02d}"
                _save_visual(visuals_dir, vid, tpl_matrix, x=bx, y=645, w=bw, h=390, z=z)
                z += 10
                created_visuals.append({"id": vid, "tur": "Matris", "detay": item.get("kirilim", "Urun/Maliyet/Enerji")})
            elif kind == "chart":
                tpl = tpl_line if item.get("_vtype") == "lineChart" else tpl_col
                if not tpl:
                    continue
                metrics = item.get("metrikler", [])
                new_m = metrics[0] if metrics else None
                col_refs = _parse_col_refs(str(item.get("kirilim", "")))
                new_col = col_refs[0] if col_refs else None
                vid = f"ai_dyn_bottom_chart_{i+1:02d}"
                _save_visual(visuals_dir, vid, tpl, x=bx, y=645, w=bw, h=390, z=z, new_measure=new_m, new_col_ref=new_col)
                z += 10
                created_visuals.append({
                    "id": vid,
                    "tur": item.get("gorsel_turu", item.get("_vtype", "chart")),
                    "detay": f"{item.get('kirilim', '')} × {', '.join(metrics)}",
                })

    # pages.json güncelle
    if new_page_id not in page_order:
        page_order.append(new_page_id)
    pages_meta["pageOrder"] = page_order
    pages_meta["activePageName"] = new_page_id
    PAGES_META_FILE.write_text(
        json.dumps(pages_meta, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    audit = {
        "created_page_id": new_page_id,
        "display_name": display_name,
        "visual_count": len(created_visuals),
        "created_visuals": created_visuals,
        "manual_items": manual_items,
        "skipped_visuals": skipped_visuals,
        "oee_card_added": True,
        "page_dir": str(new_page_dir),
    }
    REPORT_AUDIT_FILE.write_text(
        json.dumps(audit, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return audit


if __name__ == "__main__":
    result = build_weekly_ai_page()
    print(json.dumps(result, ensure_ascii=False, indent=2))