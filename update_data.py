import os
import json
import datetime
import requests
from google import genai
from google.genai import types

JST = datetime.timezone(datetime.timedelta(hours=9))
NOW = datetime.datetime.now(JST)

def get_weather_kudamatsu():
    url = (
        "https://api.open-meteo.com/v1/forecast"
        "?latitude=34.0114&longitude=131.8686"
        "&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,sunshine_duration"
        "&timezone=Asia%2FTokyo&forecast_days=3"
    )
    r = requests.get(url, timeout=15).json()["daily"]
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

    # 明日の天気から今夜の蓄電池充電を判定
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

def get_news_with_gemini(battery_verdict):
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    prompt = f"""
現在日時: {NOW.strftime('%Y年%m月%d日 %H:%M')} (日本時間)
Google検索を使い、直近24時間以内の最新ニュースを収集して、以下の厳密なJSON形式のみを出力してください（マークダウンの```jsonなどは付けず、純粋なJSONのみ）。

【優先分野】
1. 日本株・為替（日経平均、米国株、ドル円など）
2. AI・テクノロジー
3. 山口県（特に下松市・周南エリア）の地元ニュース
4. その他重要な国内・国際ニュース

【出力JSONスキーマ】
{{
  "actions": [
    "蓄電池アドバイス（{battery_verdict}）を踏まえた今日の行動1",
    "相場やニュースを踏まえた今日の行動2",
    "天気や地元情報を踏まえた今日の行動3"
  ],
  "news": [
    {{
      "category": "日本株" または "AI・テック" または "地元" または "国際・他",
      "title": "35文字以内の簡潔な見出し",
      "business": "ビジネスパーソン向けの要点（2〜3文）",
      "simple": "中学生でもわかる噛み砕いた解説（2〜3文）",
      "source": "参照元のメディア名"
    }}
  ]
}}
※newsは合計5〜6件作成してください。
"""
    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt,
        config=types.GenerateContentConfig(
            tools=[{"google_search": {}}],
            temperature=0.2
        )
    )
    text = response.text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1].rsplit("```", 1)[0].strip()
    return json.loads(text)

def main():
    weather, battery = get_weather_kudamatsu()
    ai_data = get_news_with_gemini(battery["verdict"])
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
