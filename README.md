# ₿ BTC Spot Intelligence Hub & Self-Improving Trading Journal

**ექსკლუზიური 360° ბიტკოინის (BTC) Spot ტრეიდინგის ანალიტიკური ცენტრი და თვითსწავლებადი ჟურნალი.**
სისტემა შექმნილია შენი ლოკალური **Hermes აგენტის** (Gemini 3.8 Flash, Claude 3.5, GPT და ა.შ.) ავტონომიური მართვისთვის მინიმალური ტოკენ-დანახარჯით, რეალურ დროში ტესტირებით (`Paper Trading`), რეალური სპოტით, ტრეიდერის ჟურნალით და Telegram რეპორტინგით.

---

## 🚀 სწრაფი დაწყება (1 წუთში)

### 1. ლოკალური ვებ-დაშბორდის გაშვება
ტერმინალში გაუშვი:
```bash
cd "/Users/akakisanadze/Desktop/Trading BOT"
./start_server.sh
```
გახსენი ბრაუზერში: **`http://127.0.0.1:8765`**
*(სრულიად პრივატული, ლოკალური, გარე ღრუბლოვანი დამოკიდებულებების გარეშე)*

---

## 🛠 Hermes აგენტის მართვა CLI-ით (0 ტოკენი მათემატიკაზე)

ყველა ინდიკატორს, ორდერბუქის კედელს და API მონაცემებს Python კოდი ითვლის **0 ტოკენით** და Hermes-ს აწვდის კომპაქტურ ~400-ტოკენიან ბრიფს.

### ძირითადი ბრძანებები:
```bash
# 1. სრული 360° ბაზრის ბრიფი + აქტიური ნასწავლი წესები
python3 btc_cli.py brief

# 2. ახალი სიგნალის დამატება (Intraday ან Swing)
python3 btc_cli.py signal add \
  --horizon SWING \
  --action BUY \
  --entry 78000 \
  --sl 76000 \
  --tp1 82000 \
  --tp2 85000 \
  --confidence 0.88 \
  --model "Gemini 3.8 Flash" \
  --thesis "Coinbase premium turned positive on 4h retest" \
  --invalidation "Daily close below 76k"

# 3. რეალურ დროში ტესტირების (PAPER) ან რეალური სპოტის (LIVE_SPOT) გახსნა
python3 btc_cli.py trade open \
  --type PAPER \
  --horizon SWING \
  --entry 78000 \
  --size 1000 \
  --sl 76000 \
  --tp1 82000 \
  --tp2 85000 \
  --model "Gemini 3.8 Flash"

# 4. რეალურ დროში პოზიციების შეფასება (Live PnL, MAE, MFE, TP/SL შემოწმება)
python3 btc_cli.py evaluate

# 5. ტრეიდის დახურვა
python3 btc_cli.py trade close --id 1 --exit-price 82000 --reason "Target 1 reached"

# 6. Post-Mortem ანალიზის ჩაწერა (ავტომატურად ამატებს ახალ წესს სტრატეგიაში!)
python3 btc_cli.py journal postmortem \
  --trade-id 1 \
  --outcome WIN \
  --model "Gemini 3.8 Flash" \
  --worked "EMA bounce respected" \
  --failed "Could scale 50%" \
  --cause PERFECT_CONFLUENCE \
  --lesson "Partial TP at major ask wall is optimal" \
  --rule "Always scale out 50% at TP1 and move SL to breakeven"

# 7. ტრეიდერის ჟურნალი და მოდელების რეიტინგი (Model Leaderboard)
python3 btc_cli.py journal summary

# 8. Telegram-ისთვის გამზადებული რეპორტი
python3 btc_cli.py report
```

---

## 🏛 რა მონაცემებს აკონტროლებს სისტემა?

1. **Coinbase Spot Premium Index (%):**
   ზომავს ამერიკული ინსტიტუციებისა და ETF-ების რეალურ სპოტ-მოთხოვნას `(Coinbase_Price - Binance_Price) / Binance * 100`. როცა პრემიუმი დადებითია, სპოტ-შესყიდვები დაცულია; როცა უარყოფითია — ბაზარზე ამერიკული გაყიდვებია.
2. **Orderbook Imbalance & Liquidity Walls (±5%):**
   მსხვილი Bid (მხარდაჭერის) და Ask (წინააღმდეგობის) კედლების დაფიქსირება, რათა Stop-Loss დაყენდეს კედლის უკან და არა ჰაერში.
3. **Derivatives Positioning (Spot ფილტრი):**
   Binance Perps Funding Rate & Open Interest ($B). იცავს ბოტს გადახურებულ ლონგებში შესვლისგან (High Funding = Long Flush).
4. **On-Chain & Sentiment:**
   `mempool.space` (საკომისიოები sat/vB), `Alternative.me` Fear & Greed Index (კონტრარიანული სიგნალი).
5. **Multi-Timeframe Matrix:**
   `15m`, `1h`, `4h`, `1d`, `1w` (EMA 20/50/200, RSI, MACD, ATR, Bollinger Volatility Squeeze).
6. **თვითსწავლებადი კურსის კორექტირება (`Learned Rules`):**
   ყოველი დახურული ტრეიდის Post-Mortem ანალიზიდან გამოტანილი დასკვნა ავტომატურად ხდება სისტემის აქტიური წესი და იგზავნება Hermes-ის ყველა მომდევნო ბრიფში.

---

## 📁 პროექტის სტრუქტურა

```
Trading BOT/
├── backend/
│   ├── database.py       # SQLite (snapshots, signals, trades, postmortems, rules)
│   ├── market_data.py    # 100% უფასო საჯარო API-ების აგრეგატორი (Binance, Coinbase, Mempool, F&G)
│   ├── indicators.py     # Multi-TF მათემატიკური ინდიკატორები და Confluence Scorer
│   ├── evaluator.py      # რეალურ დროში ტესტირება, PnL, MAE/MFE და TP/SL შემოწმება
│   └── server.py         # მსუბუქი ლოკალური HTTP/REST API სერვერი (127.0.0.1:8765)
├── web/
│   ├── index.html        # თანამედროვე Dark-Mode ტერმინალი Native Dialog-ებით
│   ├── styles.css        # მაღალი დონის კრიპტო-ტერმინალის სტილები
│   └── app.js            # რეალურ დროში განახლებები, ჩარტები, ტრეიდების მართვა
├── data/
│   └── btc_hub.db        # SQLite მონაცემთა ბაზა
├── btc_cli.py            # Hermes-ის ტოკენ-ეფექტური CLI
├── HERMES_SKILL.md       # Hermes აგენტის სრული ინსტრუქცია და Playbook
└── start_server.sh       # ვებ-პლატფორმის 1-კლიკიანი გამშვები
```
