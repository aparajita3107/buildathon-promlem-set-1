"""services/clash.py - DETERMINISTIC medicine safety checks. No AI decides anything here.

check_medicines(new_meds, allergies, active_meds) -> list of warning dicts.
  new_meds    [{"id": "...", "name": "Amoxicillin 250mg"}]   medicines on the new prescription
  allergies   ["Penicillin", "Peanuts"]                      the patient's recorded allergy names
  active_meds [{"name": "Aspirin 75mg"}]                     medicines the patient is taking now

Every warning: id, type, severity ('high'|'medium'|'info'), severity_raw ('high'|'medium'|'low'),
medicineName, relatedTo, medicine_a, medicine_b_or_allergy, message_en, message_hi, message_bn.
Wording rule: warnings say "may clash" and end with "please consult your doctor". Never "safe",
never "do not take". An unknown medicine is reported as "could not check", never as "no clash".
"""
import json
import re
from pathlib import Path

_DATA = json.loads((Path(__file__).parent.parent / "data" / "clash_data.json").read_text(encoding="utf-8"))
GENERICS, BRANDS = _DATA["generics"], _DATA["brands"]
CRITICAL_GENERICS = set(_DATA["critical_generics"])
_UI_SEVERITY = {"high": "high", "medium": "medium", "low": "info"}

UNKNOWN_MSG = {
    "en": "We could not check this medicine. Please ask your doctor or pharmacist.",
    "hi": "हम इस दवा की जाँच नहीं कर सके। कृपया अपने डॉक्टर या फार्मासिस्ट से पूछें।",
    "bn": "আমরা এই ওষুধটি যাচাই করতে পারিনি। অনুগ্রহ করে আপনার ডাক্তার বা ফার্মাসিস্টকে জিজ্ঞাসা করুন।",
}


def resolve(name: str) -> list[str]:
    """Medicine name -> list of generic names we know (empty list = unknown medicine)."""
    low = (name or "").lower()
    tokens = re.findall(r"[a-z][a-z\-]*", low)
    found: list[str] = []
    for t in tokens:
        for g in BRANDS.get(t, [t] if t in GENERICS else []):
            if g not in found:
                found.append(g)
    if "alcohol" in tokens and "alcohol-syrup" not in found:
        found.append("alcohol-syrup")
    return found


def _tags(generics):
    return set(generics) | {"class:" + GENERICS[g] for g in generics if g in GENERICS}


def _pretty(g):
    return "alcohol-containing syrup" if g == "alcohol-syrup" else g


def _w(wid, typ, sev_raw, a, b, en, hi, bn):
    return {"id": wid, "type": typ, "severity": _UI_SEVERITY[sev_raw], "severity_raw": sev_raw,
            "medicineName": a, "relatedTo": b, "medicine_a": a, "medicine_b_or_allergy": b,
            "message_en": en, "message_hi": hi, "message_bn": bn}


def _allergy_hits(generics, allergy_name):
    """Return the strongest severity if this allergy may clash with any of these generics, else None."""
    a = (allergy_name or "").lower()
    classes = {GENERICS[g] for g in generics if g in GENERICS}
    rank = {"high": 2, "medium": 1}
    best = None

    def bump(sev):
        nonlocal best
        if best is None or rank[sev] > rank[best]:
            best = sev

    for g in generics:                                    # allergy is named after the drug itself
        if g in a:
            bump("high")
    for brand, gens in BRANDS.items():                    # ...or after a brand
        if re.search(rf"\b{re.escape(brand)}\b", a) and set(gens) & set(generics):
            bump("high")
    for c in classes:                                     # ...or after its class ("macrolide")
        if c.replace("_", " ") in a:
            bump("high")
    for link in _DATA["allergy_links"]:                   # known cross-reactions from the table
        if any(k in a for k in link["keywords"]) and classes & set(link["classes"]):
            bump(link["severity"])
    return best


def check_medicines(new_meds, allergies, active_meds):
    out, seen = [], set()
    new = [{"id": m.get("id") or f"m{i}", "name": m["name"], "g": resolve(m["name"])}
           for i, m in enumerate(new_meds) if (m.get("name") or "").strip()]
    old = [{"name": m["name"], "g": resolve(m["name"])} for m in active_meds]

    for ni, n in enumerate(new):
        if not n["g"]:
            out.append(_w(f"warn-unk-{n['id']}", "unknown_medicine", "low", n["name"], "",
                          UNKNOWN_MSG["en"], UNKNOWN_MSG["hi"], UNKNOWN_MSG["bn"]))
            continue
        # 1) allergies
        for i, al in enumerate(allergies):
            sev = _allergy_hits(n["g"], al)
            if sev:
                out.append(_w(f"warn-alg-{n['id']}-{i}", "allergy_clash", sev, n["name"], al,
                              f"{n['name']} belongs to a group of medicines that may clash with your {al} allergy, please consult your doctor.",
                              f"{n['name']} ऐसी दवाओं के समूह की है जो आपकी {al} एलर्जी से टकरा सकती है, कृपया अपने डॉक्टर से सलाह लें।",
                              f"{n['name']} এমন ওষুধের দলের, যা আপনার {al} অ্যালার্জির সাথে সমস্যা করতে পারে, অনুগ্রহ করে আপনার ডাক্তারের পরামর্শ নিন।"))
        # 2) against medicines already being taken, and against the other new medicines
        others = [(o["name"], o["g"], f"old{j}") for j, o in enumerate(old)]
        others += [(o["name"], o["g"], f"new{o['id']}") for o in new[ni + 1:] if o["g"]]  # each pair only once
        for oname, og, okey in others:
            for rule in _DATA["interactions"]:
                ta, tb = _tags(n["g"]), _tags(og)
                if (rule["a"] in ta and rule["b"] in tb) or (rule["b"] in ta and rule["a"] in tb):
                    key = ("med", n["id"], okey, rule["a"], rule["b"])
                    if key in seen:
                        continue
                    seen.add(key)
                    r = rule["reason"]
                    out.append(_w(f"warn-med-{n['id']}-{okey}", "medicine_clash", rule["severity"], n["name"], oname,
                                  f"{n['name']} may clash with {oname}: {r['en']}, please consult your doctor.",
                                  f"{n['name']} और {oname} आपस में टकरा सकती हैं: {r['hi']}, कृपया अपने डॉक्टर से सलाह लें।",
                                  f"{n['name']} এবং {oname} একসাথে সমস্যা করতে পারে: {r['bn']}, অনুগ্রহ করে আপনার ডাক্তারের পরামর্শ নিন।"))
            shared = [g for g in n["g"] if g in og and g in GENERICS]
            if shared:
                g = _pretty(shared[0])
                out.append(_w(f"warn-dup-{n['id']}-{okey}", "duplicate_therapy", "medium", n["name"], oname,
                              f"{n['name']} may clash with {oname}: both contain {g}, so taking both may double the same medicine, please consult your doctor.",
                              f"{n['name']} और {oname} आपस में टकरा सकती हैं: दोनों में {g} है, इसलिए दोनों लेने पर एक ही दवा दोगुनी हो सकती है, कृपया अपने डॉक्टर से सलाह लें।",
                              f"{n['name']} এবং {oname} একসাথে সমস্যা করতে পারে: দুটিতেই {g} আছে, তাই দুটো নিলে একই ওষুধ দ্বিগুণ হতে পারে, অনুগ্রহ করে আপনার ডাক্তারের পরামর্শ নিন।"))
    return out


# --------------------------------------------------------------------------
# Deterministic repeated lab-test detection (no AI decides anything here)
# --------------------------------------------------------------------------
_TEST_GROUPS = {
    "cbc": ("cbc", "complete blood count", "blood count", "hemoglobin", "haemoglobin", "wbc", "platelet"),
    "hba1c": ("hba1c", "glycosylated", "glycated"),
    "blood_sugar": ("blood sugar", "fasting blood sugar", "fbs", "ppbs", "rbs", "glucose"),
    "lipid": ("lipid", "cholesterol", "ldl", "hdl", "triglyceride"),
    "creatinine": ("creatinine", "kft", "rft", "kidney", "renal"),
    "thyroid": ("thyroid", "tsh", "t3", "t4"),
    "liver": ("lft", "liver", "bilirubin", "sgpt", "sgot", "alt", "ast"),
    "xray_chest": ("chest x-ray", "chest xray", "cxr", "x-ray pa"),
    "ecg": ("ecg", "ekg", "echo", "echocardiogram"),
}

_TEST_LABELS = {
    "cbc": ("CBC Blood Test", "सीबीसी खून जाँच", "সিবিসি রক্ত পরীক্ষা"),
    "hba1c": ("HbA1c Test", "HbA1c जाँच", "HbA1c পরীক্ষা"),
    "blood_sugar": ("Blood Sugar Test", "ब्लड शुगर जाँच", "ব্লাড সুগার পরীক্ষা"),
    "lipid": ("Lipid Profile", "लिपिड प्रोफाइल", "লিপিড প্রোফাইল"),
    "creatinine": ("Kidney / Creatinine Test", "किडनी / क्रिएटिनिन जाँच", "কিডনি / ক্রিয়েটিনিন পরীক্ষা"),
    "thyroid": ("Thyroid (TSH) Test", "थायरॉइड जाँच", "থাইরয়েড পরীক্ষা"),
    "liver": ("Liver Function Test (LFT)", "लिवर फंक्शन जाँच", "লিভার ফাংশন পরীক্ষা"),
    "xray_chest": ("Chest X-Ray", "चेस्ट एक्स-रे", "বুকের এক্স-রে"),
    "ecg": ("ECG / Echo", "ईसीजी / इকো", "ইসিজি / ইকো"),
}


def _test_groups_for(title: str, values: list[dict] | None = None) -> set[str]:
    blob = " ".join([title or ""] + [str(v.get("name", "")) for v in (values or [])]).lower()
    groups = set()
    for g, kws in _TEST_GROUPS.items():
        if any(k in blob for k in kws):
            groups.add(g)
    return groups


def check_repeated_tests(new_title: str, new_values: list[dict] | None, existing_reports: list, ref_date=None, window_days: int = 90) -> list[dict]:
    """Flag tests matching a report already recorded within `window_days` (default 90 days).

    `existing_reports` is a list of dicts or ORM Report objects with title, report_date/date,
    hospital_name/hospital, and extracted_values/values.
    """
    from datetime import date as _date

    today = ref_date or _date.today()
    if isinstance(today, str):
        today = _date.fromisoformat(today[:10])
    target_groups = _test_groups_for(new_title, new_values)
    target_norm = re.sub(r"\s+", " ", (new_title or "").strip().lower())
    alerts, seen = [], set()

    for r in existing_reports:
        r_title = r["title"] if isinstance(r, dict) else r.title
        r_vals = (r.get("values") if isinstance(r, dict) else r.extracted_values) or []
        r_hosp = (r.get("hospital") if isinstance(r, dict) else r.hospital_name) or "a previous hospital"
        r_date = r.get("date") if isinstance(r, dict) else r.report_date
        if isinstance(r_date, str):
            r_date = _date.fromisoformat(r_date[:10])
        if r_date is None:
            continue
        days_ago = (today - r_date).days
        if days_ago < 0 or days_ago > window_days:
            continue

        r_groups = _test_groups_for(r_title, r_vals)
        matched = sorted(target_groups & r_groups)
        r_norm = re.sub(r"\s+", " ", (r_title or "").strip().lower())
        if not matched and target_norm and r_norm and target_norm == r_norm:
            matched = [target_norm]

        for m in matched:
            key = (m, r_date.isoformat())
            if key in seen:
                continue
            seen.add(key)
            en_name, hi_name, bn_name = _TEST_LABELS.get(m, (r_title, r_title, r_title))
            alerts.append({
                "id": f"warn-rep-{m}-{r_date.isoformat()}",
                "type": "repeated_test",
                "severity": "medium",
                "testName": en_name,
                "previousTitle": r_title,
                "previousDate": r_date.isoformat(),
                "previousHospital": r_hosp,
                "daysAgo": days_ago,
                "message_en": (
                    f"{en_name} was already done {days_ago} day(s) ago ({r_date.isoformat()}) at {r_hosp}. "
                    f"Show this report to your doctor before repeating the test."
                ),
                "message_hi": (
                    f"{hi_name} पहले ही {days_ago} दिन पहले ({r_date.isoformat()}) {r_hosp} में हो चुकी है। "
                    f"दोबारा जाँच से पहले यह रिपोर्ट डॉक्टर को दिखाएँ।"
                ),
                "message_bn": (
                    f"{bn_name} আগেই {days_ago} দিন আগে ({r_date.isoformat()}) {r_hosp}-এ করা হয়েছে। "
                    f"আবার পরীক্ষা করার আগে এই রিপোর্টটি ডাক্তারকে দেখান।"
                ),
            })
    return alerts


def find_repeated_reports(reports: list, window_days: int = 90) -> list[dict]:
    """Scan a patient's saved reports chronologically and flag pairs done within `window_days`."""
    from datetime import date as _date

    def _dt(r):
        d = r["date"] if isinstance(r, dict) else r.report_date
        return _date.fromisoformat(d[:10]) if isinstance(d, str) else d

    ordered = sorted(reports, key=_dt)
    found, seen_keys = [], set()
    for i, cur in enumerate(ordered):
        if i == 0:
            continue
        cur_title = cur["title"] if isinstance(cur, dict) else cur.title
        cur_vals = (cur.get("values") if isinstance(cur, dict) else cur.extracted_values) or []
        cur_date = _dt(cur)
        for alert in check_repeated_tests(cur_title, cur_vals, ordered[:i], ref_date=cur_date, window_days=window_days):
            key = (alert["testName"], alert["previousDate"], cur_date.isoformat())
            if key not in seen_keys:
                seen_keys.add(key)
                alert["latestTitle"] = cur_title
                alert["latestDate"] = cur_date.isoformat()
                alert["latestHospital"] = (cur.get("hospital") if isinstance(cur, dict) else cur.hospital_name) or ""
                found.append(alert)
    return found
