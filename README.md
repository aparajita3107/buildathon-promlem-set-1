# Dawa Diary

**Continuity of care across hospitals (PS-01) · Buildathon 2026**

A private health memory for each patient that follows them across hospitals. Save allergies, visits and reports at Hospital A, and get a 30-second briefing at Hospital B, with allergy and repeated-test alerts.

**Live demo:** https://buildathon-promlem-set-1.onrender.com/

> ⚠️ Demo uses **test data only**. Dawa Diary gives general information and is not medical advice.

## The problem

Patients and families who move between hospitals lose their history along the way. Allergies, past diagnoses and test results sit in paper files or one hospital's system, so the next doctor re-asks the same questions, repeats tests, and may miss an allergy.

## The solution

Dawa Diary keeps one **private, isolated memory space per patient** (powered by Geniffy). Doctors get a quick briefing instead of digging through files.

### Features

- **Record allergies** with category (medicine, food, dust/environment, other) and severity
- **Record visits** by text or voice input
- **Record lab and blood test reports** with key marker, value and status, and a repeated-test check
- **Prescription photo scan** with an allergy clash check
- **Medicine photo scan** that explains what the medicine is generally used for and checks it against the patient's allergies
- **30-second doctor briefing** with summary, allergy clashes and repeated-test warnings
- **Ask AI**: safe explanations of medicines and report values, using recalled memory
- **What do you remember?**: see exactly what is stored for a patient
- **Forget Me**: delete a patient's memory space (optionally wipe local records too)
- **English and Bengali** interface
- **Sign in** with email and password, or a one-click demo family (Sharma test data)

## The four-step flow

1. **Save (Hospital A):** record allergies, visits, reports, prescriptions and medicines
2. **Doctor briefing (Hospital B):** generate the 30-second summary
3. **What do you remember?:** inspect the patient's memory
4. **Forget Me:** delete the memory on request

## How it works

| Step | What happens |
|---|---|
| **Input** | Text, voice, or photos of prescriptions, medicine strips and lab reports |
| **Memory + AI** | One isolated Geniffy memory space per patient (`user_<id>`). AI reads photos and flags allergy clashes and repeated tests |
| **Outcome** | A doctor briefing, plain-language medicine explanations, and one-tap deletion |

The Geniffy key stays **server-side only** and is never exposed to the browser. Cross-user access is tested to return `403`.

### API endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| `POST` | `/doctor/summary` | Runs Geniffy `briefing(cue=reason)` and returns the summary, allergy clashes and repeated-test warnings |
| `GET` | `/memory/{patient}/context` | Returns what Geniffy remembers for this patient |
| `DELETE` | `/memory/{patient}` | Calls `forget_space` for the patient's memory space |

## Tech stack

Python API · Geniffy memory · SQLite · AI photo reading · English and Bengali UI

<!-- Edit to match your actual stack -->

## Try the demo

1. Open https://buildathon-promlem-set-1.onrender.com/
2. Click **Continue with Demo Family (Sharma Test Data)**
3. Record an allergy, then click **Try Demo Prescription** (Amoxicillin 250mg + Paracetamol 500mg)
4. Go to **Doctor Briefing** and click **Generate 30s Briefing**

> The app is hosted on Render, so the first load may take a moment to wake up.

## Run locally

<!-- Fill in your real commands and environment variables -->

```bash
git clone https://github.com/<your-team>/<your-repo>.git
cd <your-repo>
# install dependencies
# set environment variables (e.g. your Geniffy key)
# start the server
```

## Roadmap

- Replace demo data with consented real records
- Pilot with one clinic or family
- Harden the lab-report photo scan

## Team

| Name | Role | Contact |
|---|---|---|
| Member One | Role | @handle |
| Member Two | Role | @handle |

Built for **Buildathon 2026** by Studio1 (December 12–26, 2026).
