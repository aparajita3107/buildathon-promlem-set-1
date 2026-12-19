# Dawa Diary - curl test checklist (real backend, no frontend fallback)

Why curl? Your frontend silently switches to its built-in demo data when a call fails, times out
or returns 401/403/429/5xx - so a "working" screen does not prove the backend answered. curl has no
fallback: what you see is the real backend. (In the browser: open DevTools -> Network and check the
response header `X-Dawa-Backend: real`; also watch the app's offline/demo banner.)

Every command below was run against a live `uvicorn` server; the "Expect" lines are real output.
(Test setup: Geniffy unreachable, so `memory_status` shows `degraded`. With a working key it shows `ok`.)

## 0. Setup (two terminals)
```bash
# terminal 1
cp .env.example .env        # fill GENIFFY_API_KEY (and ANTHROPIC_API_KEY if you want real scan/explain)
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
# terminal 2
B=http://127.0.0.1:8000
T="Authorization: Bearer demo-patient-bearer-token-2026"
J="Content-Type: application/json"
```
Reset to fresh test data any time: stop the server, `rm dawa.db`, start again.

```bash
curl -si $B/health | head -8                      # Expect: 200 and header  x-dawa-backend: real
curl -s -o /dev/null -w "%{http_code}\n" $B/family/profiles          # Expect: 401 (no token)
curl -s -o /dev/null -w "%{http_code}\n" $B/patients/pat-papa/home \
     -H "Authorization: Bearer demo-patient-token-4242"              # Expect: 403 (other user, same server)
```

## 1. Prescription scan -> check -> save
The sample-scan call sends no file (same as your "try demo sample" button). For a real photo use `-F image=@rx.jpg`.
```bash
curl -s -X POST $B/prescriptions/scan -H "$T" -H "X-Patient-Id: pat-papa" -F x=y > draft.json
python3 -c "import json;d=json.load(open('draft.json'));print(d['source'],d['draftId'],[m['name'] for m in d['medicines']])"
# Expect: demo_sample rx-xxxxxxxx ['Amoxicillin 250mg', 'Paracetamol 500mg']

python3 -c "import json;d=json.load(open('draft.json'));print(json.dumps({'patient_id':'pat-papa','medicines':d['medicines']}))" > check.json
curl -s -X POST $B/prescriptions/check -H "$T" -H "$J" -d @check.json
# Expect: one warning: type allergy_clash, severity high, relatedTo Penicillin, message_en
#   "Amoxicillin 250mg belongs to a group of medicines that may clash with your Penicillin allergy, please consult your doctor."

python3 -c "import json;d=json.load(open('draft.json'));print(json.dumps({'patient_id':'pat-papa','prescription':d,'warnings':[]}))" > save.json
curl -s -X POST $B/prescriptions/save -H "$T" -H "$J" -d @save.json
# Expect: {"saved":true,"medicinesAdded":2,"warningsSaved":1,"prescriptionId":"rx-...","memory_status":"degraded"}
#   (note warnings:[] - the server re-ran the clash check itself; the client cannot skip it)
curl -s $B/patients/pat-papa/medicines -H "$T" | python3 -c "import sys,json;print([(w['type'],w['acknowledged']) for w in json.load(sys.stdin)['warnings']])"
# Expect: [('allergy_clash', False)]
```
Note: the seeded Papa has the Penicillin allergy (that is how your frontend's demo data is). To follow the
"Mummy + Penicillin" story, first add it to Mummy:
```bash
curl -s -X POST $B/patients/pat-mummy/allergies -H "$T" -H "$J" -d '{"name":"Penicillin","category":"Medicine","severity":"Severe"}'
```

## 2. Medicine dose, dose change, stop
```bash
curl -s -X POST $B/medicines/med-1/dose -H "$T" -H "$J" -d "{\"slot\":\"morning\",\"status\":\"taken\",\"date\":\"$(date +%F)\"}"
# Expect: Metformin 500mg with todayDoses.morning = "taken"   (calling it twice changes nothing)

curl -s -X POST $B/medicines/med-1/dose-change -H "$T" -H "$J" -d '{"newDose":"1 tablet twice daily after meal","doctorName":"Dr. Priya Chatterjee"}'
# Expect: "dose":"1 tablet twice daily after meal", "memory_status":"degraded"|"ok"   (memory correct() is called)
curl -s $B/patients/pat-papa/medicines -H "$T" | python3 -c "import sys,json;print([(t['type'],t.get('oldValue'),t.get('newValue')) for t in json.load(sys.stdin)['timeline'] if t['type']=='dose_changed'])"
# Expect: ('dose_changed', '1 tablet after meal', '1 tablet twice daily after meal')  (+ one seeded entry without values)

curl -s -X POST $B/medicines/med-2/stop -H "$T" -H "$J" -d '{"reason":"Doctor changed plan"}'
# Expect: "status":"stopped","stopReason":"Doctor changed plan"
```

## 3. Doctor access (patient creates it; the doctor sends NO login header)
```bash
curl -s -X POST $B/access/request-otp -H "$T" -H "$J" \
  -d '{"patient_id":"pat-papa","scope":{"allergies":true,"medicines":true,"visits":true,"bloodHighlights":true,"reports":false},"expiry_minutes":30}' > share.json
OTP=$(python3 -c "import json;print(json.load(open('share.json'))['otp'])")
TOK=$(python3 -c "import json;print(json.load(open('share.json'))['token'])")
SID=$(python3 -c "import json;print(json.load(open('share.json'))['id'])")
# Expect: 6-digit otp, 43-char token, id shr-xxxxxxxx  (the OTP is only returned because DEMO_MODE=true)

curl -s -X POST $B/access/verify-otp -H "$J" -d '{"patient_id":"pat-papa","otp":"000000"}'      # Expect: {"valid":false}
curl -s -X POST $B/access/verify-otp -H "$J" -d "{\"patient_id\":\"pat-papa\",\"otp\":\"$OTP\"}" | head -c 300
# Expect: {"valid":true,"expiresAt":"...Z","summary":{... "memoryBriefing":[...] ...},"scope":{...}}
curl -s $B/access/link/$TOK | head -c 120                                                       # Expect: valid true
curl -s "$B/access/log?patient_id=pat-papa" -H "$T"
# Expect: entries "Visiting doctor (secure link)" / "(OTP)" status Active, "Pending Doctor View", and the seeded Expired one
curl -s -X POST $B/access/revoke -H "$T" -H "$J" -d "{\"access_id\":\"$SID\"}"                  # Expect: {"revoked":true}
curl -s -X POST $B/access/verify-otp -H "$J" -d "{\"patient_id\":\"pat-papa\",\"otp\":\"$OTP\"}" # Expect: {"valid":false}
curl -s $B/access/link/$TOK                                                                     # Expect: {"valid":false}
```
Lock test: send 5 wrong OTPs for a fresh share, then the correct one -> still `{"valid":false}`.
(Invalid answers are HTTP 200 with `valid:false`, because the frontend reads that flag.)

## 4. Geniffy memory / "What do you remember?" / Forget Me / new session
```bash
curl -s -X POST $B/patients/pat-mummy/visits -H "$T" -H "$J" \
  -d '{"date":"2026-12-17","hospitalName":"City Care Hospital","doctorName":"Dr. Sen","reason":"Fever for 3 days"}'
# Expect: the visit + "memory_status":"ok"   ("degraded" = Geniffy not reachable; the visit is still saved)

# NEW SESSION: stop uvicorn (Ctrl+C), start it again. Same token works - nothing was kept in server memory.
curl -s -X POST $B/doctor/summary -H "$T" -H "$J" -d '{"patient_id":"pat-mummy","reason":"fever again"}' | python3 -m json.tool | grep -iE "fever|memory"
# Expect: a line  "Earlier record (2026-12-18): Visit on 2026-12-17 ... Reason: Fever for 3 days."   source "memory"

curl -s $B/memory/pat-mummy/context -H "$T"          # Expect: items[] with summary_en / summary_hi / summary_bn
curl -s -X DELETE $B/memory/pat-mummy -H "$T"        # Expect: {"cleared":true,"memory_status":...,"remote_deleted":N,...}
curl -s $B/memory/pat-mummy/context -H "$T"          # Expect: items = []
curl -s $B/patients/pat-mummy/visits -H "$T" | python3 -c "import sys,json;print(len(json.load(sys.stdin)))"   # Expect: unchanged - visits are kept
curl -s -X DELETE "$B/memory/pat-mummy?erase_records=true" -H "$T"   # optional full erase (the app never sends this)
```
Checking real Geniffy (needs your key in `.env`): `memory_status` must be `ok`. If it says `degraded`, the server
log has one line like `memory.remember degraded reason=...` (never any medical text):
`http_401`/`http_403` = the auth header in `memory._headers()` is not what Geniffy expects; `ConnectError`/`ConnectTimeout`
= URL/network; `rpc_error`/`tool_error` = Geniffy rejected the tool arguments. To print Geniffy's raw reply format once:
`RUN_LIVE_GENIFFY=1 pytest -s -k live test_memory.py` (it writes ONE test-data note).
