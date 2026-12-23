# 411214232-陳冠余-AIoTFinal

**專題名稱：AI 上台報告教練**

在 Arduino UNO Q 上執行的報告練習工具。對著筆電報告，板子會即時分析你有沒有看觀眾、語速、音量和停頓，用 LED 提醒你調整，結束後給出 100 分制的評分和建議。

## 專題特色

- **邊報告邊提醒**：13×8 LED 矩陣顯示圖示，RGB LED 顯示時間和表現狀態。
- **離線語音辨識**：板子把說話內容即時轉成繁體中文，顯示在畫面上，結束後提供逐字稿。
- **贅詞偵測**：統計「然後」、「就是」、「那個」、「嗯」，並在逐字稿上標色。
- **歷次成績比較**：保存每次分數，用折線圖和表格看出練習後的進步。
- **在板子上做 AI 分析**：影像、聲音和逐字稿只在記憶體中處理，不存檔，也不送到雲端。只有分數會存在板子上。
- **不用買感測器**：直接使用筆電的鏡頭和麥克風。
- **評分標準公開**：所有門檻都在 [`python/scoring.py`](python/scoring.py)，可以自行調整。

## 硬體與軟體需求

- Arduino UNO Q（以 4GB 版本為開發目標）和 USB-C 線
- 有鏡頭和麥克風的筆電，使用 Chrome 或 Edge 瀏覽器
- [Arduino App Lab](https://www.arduino.cc/en/software/)
- 筆電用 USB-C 線或同一個 Wi-Fi 連到板子，見[換電腦或換網路](#換電腦或換網路)

需要的 Python 套件列在 `python/requirements.txt`，App Lab 會自動安裝。第一次執行時板子必須連上網路，另外會下載約 160 MB 的高精準度語音模型，解壓縮後約 230 MB。下載完成後可以離線使用。下載時如果沒有網路，會先用即時辨識，連上網路後自動繼續。

## 系統架構

```mermaid
flowchart LR
  subgraph 筆電瀏覽器
    A[鏡頭與麥克風]
    F[即時提醒與評分報告]
  end
  subgraph UNO Q Linux
    B[臉部方向 AI]
    C[音量與停頓分析]
    G[離線語音辨識 AI]
    D[提醒與評分]
  end
  subgraph UNO Q 微控制器
    E[LED 矩陣與 RGB LED]
  end
  A -->|HTTPS| B --> D
  A -->|HTTPS| C --> D
  A -->|HTTPS| G --> D
  D --> F
  D -->|Bridge| E
```

| 路徑 | 用途 |
|---|---|
| `app.yaml` | App Lab 設定 |
| `assets/` | 網頁介面，負責擷取影音和顯示結果 |
| `python/main.py` | 程式進入點，連接網頁、分析和 LED |
| `python/vision.py` | 臉部模型與頭部角度 |
| `python/audio_analysis.py` | 音量與停頓 |
| `python/speech.py` | 即時語音辨識與字數 |
| `python/refiner.py` | 整句重新辨識，以及模型下載 |
| `python/owner.py` | 同時只讓一個網頁控制，短暫斷線時保留控制權 |
| `python/fillers.py` | 贅詞偵測 |
| `python/history.py` | 保存歷次成績 |
| `python/scoring.py` | 評分標準與建議 |
| `python/session.py` | 校正、報告、評分的流程 |
| `python/display.py` | LED 圖示與燈號 |
| `sketch/` | 微控制器程式 |
| `tests/` | 自動測試 |
| `CHANGELOG.md` | 版本更新紀錄 |

## 安裝與執行

1. 用 App Lab 連上板子，並讓板子連到和筆電相同的網路。
2. 把整個專案資料夾放到板子的 `/home/arduino/ArduinoApps/uno-q-presentation-coach`。
3. 在 App Lab 開啟這個 App，按下 **Run**。
4. 在筆電瀏覽器開啟 `https://<板子的 IP>:7000`，網址開頭必須是 `https`。
5. 瀏覽器會警告憑證不受信任，因為憑證是板子自己產生的。確認網址是你的板子後，選擇繼續前往。

## 換電腦或換網路

電腦不用安裝本專題的程式，只要有 Chrome 或 Edge、鏡頭和麥克風。換電腦時，先關掉舊電腦上的網頁，再用下面任一種方式開啟。

| 連線方式 | 網址 | 適合的情況 |
|---|---|---|
| USB-C 線 | 用 App Lab 以 USB 連上板子並按 Run，再開啟 App Lab 提供的 `localhost` 網址 | 學校 Wi-Fi 會擋、沒有網路，**正式展示建議用這個** |
| 手機熱點 | `https://<板子的 IP>:7000` | 不想接線，或第一次執行需要下載 |
| 家用 Wi-Fi | `https://<板子的 IP>:7000` | 平常練習 |

- **網址開頭要是 `https`**。如果 App Lab 開啟的是 `http`，請手動改成 `https`。
- **USB 沒有自動開啟網頁時**，在裝有 [adb](https://developer.android.com/tools/adb) 的電腦執行 `adb forward tcp:7000 tcp:7000`，再開啟 `https://localhost:7000`。
- **換 Wi-Fi 後 IP 會變**，可以在 App Lab 的 Network info 查看。也可以改用 `https://<板子名稱>.local:7000`，但有些網路不支援這種網址。
- **App Lab 顯示 NOT CONNECTED** 代表板子沒有連上 Wi-Fi，請按 Change 重新選擇網路，或改用 USB。
- **學校 Wi-Fi 需要登入網頁或帳號**時，板子通常連不上。就算連上了，也可能擋住裝置互連。
- **報告中斷線**時，30 秒內連回來會繼續。中斷時的聲音不會計分。


## 操作教學

1. 按「開啟鏡頭和麥克風」，並允許瀏覽器使用。
2. 確認四個項目都打勾，畫面上的綠框有框住你的臉，並等到出現「高精準度語音辨識已就緒」，再輸入報告時間。
3. 把筆電放在觀眾的方向。如果筆電放在講台上，低頭看螢幕也會被當成看觀眾。
4. 按「開始報告」，看著觀眾並安靜 3 秒，讓板子校正角度和環境噪音。
5. 開始報告，講完按「結束並評分」。報告中，畫面會顯示目前音量、語速、贅詞次數和辨識出的文字。
6. 成績會自動保存，顯示在頁面下方的「歷次成績」。要重新開始時，按「清除紀錄」。

成績存在板子專案資料夾的 `data/history.json`。更新程式時請保留 `data` 資料夾，否則紀錄會消失。

鏡頭可以找到約佔畫面高度 8% 以上的臉。如果一直找不到，請靠近一點、讓臉朝向鏡頭，並避免背對窗戶。

### LED 說明

| 矩陣圖示 | 意思 |
|---|---|
| 笑臉 | 表現很好 |
| 眼睛 | 抬頭看觀眾 |
| 問號 | 鏡頭找不到你的臉 |
| 喇叭 | 聲音太小 |
| `>>>` | 講太快，放慢 |
| `<<<` | 講太慢，加快 |
| 三個點 | 停頓超過 2 秒 |
| 叉叉 | 收不到麥克風聲音 |

網頁會同時顯示所有需要調整的地方，LED 矩陣一次只能顯示一個，會用最新的提醒。音量、視線和停頓的提示大約 2 秒跟上。

語速以準確為優先，顯示最近 30 秒的平均，開始報告約 10 秒後才會出現數字。因此語速提示比較慢，持續講太快或太慢大約 10 到 30 秒才會提醒。調整回來後，大約 5 秒就會消失。

矩陣最下面一排是時間進度，結束後矩陣會顯示總分。

- **LED3（時間）**：綠色為正常，黃色為剩下不到 20%，紅色為超時。
- **LED4（表現）**：綠色為良好，紅色為需要調整。結束後，80 分以上為綠色，60 到 79 分為黃色，60 分以下為紅色。

## 評分標準

| 項目 | 分數 | 滿分條件 |
|---|---|---|
| 看觀眾 | 25 | 95% 以上的時間面向觀眾，40% 以下為 0 分 |
| 語速 | 15 | 每分鐘約 160 到 220 字，低於 90 或高於 320 字為 0 分 |
| 音量 | 15 | 比環境噪音高 25 dB 以上，而且穩定 |
| 停頓 | 15 | 沒有超過 2 秒的空白，也不會連續講超過 15 秒不停頓 |
| 贅詞 | 15 | 每分鐘 2 次以內，10 次以上為 0 分 |
| 時間控制 | 15 | 誤差在目標時間的 5% 以內（最多 15 秒），超過 30%（最多 60 秒）為 0 分 |

整體標準：普通的報告大約 60 到 75 分，85 分以上代表每一項都表現良好。

語速用語音辨識出的字數計算，評分採用整場報告的平均，每次停頓最多算 1 秒。鏡頭找不到臉的時間，也算沒有看觀眾。

修改評分標準時，請把 `python/scoring.py` 的 `SCORING_VERSION` 加 1。不同標準的成績不會放在一起比較。

看觀眾和時間的門檻參考[聖若望大學口頭報告評分表](https://www.stjohns.edu/files/oral-presentation-rubric)，語速參考[中文報告語速整理](https://uptogo.com.tw/?p=1577837)，其餘為本專題自訂。

## AI 使用說明

- **臉部方向**：使用 Google MediaPipe Face Landmarker 的兩個預訓練模型，先找臉，再標出 478 個立體特徵點，由程式換算頭部角度。模型由 LiteRT 在板子上執行。
- **語音辨識**：使用 [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)，分成兩個階段，都在板子上離線執行：
  1. 串流式 Zipformer 小模型邊聽邊顯示文字。
  2. 一句話講完後，用較大的 SenseVoice 模型重新辨識，修正錯字、辨識英文並加上標點。
- **音量與停頓**：使用訊號處理，不是 AI 模型。
- **開發過程**：使用 Claude 撰寫程式、測試和文件。

### 限制

- 只評表達方式，不評內容好壞。
- 看觀眾是用頭的方向估計，不是追蹤眼球。
- 贅詞從逐字稿判斷。語音辨識可能漏掉「嗯」這類短音，「就是」、「那個」的正常用法也可能被算進去。
- 語音辨識以中文為主，可以夾雜英文，但英文專有名詞仍可能出錯。環境吵雜或講話含糊時，字數和語速也會有誤差。

## 測試狀態

```bash
pip install pytest numpy "opencv-python-headless>=4.13" -r python/requirements.txt
python -m pytest
```

| 項目 | 狀態 |
|---|---|
| 分析、評分、流程的自動測試 | 已通過 |
| 網頁到分析的完整流程（模擬鏡頭，播放真人中文錄音） | 已在電腦上通過 |
| 臉部模型（模擬 ARM 處理器，並排除板子沒有的 OpenCV 模組） | 已在電腦上通過 |
| 斷線 7 秒後繼續報告、斷線 33 秒後取消、換另一台接手 | 已在電腦上用模擬網路通過 |
| Firefox 使用的取樣率轉換 | 已在 Chromium 模擬通過，尚未用 Firefox 驗證 |
| UNO Q 使用 USB 連線、離線啟動與更換 Wi-Fi | 已實機測試 |
| UNO Q 上的整體功能 | 已實機測試 |
| UNO Q 上的贅詞偵測、成績紀錄與新評分標準 | 已實機測試 |
| UNO Q 上的音量、視線與停頓提示 | 已實機測試 |
| 30 秒平均語速 | v1.5.0 已用五段真人錄音在電腦上測試，尚未實機驗證 |

## 第三方元件

> **教學用途聲明**：本專案為大學課程的期末專題，使用的所有第三方模組與模型僅供教學與學習使用，不作商業用途。各模組與模型的權利屬於原作者，並依其原有授權條款使用。

- [MediaPipe Face Landmarker](https://ai.google.dev/edge/mediapipe/solutions/vision/face_landmarker) 模型：Google，Apache License 2.0
- [Socket.IO](https://socket.io/) 用戶端：MIT License
- [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)：Apache License 2.0
- [LiteRT](https://ai.google.dev/edge/litert)：Google，Apache License 2.0
- SenseVoice 語音模型：[FunAudioLLM](https://github.com/FunAudioLLM/SenseVoice)，依 [FunASR 模型授權](https://github.com/modelscope/FunASR?tab=readme-ov-file#license)，由板子自行下載，不包含在本 repo
- 即時語音模型與測試錄音：[sherpa-onnx-streaming-zipformer-small-ctc-zh-int8-2025-04-01](https://github.com/k2-fsa/sherpa-onnx/releases/tag/asr-models)。下載檔未附授權說明，本專案僅作教學使用。
- [OpenCC Python](https://pypi.org/project/opencc-python-reimplemented/)：簡繁轉換
- 測試照片：NASA 太空人 Eileen Collins 肖像，取自 scikit-image
