---
id: triage-protocol
title: CityCare Outpatient Triage Protocol (synthetic)
audience: clinical
doc_type: triage_protocol
version: 4
---
# Purpose
Guides nurses and the Triage Assistant to suggest an urgency level and a department. It does not diagnose. Emergency red flags always override this table and go straight to a nurse.

# Urgency levels
- Level 1 Immediate: emergency red flags. Send to the Emergency Department now.
- Level 2 Urgent: see within 30 minutes.
- Level 3 Soon: see within 2 hours.
- Level 4 Routine: see at the next available outpatient slot.

# Symptom rules
```yaml
rules:
  - keywords: [rash, itch, itching, skin, acne, eczema, mole, hives]
    department: DERM
    urgency: 4
    note: Skin complaints without fever or swelling of the face are routine.
  - keywords: [palpitations, racing heart, heart racing, heart keeps racing, heart pounding, skipping beats, skipped beats, irregular heartbeat, ankle swelling]
    department: CARD
    urgency: 3
    note: Palpitations without chest pain or fainting are seen soon.
  - keywords: [fever, cough, sore throat, cold, flu, body ache, fatigue, tired, weakness]
    department: GMED
    urgency: 4
    note: Raise to level 3 if fever has lasted more than 3 days.
  - keywords: [ear, earache, hearing, nose, sinus, throat pain, tonsil]
    department: ENT
    urgency: 4
    note: Routine unless there is bleeding or swelling around the eye.
  - keywords: [knee, back pain, joint, fracture, sprain, twisted, swollen ankle, shoulder, ankle injury, bone]
    department: ORTH
    urgency: 3
    note: Possible fracture with deformity is level 2.
  - keywords: [child, baby, infant, toddler, my son, my daughter]
    department: PAED
    urgency: 3
    note: Infants under 3 months with fever are always level 2 or above.
  - keywords: [pregnant, pregnancy, period, menstrual, gynae]
    department: OBGY
    urgency: 3
    note: Bleeding in pregnancy is a red flag.
  - keywords: [vomiting, diarrhoea, diarrhea, abdominal pain, stomach pain]
    department: GMED
    urgency: 3
    note: Severe abdominal pain or blood in vomit is a red flag.
```

# Escalation
When a red flag is present, the assistant tells the patient to go to Emergency or call 108, and alerts the triage nurse. The nurse decides urgency; the assistant's output is a suggestion only.
