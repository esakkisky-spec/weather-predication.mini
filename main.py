import sqlite3
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from fastapi.middleware.cors import CORSMiddleware

import requests
import os
from dotenv import load_dotenv

load_dotenv()
app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

def init_db():
    conn = sqlite3.connect('weather.db')
    conn.execute('CREATE TABLE IF NOT EXISTS alerts (id INTEGER PRIMARY KEY, msg TEXT)')
    conn.close()

init_db()

import concurrent.futures

def map_weather_code(code):
    if code == 0: return "clear sky"
    if code in [1, 2, 3]: return "partly cloudy"
    if code in [45, 48]: return "fog"
    if code in [51, 53, 55, 56, 57]: return "drizzle"
    if code in [61, 63, 65, 66, 67]: return "rain"
    if code in [71, 73, 75, 77, 85, 86]: return "snow"
    if code in [80, 81, 82]: return "rain showers"
    if code in [95, 96, 99]: return "thunderstorm"
    return "unknown"

@app.get("/api/weather")
def get_weather(lat: float = 40.7128, lon: float = -74.0060):
    params = {
        "latitude": lat,
        "longitude": lon,
        "current": "temperature_2m,relative_humidity_2m,wind_speed_10m,weather_code,uv_index,visibility",
        "hourly": "temperature_2m",
        "daily": "temperature_2m_max,temperature_2m_min,weather_code",
        "past_days": 2,
        "timezone": "auto"
    }
    response = requests.get("https://api.open-meteo.com/v1/forecast", params=params)
    if response.status_code != 200:
        raise HTTPException(status_code=response.status_code, detail="Weather data fetch failed")
    data = response.json()
    
    current = data.get("current", {})
    hourly = data.get("hourly", {})
    daily = data.get("daily", {})
    
    w_codes = daily.get("weather_code", [])
    max_temps = daily.get("temperature_2m_max", [])
    min_temps = daily.get("temperature_2m_min", [])
    
    timeline = []
    labels = ["2 Days Ago", "Yesterday", "Today", "Tomorrow", "In 2 Days"]
    for i in range(min(5, len(max_temps))):
        timeline.append({
            "label": labels[i] if i < len(labels) else f"Day {i}",
            "max": max_temps[i],
            "min": min_temps[i],
            "desc": map_weather_code(w_codes[i]) if i < len(w_codes) else "unknown",
            "current_temp": current.get("temperature_2m", 0) if i == 2 else round((max_temps[i] + min_temps[i]) / 2, 1)
        })
    
    return {
        "current": {
            "temp": current.get("temperature_2m", 0),
            "humidity": current.get("relative_humidity_2m", 0),
            "wind_speed": current.get("wind_speed_10m", 0),
            "uvi": current.get("uv_index", 0),
            "visibility": current.get("visibility", 0),
            "weather": [{"description": map_weather_code(current.get("weather_code", 0))}]
        },
        "hourly": hourly.get("temperature_2m", []),
        "daily": [{"temp": {"max": max_t, "min": min_t}} for max_t, min_t in zip(max_temps, min_temps)],
        "timeline": timeline
    }

@app.get("/api/geocode")
def geocode(city: str):
    geo_url = "https://geocoding-api.open-meteo.com/v1/search"
    params = {"name": city, "count": 1, "language": "en", "format": "json"}
    response = requests.get(geo_url, params=params)
    if response.status_code != 200 or "results" not in response.json() or not response.json()["results"]:
        raise HTTPException(status_code=404, detail="City not found")
    data = response.json()["results"][0]
    return {"lat": data["latitude"], "lon": data["longitude"], "name": data["name"]}

@app.get("/api/multi-weather")
def get_multi_weather(cities: str = "London,New York,Tokyo,Paris"):
    city_list = [c.strip() for c in cities.split(",")]
    
    def fetch_city(city):
        try:
            geo_params = {"name": city, "count": 1}
            geo_resp = requests.get("https://geocoding-api.open-meteo.com/v1/search", params=geo_params)
            if geo_resp.status_code != 200 or "results" not in geo_resp.json() or not geo_resp.json()["results"]:
                return None
            data = geo_resp.json()["results"][0]
            lat, lon, name = data["latitude"], data["longitude"], data["name"]
            
            w_params = {
                "latitude": lat,
                "longitude": lon,
                "current": "temperature_2m,weather_code"
            }
            w_resp = requests.get("https://api.open-meteo.com/v1/forecast", params=w_params)
            if w_resp.status_code == 200:
                current = w_resp.json().get("current", {})
                return {
                    "name": name,
                    "temp": current.get("temperature_2m", 0),
                    "desc": map_weather_code(current.get("weather_code", 0)),
                    "lat": lat,
                    "lon": lon
                }
        except Exception:
            pass
        return None

    results = []
    with concurrent.futures.ThreadPoolExecutor() as executor:
        for res in executor.map(fetch_city, city_list):
            if res:
                results.append(res)
    return results

@app.post("/api/logs")
async def log_search(city: str):
    with open("search_history.txt", "a") as f:
        f.write(f"Search for {city}\n")
    return {"status": "logged"}

@app.post("/api/alerts")
async def create_alert(msg: str):
    conn = sqlite3.connect('weather.db')
    conn.execute('INSERT INTO alerts (msg) VALUES (?)', (msg,))
    conn.commit()
    conn.close()
    return {"status": "alert created"}

@app.get("/api/alerts")
async def get_alerts():
    conn = sqlite3.connect('weather.db')
    cursor = conn.execute('SELECT msg FROM alerts')
    alerts = [{"msg": row[0]} for row in cursor.fetchall()]
    conn.close()
    return alerts

@app.get("/", response_class=HTMLResponse)
async def read_index():
    with open("index.html", "r") as f:
        return f.read()

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)
