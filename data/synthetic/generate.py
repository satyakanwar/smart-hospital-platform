"""Synthetic reference and demo data (fixed seed). Every person, number and record here is made up.

Usage: python data/synthetic/generate.py [--seed 42] [--patients 60]
Writes data/synthetic/output/*.json, consumed by data/synthetic/seed.py.
"""
from __future__ import annotations

import argparse
import json
import random
from datetime import date, timedelta
from pathlib import Path

from faker import Faker

OUT = Path(__file__).parent / "output"

DEPARTMENTS = [
    ("GMED", "General Medicine", "OPD Block A, Ground floor"), ("DERM", "Dermatology", "OPD Block B, 1st floor"),
    ("CARD", "Cardiology", "OPD Block A, 2nd floor"), ("ORTH", "Orthopaedics", "OPD Block C, Ground floor"),
    ("PAED", "Paediatrics", "OPD Block D, 1st floor"), ("ENT", "ENT", "OPD Block B, 2nd floor"),
    ("OBGY", "Obstetrics and Gynaecology", "OPD Block D, 2nd floor"), ("EMER", "Emergency", "Emergency wing"),
]

LAB_TESTS = [  # code, name, group, unit, ref_low, ref_high, crit_low, crit_high, price, tat_min
    ("CBC", "Complete blood count (WBC)", "haematology", "x10^9/L", 4.0, 11.0, 1.0, 30.0, 350, 60),
    ("HB", "Haemoglobin", "haematology", "g/dL", 12.0, 16.0, 7.0, 20.0, 150, 45),
    ("PLT", "Platelets", "haematology", "x10^9/L", 150, 400, 20, 1000, 200, 60),
    ("GLU", "Fasting glucose", "biochemistry", "mg/dL", 70, 100, 40, 450, 120, 45),
    ("HBA1C", "HbA1c", "biochemistry", "%", 4.0, 5.6, None, 14.0, 550, 240),
    ("NA", "Serum sodium", "biochemistry", "mmol/L", 135, 145, 120, 160, 250, 60),
    ("K", "Serum potassium", "biochemistry", "mmol/L", 3.5, 5.1, 2.5, 6.5, 250, 60),
    ("CREAT", "Serum creatinine", "biochemistry", "mg/dL", 0.6, 1.2, None, 7.0, 200, 60),
    ("ALT", "Alanine aminotransferase", "biochemistry", "U/L", 7, 56, None, 1000, 250, 90),
    ("TSH", "Thyroid stimulating hormone", "endocrinology", "mIU/L", 0.4, 4.0, None, 50, 450, 240),
    ("TROP", "Troponin I", "cardiac", "ng/mL", 0.0, 0.04, None, 0.4, 900, 45),
    ("CRP", "C-reactive protein", "immunology", "mg/L", 0.0, 10.0, None, 300, 400, 90),
    ("INR", "Prothrombin time (INR)", "haematology", "ratio", 0.8, 1.2, None, 5.0, 300, 60),
]

DRUGS = [  # code, name, generic, class, form, strength, unit, max_daily, price, reorder
    ("AMOX500", "Amoxicillin 500 mg", "amoxicillin", "penicillin", "capsule", "500 mg", "mg", 3000, 6.5, 100),
    ("AZI500", "Azithromycin 500 mg", "azithromycin", "macrolide", "tablet", "500 mg", "mg", 500, 22.0, 50),
    ("PCM500", "Paracetamol 500 mg", "paracetamol", "analgesic", "tablet", "500 mg", "mg", 4000, 1.2, 300),
    ("IBU400", "Ibuprofen 400 mg", "ibuprofen", "nsaid", "tablet", "400 mg", "mg", 2400, 2.0, 200),
    ("DICLO50", "Diclofenac 50 mg", "diclofenac", "nsaid", "tablet", "50 mg", "mg", 150, 2.5, 100),
    ("WARF5", "Warfarin 5 mg", "warfarin", "anticoagulant", "tablet", "5 mg", "mg", 15, 3.0, 60),
    ("ASP75", "Aspirin 75 mg", "aspirin", "antiplatelet", "tablet", "75 mg", "mg", 325, 0.8, 200),
    ("MET500", "Metformin 500 mg", "metformin", "biguanide", "tablet", "500 mg", "mg", 2550, 1.5, 300),
    ("AML5", "Amlodipine 5 mg", "amlodipine", "calcium channel blocker", "tablet", "5 mg", "mg", 10, 2.2, 200),
    ("ATOR20", "Atorvastatin 20 mg", "atorvastatin", "statin", "tablet", "20 mg", "mg", 80, 6.0, 150),
    ("CLAR500", "Clarithromycin 500 mg", "clarithromycin", "macrolide", "tablet", "500 mg", "mg", 1000, 28.0, 40),
    ("OMEP20", "Omeprazole 20 mg", "omeprazole", "proton pump inhibitor", "capsule", "20 mg", "mg", 40, 2.8, 200),
    ("CETR10", "Cetirizine 10 mg", "cetirizine", "antihistamine", "tablet", "10 mg", "mg", 10, 1.0, 200),
    ("PRED10", "Prednisolone 10 mg", "prednisolone", "corticosteroid", "tablet", "10 mg", "mg", 60, 1.8, 100),
    ("SALB", "Salbutamol inhaler 100 mcg", "salbutamol", "bronchodilator", "inhaler", "100 mcg", "mcg", 800, 145.0, 30),
    ("INSG", "Insulin glargine 100 IU/mL", "insulin glargine", "insulin", "pen", "100 IU/mL", "IU", 80, 780.0, 20),
    ("ONDAN4", "Ondansetron 4 mg", "ondansetron", "antiemetic", "tablet", "4 mg", "mg", 24, 4.5, 80),
    ("CEFT1G", "Ceftriaxone 1 g injection", "ceftriaxone", "cephalosporin", "vial", "1 g", "mg", 4000, 65.0, 40),
    ("SPIRO25", "Spironolactone 25 mg", "spironolactone", "potassium-sparing diuretic", "tablet", "25 mg", "mg", 200, 2.4, 60),
    ("LISIN10", "Lisinopril 10 mg", "lisinopril", "ace inhibitor", "tablet", "10 mg", "mg", 80, 2.6, 100),
]

INTERACTIONS = [  # synthetic reference entries; cited back to the knowledge base document
    ("warfarin", "nsaid", "major", "NSAIDs increase bleeding risk with warfarin; avoid or monitor INR closely."),
    ("warfarin", "aspirin", "major", "Aspirin with warfarin markedly increases bleeding risk."),
    ("warfarin", "macrolide", "moderate", "Macrolides can raise INR in patients on warfarin."),
    ("atorvastatin", "clarithromycin", "major", "Clarithromycin raises statin levels; risk of myopathy."),
    ("spironolactone", "ace inhibitor", "major", "Combined use can cause dangerous hyperkalaemia."),
    ("metformin", "ceftriaxone", "minor", "Monitor glucose in acute illness on antibiotics."),
    ("nsaid", "ace inhibitor", "moderate", "NSAIDs reduce the effect of ACE inhibitors and may harm kidneys."),
    ("prednisolone", "nsaid", "moderate", "Higher risk of gastrointestinal bleeding together."),
]

WARDS = [("GW1", "General Ward 1", "general", 1, 14), ("GW2", "General Ward 2", "general", 1, 14),
         ("ICU", "Intensive Care Unit", "icu", 3, 8), ("PVT", "Private Rooms", "private", 4, 6),
         ("PAE", "Paediatric Ward", "pediatric", 2, 8)]

TARIFFS = [("CONSULT_GEN", "General consultation", "consultation", 500, True)] + [
    (f"CONSULT_{c}", f"{n} consultation", "consultation", p, True) for c, n, p in [
        ("GMED", "General Medicine", 500), ("DERM", "Dermatology", 700), ("CARD", "Cardiology", 900),
        ("ORTH", "Orthopaedics", 800), ("PAED", "Paediatrics", 600), ("ENT", "ENT", 600),
        ("OBGY", "Obstetrics and Gynaecology", 800), ("EMER", "Emergency", 1200)]] + [
    (f"LAB_{t[0]}", t[1], "lab", t[8], True) for t in LAB_TESTS] + [
    ("BED_GENERAL", "General ward bed-day", "bed", 2500, True), ("BED_ICU", "ICU bed-day", "bed", 12000, True),
    ("BED_PRIVATE", "Private room bed-day", "bed", 6000, False), ("BED_PEDIATRIC", "Paediatric bed-day", "bed", 3000, True),
    ("BED_MATERNITY", "Maternity bed-day", "bed", 3500, True)]

INSURERS = ["SafeCare Health", "National Mutual Insurance", "Apollo Shield", "Star Wellness", "Unlisted Assurance"]


def main(seed: int, n_patients: int) -> None:
    fake = Faker("en_IN")
    Faker.seed(seed)
    rnd = random.Random(seed)
    OUT.mkdir(parents=True, exist_ok=True)

    doctors = []
    for code, dept, _ in DEPARTMENTS:
        for i in range(2):
            first, last = fake.first_name(), fake.last_name()
            doctors.append({"key": f"dr.{last.lower()}.{code.lower()}{i}", "first_name": first, "last_name": last,
                            "department_code": code, "specialty": dept, "qualification": "MBBS, MD",
                            "consultation_fee": rnd.choice([500, 600, 700, 800, 900])})
    staff = []
    for role, count in [("nurse", 4), ("receptionist", 2), ("lab_technician", 2), ("pharmacist", 2),
                        ("billing_officer", 2)]:
        for i in range(count):
            staff.append({"role": role, "first_name": fake.first_name(), "last_name": fake.last_name(),
                          "username": f"{role.split('_')[0]}{i + 1}"})
    patients = []
    for i in range(n_patients):
        sex = rnd.choice(["female", "male"])
        first = fake.first_name_female() if sex == "female" else fake.first_name_male()
        dob = date.today() - timedelta(days=rnd.randint(2 * 365, 85 * 365))
        insurer = rnd.choice(INSURERS + [None, None])
        patients.append({
            "first_name": first, "last_name": fake.last_name(), "date_of_birth": dob.isoformat(), "sex": sex,
            "phone": f"+91 9{rnd.randint(100000000, 999999999)}", "email": f"patient{i + 1}@citycare-demo.in",
            "city": rnd.choice(["Bengaluru", "Mysuru", "Hubballi", "Mangaluru"]),
            "blood_group": rnd.choice(["A+", "B+", "O+", "AB+", "O-", "A-"]),
            "insurance_provider": insurer, "insurance_number": f"POL-{rnd.randint(100000, 999999)}" if insurer else None,
            "portal_username": f"patient{i + 1}" if i < 10 else None,
            "allergies": rnd.sample(["Penicillin", "Sulfa drugs", "Aspirin", "Peanuts"], k=rnd.choice([0, 0, 0, 1]))})
    files = {
        "departments": [{"code": c, "name": n, "location": loc} for c, n, loc in DEPARTMENTS],
        "doctors": doctors, "staff": staff, "patients": patients,
        "lab_tests": [dict(zip(["code", "name", "test_group", "unit", "ref_low", "ref_high", "critical_low",
                                "critical_high", "price", "turnaround_minutes"], t)) for t in LAB_TESTS],
        "drugs": [dict(zip(["code", "name", "generic_name", "drug_class", "form", "strength", "dose_unit",
                            "max_daily_dose", "unit_price", "reorder_level"], d)) for d in DRUGS],
        "interactions": [{"drug_a": a, "drug_b": b, "severity": s, "description": d,
                          "source": "CityCare Medication Reference (synthetic), section 4"} for a, b, s, d in INTERACTIONS],
        "wards": [{"code": c, "name": n, "ward_type": t, "floor": f, "beds": b} for c, n, t, f, b in WARDS],
        "tariffs": [{"code": c, "description": d, "category": k, "amount": a, "insurance_covered": cov}
                    for c, d, k, a, cov in TARIFFS],
    }
    for name, rows in files.items():
        (OUT / f"{name}.json").write_text(json.dumps(rows, indent=2))
    print(f"wrote {', '.join(f'{len(v)} {k}' for k, v in files.items())} to {OUT}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--patients", type=int, default=60)
    a = ap.parse_args()
    main(a.seed, a.patients)
