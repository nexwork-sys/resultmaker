# School Result Maker (Python + Flask) — bina login, photo se AI

## Chalane ka tarika
1. Python 3.10+ install ho. `run.bat` double-click karo (ya terminal: `pip install -r requirements.txt` phir `python app.py`).
2. Browser: http://127.0.0.1:5000
3. Home par **Demo data load karo** dabao — pura flow dikh jayega (is demo me AI ki zaroorat nahi).

## Gemini key (photo padhne ke liye)
1. https://aistudio.google.com se free API key lo.
2. `.env.example` ko copy karke naam rakho `.env` (**app.py ke bagal me**, usi folder me jahan app.py hai).
3. `.env` me likho:
   ```
   GEMINI_API_KEY=apni_key
   GEMINI_MODEL=gemini-3.8-flash
   ```
   Model naam error de to Google AI Studio me jo current Flash model dikhe wo likh do. App khud purane naam bhi try karta hai.
4. .env badalne par app restart nahi chahiye. Key kisi ko mat dena.
Bina key ke bhi app chalta hai: marks/students seedha table me type kar sakte ho.

## Result Format (admin ka apna card)
App result ka **apna koi design nahi lagata**. Admin jo result card (photo / PDF) bhejta hai, har student ka result usi card par, usi design me banta hai.
1. **School Setup** me card ki photo / PDF upload karo (AI se ya "bina AI" wale button se).
2. Card par dikhao ki Student Name, Roll, marks table, total, grade, rank, remarks kahan likhna hai (AI ye apne aap kar deta hai, aap check/adjust karte ho). Card bhara hua ho to purana data "mask" se dhak jata hai.
3. Result page se ek student ya poori class ka PDF: har student ka ek page, admin ke card jaisa.
Card upload ya jagah set nahi hai to result PDF nahi banta; app pehle setup kholta hai.

## Flow
1. **School Setup** — naam, address, logo, marks columns, classes (Nursery–12 + sections), subjects + max marks, result PDF design.
2. **Students** — khali Student Details Form (PDF) download → print → haath se bharo → photo upload → AI padhe → table me check/theek → Save.
3. **Marks** — Marks Sheet (PDF, roll/naam/max marks chhape hue, co-scholastic grade + remarks) download → haath se bharo (absent = AB) → photo upload → AI padhe → peele cells check karo → Save.
   Columns zyada ho to sheet "Part 1/2/3" me bantti hai; sab parts ki photos ek sath upload karo.
4. **Results** — rank, %, grade, pass/fail; ek student ya poori class ka PDF (admin ke card ke format me); class summary Excel.

## Photo kheenchne ke tips
Sheet seedhi rakho, poori frame me, achhi roshni, parchhai nahi. Saaf aur bade akshar. AI galti kar sakta hai — isliye save se pehle hamesha check screen hoti hai.

## Dhyan
- Naam English (Roman) me likho — Hindi naam PDF me sahi nahi dikhenge.
- Data `data/result.db` me hai. Login baad me jodenge.
