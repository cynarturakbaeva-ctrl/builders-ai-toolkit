# Builders AI Toolkit (Android / Termux)

Не-root Android (Termux + Shizuku + Wireless ADB) құрылғысында AI видеоларды автоматты жасау, телефон экраны мен Chrome браузерін DOM арқылы басқару және YouTube каналын тікелей API арқылы жүргізуге арналған толық құралдар жиынтығы.

> 📘 **Толық нұсқаулық және 19 нақты «не істемеу керек» ережесі:** [**GUIDE.md**](./GUIDE.md) (орнату, видео өндіру циклі, ақауларды шешу кестесі, абсурдсыз промпт шаблоны).

## Құрылымы

| Бөлім | Сипаттамасы |
|---|---|
| [`android-control-mcp/`](./android-control-mcp/) | **Android Control v3.0 MCP сервері** + **`UiDaemon.java`** (тұрақты `UiAutomation` TCP сервері `127.0.0.1:18766`, ~15 мс рефлекстер, қазақ/кириллица fuzzy matching, `playbooks.json`) + **`chrome_cdp.py`** (Android Chrome DevTools Protocol `127.0.0.1:9222` DOM контроллері) |
| [`youtube-mcp/`](./youtube-mcp/) | **YouTube MCP сервері** (13 құрал, сыртқы пакетсіз, тек `requests`): YouTube Data API v3 + YouTube Analytics API v2 (статистика, удержание/retention, трафик, пікірлер, 4MB chunked видео жүктеу + **`publish_at` таймермен жоспарлау**, SEO өңдеу, OAuth 2.0 PKCE) |
| [`meta-social-mcp/`](./meta-social-mcp/) | **Threads + Instagram MCP сервері** (19 құрал): ресми Threads API v1.0 (мәтін/сурет/видео/тізбек пост, жауаптар, статистика, кілт сөзбен клиент іздеу + Chrome CDP веб-іздеу) + Instagram Login API v22.0 (Reels/фото авто-жүктеу, 1080p FFmpeg дайындау, комментарий/DM оқу және жауап беру, статистика) |
| [`builders-ai/`](./builders-ai/) | **Автономды AI видео конвейері (0 LLM лимит):** <br>1. `flow_before_after.py` — Google Flow Web-те Chrome CDP арқылы тегін `Nano Banana 3` ДО → ПОСЛЕ суреттерін (`0 кредит`) + `Start → End` 360p видеоларын генерациялау;<br>2. `flow_upscale_all_720p.py` — Google Flow-дың **ТЕГІН (`0 кредит`) `Download media → 720p Upscaled`** AI супер-разрешение арқылы 16 клипті 4.5–6.2 Mbps 720p сапаға көтеріп жүктеу;<br>3. `render_viral_shorts.py` — 50 секундтық вирустық **2K (`1440×2560` VP9-ready)** Shorts рендері (кадр-бұғатталған `concat`, `0:00–0:02` payoff hook, динамикалық таймлапс, `-14 LUFS` дыбыс, визуалды таймлайн тексерісі);<br>4. `pro_montage.py`, `gemini_cloud_montage.py`, `project_pool_bunker_keyframes.json` — қосымша QC, 2-мин монтаж және сценарий үлгісі |
| [`config/mcp_config.example.json`](./config/mcp_config.example.json) | Antigravity CLI (`~/.gemini/config/mcp_config.json`) конфигурация үлгісі |

---

## Жылдам орнату (Termux)

### 1. Тәуелділіктер
```bash
pkg install python ffmpeg ecj dx android-tools
pip install requests aiohttp pillow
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

### 5. Автономды 2 минуттық видео жасау
```bash
# 1-кезең: 18 тегін ДО -> ПОСЛЕ суреті (0 кредит) + kf_collage.jpg
python3 builders-ai/flow_before_after.py builders-ai/project_pool_bunker_keyframes.json --stage keyframes

# 2-кезең: 16 Start -> End 360p клип (автономды, CDP cookie арқылы жүктеу)
python3 builders-ai/flow_before_after.py builders-ai/project_pool_bunker_keyframes.json --stage videos --from 1 --to 16

# 3-кезең: QC коллаж + 1080p Pro монтаж (жергілікті FFmpeg немесе Gemini Neon бұлты)
python3 builders-ai/pro_montage.py builders-ai/project_pool_bunker_keyframes.json qc
python3 builders-ai/pro_montage.py builders-ai/project_pool_bunker_keyframes.json render
# немесе бұлтта:
# python3 builders-ai/gemini_cloud_montage.py /path/to/clips_16.zip --out /sdcard/Download/output_1080p.mp4
```

---

## Қауіпсіздік
Репозиторийде ешқандай құпия кілттер (`client_secret.json`, `token.json`, API key, cookie) сақталмайды — барлығы `.gitignore` арқылы бұғатталған.
