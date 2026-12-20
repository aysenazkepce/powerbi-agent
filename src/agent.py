from __future__ import annotations

import asyncio
import json
import os
import re
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

BASE_DIR = Path(__file__).resolve().parent.parent
PROCESSED_DIR = BASE_DIR / "data" / "processed"
TASKS_FILE = PROCESSED_DIR / "latest_tasks.json"
INSIGHTS_FILE = PROCESSED_DIR / "latest_insights.json"
REPORT_FILE = PROCESSED_DIR / "latest_agent_report.md"

load_dotenv(BASE_DIR / ".env")

UNSUPPORTED_SCHEMA_KEYS = {
    "$schema",
    "$id",
    "$ref",
    "additionalProperties",
    "default",
    "examples",
}

ALLOWED_TOOLS = {
    "accept_eula",
    "connection_operations",
    "table_operations",
    "column_operations",
    "measure_operations",
    "relationship_operations",
    "dax_query_operations",
    "partition_operations",
}


def find_pbi_mcp_command() -> tuple[str, list[str]]:
    override = os.getenv("PBI_MCP_EXE", "").strip()
    if override and Path(override).exists():
        return override, ["--start"]

    vscode_ext_dir = Path.home() / ".vscode" / "extensions"
    if vscode_ext_dir.exists():
        matches = sorted(
            vscode_ext_dir.glob("analysis-services.powerbi-modeling-mcp-*/**/powerbi-modeling-mcp.exe"),
            reverse=True,
        )
        if matches:
            return str(matches[0]), ["--start"]

    raise FileNotFoundError(
        "powerbi-modeling-mcp.exe bulunamadı! VS Code'da 'Power BI Authoring MCP Server' "
        "eklentisinin kurulu olduğundan emin olun."
    )


def _clean_schema(node: Any) -> Any:
    if isinstance(node, dict):
        cleaned: dict[str, Any] = {}
        for k, v in node.items():
            if k in UNSUPPORTED_SCHEMA_KEYS:
                continue
            cleaned[k] = _clean_schema(v)
        return cleaned
    if isinstance(node, list):
        return [_clean_schema(item) for item in node]
    return node


def _build_gemini_tools(mcp_tools: list[Any]) -> tuple[types.Tool, int]:
    declarations: list[types.FunctionDeclaration] = []
    for t in mcp_tools:
        if t.name not in ALLOWED_TOOLS:
            continue
        raw_schema = getattr(t, "input_schema", None) or getattr(t, "inputSchema", None)
        schema = _clean_schema(raw_schema) if raw_schema else {"type": "object", "properties": {}}
        declarations.append(
            types.FunctionDeclaration(
                name=t.name,
                description=(t.description or "")[:600],
                parameters_json_schema=schema,
            )
        )
    return types.Tool(function_declarations=declarations), len(declarations)


def _extract_mcp_text(result: Any) -> str:
    parts: list[str] = []
    for item in getattr(result, "content", []) or []:
        text = getattr(item, "text", None)
        if text:
            parts.append(text)
    if not parts:
        return json.dumps({"ok": True, "raw": str(result)}, ensure_ascii=False)
    return "\n".join(parts)


async def _call_gemini_with_retry(
    client: genai.Client,
    model_name: str,
    contents: list[types.Content],
    config: types.GenerateContentConfig,
    max_retries: int = 5,
) -> Any:
    for attempt in range(1, max_retries + 1):
        try:
            return client.models.generate_content(
                model=model_name,
                contents=contents,
                config=config,
            )
        except genai_errors.ClientError as exc:
            msg = str(exc)
            if "429" in msg or "RESOURCE_EXHAUSTED" in msg:
                m = re.search(r"retry in (\d+(?:\.\d+)?)s", msg, re.IGNORECASE)
                wait_sec = int(float(m.group(1))) + 5 if m else 45
                print(f"  [Kota limiti 429] {wait_sec} sn bekleniyor (deneme {attempt}/{max_retries})...")
                await asyncio.sleep(wait_sec)
                continue
            raise
    raise RuntimeError("Gemini API kota limiti nedeniyle maksimum yeniden deneme sayısı aşıldı.")


async def run_powerbi_agent(max_steps: int = 22, refresh_uretim: bool = True) -> str:
    if not TASKS_FILE.exists():
        raise FileNotFoundError("Önce 'python src/slide_reader.py' çalıştırın.")
    if not INSIGHTS_FILE.exists():
        raise FileNotFoundError("Önce 'python src/insight_engine.py' çalıştırın.")

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise ValueError("GEMINI_API_KEY bulunamadı (.env dosyasını kontrol edin).")
    model_name = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()

    tasks = json.loads(TASKS_FILE.read_text(encoding="utf-8"))
    insights = json.loads(INSIGHTS_FILE.read_text(encoding="utf-8"))

    command, args = find_pbi_mcp_command()
    print(f"MCP Sunucusu bulundu: {command}")

    server_params = StdioServerParameters(command=command, args=args)
    client = genai.Client(api_key=api_key)

    refresh_rule = (
        "2. Bağlandıktan sonra 'partition_operations' aracında operation='RefreshWithXMLA' "
        "(ASLA RefreshWithAPI değil!) kullanarak 'Uretim' tablosunu YENİLE ki "
        "Fabrika_Analiz.xlsx içindeki tüm yeni satırlar (3.528 kayıt) modele yüklensin.\n"
        if refresh_uretim
        else "2. Tablo yenilemeyi atla.\n"
    )

    system_instruction = (
        "Sen Power BI Desktop'a MCP üzerinden doğrudan bağlı otonom bir BI Mühendisisin. "
        "Kurallar:\n"
        "1. Önce yerel Power BI Desktop örneğini listele, gerekirse EULA kabul et ve bağlan.\n"
        + refresh_rule
        + "3. Mevcut tabloları, sütunları, ilişkileri ve ölçüleri kontrol et.\n"
        "4. 'Uretim' tablosunda eksik olan tüm DAX ölçülerini doğru formülle oluştur veya varsa kontrol et:\n"
        "   - Kayit Sayisi = COUNTROWS(Uretim)\n"
        "   - Son Tarih = MAX(Uretim[Tarih])\n"
        "   - Tekrar Farki = COUNTROWS(Uretim) - DISTINCTCOUNT(Uretim[KayitID])\n"
        "   - Durus Orani = DIVIDE(SUM(Uretim[DurusDakika]), SUM(Uretim[PlanDakika]))  (format: 0.00%)\n"
        "   - Son Gun Hata = VAR d = MAX(Uretim[Tarih]) RETURN CALCULATE([Hata Oranı], Uretim[Tarih] = d)  (format: 0.00%)\n"
        "   - Onceki 7 Gun Hata = VAR d = MAX(Uretim[Tarih]) RETURN CALCULATE([Hata Oranı], FILTER(ALL(Uretim[Tarih]), Uretim[Tarih] >= d - 7 && Uretim[Tarih] < d))  (format: 0.00%)\n"
        "   - 7 Gun Hata = VAR d = MAX(Uretim[Tarih]) RETURN CALCULATE([Hata Oranı], FILTER(ALL(Uretim[Tarih]), Uretim[Tarih] >= d - 6 && Uretim[Tarih] <= d))  (format: 0.00%)\n"
        "   - Kullanilabilirlik Orani = DIVIDE(SUM(Uretim[PlanDakika]) - SUM(Uretim[DurusDakika]), SUM(Uretim[PlanDakika]))  (format: 0.00%)\n"
        "   - Kalite Orani = DIVIDE([Toplam Uretim] - [Hatali], [Toplam Uretim])  (format: 0.00%)\n"
        "   - OEE Orani = [Kullanilabilirlik Orani] * [Hedef Oranı] * [Kalite Orani]  (format: 0.00%)\n"
        "   Not: Modelde ölçü adı 'Hata Orani' ise (noktalı i), formüllerde o gerçek adı kullan.\n"
        "5. Eklediğin veya güncellediğin ölçüleri dax_query_operations ile test edip değerlerini doğrula.\n"
        "6. KESİNLİKLE uydurma oran kullanma; sayılar latest_insights.json ile tutarlı olmalı.\n"
        "7. Bitince Türkçe Markdown formatında: (a) Yapılan Görevler Kontrol Listesi (✅), (b) Doğrulanmış KPI Tablosu, "
        "(c) 3 Bulgu + 3 Aksiyon Önerisi içeren Mühendislik Karar Notu yaz."
    )

    user_prompt = (
        f"Açık Power BI Desktop modelini RefreshWithXMLA ile yenile, tüm ölçüleri oluştur/güncelle ve doğrula.\n\n"
        f"=== ÖDEV GÖREVLERİ ===\n{json.dumps(tasks, ensure_ascii=False, indent=2)}\n\n"
        f"=== İSTATİSTİKSEL BULGULAR ===\n{json.dumps(insights, ensure_ascii=False, indent=2)}\n"
    )

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools_response = await session.list_tools()
            gemini_tool, selected_count = _build_gemini_tools(tools_response.tools)
            active_names = [t.name for t in tools_response.tools if t.name in ALLOWED_TOOLS]
            print(f"{len(tools_response.tools)} araçtan {selected_count} aktif: {active_names}")

            config = types.GenerateContentConfig(
                system_instruction=system_instruction,
                tools=[gemini_tool],
                temperature=0.1,
            )

            contents: list[types.Content] = [
                types.Content(role="user", parts=[types.Part.from_text(text=user_prompt)])
            ]

            final_text = ""
            empty_nudges = 0

            for step in range(1, max_steps + 1):
                print(f"[Adım {step}/{max_steps}] Gemini düşünüyor...")
                response = await _call_gemini_with_retry(client, model_name, contents, config)

                candidate = response.candidates[0]
                if candidate.content:
                    contents.append(candidate.content)

                function_calls = response.function_calls
                if not function_calls:
                    text = (response.text or "").strip()
                    if text:
                        final_text = text
                        break
                    empty_nudges += 1
                    print(f"  [Uyarı] Boş yanıt alındı (finish={candidate.finish_reason}), devam ettiriliyor ({empty_nudges}/2)...")
                    if empty_nudges > 2:
                        break
                    contents.append(
                        types.Content(
                            role="user",
                            parts=[
                                types.Part.from_text(
                                    text=(
                                        "Boş yanıt verdin. Lütfen ölçüleri doğrula ve Türkçe Markdown "
                                        "görev kontrol listesi + 3 Bulgu / 3 Öneri karar notunu yaz."
                                    )
                                )
                            ],
                        )
                    )
                    continue

                tool_response_parts: list[types.Part] = []
                for call in function_calls:
                    call_args = dict(call.args or {})
                    print(f"  -> MCP: {call.name}({json.dumps(call_args, ensure_ascii=False)[:160]})")
                    try:
                        mcp_result = await session.call_tool(call.name, arguments=call_args)
                        result_text = _extract_mcp_text(mcp_result)
                        print(f"     [Sonuç]: {result_text.replace(chr(10), ' ')[:140]}")
                        payload = {"result": result_text[:4000]}
                    except Exception as exc:
                        print(f"     [Hata]: {exc}")
                        payload = {"error": str(exc)}

                    tool_response_parts.append(
                        types.Part.from_function_response(
                            name=call.name,
                            response=payload,
                        )
                    )

                contents.append(types.Content(role="user", parts=tool_response_parts))
                await asyncio.sleep(1.5)

            if not final_text:
                final_text = (
                    "Ajan nihai metin raporu üretmeden durdu. Lütfen Power BI Desktop içindeki "
                    "Uretim tablosundaki yeni ölçüleri kontrol edin."
                )

            REPORT_FILE.write_text(final_text, encoding="utf-8")
            return final_text


if __name__ == "__main__":
    report = asyncio.run(run_powerbi_agent())
    print("\n" + "=" * 60)
    print(report)
    print("=" * 60)
    print(f"\nRapor kaydedildi: {REPORT_FILE}")