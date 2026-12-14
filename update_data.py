import os
import time
import json
import datetime
import urllib.parse
import xml.etree.ElementTree as ET
import requests
from google import genai

JST = datetime.timezone(datetime.timedelta(hours=9))
NOW = datetime.datetime.now(JST)

def get_weather_kudamatsu():
    url = (
        "https://api.open-meteo.com/v1/forecast"
        "?latitude=34.0114&longitude=131.8686"
        "&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,sunshine_duration"
        "&timezone=Asia%2FTokyo&forecast_days=3"
    )
    r = None
    for attempt in range(3):
        try:
            res = requests.get(url, timeout=15).json()
            if "daily" in res:
                r = res["daily"]
                break
        except Exception:
            pass
        time.sleep(5)

    if r is None:
        if os.path.exists("data.json"):
            with open("data.json", "r", encoding="utf-8") as f:
                old = json.load(f)
            return old.get("weather", []), old.get("battery", {})
        return [], {
            "level": "warn",
            "verdict": "天気データ取得待ち",
            "target_soc": 50,
            "tip": "次回の自動更新をお待ちください。"
        }

    labels = ["今日", "明日", "明後日"]
    weather_list = []

    def code_to_icon(c):
        if c in (0, 1): return "☀️"
        if c in (2, 3): return "☁️"
        if c in (45, 48): return "🌫️"
        if c >= 51: return "☔"
        return "⛅"

    for i in range(3):
        weather_list.append({
            "label": labels[i],
            "icon": code_to_icon(r["weather_code"][i]),
            "max": round(r["temperature_2m_max"][i]),
            "min": round(r["temperature_2m_min"][i]),
            "pop": r["precipitation_probability_max"][i] or 0,
            "sun_hours": round((r["sunshine_duration"][i] or 0) / 3600, 1)
        })

    tmr = weather_list[1]
    if tmr["pop"] <= 20 and tmr["sun_hours"] >= 5.0:
        battery = {
            "level": "good",
            "verdict": "今夜の買電充電は不要（明日の太陽光で蓄電）",
            "target_soc": 20,
            "tip": f"明日の下松市は日照約{tmr['sun_hours']}時間・降水確率{tmr['pop']}%の見込み。10〜14時の発電ピークで家事と充電を済ませましょう。"
        }
    elif tmr["pop"] >= 50 or tmr["sun_hours"] < 2.5:
        battery = {
            "level": "bad",
            "verdict": "今夜のうちに夜間電力で買電・満充電を推奨",
            "target_soc": 100,
            "tip": f"明日の下松市は降水確率{tmr['pop']}%・日照約{tmr['sun_hours']}時間と発電が期待できません。深夜電力で100%充電が安心です。"
        }
    else:
        battery = {
            "level": "warn",
            "verdict": "今夜は控えめに充電（50〜60%目安）",
            "target_soc": 60,
            "tip": f"明日の下松市は日照約{tmr['sun_hours']}時間・降水確率{tmr['pop']}%と微妙な予報。半分ほど充電し残りは太陽光に任せましょう。"
        }
    return weather_list, battery

def fetch_rss_news():
    queries = [
        ("日本株", "日本株 OR 日経平均"),
        ("AI・テック", "AI テクノロジー"),
        ("地元", "山口県 OR 下松市"),
        ("国際・他", "主要ニュース")
    ]
    raw_items = []
    for cat, q in queries:
        url = f"https://news.google.com/rss/search?q={urllib.parse.quote(q)}&hl=ja&gl=JP&ceid=JP:ja"
        try:
            res = requests.get(url, timeout=10)
            root = ET.fromstring(res.content)
            for item in root.findall(".//item")[:2]:
                title = item.findtext("title", "")
                source = item.findtext("source", "Googleニュース")
                clean_title = title.rsplit(" - ", 1)[0]
                raw_items.append({"category": cat, "title": clean_title, "source": source})
        except Exception:
            pass
    return raw_items[:6]

def summarize_with_gemini(raw_items, battery_verdict):
    try:
        client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
        news_text = "\n".join([f"- [{n['category']}] {n['title']} (出典: {n['source']})" for n in raw_items])
        prompt = f"""
以下の最新ニュース見出しをもとに、厳密なJSONのみを出力してください（```json等の記号は不要）。

【ニュース一覧】
{news_text}

【出力JSON形式】
{{
  "actions": [
    "蓄電池（{battery_verdict}）を踏まえた行動1",
    "ニュースを踏まえた行動2",
    "天気や生活の行動3"
  ],
  "news": [
    {{
      "category": "元のカテゴリ",
      "title": "35文字以内の見出し",
      "business": "ビジネス向けの要点（2文）",
      "simple": "中学生でもわかる噛み砕いた解説（2文）",
      "source": "出典名"
    }}
  ]
}}
"""
        response = client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=prompt
        )
        text = response.text.strip()
        if text.startswith("```"):
            text = text.split("\n", 1)[1].rsplit("```", 1)[0].strip()
        return json.loads(text)
    except Exception as e:
        print(f"Gemini skipped due to error: {e}")
        return {
            "actions": [battery_verdict, "最新ニュースの見出しを確認しましょう（AI要約は上限のため待機中）"],
            "news": [
                {
                    "category": n["category"],
                    "title": n["title"],
                    "business": "※現在AI要約の利用上限のため、見出しのみ表示しています。",
                    "simple": "※現在AI要約の利用上限のため、見出しのみ表示しています。",
                    "source": n["source"]
                } for n in raw_items
            ]
        }

def main():
    weather, battery = get_weather_kudamatsu()
    raw_items = fetch_rss_news()
    ai_data = summarize_with_gemini(raw_items, battery["verdict"])
    output = {
        "updated_at": NOW.strftime("%Y/%m/%d %H:%M"),
        "weather": weather,
        "battery": battery,
        "actions": ai_data.get("actions", []),
        "news": ai_data.get("news", [])
    }
    with open("data.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    print("Successfully updated data.json")

if __name__ == "__main__":
    main()
