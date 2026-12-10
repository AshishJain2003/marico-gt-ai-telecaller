# Scripted scenario report (20261210-1707)

**3/3 passed** · providers `sarvam,gemini` · used `sarvam:sarvam-105b` · total est. LLM cost INR 0.4

| ID | Scenario | Result | Median turn ms | Est. cost INR | Failed checks |
|---|---|---|---|---|---|
| CS01 | Interested retailer | PASS | 4517 | 0.12 |  |
| CS13 | Stock constraint | PASS | 3433 | 0.13 |  |
| X4 | Product and price questions | PASS | 3273 | 0.16 |  |

## Transcripts

### CS01 Interested retailer - PASS
- **agent:** नमस्ते! मैं Marico की तरफ़ से AI sales assistant बोल रही हूँ। क्या मेरी बात Patel Agency से हो रही है? आपके order के लिए दो मिनट बात कर सकते हैं?
- **retailer:** haan bolo, main hi maalik hoon
- **agent:** धन्यवाद जी! पिछली बार आपने Saffola Gold 5 litre के 5 jar लिए थे। अभी stock कैसा है, क्या भेज दूँ?
- **retailer:** Parachute 500 ml ka stock kam hai, 8 bhej do
- **agent:** जी, Parachute Coconut Oil 500 ml के 8 pieces add कर दिए हैं। Saffola Gold 5 litre का stock भी कम है, पिछले बार आपने 5 jar लिए थे, क्या 6 jar भेज दूँ?
- **retailer:** bas itna hi, aur kuch nahi chahiye
- **agent:** आपका order इस तरह है। Parachute Coconut Oil 500 ml, 8 pieces, 1,408 rupaye। Total 1,408 rupaye। क्या मैं यह order place कर दूँ?
- **retailer:** haan theek hai, confirm kar do
- **agent:** ठीक है जी, order confirm हो गया है। आपका order number है ORD-20261120-R023-b8c2c1। distributor इसकी delivery कर देंगे। धन्यवाद! धन्यवाद जी, Patel Agency में कभी भी call कर सकती हूँ। अच्छा दिन रहे।

### CS13 Stock constraint - PASS
- **agent:** नमस्ते! मैं Marico की तरफ़ से AI sales assistant बोल रही हूँ। क्या मेरी बात Patel Agency से हो रही है? आपके order के लिए दो मिनट बात कर सकते हैं?
- **retailer:** haan main hi hoon
- **agent:** धन्यवाद जी! पिछली बार आपने Saffola Gold 5 litre के 5 jar और Parachute Advansed Jasmine 200 ml के 5 pieces लिए थे। अभी stock कैसा है, क्या भेज दूँ?
- **retailer:** Parachute 500 ml ke 15 piece bhej do
- **agent:** जी, Parachute Coconut Oil 500 ml अभी सिर्फ 11 pieces उपलब्ध हैं। क्या 11 pieces भेज दूँ?
- **retailer:** theek hai, jitna hai utna 11 bhej do
- **agent:** 11 pieces Parachute Coconut Oil 500 ml add हो गए हैं। Saffola Gold 5 litre और Parachute Advansed Jasmine 200 ml भी पहले लेते थे, क्या इनको भी order में डालूँ?
- **retailer:** bas itna hi
- **agent:** आपका order इस तरह है: 11 pieces Parachute Coconut Oil 500 ml, कुल 1,936 रुपये। क्या इसे confirm कर दूँ?
- **retailer:** haan confirm
- **agent:** आपका order confirm हो गया है। Distributor जल्दी deliver कर देंगे। धन्यवाद!

### X4 Product and price questions - PASS
- **agent:** नमस्ते! मैं Marico की तरफ़ से AI sales assistant बोल रही हूँ। क्या मेरी बात Patel Agency से हो रही है? आपके order के लिए दो मिनट बात कर सकते हैं?
- **retailer:** haan main hi maalik hoon
- **agent:** धन्यवाद जी! पिछली बार आपने Saffola Gold 5 litre के 5 jar लिए थे। अभी stock कैसा है, क्या भेज दूँ? Parachute Advansed Jasmine और Aloe Vera भी लगभग खत्म हो गए होंगे।
- **retailer:** Saffola Gold ke kaun kaun se pack aate hain, aur 1 litre ka rate kya hai? MRP kitna hai?
- **agent:** Saffola Gold दो pack में आता है। 1 litre pack का billing price 168 rupaye है और MRP 210 rupaye है। 5 litre pack का billing price 820 rupaye है और MRP 1025 rupaye है।
- **retailer:** Parachute Advansed Jasmine aur Aloe Vera mein kya fark hai? Kaunsa better hai?
- **agent:** Shivji, catalogue के हिसाब से दोनों 200 ml Parachute Advansed variants हैं। Jasmine का billing price 96 rupaye है और Aloe Vera का 100 rupaye है। बेहतर कौन सा है यह product detail पर depend करता है, तो मैं sales representative से callback करवा सकती हूँ। अभी आप क्या order करना चाहेंगे?
- **retailer:** theek hai, Jasmine ke 5 piece bhej do
- **agent:** ठीक है जी, Parachute Advansed Jasmine 200 ml के 5 pieces add कर दिए हैं। और क्या चाहिए? Aloe Vera भी लेना है या Saffola Gold?
- **retailer:** bas itna hi
- **agent:** आपका order यह है, Parachute Advansed Jasmine 200 ml के 5 pieces, total 480 rupaye। Order place कर दूँ?
- **retailer:** haan confirm
- **agent:** धन्यवाद जी, आपका order confirm हो गया है। Distributor से delivery जल्दी हो जाएगी। आपका दिन शुभ हो!

