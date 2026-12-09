# Sanket: SBAR handoff (template, no AI needed)

Build the handoff in **plain code from verified fields only** (verdict `supported`, or confirmed by the user). Do NOT use a third Gemini call for this. Deterministic output is safer and faster, and it shows judges that the final card contains nothing unverified.

```
SANKET EMERGENCY HANDOFF            Triage: {RED|AMBER|GREEN}
Generated {time} · All items verified by source + user confirmation

S - SITUATION
  {patient.name}, {age} {sex}. {situation_summary}
  Onset: {onset_time or "not stated"}

B - BACKGROUND
  Conditions: {conditions}
  Medicines: {brand (generic) dose frequency}  ← high-alert drugs in bold
  ALLERGIES: {allergies or "None recorded (confirmed by user)"}

A - ASSESSMENT (rules engine, not a diagnosis)
  Red flags: {rule id + name}
  Interactions: {pair + severity}
  Unresolved / unverified: {list or "none"}

R - RECOMMENDATION
  {checklist from fired rules, most urgent first}
  Call 112 (emergency) / 108 (ambulance)

Decision support only. Not a medical diagnosis.
```

Also export the same verified data as a FHIR-lite JSON bundle (Patient, Condition, MedicationStatement, AllergyIntolerance, Observation for vitals).
