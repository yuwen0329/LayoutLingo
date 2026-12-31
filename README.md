# LayoutLingo

Translate offline. Keep the layout.

Windows 本機文件翻譯工具。可選「僅譯文」或「原文＋譯文對照」，翻完後能逐段修改、切換輸出方式，不必重新翻譯。PDF 可在下載前直接查看實際版面。

![LayoutLingo 文件翻譯介面](docs/home.png)

## 在 Windows 開始使用

1. 安裝 [Python 3.13 64 位元版](https://www.python.org/downloads/windows/)，保留 Python Launcher 或將 Python 加入 PATH。建議先預留 4 GB 硬碟空間。
2. 下載並解壓縮專案，雙擊 **LayoutLingo.cmd**。首次會自動執行 **Install.cmd**，建立專案專用的虛擬環境，從 PyPI 安裝套件，並從 Argos 下載 12 個翻譯模型。模型下載量約 1.43 GB。安裝期間請保持網路連線。
3. 瀏覽器會開啟 [本機介面](http://127.0.0.1:17862/)。按「試用範例文件」或拖入檔案，選擇語言與輸出內容，按「開始翻譯」。
4. 在「逐段校對」修改譯文。輸出 PDF 時可切換到「版面預覽」放大檢查。按下載按鈕儲存結果。需要兩種版本時，直接切換「輸出內容」再下載一次。
5. 使用時請保持命令提示字元視窗開啟。完成後按 Ctrl+C 或關閉該視窗即可停止服務。若初次安裝中斷，可重新執行 Install.cmd，已完整安裝的語言包會略過。

若這台電腦已安裝完成，往後只需雙擊 LayoutLingo.cmd。啟動時會檢查模型檔是否齊全。正常翻譯在本機 CPU 執行，不需 API 金鑰，沒有按 token 計費，也不使用 ChatGPT 額度。

## 輸出與排版

| 格式 | 僅譯文 | 原文＋譯文對照 |
| --- | --- | --- |
| PDF | 在原欄位調整段落、字級及行距，保留頁面尺寸與圖表 | 同頁左原文、右譯文，頁寬加倍 |
| DOCX | 保留可編輯段落、樣式、表格及圖片 | 保留原文，另起新頁附上翻譯內容 |
| DOCX → 固定版面 PDF | 先由本機 Word 排版，再翻譯 PDF | 依照原頁左右對照 |
| PPTX | 沿用原文字框與投影片 | 每張原投影片後接翻譯頁 |
| XLSX | 替換文字，保留數值、格式與公式 | 每張原工作表後附上翻譯表 |
| TXT 或貼上文字 | 匯出 TXT、DOCX 或 PDF | 逐段上下對照，PDF 為左右欄 |
| SRT、VTT | 保留時間碼與字幕標記 | 原文下方加譯文，時間碼不變 |

這是程式內附的[英文範例文件](web/sample.pdf)經本機模型翻成繁體中文後的雙語輸出。

![同一頁的原文及譯文](docs/bilingual.png)

### 哪些內容需要人工檢查？

- **固定頁面優先選 PDF**。可編輯 Word 會依字型與文字長度重新分頁。固定版面選項需要已啟用的桌面版 Microsoft Word，僅用於可信任的 DOCX。若文件含有外部資源或不支援的欄位，請先自行另存為 PDF。
- **PDF 需要可選取的可見文字**。掃描影像、圖片內文字和轉成向量外框的文字不會翻譯。加密、互動表單或含簽章的文件請先處理成可閱讀的靜態副本。連結可能失去互動功能，註解可能轉為靜態外觀。中文內文會在原欄位合併被拆開的段落，依可用空間調整字級和行距。獨立的公式符號、下標與部分縮寫會沿用原文。部分字型會替換，譯文太長時會縮小字級或使用編號及附頁。
- **Office 文件**保留主要結構，文字長度或缺字型仍可能導致換行或溢出。Excel 公式保留原參照，雙語模式中的跨工作表公式可能仍指向原文工作表。圖像、圖表內嵌文字及複雜物件不保證能翻譯。僅譯文輸出不是文件去識別化工具。
- 單檔上限為 PDF 100 MB、Office 50 MB、文字與字幕 5 MB。每份最多 30,000 段或 120 萬字，貼上文字最多 20,000 字。建議使用 UTF-8。

## 語言與本機運算

支援繁體中文、簡體中文、英文、日文、韓文、法文、德文及西班牙文。自動偵測以整份文件為單位。短句、混合語言或專有名詞請手動指定原文語言並校對。

- [Argos 語言包](https://github.com/argosopentech/argospm-index)由 [CTranslate2](https://github.com/OpenNMT/CTranslate2) 使用 CPU 執行。模型內部仍會將文字切分為 token。英文與其他語言直接互譯，非英文的跨語言翻譯透過英文中轉。中文繁簡轉換使用 OpenCC。
- 可用文字編輯器修改 [glossary.json](glossary.json)，重啟程式生效。以語言方向作為鍵，例如 en_zh-TW。只有整段或單一儲存格文字完全符合時才套用，忽略英文大小寫。適合補充容易誤譯的短欄名。
- 主程式只監聽 127.0.0.1，不透過外部翻譯服務處理內容。文件工作保留在記憶體，重新翻譯、清除、閒置一小時或停止服務會釋放。固定版面 Word 會使用系統暫存目錄，轉檔後清理。下載的檔案會保留在瀏覽器指定的位置。
- [選用的 Chrome／Edge 擴充功能](extension/README.md)支援網頁翻譯、反白選取及 HTML5 文字字幕，需另外載入。網頁上的譯文會插入目前的頁面，網站本身可能讀到這些文字。

## 開發及驗證

在已安裝的專案資料夾執行以下 PowerShell 命令。瀏覽器端對端測試需 Chrome 及額外安裝的 Playwright，測試前先關閉正在執行的主程式。

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m pip install playwright
.\.venv\Scripts\python.exe tests/browser_smoke.py
```

測試涵蓋 Office 結構、PDF 原座標與並排頁面、超長內容、Word 轉檔前檢查、字幕時間碼、本機服務及離線推論。初次安裝會核對 [model_hashes.json](model_hashes.json) 中的 SHA-256。模型和本機環境不放進 Git。模型來源與著作資訊隨各語言包保存在 models 目錄。

重新散布時請檢視第三方套件、字型和模型的授權條款，尤其是 [PyMuPDF 授權](https://pymupdf.readthedocs.io/en/latest/about.html#license)。
