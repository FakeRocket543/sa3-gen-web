# sa3-gen-web — SA3 簡易生成器

以模板為主的 [Stable Audio 3](https://github.com/Stability-AI/stable-audio-3) 網頁介面，寫給不懂 steps、CFG、σmax 這些參數的人：選模板 → 描述需求 → 按生成。

[English](README.md) | 繁體中文

![生成頁面](assets/screenshots/zh-Hant/generate.png)

## 為什麼要做這個

大多數其他 Stable Audio 3 介面都是「參數優先」，預設你已經懂 diffusion sampler 的設定。這個介面則是**任務優先**：

- **貼近真實用途的模板** — 企業形象片、Podcast 片頭、紀錄片訪談、腳步聲、雨聲……每個模板都帶有建議參數，以及一行說明它適合什麼。
- **10 種語言介面** — English、繁體中文、हिन्दी、Español、Français、العربية、বাংলা、Português、Русский、اردو（以總使用人口計的前十名語言），可在「設定」即時切換（就我們所知，目前唯一有繁中介面的 SA3 UI）。全新安裝預設為繁體中文。
- **歷程與音檔庫** — 每次生成都連同完整參數一起留存，可重播、可接續生成、可批次打包下載 zip、可批次刪除。
- **給 Agent 的 MCP 介面** — 以 stdio JSON-RPC 提供同一套模板與生成引擎，並帶持久化的工作佇列，供 agent harness 掛載（見 [docs/MCP.md](docs/MCP.md)）。
- **本機執行、隱私自保** — 直接跑在自己安裝的 Stable Audio 3 上：Apple Silicon 用 MLX（Metal GPU），Windows／Linux 用 TFLite（CPU），Windows 的 NVIDIA 顯卡可改走 PyTorch CUDA。沒有雲端、沒有 API key。

搭配文件：研究／教學頁 [`index.html`](index.html)（繁體中文）深入說明整體管線、參數、prompt 工程與實測數據，用瀏覽器直接開啟即可。

## 安裝

請見 [INSTALL.md](INSTALL.md)（給人看）或 [AGENTS.md](AGENTS.md)（給 AI agent 的安裝指引：非互動流程、授權矩陣、驗證指令、已知陷阱）。簡短版：

```bash
# macOS / Linux
./install.sh    # 複製上游 stable-audio-3、裝好 runtime 與本介面，完成後直接啟動
./run.sh        # 之後要重新啟動介面時使用

# Windows（PowerShell）
.\install.ps1
.\run.bat        # 之後要重新啟動介面時使用
```

完成後開啟 http://127.0.0.1:7860

環境需求：Python 3.11、uv、約 8 GB 磁碟空間（模型權重）。Apple Silicon 使用 MLX runtime；Windows／Linux 預設使用 TFLite runtime（CPU），若機器有 NVIDIA 顯卡（Windows 或 Linux），可改用 PyTorch CUDA 路線。

### 模型下載與 Hugging Face 授權

權重會在第一次使用時自動下載。**需不需要 Hugging Face 帳號，取決於你用的 runtime**：

| Runtime | 常見平台 | 需要 HF 帳號？ |
|---|---|---|
| MLX（`optimized/mlx`） | macOS Apple Silicon | **不需要** |
| TFLite（`optimized/tflite`） | Windows／Linux，CPU | **不需要** |
| PyTorch（上游 `stable-audio-3`） | NVIDIA GPU | **需要** |

原因：MLX／TFLite 用的是 `stabilityai/stable-audio-3-optimized` 裡的*最佳化*權重，這個 repo 是公開的，匿名即可下載。而原版 PyTorch 的 SA3 權重（`stable-audio-3-medium`、`stable-audio-3-small-music`、`stable-audio-3-small-sfx`）是 **gated（需授權）**：要有 HF 帳號、必須在各模型頁面點過 **Agree and access repository**（同意授權），而且執行環境必須已登入（`HF_TOKEN` 或 `hf auth login`）。

#### Windows：哪條路線需要什麼

- **CPU 路線（TFLite，預設）：** 不需要 Hugging Face 帳號。`.\install.ps1` 會裝好 runtime，第一次生成時權重會從公開的最佳化 repo 匿名下載（約 8 GB），讓它跑完即可。
- **NVIDIA GPU 路線（PyTorch/CUDA）：** 會遇到 HF 授權限制。`install.ps1` 偵測到 GPU 時會要求 token；若當時跳過，請這樣補：
  1. 到 https://huggingface.co 註冊帳號
  2. 開啟 https://huggingface.co/stabilityai/stable-audio-3-medium 並點 **Agree and access repository**（若會用到 `stable-audio-3-small-music` 也請一併同意）
  3. 執行 `uvx --from huggingface_hub hf auth login`（或設定 `HF_TOKEN`）
  4. 重新執行 `.\install.ps1`
- 注意：只登入還不夠 — 沒有點「Agree」，下載一樣會回 403。
- 另外注意：PyPI 上的 Windows torch 輪子是 CPU 版；`install.ps1` 會改裝 CUDA 版。之後不要再跑一次單純的 `uv sync`，否則會悄悄退回 CPU。

## 使用方法

介面有四個分頁：**生成**、**歷程**、**音檔庫**、**設定**。以下步驟在繁體中文與英文介面完全一致。

### 1. 選生成器

**生成**分頁底下依模型分成三個子分頁：

| 子分頁 | 模型 | 適合 |
|---|---|---|
| 音樂（快速） | `sm-music` | 快速背景音樂、loop、底樂 |
| 音效 | `sm-sfx` | 短音效、foley、環境音 |
| 高品質音樂 | `medium` | 要品質的正式配樂（較慢） |

### 2. 選模板，再改描述

從 **模板** 下拉選單挑一個（企業形象片、Podcast 片頭、雨聲……），它會自動帶入 prompt、長度與建議參數，並顯示一行用途提示。描述欄仍可自由修改：模板是起點，不是框。

### 3. 設定長度與批次數量

- **長度（秒）** — 3–120 秒。預設值依子分頁而定（音樂 10 秒、音效 5 秒）。
- **批次數量** — 每次 1–8 個版本。每個版本有各自的 seed，喜歡哪個就留哪個，之後也能用同一 seed 重現。

### 4. 按「生成」

進度會即時顯示在按鈕下方的狀態列。完成的版本會有播放器與下載框；**取消** 會立刻停止整批 — 進行中的版本會被捨棄，已完成的版本保留。每次結果都寫入 `output/archive/<時間戳>_<slug>/`，內含 `prompt.txt` 與 `meta.json`，任何一個音檔都能重現。

### 5. 進階設定（可選）

需要更細的控制時，展開「進階設定」：

- **解碼器（Decoder）** — `same-s`（快）／`same-l`（細）。
- **Steps**（1–16）— 越高越慢，細節可能越多。
- **CFG**（0–10）— 描述要被遵循得多嚴格；預設 1.0 就不錯。
- **σmax**（0.01–2.0）— 初始雜訊強度。
- **Seed** — 隨機，或固定數值以重現（每次生成後會顯示實際使用的 seed）。
- **負面描述** — 你不想要的東西（例如「no vocals」、「no drums」）。
- **參考音訊**（A2A）— 上傳 44.1 kHz WAV，以它為底轉換／延伸。
- **Inpaint 範圍** — 秒數區間 `start,end`（例如 `4,7`），只重生成參考音訊中的某一段。

![進階設定](assets/screenshots/zh-Hant/advanced.png)

### 6. 歷程

每次生成都是一筆：時間、描述、模板、模型、長度、檔案數。可依風格／模型／長度／關鍵字篩選，選取一筆即可重播音檔、檢視摘要；完整參數（含負面描述、批次數量、inpaint 與參考音訊）在「接續使用（帶入參數）」面板，可整組帶回生成面板再生成更多版本。

![歷程頁面](assets/screenshots/zh-Hant/history.png)

### 7. 音檔庫

以檔案為中心的檢視：每個生成檔案連同其中繼資料。勾選單一檔案即可試聽、批次下載 zip 或批次刪除（刪除時也會一併清掉對應的歷程紀錄與 archive 資料夾）。

![音檔庫頁面](assets/screenshots/zh-Hant/library.png)

### 8. 設定

- **介面語言** — 10 種語言即時切換。
- **色系** — 7 組配色即時預覽；另有外觀模式（跟隨系統／淺色／深色）。
- **Runtime 路徑** — 指定你的 SA3 runtime（`optimized/mlx`、`optimized/tflite` 或上游 repo 根目錄），按「儲存並檢查」驗證。
- 同時顯示 HF 授權提醒、輸出目錄，以及目前生效的 runtime 路徑。

![設定頁面](assets/screenshots/zh-Hant/settings.png)

## 設定說明

Runtime 解析順序：

1. `SA3_REPO` / `SA3_PYTHON` 環境變數（`run` 腳本會透過 `.sa3-ui.env` 設定）
2. `settings.json`（可從「設定」分頁修改）
3. 平台預設 `~/stable-audio-3/optimized/<mlx|tflite>`

生成的音檔放在 `output/archive/<時間戳>_<slug>/`，連同 `prompt.txt` 與 `meta.json`，因此每一段都能重現。`output/` 與 `settings.json` 不進版控。設定 `SA3_DATA_DIR` 可一次搬移 `output/`、歷程與設定（可攜式安裝、測試用）。

## 開發

E2E 測試（Playwright 1.64）在 `tests/e2e`：

```bash
npm install && npx playwright install chromium
npm test
```

測試會用隔離的資料目錄啟動介面（每輪在作業系統暫存目錄開新的 `SA3_DATA_DIR`），不會動到真正的 `output/` 與 `settings.json`。生成測試需要可用的 SA3 runtime（依 `SA3_REPO`／`SA3_PYTHON`、`settings.json` 或 `~/stable-audio-3/optimized/mlx` 解析，見 `playwright.config.mjs`）；開機與視覺測試則不需要。測試有順序依賴，單一 worker 共用一個伺服器。介面需要 Gradio >= 6（`requirements.txt`）— 在 Gradio 5 上雖然能啟動，但音訊播放器會默默 404。

## 授權堆疊 — 使用前請讀

本 repo（介面、模板、文件）為 **MIT 授權**（見 [LICENSE](LICENSE)）。但它驅動的元件不是：

| 層 | 條款 |
|---|---|
| 本 repo（UI 程式碼、模板、教學頁） | MIT |
| 上游推論程式碼（[Stability-AI/stable-audio-3](https://github.com/Stability-AI/stable-audio-3)） | MIT，© Stability AI |
| 模型權重 | [Stability AI Community License](https://stability.ai/license) — 年營收 US$1M 以下免費，商業使用需註冊；在法規允許範圍內你擁有自己的產出，模型以 AS IS 提供、不附帶任何保證 |
| T5Gemma 文字編碼器 | [Gemma 使用條款](https://ai.google.dev/gemma/terms)，含使用限制 |

`assets/audio/` 的範例 WAV 是本地用 Stable Audio 3 生成的模型輸出範例 — prompt／seed 來源與產出物的適用條款見 [NOTICE](NOTICE)。`index.html` 含有改寫自上游 MIT 授權 README／文件的內容（出處列於附錄）。

> ⚠️ **安全性：** 本介面沒有身分驗證 — 請保持只監聽 `127.0.0.1`。無論以何種方式對外公開之前，先讀 [SECURITY.md](SECURITY.md)。

## 專案結構

```
├── install.sh / install.ps1 / run.sh / run.bat   # 跨平台安裝與啟動
├── ui/sa3_template_ui.py   # 應用本體（Gradio）
├── ui/sa3_mcp.py + ui/sa3_core.py                # 給 agent 的 stdio MCP server＋共用核心（不依賴 Gradio）
├── ui/i18n.py + ui/locales/                      # 10 種語言：en, zh-Hant, hi, es, fr, ar, bn, pt, ru, ur
├── templates.json          # 10 種語言模板庫（音樂 + 音效；prompt 維持英文）
├── index.html              # 繁中深度教學頁
├── prompts/prompt_library.md                     # prompt 速查表
└── assets/
    ├── audio/              # 本地生成的範例音檔
    └── screenshots/        # README 截圖（en / zh-Hant）
```
