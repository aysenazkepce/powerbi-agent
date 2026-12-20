from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from google import genai
from google.genai import types
from PIL import Image
from pptx import Presentation
from pypdf import PdfReader

BASE_DIR = Path(__file__).resolve().parent.parent
SLIDES_DIR = BASE_DIR / "slides"
PROCESSED_DIR = BASE_DIR / "data" / "processed"
TASKS_FILE = PROCESSED_DIR / "latest_tasks.json"

load_dotenv(BASE_DIR / ".env")

SYSTEM_PROMPT = """
Sen uzman bir Microsoft Power BI ödev analiz asistanısın.
Öğretmenin gönderdiği ödev slaytını veya yönergesini dikkatlice oku ve SADECE geçerli JSON formatında şu yapıyı döndür:

{
  "hafta_ozeti": "Ödevin 1-2 cümlelik net özeti",
  "istenen_kpi_ve_olculer": [
    {
      "ad": "Ölçü/KPI adı",
      "aciklama": "Ne hesaplanmalı",
      "olasi_dax_mantigi": "Kısa formül/mantık özeti"
    }
  ],
  "istenen_gorseller_ve_kirilimlar": [
    {
      "gorsel_turu": "Çizgi grafik / Çubuk grafik / Kart / Tablo / Dilimleyici vb.",
      "metrikler": ["Kullanılacak metrik veya sütunlar"],
      "kirilim": "Tarih / MakineID / UrunID / Vardiya vb.",
      "aciklama": "Öğretmenin belirttiği özel detay"
    }
  ],
  "ekstra_istegi_notu": "Öğretmenin 'kendinizden bir ekstra ekleyin' talebine dair tüm detaylar",
  "ozel_kurallar_ve_teslim": ["Teslim formatı, isimlendirme, sayfa sayısı vb. kurallar"]
}

Kurallar:
- Slaytta olmayan şeyleri uydurma; sadece yazan/görünen görevleri çıkar.
- Tüm metinleri Türkçe yaz.
- Yanıt sadece JSON olsun, markdown kod bloğu (```json) ekleme.
""".strip()


def _extract_text_from_pptx(path: Path) -> str:
    prs = Presentation(str(path))
    parts: list[str] = []
    for idx, slide in enumerate(prs.slides, start=1):
        slide_texts: list[str] = []
        for shape in slide.shapes:
            if shape.has_text_frame:
                txt = shape.text_frame.text.strip()
                if txt:
                    slide_texts.append(txt)
            if shape.has_table:
                for row in shape.table.rows:
                    row_txt = " | ".join(cell.text.strip() for cell in row.cells)
                    if row_txt.strip():
                        slide_texts.append(row_txt)
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
            note = slide.notes_slide.notes_text_frame.text.strip()
            if note:
                slide_texts.append(f"[Not]: {note}")
        if slide_texts:
            parts.append(f"--- Slayt {idx} ---\n" + "\n".join(slide_texts))
    return "\n\n".join(parts)


def _extract_text_from_pdf(path: Path) -> str:
    reader = PdfReader(str(path))
    parts: list[str] = []
    for idx, page in enumerate(reader.pages, start=1):
        txt = (page.extract_text() or "").strip()
        if txt:
            parts.append(f"--- Sayfa {idx} ---\n{txt}")
    return "\n\n".join(parts)


def _get_client() -> tuple[genai.Client, str]:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key or "BURAYA_" in api_key:
        raise ValueError(
            "GEMINI_API_KEY bulunamadı! Ana klasördeki '.env' dosyasına gerçek anahtarınızı yazın."
        )
    model_name = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
    return genai.Client(api_key=api_key), model_name


def parse_slide(file_path: str | Path) -> dict[str, Any]:
    """PDF, PPTX, görsel (PNG/JPG/WEBP) veya TXT dosyasını okuyup görev JSON'u üretir."""
    SLIDES_DIR.mkdir(parents=True, exist_ok=True)
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)

    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"Slayt dosyası bulunamadı: {path}")

    client, model_name = _get_client()
    suffix = path.suffix.lower()

    contents: list[Any] = [SYSTEM_PROMPT]

    if suffix == ".pptx":
        text = _extract_text_from_pptx(path)
        if not text:
            raise ValueError("PPTX dosyasından metin okunamadı (tamamı görsel olabilir).")
        contents.append(f"Ödev Slaytı İçeriği ({path.name}):\n\n{text}")

    elif suffix == ".pdf":
        text = _extract_text_from_pdf(path)
        if len(text) >= 40:
            contents.append(f"Ödev PDF İçeriği ({path.name}):\n\n{text}")
        else:
            # Taranmış / görsel ağırlıklı PDF ise doğrudan Gemini'ye PDF olarak ver
            pdf_bytes = path.read_bytes()
            contents.append(
                types.Part.from_bytes(data=pdf_bytes, mime_type="application/pdf")
            )
            contents.append(f"Yukarıdaki PDF dosyasındaki ({path.name}) ödev görevlerini çıkar.")

    elif suffix in {".png", ".jpg", ".jpeg", ".webp"}:
        img = Image.open(path)
        contents.append(img)
        contents.append(f"Yukarıdaki ödev görselindeki ({path.name}) tüm görevleri çıkar.")

    elif suffix in {".txt", ".md"}:
        text = path.read_text(encoding="utf-8")
        contents.append(f"Ödev Yönergesi ({path.name}):\n\n{text}")

    else:
        raise ValueError(f"Desteklenmeyen slayt formatı: {suffix}")

    response = client.models.generate_content(
        model=model_name,
        contents=contents,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.1,
        ),
    )

    raw_text = (response.text or "").strip()
    tasks = json.loads(raw_text)
    tasks["_kaynak_dosya"] = path.name

    TASKS_FILE.write_text(
        json.dumps(tasks, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return tasks


if __name__ == "__main__":
    SLIDES_DIR.mkdir(parents=True, exist_ok=True)
    supported = {".pdf", ".pptx", ".png", ".jpg", ".jpeg", ".webp", ".txt", ".md"}
    candidates = sorted(
        p for p in SLIDES_DIR.iterdir()
        if p.is_file() and p.suffix.lower() in supported
    )
    if not candidates:
        print(f"Test için '{SLIDES_DIR}' klasörüne öğretmeninizin slaytını (PDF/PPTX/görsel) koyup tekrar çalıştırın.")
    else:
        print(f"Okunuyor: {candidates[0].name}")
        result = parse_slide(candidates[0])
        print(json.dumps(result, ensure_ascii=False, indent=2))
        print(f"\nKaydedildi: {TASKS_FILE}")