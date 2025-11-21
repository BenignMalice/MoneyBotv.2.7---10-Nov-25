@echo off
echo Starting all services...

REM Start app/main_api.py in a new window
start "Main API" cmd /k ".venv\Scripts\activate.bat && python app/main_api.py"

REM Start hub/command_hub.py in a new window
start "Command Hub" cmd /k ".venv\Scripts\activate.bat && python hub/command_hub.py"

REM Start desktop_agent.py in a new window
start "Desktop Agent" cmd /k ".venv\Scripts\activate.bat && python desktop_agent.py"

REM Start dtms_api_server.py in a new window
start "DTMS API Server" cmd /k ".venv\Scripts\activate.bat && python dtms_api_server.py"

REM Start chatgpt_bot.py in a new window
start "ChatGPT Bot" cmd /k ".venv\Scripts\activate.bat && python chatgpt_bot.py"

REM Start root main_api (port 8010) via uvicorn in a new window
start "Root API (8010)" cmd /k ".venv\Scripts\activate.bat && python -m uvicorn main_api:app --host 0.0.0.0 --port 8010 --reload"

REM Start ngrok in a new window
start "Ngrok" cmd /k ".venv\Scripts\activate.bat && ngrok http 8000 --url=verbally-faithful-monster.ngrok-free.app"

REM Start news feed fetcher in a new window
start "News Feed Fetcher" cmd /k ".venv\Scripts\activate.bat && python fetch_news_feed.py"

REM Start breaking news scraper in a new window
start "Breaking News Scraper" cmd /k ".venv\Scripts\activate.bat && python priority2_breaking_news_scraper.py"

REM Start news sentiment fetcher in a new window
start "News Sentiment Fetcher" cmd /k ".venv\Scripts\activate.bat && python fetch_news_sentiment.py"

REM Open main dashboard in default browser
start "" "http://localhost:8010/"

echo All services started in separate windows.
timeout /t 2 /nobreak >nul

