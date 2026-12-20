from __future__ import annotations

import asyncio
import json
import os
import zipfile
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

from agent import REPORT_FILE, run_powerbi_agent
from audit import AUDIT_MD_FILE, build_audit_report
from data_manager import HISTORY_FILE, RAW_DIR, ingest_weekly_file
from insight_engine import INSIGHTS_FILE, generate_insights
from report_builder import build_weekly_ai_page
from slide_reader import SLIDES_DIR, TASKS_FILE, parse_slide

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DATA_EXTS = {".xlsx", ".xls", ".csv"}
ZIP_EXTS = {".zip"}
SLIDE_EXTS = {".pdf", ".pptx", ".png", ".jpg", ".jpeg", ".webp", ".txt", ".md"}


def _is_authorized(update: Update) -> bool:
    allowed_raw = os.getenv("TELEGRAM_ALLOWED_USER_ID", "").strip()
    if not allowed_raw:
        return True
    user = update.effective_user
    return user is not None and str(user.id) == allowed_raw


async def _send_long_text(update: Update, text: str, chunk_size: int = 3800) -> None:
    if not update.message:
        return
    text = text.strip() or "(Boş yanıt)"
    for i in range(0, len(text), chunk_size):
        await update.message.reply_text(text[i : i + chunk_size])


def _extract_and_ingest_zip(zip_path: Path) -> dict:
    extract_dir = RAW_DIR / "unzipped" / zip_path.stem
    extract_dir.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(zip_path, "r") as zf:
        zf.extractall(extract_dir)

    all_data_files = sorted(
        p for p in extract_dir.rglob("*")
        if p.is_file() and p.suffix.lower() in DATA_EXTS
    )

    yeni_gunler_files = [
        p for p in all_data_files
        if any(part.lower() in {"yeni_gunler", "yeni gunler", "yenigunler"} for part in p.parts)
    ]
    targets = yeni_gunler_files if yeni_gunler_files else all_data_files

    if not targets:
        raise ValueError("ZIP içinde işlenebilir CSV/Excel veri dosyası bulunamadı.")

    total_incoming = 0
    total_added = 0
    total_dups = 0
    last_report: dict = {}

    for idx, fpath in enumerate(targets, start=1):
        is_last = idx == len(targets)
        rep = ingest_weekly_file(fpath, sync_pbi_xlsx=is_last)
        total_incoming += rep["incoming_rows"]
        total_added += rep["added_rows"]
        total_dups += rep["duplicates_removed"]
        last_report = rep

    insights = generate_insights()
    return {
        "files_processed": [p.name for p in targets],
        "used_yeni_gunler": bool(yeni_gunler_files),
        "total_incoming": total_incoming,
        "total_added": total_added,
        "total_dups": total_dups,
        "total_rows_master": last_report.get("total_rows_master", 0),
        "pbi_workbook_sync": last_report.get("pbi_workbook_sync", {}),
        "insights": insights,
    }


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_authorized(update):
        return
    msg = (
        "Power BI Tam Otomatik Agent Bot hazır!\n\n"
        "Komutlar:\n"
        "• .zip / .xlsx / .csv gönder -> Veriyi birleştirir ve Fabrika_Analiz.xlsx (Uretim) günceller.\n"
        "• .pptx / .pdf / fotoğraf gönder -> Görevleri ve DAX listesini çıkarır.\n"
        "• /run -> Power BI Desktop'ı yeniler, DAX ölçülerini doğrular, dinamik PBIR sayfasını üretir ve Görev Denetim Raporu'nu gönderir.\n"
        "• /audit -> Sadece 'Yapılanlar & Kalanlar' denetim raporunu gönderir.\n"
        "• /status -> Güncel durumu gösterir.\n"
        "• /report -> Son ajan karar raporunu gönderir."
    )
    await _send_long_text(update, msg)


async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_authorized(update):
        return

    lines = ["=== Güncel Proje Durumu ==="]
    if HISTORY_FILE.exists():
        history = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        last = history[-1] if history else {}
        lines.append(f"• İşlenen dosya sayısı: {len(history)}")
        lines.append(f"• Toplam master satır: {last.get('total_rows_master', '?')}")
        lines.append(f"• Son veri dosyası: {last.get('source_file', '?')}")
        sync = last.get("pbi_workbook_sync", {})
        if sync:
            lines.append(
                f"• Fabrika_Analiz.xlsx senkronu: {'Başarılı' if sync.get('synced') else sync.get('reason', 'Hayır')}"
            )
    else:
        lines.append("• Henüz veri dosyası yüklenmedi.")

    if TASKS_FILE.exists():
        tasks = json.loads(TASKS_FILE.read_text(encoding="utf-8"))
        lines.append(f"• Son slayt: {tasks.get('_kaynak_dosya', '?')}")
        lines.append(f"• Çıkarılan KPI sayısı: {len(tasks.get('istenen_kpi_ve_olculer', []))}")
        lines.append(f"• Çıkarılan görsel sayısı: {len(tasks.get('istenen_gorseller_ve_kirilimlar', []))}")
    else:
        lines.append("• Henüz slayt yüklenmedi.")

    lines.append(f"• İstatistik analizi: {'Hazır' if INSIGHTS_FILE.exists() else 'Yok'}")
    lines.append(f"• Son ajan raporu: {'Hazır' if REPORT_FILE.exists() else 'Yok'}")
    await _send_long_text(update, "\n".join(lines))


async def cmd_audit(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_authorized(update):
        return
    try:
        audit_md = await asyncio.to_thread(build_audit_report)
        await _send_long_text(update, audit_md)
    except Exception as exc:
        await _send_long_text(update, f"Denetim raporu hatası:\n{exc}")


async def cmd_report(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_authorized(update):
        return
    if not REPORT_FILE.exists():
        await _send_long_text(update, "Henüz bir rapor yok. Önce /run çalıştırın.")
        return
    text = REPORT_FILE.read_text(encoding="utf-8")
    await _send_long_text(update, text)
    if update.message:
        await update.message.reply_document(document=REPORT_FILE.open("rb"), filename=REPORT_FILE.name)


async def cmd_run(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_authorized(update):
        return
    if not update.message:
        return

    if not TASKS_FILE.exists():
        await update.message.reply_text("Önce ödev slaytını gönderin (görev listesi henüz oluşmadı).")
        return
    if not INSIGHTS_FILE.exists():
        await update.message.reply_text("Önce veri dosyasını (.zip/.csv/.xlsx) gönderin.")
        return

    await update.message.reply_text(
        "Tam otomasyon başlatıldı:\n"
        "1) Power BI Desktop'ta Uretim tablosu yenilenip DAX ölçüleri doğrulanıyor...\n"
        "2) Dinamik PBIR rapor sayfası oluşturuluyor...\n"
        "3) Görev Denetim Raporu hazırlanıyor...\n"
        "Lütfen 30-90 saniye bekleyin."
    )

    agent_note = ""
    try:
        agent_report = await run_powerbi_agent(refresh_uretim=True)
        agent_note = agent_report
    except Exception as exc:
        agent_note = f"Power BI Ajan uyarısı:\n{exc}"

    try:
        page_info = await asyncio.to_thread(build_weekly_ai_page)
        page_header = (
            f"Sayfa güncellendi: {page_info['display_name']} "
            f"({page_info['visual_count']} görsel)\n"
            "(Yeni sayfayı görmek için Power BI'da kaydedip .pbip dosyasını yeniden açabilirsiniz.)\n\n"
        )
    except Exception as exc:
        page_header = f"Sayfa oluşturma uyarısı: {exc}\n\n"

    # Görev Denetim Raporu'nu üret ve Telegram'a gönder
    try:
        audit_md = await asyncio.to_thread(build_audit_report)
        await _send_long_text(update, page_header + audit_md)
        if AUDIT_MD_FILE.exists():
            await update.message.reply_document(
                document=AUDIT_MD_FILE.open("rb"),
                filename="latest_audit_report.md",
                caption="Görev Denetim Raporu (Yapılanlar & Kalanlar)",
            )
    except Exception as exc:
        await _send_long_text(update, page_header + f"Denetim raporu hatası: {exc}")

    # Ajanın ürettiği Mühendislik Karar Notu'nu da gönder
    if agent_note:
        await _send_long_text(update, agent_note)


async def handle_file(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_authorized(update):
        return
    if not update.message:
        return

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    SLIDES_DIR.mkdir(parents=True, exist_ok=True)

    if update.message.document:
        doc = update.message.document
        filename = doc.file_name or f"dosya_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        suffix = Path(filename).suffix.lower()
        tg_file = await context.bot.get_file(doc.file_id)
    elif update.message.photo:
        photo = update.message.photo[-1]
        filename = f"slayt_{datetime.now().strftime('%Y%m%d_%H%M%S')}.jpg"
        suffix = ".jpg"
        tg_file = await context.bot.get_file(photo.file_id)
    else:
        return

    if suffix in ZIP_EXTS:
        dest = RAW_DIR / filename
        await tg_file.download_to_drive(custom_path=str(dest))
        await update.message.reply_text(
            f"ZIP paketi alındı: {filename}\n"
            "Açılıyor, Yeni_Gunler CSV'leri birleştiriliyor ve Fabrika_Analiz.xlsx güncelleniyor..."
        )
        try:
            res = await asyncio.to_thread(_extract_and_ingest_zip, dest)
            kpi = res["insights"].get("genel_kpi", {})
            date_rng = res["insights"].get("tarih_araligi", {})
            sync = res.get("pbi_workbook_sync", {})

            reply = (
                f"ZIP paketi başarıyla işlendi!\n"
                f"• Kaynak: {'Yeni_Gunler klasörü' if res['used_yeni_gunler'] else 'Tüm veri dosyaları'}\n"
                f"• İşlenen dosya ({len(res['files_processed'])}): {', '.join(res['files_processed'])}\n"
                f"• Gelen satır: {res['total_incoming']}\n"
                f"• Eklenen yeni satır: {res['total_added']}\n"
                f"• Atlanan mükerrer: {res['total_dups']}\n"
                f"• Toplam master satır: {res['total_rows_master']}\n"
                f"• Tarih aralığı: {date_rng.get('baslangic', '-')} → {date_rng.get('bitis', '-')}\n"
                f"• Fabrika_Analiz.xlsx (Uretim): {'Güncellendi' if sync.get('synced') else sync.get('reason', 'Atlandı')}\n"
            )
            if kpi:
                reply += (
                    "\nGüncel Özet KPI:\n"
                    f"• Toplam Üretim: {kpi.get('toplam_uretim_adet', '-')}\n"
                    f"• Hata Oranı: %{kpi.get('hatali_orani_yuzde', '-')}\n"
                    f"• Kullanılabilirlik: %{kpi.get('kullanilabilirlik_orani_yuzde', '-')}\n"
                    f"• Hedef Gerçekleşme: %{kpi.get('hedef_gerceklesme_yuzde', '-')}\n"
                    f"• Tahmini OEE: %{kpi.get('oee_tahmini_yuzde', '-')}\n"
                )
            reply += "\nŞimdi PowerPoint slaytını gönderin veya /run yazın!"
            await _send_long_text(update, reply)
        except Exception as exc:
            await _send_long_text(update, f"ZIP işleme hatası:\n{exc}")

    elif suffix in DATA_EXTS:
        dest = RAW_DIR / filename
        await tg_file.download_to_drive(custom_path=str(dest))
        await update.message.reply_text(
            f"Veri dosyası alındı: {filename}\n"
            "Birleştirme, Fabrika_Analiz.xlsx senkronizasyonu ve analiz yapılıyor..."
        )
        try:
            report = await asyncio.to_thread(ingest_weekly_file, dest, True)
            insights = await asyncio.to_thread(generate_insights)
            kpi = insights.get("genel_kpi", {})
            sync = report.get("pbi_workbook_sync", {})

            reply = (
                f"Veri işlendi ({filename})!\n"
                f"• Gelen satır: {report['incoming_rows']}\n"
                f"• Eklenen yeni satır: {report['added_rows']}\n"
                f"• Atlanan mükerrer: {report['duplicates_removed']}\n"
                f"• Toplam master satır: {report['total_rows_master']}\n"
                f"• Fabrika_Analiz.xlsx (Uretim): {'Güncellendi' if sync.get('synced') else sync.get('reason', 'Atlandı')}\n"
            )
            if kpi:
                reply += (
                    "\nGüncel Özet KPI:\n"
                    f"• Hata Oranı: %{kpi.get('hatali_orani_yuzde', '-')}\n"
                    f"• Kullanılabilirlik: %{kpi.get('kullanilabilirlik_orani_yuzde', '-')}\n"
                    f"• Tahmini OEE: %{kpi.get('oee_tahmini_yuzde', '-')}\n"
                )
            reply += "\nŞimdi slaytı gönderin veya /run yazın!"
            await _send_long_text(update, reply)
        except Exception as exc:
            await _send_long_text(update, f"Veri işleme hatası:\n{exc}")

    elif suffix in SLIDE_EXTS:
        dest = SLIDES_DIR / filename
        await tg_file.download_to_drive(custom_path=str(dest))
        await update.message.reply_text(f"Slayt alındı: {filename}\nGörevler çıkarılıyor...")
        try:
            tasks = await asyncio.to_thread(parse_slide, dest)
            kpis = [k.get("ad", "") for k in tasks.get("istenen_kpi_ve_olculer", [])]
            gorsel_sayisi = len(tasks.get("istenen_gorseller_ve_kirilimlar", []))
            reply = (
                f"Slayt okundu: {filename}\n"
                f"• Özet: {tasks.get('hafta_ozeti', '')}\n"
                f"• Tespit edilen KPI ({len(kpis)}): {', '.join(kpis)}\n"
                f"• Tespit edilen görsel isteği: {gorsel_sayisi}\n\n"
                "Power BI Desktop açıkken /run yazarak tüm otomasyonu başlatın!"
            )
            await _send_long_text(update, reply)
        except Exception as exc:
            await _send_long_text(update, f"Slayt okuma hatası:\n{exc}")
    else:
        await update.message.reply_text(
            f"Desteklenmeyen dosya türü ({suffix}).\n"
            f"Veri: .zip, {', '.join(sorted(DATA_EXTS))}\n"
            f"Slayt: {', '.join(sorted(SLIDE_EXTS))}"
        )


def main() -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token or "BURAYA_" in token:
        raise ValueError(
            "TELEGRAM_BOT_TOKEN bulunamadı! Ana klasördeki '.env' dosyasına BotFather token'ınızı ekleyin."
        )

    app = Application.builder().token(token).build()
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(CommandHandler("audit", cmd_audit))
    app.add_handler(CommandHandler("report", cmd_report))
    app.add_handler(CommandHandler("run", cmd_run))
    app.add_handler(MessageHandler(filters.Document.ALL | filters.PHOTO, handle_file))

    print("Tam Otomatik Power BI Agent Bot (Dinamik Grafik + Denetim Raporlu) çalışıyor... (Ctrl + C)")
    app.run_polling()


if __name__ == "__main__":
    main()