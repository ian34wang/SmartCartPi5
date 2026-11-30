# JSZhuyin（第三方，MIT）

搜尋頁注音鍵盤的選字引擎：<https://github.com/timdream/jszhuyin>（npm `jszhuyin`，原為 Firefox OS 的注音輸入法）。
全部在前端跑，不用網路。

| 檔案 | 來源 |
|---|---|
| `jszhuyin_data_pack.js`、`bopomofo_encoder.js`、`storage.js`、`jszhuyin.js` | 套件的 `lib/`，原封不動 |
| `jszhuyin_data.js` | 套件的 `data/database.data` 轉 base64（畫面是 file:// 載入，不能用 XHR 讀二進位檔） |
| `LICENSE` | 套件授權（MIT） |

更新：`npm pack jszhuyin`，解開後照上表複製；`jszhuyin_data.js` 用

```bash
python3 -c "import base64,sys; d=open(sys.argv[1],'rb').read(); print('window.JSZHUYIN_DATA_B64 = \"' + base64.b64encode(d).decode() + '\";')" package/data/database.data > jszhuyin_data.js
```
