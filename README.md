# AI Interview Coach (AI Hiring Tool)

A full-stack recruitment support system that helps organizations screen candidates faster by combining:
- **ATS-style resume evaluation** (match score, strengths/weaknesses, keywords)
- **Real-time interview session** (WebSocket Q/A + feedback + summary)
- **HR/Admin view** for ranking candidates and exporting a **DOCX** evaluation report

> Note: This repository contains the **source code only**. Reports and documents are intentionally excluded.

---

## Key Features

### Candidate
- Select a job/role and view requirements
- Upload resume (**PDF / DOCX / TXT**) and receive ATS-style evaluation
- Start an interview session and answer questions (text + optional voice)
- Receive feedback and a final interview summary

### HR/Admin
- Create/manage job posts (title, description, time limits, question count, scoring weights)
- View candidates and **rank** them using weighted scoring
- Download a professional **DOCX** report that includes:
  - Score summary (resume, interview, weights, final score)
  - Job requirements
  - Extracted resume text
  - ATS evaluation details
  - Interview Q/A + feedback + overall summary

---

## Tech Stack

- **Frontend:** React
- **Backend:** FastAPI (Python)
- **Real-time:** WebSocket (interview session)
- **Database:** PostgreSQL (SQLAlchemy)
- **AI Integration:** HuggingFace Router (OpenAI-compatible chat completion)
- **Resume Parsing:** PyPDF2 (+ DOCX/TXT support)
- **Report Export:** python-docx
- **Optional Voice:** SpeechRecognition + pydub

---

