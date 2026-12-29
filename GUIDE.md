# Builders AI Toolkit — Толық тәжірибелік нұсқаулық және қателерден сақтану ережелері

Бұл нұсқаулық **не-root Android (Termux + Shizuku + Wireless ADB)** телефонында AI видео өндіру, телефон мен Chrome браузерін автоматты басқару және YouTube каналын жүргізу кезінде нақты тәжірибеде анықталған **барлық жұмыс істейтін әдістер мен жібермеу керек қателерді** жинақтайды.

---

## 1. Жүйе архитектурасы (4 деңгей)

| Деңгей | Құрал | Не үшін қолданылады | Жылдамдығы |
|---|---|---|---|
| **0. API (Экрансыз)** | `youtube-mcp/`, `meta-social-mcp/`, `messenger-hub/` | YouTube статистика/Analytics/жүктеу, Threads/Instagram пост/іздеу, 24/7 WhatsApp + Telegram хат алмасу | ~0.5 сек |
| **1. Chrome DOM (CDP)** | `android-control-mcp/chrome_cdp.py` | Барлық веб-сайттар: Google Flow Web, Google Cloud, YouTube Studio Web (**барлық Google аккаунттары дайын!**) | ~30–50 мс |
| **2. Native Android UI** | `android-control-mcp/UiDaemon.java` + `server.py` | Native қосымшалар (WhatsApp Document, Telegram, т.б.): мәтінмен басу, теру, playbook | ~15–50 мс |
| **3. Автономды AI Конвейер** | `builders-ai/flow_before_after.py` + `render_viral_shorts.py` + `build_morph_pptx.py` + `render_morph_video.py` + `canva_web.py` + `find_ai_leads.py` | **0 LLM лимитпен** тегін суреттер + 3–15с клиптер + 2K `libx264` монтаж + Cinema PowerPoint `Morph` `.pptx`/видео + Canva Web CDP + Blue Ocean клиент радары | ~2–30 мин |

---

## 2. Қадам-қадаммен толық іске қосу нұсқаулығы

### 2.1. Termux ортасын дайындау
```bash
pkg update && pkg install -y python ffmpeg ecj dx android-tools termux-api
pip install requests aiohttp pillow
termux-setup-storage
```

### 2.2. `UiDaemon` DEX құрастыру (Shizuku-қауіпсіз)
```bash
bash android-control-mcp/build_dex.sh
```
> **Маңызды:** `UiDaemon`-ды `/data/local/tmp/ui_daemon.dex` ішіне көшіргенде Android 14+ талаптары бойынша бұрынғы read-only файлды алдымен өшіріп (`rm -f`), жаңасына **`chmod 444`** қою міндетті!

### 2.3. Wireless ADB + Chrome CDP (`127.0.0.1:9222`) қосу
Бұл телефондағы **өз Android Chrome-ыңызды** (барлық Google аккаунттары, Flow, Gemini, YouTube Studio логинмен дайын!) DOM арқылы басқаруға мүмкіндік береді.

1. **Бір реттік жұптау (мәңгі сақталады):**
   - **Termux**-ты соңғы қосымшалардан (`≡` → `⋮`) **«Плавающее окно» (қалқымалы терезе)** немесе **«Разделение экрана»** күйінде ашыңыз.
   - **Настройки → Для разработчиков → Отладка по Wi-Fi → Подключить устройство с помощью кода подключения** басыңыз (терезені жаппаңыз!).
   - Қалқымалы Termux ішінде теріңіз:
     ```bash
     adb pair <IP>:<КОД_ПОРТЫ> <6_САНДЫ_КОД>
     ```
2. **Жалғану және Chrome CDP ашу (әр Wi-Fi ауысқанда тек `connect` + `forward`):**
   ```bash
   adb connect <IP>:<НЕГІЗГІ_ПОРТ>
   adb forward tcp:9222 localabstract:chrome_devtools_remote
   python3 android-control-mcp/chrome_cdp.py version
   python3 android-control-mcp/chrome_cdp.py tabs
   ```

### 2.4. YouTube MCP OAuth 2.0 баптау
1. [Google Cloud Console](https://console.cloud.google.com)-да жоба ашып, екі API-ді **Enable** етіңіз:
   - **YouTube Data API v3**
   - **YouTube Analytics API**
2. **Google Auth Platform → Overview → Get started**: External таңдап сақтаңыз.
3. **Audience → Test users → + Add users**: YouTube каналыңыз тіркелген **өз Gmail поштаңызды міндетті түрде қосыңыз!**
4. **Clients → Create Client → Desktop app → Download JSON** (файл `/sdcard/Download/` ішіне түседі).
5. Termux-та 1 рет кіріңіз (`auth.py` файлды `/sdcard/Download/` ішінен өзі тауып `0600` құқығымен сақтайды):
   ```bash
   python3 youtube-mcp/auth.py
   python3 youtube-mcp/auth.py --status
   ```
6. `~/.gemini/config/mcp_config.json` ішіне `config/mcp_config.example.json` үлгісі бойынша `android-control` пен `youtube` серверлерін тіркеңіз.

### 2.5. Автономды 2 минуттық видео өндіру циклі (0 LLM лимит!)
1. **Тақырып зерттеу (YouTube API):** ең көп қаралым жинаған тақырыптарды `youtube-mcp` (`search_youtube` + `list_videos`) арқылы таңдаңыз.
2. **Сценарий JSON дайындау:** `builders-ai/project_pool_bunker_keyframes.json` үлгісімен 18 `keyframes` + 16 `clips` жазыңыз.
3. **1-кезең — 18 тегін ДО → ПОСЛЕ суреті (`Nano Banana 3`, `0 кредит`, ~6 мин):**
   ```bash
   adb shell 'svc power stayon true; am start -n com.android.chrome/com.google.android.apps.chrome.Main'
   python3 -u builders-ai/flow_before_after.py builders-ai/project_pool_bunker_keyframes.json --stage keyframes
   ```
   > Дайын болғанда **`kf_collage.jpg`** ашып тексеріңіз — егер қайсыбір суретте брак болса, видеоға кредит кетірмей тұрып тек сол суретті қайта жасаңыз!
4. **2-кезең — 16 `Start → End` 360p видео (`Omni 1.2 Flash`, `8 кредит/клип`, ~13 мин):**
   ```bash
   python3 -u builders-ai/flow_before_after.py builders-ai/project_pool_bunker_keyframes.json --stage videos --from 1 --to 16
   ```
5. **3-кезең — Google Flow AI `720p Upscaled` жүктеу:**
   ```bash
   python3 -u builders-ai/flow_upscale_all_720p.py
   ```
   > Әр клип `4.5–6.2 Mbps` 720p AI супер-разрешение сапасына көтеріледі (кредит қорын ескеріңіз: Omni 1.2 Flash-та 5 кредит алуы мүмкін).
6. **4-кезең — Кадр-бұғатталған 2K `libx264` рендер + визуалды таймлайн QC (`hqdn3d`-сіз, `xfade`-сіз!):**
   ```bash
   python3 -u builders-ai/render_viral_shorts.py
   ```
   > Скрипт `assert abs(v_dur - a_dur) < 0.15` тексерісін және `verify_timeline.jpg` коллажын автоматты жасайды. Егер 1–2 клипте брак көрінсе, `state.json`-нан сол клип ID-ін өшіріп, `--from N --to N` арқылы тек соны қайта жасаңыз.
7. **5-кезең — Галереяға шығару:**
   ```bash
   cp /sdcard/Download/BuildersAI_Pool_Bunker_Shorts_2K.mp4 /sdcard/DCIM/
   termux-media-scan /sdcard/DCIM/BuildersAI_Pool_Bunker_Shorts_2K.mp4
   adb shell content call --uri content://media --method scan_file --arg /storage/emulated/0/DCIM/BuildersAI_Pool_Bunker_Shorts_2K.mp4
   ```
8. **Экранды қалыпқа келтіру:**
   ```bash
   adb shell svc power stayon false
   ```

---

## 3. ⚠️ ЖІБЕРМЕУ КЕРЕК 32 НАҚТЫ ҚАТЕ (Тәжірибеден алынған!)

### 🎬 А. AI Видео және Промпт қателері (абсурдты 0-ге түсіру)

1. **❌ Промптта `"tripod"` сөзін жазу**
   - *Не болады:* AI видеоның ішіне кәдімгі физикалық штатив (тренога) салып қояды.
   - *✅ Дұрыс:* Әрқашан `"Static fixed camera"` немесе `"Locked-off architectural camera"` деп жазыңыз.

2. **❌ Google Flow-дың «Увеличить длину» (Extend) функциясын қолдану**
   - *Не болады:* 2–3 созудан кейін сапа бұлыңғырланып, түстер мен құрылыс геометриясы «еріп» кетеді.
   - *✅ Дұрыс:* Әр сахнаны бөлек **`Frames (Start → End)`** клипімен жасап, FFmpeg-те кадр-бұғатталған `concat` (Annex-B MPEG-TS / бірдей `timescale`) арқылы біріктіру (`xfade` қолданбаңыз!).

3. **❌ Тек мәтінмен немесе тек `Start` суретімен таймлапс жасау**
   - *Не болады:* Камера баяу ауытқып кетеді, ал соңғы кадр келесі этаппен сәйкес келмейді; абсурд кадрлар көбейеді.
   - *✅ Дұрыс:* Алдымен **`Nano Banana 3`** (`0 кредит`!) арқылы алдыңғы суретті reference етіп **барлық ДО → ПОСЛЕ суреттерін** жасап алыңыз, содан кейін видеоны `Start = kf_k`, `End = kf_{k+1}` етіп жіберіңіз.

4. **❌ Бір 8 секундтық клипке 3–4 үлкен құрылыс этапын сыйғызу**
   - *Не болады:* AI 8 секундта үлгермей, заттарды ауадан «сиқырмен» пайда қылады немесе геометрияны бұзады (ең басты абсурд көзі!).
   - *✅ Дұрыс:* **1 клип = тек 1 қарапайым физикалық этап** (мысалы: 1) тек шұңқыр қазу, 2) тек еден бетон құю, 3) тек қабырға көтеру, 4) тек төбе жабу).

5. **❌ `Start`/`End` суреттерінде адам жоқ кезде видео промптта `"builders..."` жазу**
   - *Не болады:* Құрылысшылар кенеттен «еритіндей» пайда болып, клип соңында ғайып болады, қол-аяғы бұзылады.
   - *✅ Дұрыс:* Не **мүлде адамсыз таза стоп-моушн / self-assembling таймлапс** (`no people, clean architectural timelapse`), не 1–2 жұмысшыны `Start` және `End` суреттерінің өзінде тұрақты бекітіп салу.

6. **❌ `Start → End` видео промптын 350+ таңба қылып тым ұзарту**
   - *Не болады:* `Start` пен `End` суреттері визуалды өзгерісті өзі көрсетіп тұр; тым ұзын промпт AI-ды шатастырып, артық заттар ойдан қостырады.
   - *✅ Дұрыс:* 1–2 қысқа, нақты сөйлем: тек **қозғалыс түрі + табиғи ASMR дыбысы** (мысалы: *«Steady architectural construction timelapse from start frame to end frame: concrete smoothly fills the pit walls, no teleporting objects, natural daylight, realistic construction ASMR.»*).

7. **❌ Визуалды коллаж тексермей бірден жариялау немесе клиентке жіберу**
   - *Не болады:* 1 ғана брак немесе ауысып кеткен клип бүкіл видеоны бұзады (мысалы, қате жүктелген `Clip 01` немесе ескі кадрды тек визуалды коллаж арқылы 1 секундта ұстауға болады).
   - *✅ Дұрыс:* Монтаж алдында және кейін міндетті түрде барлық сахнаның коллажын (`verify_timeline.jpg`) тексеріп, дыбысын басынан аяғына тыңдаңыз.

---

### 📱 Б. Android / Shizuku / ADB / Chrome CDP техникалық қателері

8. **❌ `dx` компиляторын әдепкі жадымен іске қосу**
   - *Не болады:* 2.5 минутқа созылып, Android LMK (Low Memory Killer) **Shizuku-ды өлтіріп тастайды**.
   - *✅ Дұрыс:* Әрқашан `android-control-mcp/build_dex.sh` (`dalvikvm -Xcompiler-option --compiler-filter=quicken -Xmx128m`) қолданыңыз (<5 сек, Shizuku аман).

9. **❌ Chrome веб-сайттарын `UiDaemon` + скриншотпен басқару**
   - *Не болады:* `UiDaemon` Chrome WebView ішіндегі HTML түймелерді көрмейді (тек `"Веб-версия"` дейді) → 2 минуттық жұмыс 18 минутқа созылып, көп LLM лимитін жейді.
   - *✅ Дұрыс:* Барлық веб-сайттарда **Chrome CDP (`chrome_cdp.py`, `127.0.0.1:9222`)** қолданыңыз — DOM 50 мс-та көрінеді.

10. **❌ `@chrome_devtools_remote` сокетіне Shizuku (`u:r:shell:s0`) арқылы тікелей жалғану**
    - *Не болады:* `java.io.IOException: Permission denied` (Android SELinux оған тек ресми `adbd` процесіне рұқсат береді).
    - *✅ Дұрыс:* Тек ресми `adb forward tcp:9222 localabstract:chrome_devtools_remote` қолданыңыз.

11. **❌ CDP сұраныстарында `Host: localhost` тақырыбын ұмыту**
    - *Не болады:* Android Chrome `@chrome_devtools_remote` `Host: 127.0.0.1:9222` келгенде байланысты бірден үзеді (`ServerDisconnectedError`).
    - *✅ Дұрыс:* Барлық HTTP және WebSocket CDP сұраныстарына **`headers={"Host": "localhost"}`** беру (`chrome_cdp.py` ішінде дайын).

12. **❌ `adb pair` кезінде Настройки-ден шығып кету немесе Shizuku хабарламасына код жазу**
    - *Не болады:* Настройки-ден ауысқан сәтте Android жұптау портын жауып тастайды (`protocol fault`); ал көк мысық иконкалы хабарламаға жазсаңыз, Termux емес Shizuku жұпталады.
    - *✅ Дұрыс:* Termux-ты **қалқымалы терезеде (Floating window)** ашып, диалог ашық тұрғанда `adb pair <IP>:<порт> <код>` теру.

13. **❌ Генерация кезінде Chrome-ды фонға түсіру немесе экранды өшіру**
    - *Не болады:* Android фондық Chrome-ның JS рендерін қатырып тастайды → CDP `TimeoutError` береді.
    - *✅ Дұрыс:* Ұзақ скрипт кезінде `adb shell 'svc power stayon true; am start -n com.android.chrome/com.google.android.apps.chrome.Main'` қосып, аяқталғанда `svc power stayon false` қайтару.

14. **❌ Google Flow / Gemini Web-те `element.click()` арқылы Submit басу**
    - *Не болады:* `isTrusted: false` болғандықтан Angular/reCAPTCHA басуды елемейді; немесе пернетақта ашылып-жабылғанда `y` координаты жылжып кетеді.
    - *✅ Дұрыс:* Мәтінді CDP `Input.insertText`-пен жазып → `blur()` арқылы пернетақтаны жабу → `0.6с` күтіп, **CDP `Input.dispatchMouseEvent`** (`mousePressed` + `mouseReleased`) арқылы басу.

15. **❌ Flow `Start`/`End` тізімінде бірінші `cdk-virtual-scroll-viewport`-ты скроллдау**
    - *Не болады:* Бетте **екі** `cdk-virtual-scroll-viewport` бар — біріншісі артқы галерея, екіншісі ғана `Start`/`End` тізімі! Біріншісін скроллдасаңыз `kf_00`/`kf_01` ешқашан табылмайды.
    - *✅ Дұрыс:* `.asset-thumbnail` бар viewport-ты таңдап скроллдау және сурет URL-ын `url.split('?')[0].split('=')[0]` арқылы салыстыру (`=s512-rw` vs `=s128-rw` айырмасын елемеу үшін).

16. **❌ Flow видеосын браузер ішіндегі `fetch()`-пен жүктеуге тырысу немесе `<video>` тегін күту**
    - *Не болады:* Flow галереясында дайын видео `<video>` емес, `img[alt="Generated video thumbnail"]` болып шығады; ал видео сілтемесі `fetch()` кезінде CORS (`TypeError: Failed to fetch`) береді.
    - *✅ Дұрыс:* Жаңа `img[alt="Generated video thumbnail"]` шыққан сәтте оның `src` негізіне **`=mm,18,15?authuser=8`** жалғап, CDP `Network.getCookies` + Python `requests` арқылы 0.4 сек-та тікелей жүктеу!

---

### 🔧 В. Termux / FFmpeg / YouTube / Қауіпсіздік қателері

17. **❌ Termux-та `/tmp/` папкасына жазу немесе FFmpeg 9.x-та `-sseof -0.06` / `-vsync 0` қолдану**
    - *Не болады:* `/tmp/` `Permission denied` береді; FFmpeg 9.x-та `-sseof -0.06` бос кадр шығарады (exit code 8).
    - *✅ Дұрыс:* Тек `$TMPDIR` немесе `/sdcard/Movies/...` қолданыңыз; соңғы кадр үшін `-sseof -0.6` (`-vsync 0`-сіз).

18. **❌ Үлкен видеоны Gemini Web-ке жүктеуге тырысу немесе видеоны MediaStore-сыз Галереядан іздеу**
    - *Не болады:* Gemini Web мобильді файл таңдау/көлем шектеуіне және sandbox тайм-аутына тіреледі; ал Python жазған MP4 файл MediaStore сканерленбесе Галереяда көрінбейді.
    - *✅ Дұрыс:* Рендерді жергілікті Termux FFmpeg-те сегмент-сегментпен **`libx264 -preset superfast -crf 19 -g 48`** арқылы жасаңыз (RAM-қауіпсіз, толық бақылау); дайын болғанда `termux-media-scan` + `content call --uri content://media --method scan_file` шақырыңыз.

19. **❌ Google Cloud OAuth-та `Test users` қоспау немесе GitHub-қа құпия кілт жіберіп алу**
    - *Не болады:* `Test users` болмаса Google `Error 403: access_denied` деп блоктайды; ал `client_secret.json` / `token.json` GitHub-қа түссе аккаунт қауіпке ұшырайды.
    - *✅ Дұрыс:* Өз Gmail-іңізді `Audience → Test users` ішіне қосыңыз, `.gitignore` қорғанысын сақтаңыз, `git push` алдында `GOCSPX-` / `ya29.` / `AIza` жоқтығын тексеріңіз.

---

## 4. Ақауларды жылдам шешу кестесі (Troubleshooting)

| Қате / Белгі | Себебі | 1 жолдық шешім |
|---|---|---|
| `Server is not running` (`rish`) | Shizuku өшіп қалды | Shizuku қосымшасын ашып қайта қосыңыз |
| `RISH_APPLICATION_ID is not set` | Орта айнымалысы жоқ | `export RISH_APPLICATION_ID=com.termux` |
| `adb: device offline` | Wi-Fi отладка порты ауысты | Настройки-ден жаңа портты алып `adb connect <IP>:<PORT> && adb forward tcp:9222 localabstract:chrome_devtools_remote` |
| `SSLV3_ALERT_CERTIFICATE_UNKNOWN` | Termux `adb` әлі жұпталмаған | Қалқымалы Termux арқылы 1 рет `adb pair <IP>:<код_порты> <6_сан>` |
| `ServerDisconnectedError` (CDP 9222) | `Host: localhost` жоқ немесе Chrome жабық | Chrome-ды ашып, `chrome_cdp.py` қолданыңыз |
| `Sorry, this video failed to generate` | Flow уақытша қатесі (кредит қайтарылады!) | `flow_before_after.py` автоматты 3 рет қайталайды |
| `Clip N` реті ауысып кетті | Параллель генерациялар бірге бітті | `gallery_videos.json` арқылы галереяны басынан аяғына дейін кері ретпен (`reversed`) синхрондаңыз |
| Видео Галереяда көрінбейді | Android MediaStore сканерлемеген | `termux-media-scan <файл>` және `adb shell content call --uri content://media --method scan_file --arg <файл>` |

---

## 5. Идеал таймлапс промпт шаблоны (Абсурдсыз!)

Келесі видеода жоғары сапа алу үшін мына 4 алтын ережені ұстаныңыз:

1. **Суреттер (ДО → ПОСЛЕ, `Nano Banana 3`, 0 кредит):**
   - `kf_00`: Нақты локация, статикалық ракурс, таза жарық, **адамсыз** (немесе тұрақты 1 стиль).
   - `kf_{k}` (`ref = kf_{k-1}`): *"Edit this exact photo keeping the identical camera angle, background, lighting, and perspective. Only add ONE single construction step: [1 нақты өзгеріс]."*
2. **Видеолар (`Start = kf_k`, `End = kf_{k+1}`, `Omni 1.2 Flash 360p`):**
   - Қысқа, нақты қозғалыс промпты (1–2 сөйлем, `"tripod"` сөзінсіз, жаңа объект қоспай):
     > *"Steady photorealistic architectural timelapse smoothly transitioning from the start frame to the end frame, static fixed camera, no morphing or teleporting objects, natural lighting, crisp [дыбыс түрі] ASMR."*
3. **Монтаж (`render_viral_shorts.py` / жергілікті FFmpeg `libx264`):**
   - **Ешқашан `xfade` және `hqdn3d` қолданбаңыз!** Әр клипті жеке-жеке кадр-бұғаттап (`trim` + `atrim` + бірдей `fps=24` / `timescale`), **Annex-B MPEG-TS (`-bsf:v h264_mp4toannexb -f mpegts`)** немесе `-video_track_timescale 30000` арқылы `-f concat -c:v copy` етіп қосыңыз.
   - 720p → 2K (`1440×2560` немесе `2560×1440`): таза 2× `Lanczos` + жеңіл `unsharp=3:3:0.35:3:3:0.0` + `libx264 -preset superfast -crf 19 -g 48` + `-14/-15 LUFS` дыбыс.


---

## 6. 2K VP9 сапасы, Тегін 720p AI Upscale және Meta Social MCP (v2.0 жаңарту)

### 20. Google Flow-да 720p сапаны 3 есе арзан алу тәсілі (AI Super-Resolution)
- **Қате:** Генерацияны бірден `720p` режимінде жасау (`24 кредит/клип` — 3 есе қымбат) немесе 360p превьюді (`=mm,18,15`, `476 kbps`) FFmpeg-пен ғана үлкейту (пикселдену мен бұлдырлық қалады).
- **Шешімі (`flow_upscale_all_720p.py`):**
  1. Клиптерді `360p` (`8 кредит/клип`) режимінде жасатыңыз.
  2. Сәтті шыққан клиптерді ғана `More options → Download media → 720p Upscaled` арқылы жүктеңіз — Google-дың нақты **AI Video Super-Resolution** моделі `720×1280` / **`4.5–6.2 Mbps`** (10 есе жоғары битрейт, анық текстура!) MP4 береді. *(Ескерту: кейбір Veo клиптерінде 0 кредит, ал Omni 1.2 Flash-та 5 кредит алуы мүмкін — бәрібір бірден 720p генерациялаудан әлдеқайда үнемді.)*
  3. Келесі күні `/asb/...` токендері жаңарғандықтан, алдымен галерея URL тізімін жаңартып барып апскейл жасаңыз.

### 21. YouTube Shorts-та VP9 кодегін мәжбүрлеп қосу (2K трюгі) + `xfade` EOF-қатесі
- **Қате 1 (Бұлдыр Shorts):** Кішкентай арналарға (<1000 жазылушы) YouTube `1080p` видеода нашар `avc1` кодегін береді, ал `hqdn3d` фильтрі қосымша бұлдырлатады.
- **Қате 2 (`FFmpeg 9.0.2 xfade` видеоны кесіп тастауы):** `xfade` сүзгісінде `format.duration` (видео ағынынан 0.03с ұзын) берілсе, stream 0 EOF-қа ерте жетіп, бастапқы клиптер түсіп қалады (видео қатып, тек дыбыс ойнайды!).
- **Шешімі (`render_viral_shorts.py` v2.0):**
  - Әр сегментті жеке-жеке кадр-бұғаттап (`trim` + `atrim` + `-t` + `-video_track_timescale 30000`) **2× бүтін Lanczos (`720×1280 → 1440×2560` 2K)**, **`hqdn3d`-сіз**, `17 Mbps` етіп дайындап, соңында **`-f concat -c:v copy`** арқылы біріктіріңіз.
  - Әр рендерден кейін міндетті түрде `assert abs(v_dur - a_dur) < 0.15` тексерісін және `.png` кадрлардан таймлайн коллажын (`verify_timeline.jpg`) тексеріңіз (`.jpg` mjpeg экспорты `Non full-range YUV` қатесін беруі мүмкін).
  - YouTube-қа **`publish_at`** арқылы 6–8 сағат бұрын таймермен жүктеңіз (`yt_auth.py`) — бірінші көрермен кіргенше 2K VP9 толық өңделіп үлгереді.

### 22. `meta-social-mcp` (Threads + Instagram API және клиент іздеу)
- **Файлдар:** `meta-social-mcp/meta_client.py`, `meta-social-mcp/server.py` (19 құрал).
- **Ерекшелігі:**
  - Instagram-да **Instagram Login API v22.0** (`graph.instagram.com`) қолданылады — **Facebook Page байлау міндетті емес**, тек кәсіби (Creator/Business) Instagram аккаунты жеткілікті.
  - Жергілікті MP4 видеоны Instagram Reels / Threads талабына (`1080p`, H.264 `yuv420p`, AAC `44100Hz`) автоматты дайындап, 1 сағаттық уақытша HTTPS URL арқылы Meta серверіне жүктейді.
  - Threads-те `threads_keyword_search` ресми API App Review күткен кезде, `threads_search_clients` құралы автоматты түрде **Chrome CDP (`threads.com/search`)** арқылы клиент іздеуге ауысады.
- **Meta «жаңа құрылғы» ережесі:** Facebook аккаунтына Chrome браузері арқылы алғаш рет кіргенде, Meta Developers тіркеуі электронды поштаны растауға **1–2 күн** уақытша шектеу қояды (*«Сейчас вы не можете внести это изменение»*). Chrome-нан шықпай 1–2 күн күтіңіз немесе Facebook қосымшасынан кіруді растаңыз.

---

## 7. 5 минуттық 2K коммерциялық фильмдер, RNNoise дыбыс және Omni 1.2 Flash сабақтары (v2.1 жаңарту)

### 23. Android `h264_mediacodec` битрейт және keyframe ақауы
- **Қате:** Ұзын видеоны жылдамдатамын деп `-c:v h264_mediacodec` қолдану — Android аппараттық кодері `-b:v` пен `-g 48` параметрлерін елемей, бүкіл 5 минутты ~823 kbps сапамен және бар болғаны **1 ғана keyframe**-мен шығарады (видео бұлдыр әрі алға-артқа жылжытылмайды).
- **✅ Шешімі:** Әрқашан **`-c:v libx264 -preset superfast -crf 19 -g 48 -pix_fmt yuv420p`** қолданыңыз (`2560×1440` 2K-да ~14.7 Mbps, дәл 2 секунд сайын keyframe).

### 24. Көп клипті біріктірудегі `2185s` PTS жарылысы және үзілген `.ts` тұзағы
- **Қате 1:** Әр түрлі `timescale`-ы бар шикі Flow MP4 файлдарын тікелей `-f concat -c copy` арқылы қосу (`duration=2185s` болып бұзылады).
- **Қате 2:** Қайта жалғастырылатын (resumable) рендерде кэштелген сегментті тек файл өлшемімен (`> 500 KB`) тексеру — тоқтап қалған `1.875s` 2K сегмент `3.0 MB` болуы мүмкін және видеоны 13 секундқа кесіп тастайды.
- **✅ Шешімі:** Әр клипті алдымен **Annex-B MPEG-TS** форматына (`-bsf:v h264_mp4toannexb -f mpegts`) келтіріп `concat:` арқылы біріктіріңіз, ал кэштелген сегменттерді міндетті түрде `ffprobe` нақты ұзақтығымен (`14.8–15.3s`) тексеріңіз.

### 25. Termux ARM процессорында 60× жылдам студиялық дауыс тазарту
- **Қате:** `Kim_Vocal_2.onnx` моделін телефон CPU-ында жүргізу (бір 15 сек клипке >2.5 минут, 5 минутқа >50 минут кетеді).
- **✅ Шешімі (~1.5 мин / 5 мин фильм):** Орталық арнаға фокус (mono center) + `highpass=105Hz` + `lowpass=7800Hz` + FFmpeg `arnndn` (`bd.rnnn`) + `afftdn=nf=-26` + `2.8 kHz +2.5 dB` EQ + 20 мс адаптивті Speech-Activity Gate (клип арасындағы AI шуын нөлге түсіреді) + біркелкі біртұтас фондық музыка (`sidechaincompress` + `loudnorm=-15 LUFS`).

### 26. Android Chrome-да Scoped Storage-сіз жергілікті сурет жүктеу (JS Memory Upload)
- **Қате:** Chrome CDP арқылы Flow-ға нақты адам фотосын немесе ғимарат суретін жүктегенде Android файл таңдау терезесі ашылып, скрипт тоқтап қалады.
- **✅ Шешімі:** `HTMLInputElement.prototype.click` әдісін уақытша ұстап алып `<input type="file">` элементін алыңыз да, Base64 байттарды `new DataTransfer()` + `new File(...)` арқылы тікелей JS жадында беріп `change` оқиғасын жіберіңіз (экранда пикер ашылмай 100% автоматты жүктеледі).

### 27. Chrome фондық қатуы, Omni 1.2 Flash 15s слайдері және 45-қадамды актив пикері
- **Фондық қату:** Телефон экраны өшсе немесе Chrome артқа кетсе CDP `TimeoutError` береді — әр генерация алдында `wake_chrome()` (`adb shell input keyevent KEYCODE_WAKEUP` + `am start`) шақырыңыз.
- **Omni 1.2 Flash `Length` слайдері (`flow_before_after.py`):** 3–15 секундтық клиптер үшін `input[type="range"][aria-label="Length"]` мәні `duration_sec - 3` (`0 → 3s`, `12 → 15s`). Сондай-ақ көп кейфреймді жобаларда `pick_asset_by_url` 45 скролл қадамымен (`30..780` аумағы) іздейді.
- **Кредит ескертпесі:** Omni 1.2 Flash клиптерінде `720p Upscaled` батырмасы **5 кредит** жұмсауы мүмкін — кредит қорын алдын ала есептеңіз.

### 28. Жылдам PNG титр қабаттау және `documentsui` (WhatsApp Document) басқаруы
- **FFmpeg PNG титрі:** `-loop 1 -t 298` орнына **`-framerate 24 -loop 1 -t 5.2`** + `setpts=PTS+start/TB` + `overlay=0:0:eof_action=pass` қолданыңыз (әйтпесе жылдамдық 0.5 fps-ке дейін құлайды).
- **Үлкен MP4-ті WhatsApp-қа Document ретінде жіберу:** Android `documentsui` файл карточкасы `UiDaemon` accessibility-басуын елемесе, тікелей `adb shell input tap <x> <y>` қолданыңыз.
- **Клиент радары (`builders-ai/find_ai_leads.py` + `blue_ocean_groups.md`):** 28 Telegram арнасын (Blue Ocean UZ/KG/KZ/AZ + Kaspi/WB/UGC + ТМД) + Kwork (<=15 өтінім) + Habr Freelance + FL.ru RSS-ті Unicode word-boundary сүзгісімен ~5 секундта сүзіп береді.

---

## 8. PowerPoint Morph, Canva Web CDP және Blue Ocean анти-спам ережелері (v2.2 жаңарту)

### 29. Canva Web редакторы `iframe[0].contentDocument` ішінде орналасады
- **Қате:** Ресми `canva` MCP `create-design` арқылы жасалған презентациялар біркелкі AI-шаблон сияқты көрінеді және анимация қосу құралы жоқ; ал `canva.com/design/.../edit` бетінде негізгі `document`-тан редактор түймелері табылмайды.
- **✅ Шешімі (`canva_web.py`):** Chrome CDP-да десктоп `User-Agent` (`1280×800`) қосып, редактордың нағыз UI-ын (барлық 30+ анимация, шрифт өлшемі, дизайнерлік шаблондар) **`document.querySelectorAll('iframe')[0].contentDocument`** ішінен басқарыңыз; содан кейін `canva` MCP арқылы `get-design-thumbnails` / `export-design` (`.pptx`/`.pdf`) алуға болады.

### 30. PowerPoint `Morph` бірқалыптылығы (`p14:dur`) және Google Flow WebP алдауы
- **Қате 1 (Секірмелі Morph):** Стандартты `spd="med"` өтуі небәрі `0.75s` (тым тез әрі жұлқынады); ал `python-pptx` Google Flow-дан `.png` атымен түскен файлдарды ашқанда `ValueError: unsupported image format, got 'WEBP'` береді.
- **✅ Шешімі (`build_morph_pptx.py` + `run_flow_pptx_images.py`):**
  - Әр слайдтың `p159:morph option="byObject"` тегіне нақты миллисекунд **`p14:dur="1350..1850"`** беріңіз, объектілерді `!!` префиксімен жұптаңыз, ал Flow суреттерін `PIL.Image.open(...).convert("RGB").save(..., format="PNG")` арқылы таза PNG-ге айналдырыңыз.
  - Кинолық камера артқа шегінуі (dolly-out) үшін соңғы кадрдағы музей қабырғасын алдыңғы слайдта дәл `SLIDE_W / frame_w` есе үлкейтіп (`pre-stage`) қойыңыз — сонда картина мен қабырға бірге рамкаға отырады.

### 31. `ffmpeg boxblur` баяулығы және Android Галерея папкасы
- **Қате:** 1080×1920 вертикал фонға тікелей `boxblur=28:4` қолдану ARM CPU-да өте баяу істейді; ал видеоны жай `/sdcard/DCIM/`-ке көшіру Android Галереясында (TikTok таңдау терезесінде) көрсетпеуі мүмкін.
- **✅ Шешімі (`render_morph_video.py`):** Фонды алдымен `135×240` дейін кішірейтіп → `boxblur=4:2` → `1080×1920:flags=bilinear` етіп қайта үлкейтіңіз (**20× жылдам**, боке таза). Дайын файлды міндетті түрде **`/sdcard/DCIM/Camera/`** ішіне көшіріп `termux-media-scan` шақырыңыз.

### 32. Жаңа Telegram аккаунттағы `PeerFloodError` және ортақ сессия қаупі
- **Қате 1:** `@SpamBot` таза көрсетсе де, жаңа (Premium емес) Telegram аккаунтынан бейтаныс 3–4 адамға қатарынан суық хат жіберу уақытша `PeerFloodError` тудырады; ал кейбір адресаттар `ALLOW_PAYMENT_REQUIRED_400` (Stars) талап етеді.
- **Қате 2:** Railway `messenger-hub` қолданып отырған Telethon `.session` файлын Termux-тан қатар ашу `AuthKeyDuplicatedError` қаупін тудырады.
- **✅ Шешімі:** Суық хаттарды сирек әрі кідіріспен (күніне 2–3 нақты тапсырыс, сілтемесіз, табиғи мәтінмен) жіберіп, негізгі клиент ағынын ашық чаттар мен TikTok/Reels портфолиосы арқылы тартыңыз. Локалды сканерлеуде ешқашан Railway сессиясын қолданбаңыз — ашық `t.me/s/` парсерін (`find_ai_leads.py`) пайдаланыңыз.
