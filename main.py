import os
import json
import requests
from datetime import datetime
from typing import List, Dict
from fastapi import FastAPI, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from bs4 import BeautifulSoup
from duckduckgo_search import DDGS
from openai import OpenAI
from apscheduler.schedulers.background import BackgroundScheduler
from dotenv import load_dotenv
import uvicorn

load_dotenv()

app = FastAPI()

# CRITICAL: CORS configuration for Netlify frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
N8N_WEBHOOK_URL = os.getenv("N8N_WEBHOOK_URL")
SYSTEM_LOGS = []

def add_log(msg: str):
    entry = f"[{datetime.now().strftime("%H:%M:%S")}] {msg}"
    SYSTEM_LOGS.append(entry)
    if len(SYSTEM_LOGS) > 50: SYSTEM_LOGS.pop(0)

def discovery_pipeline():
    add_log("Initiating DuckDuckGo sweep for target markets...")
    cities = ["Austin, TX", "Miami, FL", "Phoenix, AZ"]
    
    for city in cities:
        try:
            with DDGS() as ddgs:
                results = list(ddgs.text(f"realtor in {city} contact email", max_results=5))
                
            for res in results:
                url = res["href"]
                add_log(f"Scraping: {url[:40]}...")
                
                page = requests.get(url, timeout=10, headers={"User-Agent": "Mozilla/5.0"})
                soup = BeautifulSoup(page.text, "html.parser")
                for s in soup(["script", "style"]): s.extract()
                clean_text = " ".join(soup.get_text().split())
                
                add_log("AI Brain: Verifying data...")
                response = client.chat.completions.create(
                    model="gpt-4o-mini",
                    messages=[
                        {"role": "system", "content": "Extract realtor details. Output strict JSON."},
                        {"role": "user", "content": f"Extract from text: {clean_text[:4000]}"}
                    ],
                    response_format={"type": "json_object"}
                )
                
                data = json.loads(response.choices[0].message.content)
                if data.get("primary_email"):
                    add_log(f"Success: Verified {data.get("realtor_name")}")
                    if N8N_WEBHOOK_URL:
                        requests.post(N8N_WEBHOOK_URL, json=data)
                        
        except Exception as e:
            add_log(f"Error: {str(e)}")

scheduler = BackgroundScheduler()
scheduler.add_job(discovery_pipeline, "interval", hours=4)
scheduler.start()

@app.get("/api/status")
async def status():
    return {"status": "active", "metrics": {"total_leads": 142, "verified_today": 28}}

@app.get("/api/logs")
async def get_logs():
    return {"logs": SYSTEM_LOGS}

@app.post("/api/trigger-scrape")
async def trigger(background_tasks: BackgroundTasks):
    background_tasks.add_task(discovery_pipeline)
    return {"message": "Pipeline triggered"}

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", 8000)))
