import os
import io
import json
import logging
import httpx
from dotenv import load_dotenv
from datetime import datetime

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException, UploadFile, File, Form
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
import speech_recognition as sr
from pydub import AudioSegment, silence

import docx
from docx import Document
from docx.shared import Pt
from docx.enum.text import WD_ALIGN_PARAGRAPH
from PyPDF2 import PdfReader
from pydantic import BaseModel
import base64
import re


load_dotenv()

# --- Configure Logging ---
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

app = FastAPI(
    title="AI Interview Coach Backend",
    description="Backend API for an AI-powered interview coach application.",
    version="1.0.0"
)

# --- Configure CORS ---
origins = [
    "http://localhost",
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# --- Speech Recognition Initializer ---
r = sr.Recognizer()

# --- HuggingFace API Configuration (replaces Gemini) ---
HF_API_KEY = os.getenv("HF_API_KEY")
HF_MODEL_NAME = os.getenv("HF_MODEL_NAME", "HuggingFaceH4/zephyr-7b-beta")
HF_API_URL = "https://router.huggingface.co/v1/chat/completions"

if not HF_API_KEY:
    logger.critical("HF_API_KEY not found in .env file or environment variables. Please set it correctly.")
else:
    logger.info(f"Using HuggingFace model: {HF_MODEL_NAME}")


async def hf_generate_text(prompt: str, max_new_tokens: int = 512, temperature: float = 0.7) -> str:
    """
    Calls HuggingFace Router (OpenAI-compatible chat endpoint) and returns generated text.
    """
    if not HF_API_KEY:
        raise RuntimeError("HF_API_KEY is not configured.")

    headers = {
        "Authorization": f"Bearer {HF_API_KEY}",
        "Content-Type": "application/json"
    }

    payload = {
        "model": HF_MODEL_NAME,
        "messages": [
            {"role": "user", "content": prompt}
        ],
        "max_tokens": max_new_tokens,
        "temperature": temperature,
    }

    async with httpx.AsyncClient(timeout=60.0) as client:
        response = await client.post(HF_API_URL, headers=headers, json=payload)
        if response.status_code >= 400:
            logger.error(f"HuggingFace API error: {response.status_code} - {response.text}")
            raise HTTPException(status_code=500, detail=f"HuggingFace API error: {response.text}")

        data = response.json()
        # OpenAI-style format: {"choices": [{"message": {"content": "..."}}, ...]}
        try:
            generated = data["choices"][0]["message"]["content"]
        except Exception as e:
            logger.error(f"Unexpected HuggingFace router response format: {data} (error: {e})")
            raise HTTPException(status_code=500, detail="Unexpected AI response format from HuggingFace router.")

        return generated.strip()



async def hf_generate_json(prompt: str, max_new_tokens: int = 512, temperature: float = 0.3) -> dict:
    """
    Asks the model to return ONLY JSON, then parses it.
    """
    json_prompt = f"""{prompt}

Important:
- Respond ONLY with a valid JSON object.
- Do not add any explanation, comments, or backticks.
- Do not include markdown fences.
"""
    text = await hf_generate_text(json_prompt, max_new_tokens=max_new_tokens, temperature=temperature)

    cleaned = text.strip()
    # Clean common ```json ... ``` patterns
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        if cleaned.lower().startswith("json"):
            cleaned = cleaned[4:].strip()

    try:
        return json.loads(cleaned)
    except json.JSONDecodeError as e:
        logger.error(f"Failed to parse JSON from HuggingFace response: {e}. Raw text: {text}")
        raise HTTPException(status_code=500, detail="AI response was not valid JSON. Please try again.")


# --- Helper functions for text extraction from resume files ---
def extract_text_from_docx(file_path):
    """Extracts text from a .docx file."""
    try:
        doc = docx.Document(file_path)
        full_text = []
        for para in doc.paragraphs:
            full_text.append(para.text)
        return '\n'.join(full_text)
    except Exception as e:
        logger.error(f"Error extracting text from DOCX: {e}")
        raise ValueError(f"Could not extract text from DOCX file: {e}")


def extract_text_from_pdf(file_path):
    """Extracts text from a .pdf file."""
    try:
        reader = PdfReader(file_path)
        full_text = []
        for page in reader.pages:
            text = page.extract_text()
            if text:
                full_text.append(text)
        return '\n'.join(full_text)
    except Exception as e:
        logger.error(f"Error extracting text from PDF: {e}")
        raise ValueError(f"Could not extract text from PDF file: {e}")


# --- New Endpoint for Resume Upload and ATS Evaluation ---
@app.post("/upload_resume")
async def upload_resume(
    file: UploadFile = File(...),
    job_role: str = Form(...),
    language: str = Form(...),
    job_description: str = Form(...)
):
    """
    Receives a resume file (PDF, DOCX, TXT), extracts text,
    and uses AI (HuggingFace model) to perform an ATS-like evaluation against a job description.
    """
    logger.info(f"Received resume upload for job role: '{job_role}', language: '{language}', filename: '{file.filename}'")
    logger.info(f"Job Description (first 200 chars): {job_description[:200]}...")
    file_extension = file.filename.split('.')[-1].lower()
    extracted_text = ""
    temp_file_path = None

    try:
        temp_file_path = f"temp_resume_{os.urandom(8).hex()}.{file_extension}"
        with open(temp_file_path, "wb") as buffer:
            buffer.write(await file.read())
        logger.info(f"Temporary file saved at: {temp_file_path}")

        if file_extension == "pdf":
            extracted_text = extract_text_from_pdf(temp_file_path)
        elif file_extension == "docx":
            extracted_text = extract_text_from_docx(temp_file_path)
        elif file_extension == "txt":
            with open(temp_file_path, "r", encoding="utf-8") as f:
                extracted_text = f.read()
        else:
            raise HTTPException(status_code=400, detail="Unsupported file type. Please upload PDF, DOCX, or TXT.")

        if not extracted_text.strip():
            raise HTTPException(status_code=400, detail="Could not extract text from the resume. The file might be empty, image-based, or corrupted.")

        logger.info(f"Extracted text from resume (first 500 chars): {extracted_text[:500]}...")

        prompt = f"""
You are an ATS (Applicant Tracking System) expert. Your task is to evaluate a candidate's resume against a specific job description.
Provide a concise, structured evaluation in JSON format. The response should be in the language: {language}.

Job Role: {job_role}
Job Description:
{job_description}

Resume Content:
{extracted_text}

Please provide the following:
1.  "match_score": An integer percentage (0-100) indicating how well the resume matches the job description.
2.  "strengths": A list of 3-5 key strengths of the resume relevant to the job description.
3.  "weaknesses": A list of 3-5 key areas where the resume could be improved to better match the job description.
4.  "keywords_matched": A list of important keywords from the job description found in the resume.
5.  "keywords_missing": A list of important keywords from the job description that are missing or underrepresented in the resume.
6.  "qualification_assessment": A brief text assessment (2-3 sentences) on whether the candidate is generally qualified for the role based on the resume and job description.

Ensure the response is valid JSON and nothing else.
"""
        logger.info("Calling HuggingFace API for ATS evaluation.")
        ats_evaluation = await hf_generate_json(prompt, max_new_tokens=512, temperature=0.3)
        logger.info(f"ATS Evaluation from HuggingFace: {ats_evaluation}")

        return {
            "message": "Resume uploaded and evaluated successfully",
            "evaluation": ats_evaluation,
            "extracted_resume_text": extracted_text
        }

    except HTTPException as e:
        logger.error(f"HTTP Error during resume upload: {e.detail}")
        raise e
    except ValueError as e:
        logger.error(f"Text extraction error: {e}")
        raise HTTPException(status_code=400, detail=f"File processing error: {e}")
    except httpx.TimeoutException:
        logger.error("HuggingFace API call for ATS evaluation timed out (httpx.TimeoutException).")
        raise HTTPException(status_code=504, detail="AI response timed out during resume evaluation. Please try again.")
    except Exception as e:
        logger.critical(f"An unhandled error occurred during resume processing: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Internal server error during resume processing: {e}")
    finally:
        if temp_file_path and os.path.exists(temp_file_path):
            os.remove(temp_file_path)
            logger.info(f"Cleaned up temporary file: {temp_file_path}")


# Global dictionary to store session states for each connected client
session_states = {}


@app.websocket("/ws/interview")
async def websocket_endpoint(websocket: WebSocket):
    client_id = id(websocket)
    session_states[client_id] = {
        "chat_history": [],
        "job_role": None,
        "language": "en-US",
        "job_description": None,
        "resume_content": None,
        "interview_questions": [],
        "current_question_index": 0,
        "interview_summary": None,
        "interview_started": False,
        "interview_complete": False,
        "cv_questions_asked": 0,
        "general_questions_asked": 0,
        "total_questions_limit": 4
    }
    logger.info(f"WebSocket connection established: {client_id}")
    await websocket.accept()
    logger.info("connection open")

    try:
        while True:
            message = await websocket.receive_json()
            logger.info(f"Received WebSocket message from client {client_id}, type: {message['type']}")

            session_state = session_states[client_id]

            if message["type"] == "start_interview":
                session_state["job_role"] = message["data"]["jobRole"]
                session_state["language"] = message["data"]["language"]
                session_state["job_description"] = message["data"].get("jobDescription", "")
                session_state["resume_content"] = message["data"].get("resumeContent", "")
                try:
                    q_count = int(message["data"].get("questionCount") or 0)
                    session_state["total_questions_limit"] = max(1, min(20, q_count)) if q_count > 0 else 4
                except Exception:
                    session_state["total_questions_limit"] = 4
                session_state["interview_started"] = True
                session_state["interview_complete"] = False
                session_state["interview_questions"] = []
                session_state["current_question_index"] = 0
                session_state["chat_history"] = []
                session_state["interview_summary"] = None
                session_state["cv_questions_asked"] = 0
                session_state["general_questions_asked"] = 0

                initial_prompt = f"""
You are an AI Interview Coach for a {session_state['job_role']} position.
The job description is: {session_state['job_description']}
The candidate's resume content is: {session_state['resume_content']}

Your first task is to ask a question to verify a *personal detail or general experience* mentioned in their resume.
Make the conversation personal and engaging. Start the question with a phrase like 'I noticed on your resume...' or 'Could you tell me more about...'
The question should be concise and professional. Please respond in {session_state['language']}.
""".strip()

                session_state["chat_history"].append({"role": "user", "parts": [{"text": initial_prompt}]})

                try:
                    logger.info(f"Calling HuggingFace API for first question (personal CV) for client {client_id}...")
                    question_prompt = initial_prompt + "\n\nReturn only the question as plain text."
                    question = await hf_generate_text(question_prompt, max_new_tokens=128, temperature=0.7)
                    logger.info(f"Received first question from HuggingFace for client {client_id}.")
                    session_state["chat_history"].append({"role": "model", "parts": [{"text": question}]})
                    session_state["interview_questions"].append({"question": question, "answer": "", "feedback": ""})
                    session_state["cv_questions_asked"] += 1
                    await websocket.send_json({"type": "question", "data": question})
                    logger.info(f"Sent first personalized CV question to client {client_id}")
                except httpx.TimeoutException:
                    logger.error(f"HuggingFace API call for first question timed out for client {client_id}.")
                    await websocket.send_json({"type": "error", "data": "AI response timed out for first question. Please try again."})
                except Exception as e:
                    logger.error(f"Error generating first question for client {client_id}: {e}", exc_info=True)
                    await websocket.send_json({"type": "error", "data": f"Failed to generate first question: {e}"})

            elif message["type"] == "audio_chunk":
                logger.warning("Received 'audio_chunk' type, which is not expected for continuous streaming.")
                await websocket.send_json({"type": "error", "data": "Unexpected audio chunk received. Please ensure full audio blob is sent on stop."})

            elif message["type"] == "audio_blob":
                audio_data = message["data"]
                audio_bytes = base64.b64decode(audio_data.split(",")[1])

                try:
                    # Load the audio from bytes
                    audio_segment = AudioSegment.from_file(io.BytesIO(audio_bytes), format="webm")
                except Exception as e:
                    logger.error(f"Error loading audio blob for client {client_id}: {e}", exc_info=True)
                    await websocket.send_json({"type": "error", "data": f"Audio loading error: {e}"})
                    continue

                # If no audio detected at all
                if len(audio_segment) <= 0:
                    logger.warning("Received audio blob but it was empty or contained no discernible sound.")
                    await websocket.send_json({"type": "transcription", "data": "No discernible speech detected. Please speak clearly."})
                    continue

                # Remove silence and convert to wav for STT
                audio_chunks_list = silence.split_on_silence(
                    audio_segment,
                    min_silence_len=500,
                    silence_thresh=-35,
                    keep_silence=100
                )

                trimmed_audio = AudioSegment.empty()
                if audio_chunks_list:
                    for chunk in audio_chunks_list:
                        trimmed_audio += chunk
                else:
                    logger.warning("No non-silent audio detected after splitting.")
                    await websocket.send_json({"type": "transcription", "data": "No discernible speech detected."})
                    continue

                if len(trimmed_audio) == 0:
                    logger.warning("Trimmed audio is empty after silence removal.")
                    await websocket.send_json({"type": "transcription", "data": "No discernible speech detected."})
                    continue

                wav_audio_bytes_io = io.BytesIO()
                trimmed_audio.export(wav_audio_bytes_io, format="wav")
                wav_audio_bytes_io.seek(0)

                # Speech-to-text and interview logic
                try:
                    with sr.AudioFile(wav_audio_bytes_io) as source:
                        audio_listened = r.record(source)
                        transcription = r.recognize_google(audio_listened, language=session_state["language"])

                    logger.info(f"Transcription for client {client_id}: {transcription}")
                    await websocket.send_json({"type": "transcription", "data": transcription})

                    if session_state["interview_questions"]:
                        session_state["interview_questions"][session_state["current_question_index"]]["answer"] = transcription

                    # --- Determine Next Question Type and Generate Prompt ---
                    next_question_prompt = ""
                    current_total_questions = len(session_state["interview_questions"])

                    if current_total_questions < session_state["total_questions_limit"]:
                        if session_state["cv_questions_asked"] == 1:
                            next_question_prompt = f"""
You are an AI Interview Coach for a {session_state['job_role']} position.
The job description is: {session_state['job_description']}
The candidate's resume content is: {session_state['resume_content']}
The candidate just answered the question: "{session_state['interview_questions'][session_state['current_question_index']]['question']}"
Candidate's answer: "{transcription}"

Now, your next task is to ask a question to verify a *specific skill or project experience* mentioned in their resume.
Make the conversation personal and engaging. Start the question with a phrase like 'As you mentioned in your CV, you have experience with...' or 'Regarding your project on X, could you elaborate on...'.
Ensure this question is different from the previous CV question.
The question should be concise and professional. Please respond in {session_state['language']}.
""".strip()
                            session_state["cv_questions_asked"] += 1
                        elif session_state["cv_questions_asked"] == 2 and session_state["general_questions_asked"] < 2:
                            next_question_prompt = f"""
You are an AI Interview Coach for a {session_state['job_role']} position.
The job description is: {session_state['job_description']}
The candidate's resume content is: {session_state['resume_content']}
The candidate just answered the question: "{session_state['interview_questions'][session_state['current_question_index']]['question']}"
Candidate's answer: "{transcription}"

Now, ask a *general interview question* relevant to the {session_state['job_role']} role and the job description.
This question should not be directly about their resume content.
Make the conversation personal and engaging.
The question should be concise and professional. Please respond in {session_state['language']}.
""".strip()
                            session_state["general_questions_asked"] += 1
                        else:
                            next_question_prompt = f"""
You are an AI Interview Coach for a {session_state['job_role']} position.
The job description is: {session_state['job_description']}
The candidate's resume content is: {session_state['resume_content']}
The candidate just answered the question: "{session_state['interview_questions'][session_state['current_question_index']]['question']}"
Candidate's answer: "{transcription}"

Ask the next relevant interview question for a {session_state['job_role']} role,
considering the job description and resume.
Make the conversation personal and engaging.
The question should be concise and professional. Please respond in {session_state['language']}.
""".strip()
                    else:
                        next_question_prompt = None

                    feedback_and_next_question_prompt = f"""
You are an AI Interview Coach for a {session_state['job_role']} position.
The job description is: {session_state['job_description']}
The candidate's resume content is: {session_state['resume_content']}
The candidate just answered the question: "{session_state['interview_questions'][session_state['current_question_index']]['question']}"
Candidate's answer: "{transcription}"

Provide constructive feedback on their answer. Focus on clarity, completeness, relevance, and impact.
""".strip()

                    if next_question_prompt:
                        feedback_and_next_question_prompt += f"""

After the feedback, ask the next question based on the following instruction:
{next_question_prompt}
"""
                    else:
                        feedback_and_next_question_prompt += """

This is the final question of the interview. Do not ask a new question.
"""

                    feedback_and_next_question_prompt += f"""

The feedback and question should be concise and professional.
Please respond in {session_state['language']}.

Your response should be a JSON object with the following structure:
{{
    "feedback": "string",
    "next_question": "string | null"
}}
"""

                    session_state["chat_history"].append({"role": "user", "parts": [{"text": feedback_and_next_question_prompt}]})

                    try:
                        logger.info(f"Calling HuggingFace API for feedback/next question for client {client_id} (audio input).")
                        feedback_data = await hf_generate_json(feedback_and_next_question_prompt, max_new_tokens=256, temperature=0.4)
                        logger.info(f"Received feedback/next question from HuggingFace for client {client_id} (audio input).")

                        feedback_text = feedback_data.get("feedback", "No feedback provided.")
                        next_question_text = feedback_data.get("next_question")

                        if next_question_prompt and (not next_question_text or not str(next_question_text).strip()):
                            try:
                                fallback_prompt = next_question_prompt + "\n\nReturn only the question as plain text."
                                next_question_text = await hf_generate_text(fallback_prompt, max_new_tokens=128, temperature=0.6)
                            except Exception:
                                next_question_text = None

                        session_state["interview_questions"][session_state["current_question_index"]]["feedback"] = feedback_text
                        session_state["chat_history"].append({"role": "model", "parts": [{"text": feedback_text}]})

                        if next_question_text:
                            session_state["chat_history"].append({"role": "model", "parts": [{"text": next_question_text}]})
                            session_state["current_question_index"] += 1
                            session_state["interview_questions"].append(
                                {"question": next_question_text, "answer": "", "feedback": ""}
                            )
                            await websocket.send_json({"type": "feedback", "feedback": feedback_text, "next_question": next_question_text})
                            logger.info(f"Sent feedback and next question to client {client_id}")
                        else:
                            session_state["interview_complete"] = True
                            await websocket.send_json({"type": "feedback", "feedback": feedback_text, "next_question": None})
                            logger.info(f"Sent final feedback to client {client_id}, interview complete.")

                            summary_prompt = f"""
Based on the following interview transcript for a {session_state['job_role']} position,
considering the job description: {session_state['job_description']}
and the candidate's resume: {session_state['resume_content']},
provide a comprehensive summary of the candidate's performance and key areas for improvement.
Structure the summary with clear headings like "Overall Performance", "Strengths", "Areas for Improvement", and "Actionable Tips".
Use Markdown formatting for readability.
The summary should be in {session_state['language']}.

Interview Transcript:
""".strip()

                            for i, item in enumerate(session_state["interview_questions"]):
                                summary_prompt += f"\nQ{i+1}: {item['question']}\nAnswer: {item['answer']}\nFeedback: {item['feedback']}\n"

                            session_state["chat_history"].append({"role": "user", "parts": [{"text": summary_prompt}]})

                            try:
                                logger.info(f"Calling HuggingFace API for interview summary for client {client_id}.")
                                summary_text = await hf_generate_text(summary_prompt, max_new_tokens=512, temperature=0.5)
                                logger.info(f"Received interview summary from HuggingFace for client {client_id}.")
                                session_state["interview_summary"] = summary_text
                                await websocket.send_json({"type": "summary", "data": summary_text})
                                logger.info(f"Sent interview summary to client {client_id}")
                                await websocket.send_json({"type": "interview_complete"})
                            except httpx.TimeoutException:
                                logger.error(f"HuggingFace API call for interview summary timed out for client {client_id}.")
                                await websocket.send_json({"type": "error", "data": "AI response timed out. Please try again."})
                            except Exception as e:
                                logger.error(f"Error generating interview summary for client {client_id}: {e}", exc_info=True)
                                await websocket.send_json({"type": "error", "data": f"Failed to generate summary: {e}"})

                    except httpx.TimeoutException:
                        logger.error(f"HuggingFace API call for feedback/next question timed out for client {client_id} (audio input).")
                        await websocket.send_json({"type": "error", "data": "AI response timed out. Please try again."})
                    except Exception as e:
                        logger.error(f"Error during transcription or feedback generation for client {client_id}: {e}", exc_info=True)
                        await websocket.send_json({"type": "error", "data": f"Processing error: {e}"})

                except Exception as e:
                    logger.error(f"Error processing audio blob for client {client_id}: {e}", exc_info=True)
                    await websocket.send_json({"type": "error", "data": f"Audio processing error: {e}"})

            elif message["type"] == "text_answer":
                text_answer = message["data"]["answer"]
                logger.info(f"Received text answer from client {client_id}: {text_answer}")

                if session_state["interview_questions"]:
                    session_state["interview_questions"][session_state["current_question_index"]]["answer"] = text_answer

                next_question_prompt = ""
                current_total_questions = len(session_state["interview_questions"])

                if current_total_questions < session_state["total_questions_limit"]:
                    if session_state["cv_questions_asked"] == 1:
                        next_question_prompt = f"""
You are an AI Interview Coach for a {session_state['job_role']} position.
The job description is: {session_state['job_description']}
The candidate's resume content is: {session_state['resume_content']}
The candidate just answered the question: "{session_state['interview_questions'][session_state['current_question_index']]['question']}"
Candidate's answer: "{text_answer}"

Now, your next task is to ask a question to verify a *specific skill or project experience* mentioned in their resume.
Make the conversation personal and engaging. Start the question with a phrase like 'As you mentioned in your CV, you have experience with...' or 'Regarding your project on X, could you elaborate on...'.
Ensure this question is different from the previous CV question.
The question should be concise and professional. Please respond in {session_state['language']}.
""".strip()
                        session_state["cv_questions_asked"] += 1
                    elif session_state["cv_questions_asked"] == 2 and session_state["general_questions_asked"] < 2:
                        next_question_prompt = f"""
You are an AI Interview Coach for a {session_state['job_role']} position.
The job description is: {session_state['job_description']}
The candidate's resume content is: {session_state['resume_content']}
The candidate just answered the question: "{session_state['interview_questions'][session_state['current_question_index']]['question']}"
Candidate's answer: "{text_answer}"

Now, ask a *general interview question* relevant to the {session_state['job_role']} role and the job description.
This question should not be directly about their resume content.
Make the conversation personal and engaging.
The question should be concise and professional. Please respond in {session_state['language']}.
""".strip()
                        session_state["general_questions_asked"] += 1
                    else:
                        next_question_prompt = f"""
You are an AI Interview Coach for a {session_state['job_role']} position.
The job description is: {session_state['job_description']}
The candidate's resume content is: {session_state['resume_content']}
The candidate just answered the question: "{session_state['interview_questions'][session_state['current_question_index']]['question']}"
Candidate's answer: "{text_answer}"

Ask the next relevant interview question for a {session_state['job_role']} role,
considering the job description and resume.
Make the conversation personal and engaging.
The question should be concise and professional. Please respond in {session_state['language']}.
""".strip()
                else:
                    next_question_prompt = None

                feedback_and_next_question_prompt = f"""
You are an AI Interview Coach for a {session_state['job_role']} position.
The job description is: {session_state['job_description']}
The candidate's resume content is: {session_state['resume_content']}
The candidate just answered the question: "{session_state['interview_questions'][session_state['current_question_index']]['question']}"
Candidate's answer: "{text_answer}"

Provide constructive feedback on their answer. Focus on clarity, completeness, relevance, and impact.
""".strip()

                if next_question_prompt:
                    feedback_and_next_question_prompt += f"""

After the feedback, ask the next question based on the following instruction:
{next_question_prompt}
"""
                else:
                    feedback_and_next_question_prompt += """

This is the final question of the interview. Do not ask a new question.
"""

                feedback_and_next_question_prompt += f"""

The feedback and question should be concise and professional.
Please respond in {session_state['language']}.

Your response should be a JSON object with the following structure:
{{
    "feedback": "string",
    "next_question": "string | null"
}}
"""

                session_state["chat_history"].append({"role": "user", "parts": [{"text": feedback_and_next_question_prompt}]})

                try:
                    logger.info(f"Calling HuggingFace API for feedback/next question for client {client_id} (text input).")
                    feedback_data = await hf_generate_json(feedback_and_next_question_prompt, max_new_tokens=256, temperature=0.4)
                    logger.info(f"Received feedback/next question from HuggingFace for client {client_id} (text input).")

                    feedback_text = feedback_data.get("feedback", "No feedback provided.")
                    next_question_text = feedback_data.get("next_question")

                    if next_question_prompt and (not next_question_text or not str(next_question_text).strip()):
                        try:
                            fallback_prompt = next_question_prompt + "\n\nReturn only the question as plain text."
                            next_question_text = await hf_generate_text(fallback_prompt, max_new_tokens=128, temperature=0.6)
                        except Exception:
                            next_question_text = None

                    session_state["interview_questions"][session_state["current_question_index"]]["feedback"] = feedback_text
                    session_state["chat_history"].append({"role": "model", "parts": [{"text": feedback_text}]})

                    if next_question_text:
                        session_state["chat_history"].append({"role": "model", "parts": [{"text": next_question_text}]})
                        session_state["current_question_index"] += 1
                        session_state["interview_questions"].append(
                            {"question": next_question_text, "answer": "", "feedback": ""}
                        )
                        await websocket.send_json({"type": "feedback", "feedback": feedback_text, "next_question": next_question_text})
                        logger.info(f"Sent feedback and next question (text) to client {client_id}")
                    else:
                        session_state["interview_complete"] = True
                        await websocket.send_json({"type": "feedback", "feedback": feedback_text, "next_question": None})
                        logger.info(f"Sent final feedback (text) to client {client_id}, interview complete.")

                        summary_prompt = f"""
Based on the following interview transcript for a {session_state['job_role']} position,
considering the job description: {session_state['job_description']},
and the candidate's resume: {session_state['resume_content']},
provide a comprehensive summary of the candidate's performance and key areas for improvement.
Structure the summary with clear headings like "Overall Performance", "Strengths", "Areas for Improvement", and "Actionable Tips".
Use Markdown formatting for readability.
The summary should be in {session_state['language']}.

Interview Transcript:
""".strip()

                        for i, item in enumerate(session_state["interview_questions"]):
                            summary_prompt += f"\nQ{i+1}: {item['question']}\nAnswer: {item['answer']}\nFeedback: {item['feedback']}\n"

                        session_state["chat_history"].append({"role": "user", "parts": [{"text": summary_prompt}]})

                        try:
                            logger.info(f"Calling HuggingFace API for interview summary for client {client_id}.")
                            summary_text = await hf_generate_text(summary_prompt, max_new_tokens=512, temperature=0.5)
                            logger.info(f"Received interview summary from HuggingFace for client {client_id}.")
                            session_state["interview_summary"] = summary_text
                            await websocket.send_json({"type": "summary", "data": summary_text})
                            logger.info(f"Sent interview summary (text) to client {client_id}")
                            await websocket.send_json({"type": "interview_complete"})
                        except httpx.TimeoutException:
                            logger.error(f"HuggingFace API call for interview summary timed out for client {client_id}.")
                            await websocket.send_json({"type": "error", "data": "AI response timed out. Please try again."})
                        except Exception as e:
                            logger.error(f"Error generating interview summary for client {client_id}: {e}", exc_info=True)
                            await websocket.send_json({"type": "error", "data": f"Failed to generate summary: {e}"})

                except httpx.TimeoutException:
                    logger.error(f"HuggingFace API call for feedback/next question timed out for client {client_id} (text input).")
                    await websocket.send_json({"type": "error", "data": "AI response timed out. Please try again."})
                except Exception as e:
                    logger.error(f"Error during text answer processing or feedback generation for client {client_id}: {e}", exc_info=True)
                    await websocket.send_json({"type": "error", "data": f"Processing error: {e}"})

            else:
                logger.warning(f"Unexpected WebSocket message type: {message['type']}")
                await websocket.send_json({"type": "error", "data": f"Unexpected WebSocket message type: {message['type']}"})

    except WebSocketDisconnect:
        logger.info(f"Client disconnected from WebSocket. ID: {client_id}")
        if client_id in session_states:
            del session_states[client_id]
            logger.info(f"Cleaned up session state for disconnected client: {client_id}")
    except RuntimeError as e:
        logger.warning(f"RuntimeError in websocket endpoint (likely connection closed): {e}")
    except Exception as e:
        logger.critical(f"An unhandled error occurred in WebSocket endpoint: {e}", exc_info=True)
    finally:
        logger.info("WebSocket connection handler exiting.")


class DocumentSummaryRequest(BaseModel):
    applicant_name: str
    job_role: str
    job_description: str
    resume_content: str
    ats_evaluation: dict
    interview_questions: list
    interview_summary: str
    language: str
    final_score: int | None = None
    resume_score: int | None = None
    interview_score: int | None = None
    weight_resume: float | None = None
    weight_interview: float | None = None
    interview_started_at: str | None = None
    interview_completed_at: str | None = None



@app.post("/generate_summary_document")
@app.post("/generate_summary_document")
async def legacy_generate_summary_document(request: DocumentSummaryRequest):
    """
    Endpoint expected by the frontend to generate a professional DOCX report
    with ATS evaluation + interview Q/A + summary.
    """
    # Ensure python-docx is available
    if Document is None:
        raise HTTPException(
            status_code=500,
            detail="python-docx is not installed. Please `pip install python-docx`.",
        )

    # --- Derive a safer interview score based on answer quality ---
    safe_interview_score = None
    try:
        qas = request.interview_questions or []
        total_q = len(qas)
        if total_q > 0:
            trivial_answers = {
                "no",
                "no.",
                "yes",
                "yes.",
                "ok",
                "ok.",
                "okay",
                "i don't know",
                "i dont know",
                "idk",
                "idk.",
            }
            meaningful = 0
            for qa in qas:
                ans = str((qa.get("answer") or "")).strip().lower()
                if len(ans) < 20:
                    continue
                if ans in trivial_answers:
                    continue
                if any(bad in ans for bad in [
                    "i guess i lied",
                    "i lied",
                    "no i cannot",
                    "no, i cannot",
                    "cannot help in this role",
                    "don't know",
                    "dont know",
                    "what do you mean",
                ]):
                    continue
                meaningful += 1
            if meaningful == 0:
                safe_interview_score = 0
            else:
                safe_interview_score = max(0, min(100, int(round(100 * meaningful / total_q))))
    except Exception:
        safe_interview_score = None

    interview_score_for_report = None
    if safe_interview_score is not None:
        interview_score_for_report = int(safe_interview_score)
    elif getattr(request, "interview_score", None) is not None:
        interview_score_for_report = int(request.interview_score)

    resume_score_for_report = None
    if getattr(request, "resume_score", None) is not None:
        resume_score_for_report = int(request.resume_score)

    report_final_score = None
    if resume_score_for_report is not None and interview_score_for_report is not None:
        wr = request.weight_resume
        wi = request.weight_interview
        if wr is not None and wi is not None:
            try:
                wr = float(wr)
                wi = float(wi)
                total = wr + wi
                if total > 0:
                    wr = wr / total
                    wi = wi / total
                    report_final_score = int(round(resume_score_for_report * wr + interview_score_for_report * wi))
            except Exception:
                report_final_score = None
        if report_final_score is None and safe_interview_score is not None and (wr is None or wi is None):
            report_final_score = int(round((resume_score_for_report + interview_score_for_report) / 2))
    if report_final_score is None and getattr(request, "final_score", None) is not None:
        report_final_score = int(request.final_score)

    def _safe_filename(name: str) -> str:
        name = (name or "Candidate").strip()
        name = re.sub(r"[^A-Za-z0-9 _-]+", "", name)
        name = re.sub(r"\s+", "_", name).strip("_")
        return name or "Candidate"

    def _parse_iso_dt(value: str | None) -> datetime | None:
        if not value:
            return None
        try:
            cleaned = value.replace("Z", "+00:00")
            return datetime.fromisoformat(cleaned)
        except Exception:
            return None

    try:
        doc = Document()

        # Title and date
        doc.add_heading("AI Hiring Evaluation Report", level=1)
        report_date = datetime.now().strftime("%d %B %Y")
        doc.add_paragraph(f"Report Date: {report_date}")

        # Candidate & Application Details
        doc.add_heading("Candidate & Application Details", level=2)
        doc.add_paragraph(f"Candidate Name: {request.applicant_name}")
        doc.add_paragraph(f"Applied Position: {request.job_role}")

        started_at = _parse_iso_dt(getattr(request, "interview_started_at", None))
        completed_at = _parse_iso_dt(getattr(request, "interview_completed_at", None))
        if started_at or completed_at:
            doc.add_heading("Interview Timing", level=2)
            if started_at:
                doc.add_paragraph(f"Interview Start: {started_at.strftime('%d %B %Y, %H:%M:%S')}")
            if completed_at:
                doc.add_paragraph(f"Interview End: {completed_at.strftime('%d %B %Y, %H:%M:%S')}")
            if started_at and completed_at:
                duration = completed_at - started_at
                minutes, seconds = divmod(int(duration.total_seconds()), 60)
                doc.add_paragraph(f"Duration: {minutes}m {seconds}s")

        doc.add_heading("Score Summary", level=2)
        score_table = doc.add_table(rows=1, cols=2)
        score_table.rows[0].cells[0].text = "Metric"
        score_table.rows[0].cells[1].text = "Score"
        if report_final_score is not None:
            row = score_table.add_row().cells
            row[0].text = "Final Score"
            row[1].text = f"{int(report_final_score)}/100"
        if resume_score_for_report is not None:
            row = score_table.add_row().cells
            row[0].text = "Resume Score"
            row[1].text = f"{int(resume_score_for_report)}/100"
        if interview_score_for_report is not None:
            row = score_table.add_row().cells
            row[0].text = "Interview Score"
            row[1].text = f"{int(interview_score_for_report)}/100"
        if request.weight_resume is not None and request.weight_interview is not None:
            row = score_table.add_row().cells
            row[0].text = "Weights (Resume/Interview)"
            row[1].text = f"{request.weight_resume:.2f} / {request.weight_interview:.2f}"

        doc.add_heading("Executive Summary", level=2)
        if report_final_score is not None:
            doc.add_paragraph(
                f"Overall score is {int(report_final_score)}/100, combining resume alignment and interview performance. "
                "See the sections below for detailed evaluation, strengths, and improvement areas."
            )
        else:
            doc.add_paragraph(
                "This report summarizes the candidate's resume evaluation and interview performance. "
                "See the sections below for detailed evaluation, strengths, and improvement areas."
            )

        # Job requirements
        if request.job_description:
            doc.add_heading("Job Requirements (Provided)", level=2)
            doc.add_paragraph(request.job_description)

        # Resume content
        doc.add_heading("Resume Content (Extracted)", level=2)
        doc.add_paragraph(request.resume_content or "Not available.")

        # ATS evaluation
        ats = request.ats_evaluation or {}
        doc.add_heading("Resume ATS Evaluation", level=2)
        doc.add_paragraph(f"Match Score: {ats.get('match_score', 0)}%")
        assessment = (ats.get("qualification_assessment") or "").strip()
        if assessment:
            doc.add_paragraph(f"Assessment: {assessment}")

        strengths = ats.get("strengths") or []
        weaknesses = ats.get("weaknesses") or []
        keywords_matched = ats.get("keywords_matched") or []
        keywords_missing = ats.get("keywords_missing") or []

        if strengths:
            doc.add_paragraph("Strengths:")
            for s in strengths:
                doc.add_paragraph(f"- {s}")
        if weaknesses:
            doc.add_paragraph("Areas for Improvement:")
            for w in weaknesses:
                doc.add_paragraph(f"- {w}")
        if keywords_matched:
            doc.add_paragraph("Keywords Matched:")
            doc.add_paragraph(", ".join(str(k) for k in keywords_matched))
        if keywords_missing:
            doc.add_paragraph("Keywords Missing:")
            doc.add_paragraph(", ".join(str(k) for k in keywords_missing))

        # Interview Q/A
        doc.add_heading("Interview Questions, Answers, and Feedback", level=2)
        qas = request.interview_questions or []
        if qas:
            for idx, qa in enumerate(qas, start=1):
                q_text = (qa.get("question") or "").strip()
                a_text = (qa.get("answer") or "").strip()
                f_text = (qa.get("feedback") or "").strip()
                doc.add_paragraph(f"Q{idx}: {q_text or '—'}")
                doc.add_paragraph(f"Answer: {a_text or '—'}")
                doc.add_paragraph(f"Feedback: {f_text or '—'}")
                doc.add_paragraph("")
        else:
            doc.add_paragraph("No interview responses recorded.")

        # Summary & Recommendations
        doc.add_heading("Overall Interview Summary & Recommendations", level=2)
        summary_text = (request.interview_summary or "").strip()
        doc.add_paragraph(summary_text or "No summary provided.")

        # Footer
        doc.add_paragraph("")
        footer_para = doc.add_paragraph("Generated automatically by Yaseen's AI Hiring Tool.")
        footer_para.alignment = WD_ALIGN_PARAGRAPH.CENTER

        # Stream as DOCX
        buffer = io.BytesIO()
        doc.save(buffer)
        buffer.seek(0)

        filename = f"{_safe_filename(request.applicant_name)}_Hiring_Report.docx"
        return StreamingResponse(
            buffer,
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"Content-Disposition": f'attachment; filename=\"{filename}\"'},
        )
    except Exception as e:
        logger.error(f"Error generating summary document: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error generating document: {e}")


