# Builders AI Toolkit (Android / Termux)

Не-root Android (Termux + Shizuku + Wireless ADB) құрылғысында AI видеоларды автоматты жасау, телефон экраны мен Chrome браузерін DOM арқылы басқару және YouTube каналын тікелей API арқылы жүргізуге арналған толық құралдар жиынтығы.

> 📘 **Толық нұсқаулық және 32 нақты «не істемеу керек» ережесі:** [**GUIDE.md**](./GUIDE.md) (орнату, видео өндіру циклі, ақауларды шешу кестесі, абсурдсыз промпт шаблоны, 2K libx264 + RNNoise студиялық дыбыс, Canva Web CDP және PowerPoint Morph видео конвейері).

## Құрылымы

| Бөлім | Сипаттамасы |
|---|---|
| [`android-control-mcp/`](./android-control-mcp/) | **Android Control v3.0 MCP сервері** + **`UiDaemon.java`** (тұрақты `UiAutomation` TCP сервері `127.0.0.1:18766`, ~15 мс рефлекстер, қазақ/кириллица fuzzy matching, `playbooks.json`) + **`chrome_cdp.py`** (Android Chrome DevTools Protocol `127.0.0.1:9222` DOM контроллері) |
| [`youtube-mcp/`](./youtube-mcp/) | **YouTube MCP сервері** (13 құрал, сыртқы пакетсіз, тек `requests`): YouTube Data API v3 + YouTube Analytics API v2 (статистика, удержание/retention, трафик, пікірлер, 4MB chunked видео жүктеу + **`publish_at` таймермен жоспарлау**, SEO өңдеу, OAuth 2.0 PKCE) |
| [`meta-social-mcp/`](./meta-social-mcp/) | **Threads + Instagram MCP сервері** (19 құрал): ресми Threads API v1.0 (мәтін/сурет/видео/тізбек пост, жауаптар, статистика, кілт сөзбен клиент іздеу + Chrome CDP веб-іздеу) + Instagram Login API v22.0 (Reels/фото авто-жүктеу, 1080p FFmpeg дайындау, комментарий/DM оқу және жауап беру, статистика) |
| [`messenger-hub/`](./messenger-hub/) | **24/7 WhatsApp + Telegram MCP хабы** (`server.mjs` Baileys + `tg_bridge.py` Telethon + `Dockerfile` Railway деплойына): экрансыз WhatsApp/Telegram хат оқу-жіберу, соңғы хабарламалар, жеке чаттар тізімі және self-chat жазбалары |
| [`builders-ai/`](./builders-ai/) | **Автономды AI видео, презентация және клиент радары конвейері (0 LLM лимит):** <br>1. `flow_before_after.py` — Google Flow Web-те Chrome CDP арқылы тегін `Nano Banana 3` ДО → ПОСЛЕ суреттерін (`0 кредит`), `9:16` / `16:9` коллаждарын және `Start → End` (немесе тек `Start`) **3–15 сек** (`Omni 1.2 Flash` `Length` слайдері + 45-қадамды актив пикері) видеоларын генерациялау;<br>2. `flow_upscale_all_720p.py` — Google Flow-дың `Download media → 720p Upscaled` AI супер-разрешение арқылы клиптерді 4.5–6.2 Mbps 720p сапаға көтеріп жүктеу;<br>3. `render_viral_shorts.py` — **2K (`1440×2560` VP9-ready)** кадр-бұғатталған `concat` рендері (`hqdn3d`-сіз, `xfade`-сіз, `0:00–0:02` payoff hook, `-14 LUFS` дыбыс, автоматты визуалды таймлайн тексерісі);<br>4. `run_flow_pptx_images.py` + `build_morph_pptx.py` + `render_morph_video.py` — Google Flow (`0 кредит`) арттарынан нағыз **PowerPoint `Morph` (`p159:morph` + `p14:dur`, `!!` объект жұптауы)** `.pptx` презентациясын және **16:9 Full HD / 9:16 TikTok** видеосын рендерлеу (`project_kazakh_history_pptx.json` үлгісімен);<br>5. `canva_web.py` — Android Chrome CDP арқылы толық десктоп `canva.com` редакторын (`iframe[0].contentDocument`, дизайнерлік шаблондар мен 30+ анимация) басқару;<br>6. `find_ai_leads.py` + `blue_ocean_groups.md` — AI-видео, презентация, Reels/Shorts және бот тапсырыстарын **28 Telegram арнасы (Blue Ocean UZ/KG/KZ/AZ + Kaspi/WB/UGC + ТМД) + Kwork + Habr + FL.ru** бойынша word-boundary сүзгісімен ~5 секундта табатын клиент радары;<br>7. `project_pool_bunker_keyframes.json` — таймлапс видео сценарийінің JSON үлгісі |
| [`config/mcp_config.example.json`](./config/mcp_config.example.json) | Antigravity CLI (`~/.gemini/config/mcp_config.json`) конфигурация үлгісі (`android-control`, `youtube`, `meta-social`, `messenger-hub`) |

---

## Жылдам орнату (Termux)

### 1. Тәуелділіктер
```bash
pkg install python ffmpeg ecj dx android-tools
pip install requests aiohttp pillow numpy python-pptx
```

### 2. `UiDaemon` DEX құрастыру (Shizuku LMK-қауіпсіз, <5 сек)
```bash
bash android-control-mcp/build_dex.sh
```

### 3. Android Chrome CDP (`127.0.0.1:9222`) қосу
Бір рет «Отладка по Wi-Fi»-мен жұптап, портты ашыңыз:
```bash
adb pair <IP>:<PAIR_PORT> <6_DIGIT_CODE>
adb connect <IP>:<PORT>
adb forward tcp:9222 localabstract:chrome_devtools_remote
python3 android-control-mcp/chrome_cdp.py tabs
```

### 4. YouTube MCP OAuth баптау
Google Cloud Console-дан Desktop App `client_secret.json` файлын жүктеп (YouTube Data API v3 + YouTube Analytics API қосулы), іске қосыңыз:
```bash
python3 youtube-mcp/auth.py
```

### 5. Автономды 2K видео жасау және клиент табу
```bash
# 1-кезең: 18 тегін ДО -> ПОСЛЕ суреті (0 кредит) + kf_collage.jpg
python3 builders-ai/flow_before_after.py builders-ai/project_pool_bunker_keyframes.json --stage keyframes

# 2-кезең: 16 Start -> End 360p клип (автономды, CDP cookie арқылы жүктеу)
python3 builders-ai/flow_before_after.py builders-ai/project_pool_bunker_keyframes.json --stage videos --from 1 --to 16

# 3-кезең: Google Flow AI 720p Upscaled жүктеу
python3 builders-ai/flow_upscale_all_720p.py

# 4-кезең: 2K (VP9-ready) кадр-бұғатталған concat рендер + таймлайн тексерісі
python3 builders-ai/render_viral_shorts.py

# Қосымша 1: PowerPoint Morph презентация + 16:9 / 9:16 TikTok видео (0 кредит)
python3 builders-ai/run_flow_pptx_images.py builders-ai/project_kazakh_history_pptx.json
python3 builders-ai/build_morph_pptx.py
python3 builders-ai/render_morph_video.py --lang ru --handle @your_handle --gallery

# Қосымша 2: Canva Web десктоп редакторын Chrome CDP арқылы ашу
python3 builders-ai/canva_web.py open https://www.canva.com/presentations/templates/

# Қосымша 3: AI-тапсырыс клиенттерін 28 арна + биржалардан 5 секундта іздеу
python3 builders-ai/find_ai_leads.py
```

---

## Қауіпсіздік
Репозиторийде ешқандай құпия кілттер (`client_secret.json`, `token.json`, API key, cookie) сақталмайды — барлығы `.gitignore` арқылы бұғатталған.
