  import React, { useEffect, useMemo, useRef, useState } from "react";
  import "./App.css";

  const API_BASE = "http://localhost:8000";
  const WS_URL = "ws://localhost:8000/ws/interview";

  const LS_JOBS_KEY = "ai_hiring_jobs_v2";
  const LS_APPS_KEY = "ai_hiring_applications_v2";

  // Demo credentials (frontend-only). Change these if you want.
  const HR_USERNAME = "hr";
  const HR_PASSWORD = "123456";

  function loadJson(key, fallback) {
    try {
      const v = localStorage.getItem(key);
      if (!v) return fallback;
      return JSON.parse(v);
    } catch {
      return fallback;
    }
  }
  function saveJson(key, value) {
    localStorage.setItem(key, JSON.stringify(value));
  }
  function uid(prefix = "id") {
    return `${prefix}_${Math.random().toString(16).slice(2)}_${Date.now()}`;
  }
  function clamp(n, min, max) {
    const x = Number.isFinite(n) ? n : 0;
    return Math.max(min, Math.min(max, x));
  }
  function ensureArray(v) {
    return Array.isArray(v) ? v : [];
  }
  function normalizeAts(evaluation) {
    const ev = evaluation || {};
    const match = Number(ev.match_score);
    return {
      match_score: Number.isFinite(match) ? match : 0,
      qualification_assessment: typeof ev.qualification_assessment === "string" ? ev.qualification_assessment : "",
      strengths: ensureArray(ev.strengths),
      weaknesses: ensureArray(ev.weaknesses),
      keywords_matched: ensureArray(ev.keywords_matched),
      keywords_missing: ensureArray(ev.keywords_missing),
    };
  }
  function scoreFromInterview(interviews, totalLimit) {
    const answered = ensureArray(interviews).filter((x) => (x?.answer || "").trim().length > 0).length;
    const qLimit = Number(totalLimit);
    const denom = Number.isFinite(qLimit) && qLimit > 0
      ? qLimit
      : Math.max(1, ensureArray(interviews).length || 1);
    return clamp(Math.round((answered / denom) * 100), 0, 100);
  }
  function safeInterviewScoreFromAnswers(interviews) {
    const qas = ensureArray(interviews);
    const total = qas.length;
    if (!total) return null;
    const trivialAnswers = new Set([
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
    ]);
    let meaningful = 0;
    for (const qa of qas) {
      const ans = String(qa?.answer || "").trim().toLowerCase();
      if (ans.length < 20) continue;
      if (trivialAnswers.has(ans)) continue;
      if ([
        "i guess i lied",
        "i lied",
        "no i cannot",
        "no, i cannot",
        "cannot help in this role",
        "don't know",
        "dont know",
        "what do you mean",
      ].some((bad) => ans.includes(bad))) continue;
      meaningful += 1;
    }
    if (meaningful === 0) return 0;
    return clamp(Math.round((meaningful / total) * 100), 0, 100);
  }
  function questionLimitFromJob(job) {
    const q = Number(job?.questionCount);
    return Number.isFinite(q) && q > 0 ? q : 4;
  }
  function computeFinalScore(resumeScore, interviewScore, job) {
    if (!job) return null;
    const rs = clamp(Number(resumeScore), 0, 100);
    const is = clamp(Number(interviewScore), 0, 100);
    let wr = Number(job.weightResume);
    let wi = Number(job.weightInterview);
    if (!Number.isFinite(wr) || !Number.isFinite(wi)) return null;
    const total = wr + wi;
    if (total <= 0) return null;
    wr /= total;
    wi /= total;
    return clamp(Math.round(rs * wr + is * wi), 0, 100);
  }

export default function App() {
  const [view, setView] = useState("candidate"); // candidate | hr
  const [candidateStep, setCandidateStep] = useState("application"); // application | interview

    // HR auth (IMPORTANT: not persisted; always requires password)
    const [hrAuthed, setHrAuthed] = useState(false);
    const [showHrLogin, setShowHrLogin] = useState(false);
    const [hrLogin, setHrLogin] = useState({ username: "", password: "" });

    // Jobs + selected job
    const [jobs, setJobs] = useState(() => loadJson(LS_JOBS_KEY, []));
    const [selectedJobId, setSelectedJobId] = useState(() => {
      const initial = loadJson(LS_JOBS_KEY, []);
      return initial?.[0]?.id || "";
    });
    const selectedJob = useMemo(() => jobs.find((j) => j.id === selectedJobId) || null, [jobs, selectedJobId]);

    const [jobForm, setJobForm] = useState({
      title: "",
      requirements: "",
      timeLimitSec: 60,
      questionCount: 4,
      weightResume: 0.6,
      weightInterview: 0.4,
    });

    // Applications list (HR)
    const [applications, setApplications] = useState(() => loadJson(LS_APPS_KEY, []));
    const [topN, setTopN] = useState(15);

    // Candidate info
    const [candidate, setCandidate] = useState({ fullName: "", email: "", language: "en-US" });
    const [resumeFile, setResumeFile] = useState(null);

    // Hidden to candidate UI; stored for HR/report
    const [ats, setAts] = useState(null);
    const atsNormalized = useMemo(() => normalizeAts(ats), [ats]);
    const extractedResumeTextRef = useRef("");

    // Interview
    const wsRef = useRef(null);
    const lastQuestionRef = useRef("");
    const autoSavedRef = useRef(false);

    const [wsConnected, setWsConnected] = useState(false);
  const [interviewStarted, setInterviewStarted] = useState(false);
  const [interviewCompleted, setInterviewCompleted] = useState(false);
  const [interviews, setInterviews] = useState([]); // {question, answer, feedback}
  const [currentAnswer, setCurrentAnswer] = useState("");
  const [interviewSummary, setInterviewSummary] = useState("");
  const [interviewStartedAt, setInterviewStartedAt] = useState("");

    const [status, setStatus] = useState("");
    const [errorStatus, setErrorStatus] = useState("");
    const [downloadingDoc, setDownloadingDoc] = useState(false);

    // Persist jobs + apps
    useEffect(() => saveJson(LS_JOBS_KEY, jobs), [jobs]);
    useEffect(() => saveJson(LS_APPS_KEY, applications), [applications]);

    // Security guard: never allow HR view without auth
    useEffect(() => {
      if (view === "hr" && !hrAuthed) {
        setView("candidate");
      }
    }, [view, hrAuthed]);

    // ---------------- HR auth ----------------
    function openHr() {
      setShowHrLogin(true);
      setHrLogin({ username: "", password: "" });
      setErrorStatus("");
    }
    function doHrLogin() {
      const u = (hrLogin.username || "").trim();
      const p = (hrLogin.password || "").trim();
      if (u === HR_USERNAME && p === HR_PASSWORD) {
        setHrAuthed(true);
        setShowHrLogin(false);
        setView("hr");
        setStatus("HR login successful.");
        setErrorStatus("");
      } else {
        setErrorStatus("Wrong HR username/password.");
      }
    }
    function hrLogout() {
      setHrAuthed(false);
      setView("candidate");
      setStatus("Logged out from HR.");
      setErrorStatus("");
    }

    // ---------------- WebSocket ----------------
    function connectWs() {
      if (wsRef.current && (wsRef.current.readyState === WebSocket.OPEN || wsRef.current.readyState === WebSocket.CONNECTING)) return;

      const ws = new WebSocket(WS_URL);
      wsRef.current = ws;

    ws.onopen = () => {
      setWsConnected(true);
      setStatus("Connected to interview service.");
      setErrorStatus("");
      if (interviewStarted && !lastQuestionRef.current) {
        sendStartInterviewPayload();
      }
    };
      ws.onclose = () => {
        setWsConnected(false);
        setStatus("Disconnected.");
      };
      ws.onerror = () => {
        setWsConnected(false);
        setErrorStatus("WebSocket error. Restart backend and refresh.");
      };

      ws.onmessage = (event) => {
        let message;
        try {
          message = JSON.parse(event.data);
        } catch {
          return;
        }

        if (message.type === "question") {
          const qText = (message.data || "").trim();
          if (!qText) return;
          if (qText === (lastQuestionRef.current || "").trim()) return;

          lastQuestionRef.current = qText;
          setInterviews((prev) => [...prev, { question: qText, answer: "", feedback: "" }]);
          return;
        }

        if (message.type === "feedback") {
          // Store feedback for HR/report only
          setInterviews((prev) => {
            const updated = [...prev];
            const idx = updated.length - 1;
            if (idx >= 0) updated[idx] = { ...updated[idx], feedback: message.feedback || "" };
            return updated;
          });

          // ✅ IMPORTANT FIX:
          // Some backend versions send the next question inside the feedback payload (next_question),
          // and do NOT send a separate "question" event.
          const nextQ = (message.next_question || "").trim();
          if (nextQ && nextQ !== (lastQuestionRef.current || "").trim()) {
            lastQuestionRef.current = nextQ;
            setInterviews((prev) => [...prev, { question: nextQ, answer: "", feedback: "" }]);
          }
          return;
        }

        if (message.type === "summary") {
          setInterviewSummary(message.data || "");
          return;
        }

        if (message.type === "interview_complete") {
          setInterviewCompleted(true);
          setStatus("Interview complete.");
          return;
        }

        if (message.type === "error") {
          setErrorStatus(`Error occurred.: ${message.data}`);
        }
      };
    }

    function disconnectWs() {
      try { wsRef.current?.close(); } catch {}
      wsRef.current = null;
      setWsConnected(false);
    }

    // ---------------- HR jobs ----------------
    function createJob() {
      if (!jobForm.title.trim()) return setErrorStatus("Please enter a job title.");
      if (!jobForm.requirements.trim()) return setErrorStatus("Please enter job requirements/description.");
      setErrorStatus("");

      const wR = clamp(Number(jobForm.weightResume), 0, 1);
      const wI = clamp(Number(jobForm.weightInterview), 0, 1);
      const sum = wR + wI || 1;

      const newJob = {
        id: uid("job"),
        title: jobForm.title.trim(),
        requirements: jobForm.requirements.trim(),
        timeLimitSec: clamp(Number(jobForm.timeLimitSec), 10, 600),
        questionCount: clamp(Number(jobForm.questionCount), 1, 20),
        weightResume: wR / sum,
        weightInterview: wI / sum,
        createdAt: new Date().toISOString(),
      };

      setJobs((prev) => [newJob, ...prev]);
      setSelectedJobId(newJob.id);
      setJobForm({ title: "", requirements: "", timeLimitSec: 60, questionCount: 4, weightResume: 0.6, weightInterview: 0.4 });
      setStatus("Job created.");
    }

    function deleteJob(jobId) {
      setJobs((prev) => prev.filter((j) => j.id !== jobId));
      setApplications((prev) => prev.filter((a) => a.jobId !== jobId));
    }

    // ---------------- Candidate: Upload resume ----------------
    async function uploadResumeForAts() {
      if (!selectedJob) throw new Error("HR must create/select a job first.");
      if (!resumeFile) throw new Error("Please choose a resume file (PDF/DOCX/TXT).");

      setErrorStatus("");
      setStatus("Uploading resume...");

      const fd = new FormData();
      fd.append("file", resumeFile);
      fd.append("job_role", selectedJob.title);
      fd.append("language", candidate.language);
      fd.append("job_description", selectedJob.requirements);

      const res = await fetch(`${API_BASE}/upload_resume`, { method: "POST", body: fd });
      if (!res.ok) throw new Error((await res.text()) || "Failed to upload resume.");

      const data = await res.json();
      setAts(data?.evaluation || null);
      extractedResumeTextRef.current = data?.extracted_resume_text || "";
      setStatus("Resume uploaded. Start the interview.");
    }

  // ---------------- Candidate: Start interview ----------------
  function sendStartInterviewPayload() {
    if (!wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) return false;
    wsRef.current.send(JSON.stringify({
      type: "start_interview",
      data: {
        jobRole: selectedJob.title,
        language: candidate.language,
        jobDescription: selectedJob.requirements,
        resumeContent: extractedResumeTextRef.current || "",
        timeLimitSec: selectedJob.timeLimitSec,
        questionCount: selectedJob.questionCount,
      }
    }));
    setStatus("Interview started.");
    return true;
  }

  function startInterview() {
    if (!selectedJob) return setErrorStatus("Select a job first.");
    if (!candidate.fullName.trim()) return setErrorStatus("Please enter your full name.");
    const emailKey = (candidate.email || "").trim().toLowerCase();
    if (!emailKey) return setErrorStatus("Please enter your email.");
    if (!resumeFile) return setErrorStatus("Please upload your resume first.");
    if (!ats) return setErrorStatus("Please upload your resume first (evaluation must be generated).");

    setErrorStatus("");
    setStatus("Starting interview...");
    setInterviewStarted(true);
    setInterviewCompleted(false);
    autoSavedRef.current = false;
    setInterviews([]);
    setInterviewSummary("");
    setCurrentAnswer("");
    lastQuestionRef.current = "";
    setInterviewStartedAt(new Date().toISOString());

    if (!wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) {
      connectWs();
    }

    let attempts = 0;
    const trySend = () => {
      attempts += 1;
      if (sendStartInterviewPayload()) return;
      if (attempts >= 10) {
        setErrorStatus("WebSocket not connected yet. Try again.");
        return;
      }
      setTimeout(trySend, 200);
    };
    trySend();
  }

    function sendTextAnswer() {
      if (!wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) return setErrorStatus("WebSocket not connected.");
      const answer = currentAnswer.trim();
      if (!answer) return;

      setInterviews((prev) => {
        const updated = [...prev];
        const idx = updated.length - 1;
        if (idx >= 0) updated[idx] = { ...updated[idx], answer };
        return updated;
      });

      setCurrentAnswer("");
      wsRef.current.send(JSON.stringify({ type: "text_answer", data: { answer } }));
      setStatus("Answer submitted.");
    }

    // ---------------- AUTO record application on interview completion ----------------
    useEffect(() => {
      if (!interviewCompleted) return;
      if (!selectedJob) return;
      if (autoSavedRef.current) return;

      const emailKey = (candidate.email || "").trim().toLowerCase();
      if (!emailKey) return;

      const resumeScore = clamp(Number(atsNormalized.match_score), 0, 100);
      const interviewScore = safeInterviewScoreFromAnswers(interviews) ?? scoreFromInterview(interviews, questionLimitFromJob(selectedJob));
      const finalScore = clamp(Math.round(resumeScore * selectedJob.weightResume + interviewScore * selectedJob.weightInterview), 0, 100);

      const record = {
        id: uid("app"),
        jobId: selectedJob.id,
        jobTitle: selectedJob.title,
        candidateName: candidate.fullName?.trim() || "Unnamed Applicant",
        candidateEmail: emailKey,
        resumeScore,
        interviewScore,
        finalScore,
        ats: atsNormalized,
        interviewSummary: interviewSummary || "",
        interviews: ensureArray(interviews),
        resumeExtracted: extractedResumeTextRef.current || "",
        startedAt: interviewStartedAt || new Date().toISOString(),
        completedAt: new Date().toISOString(),
        createdAt: new Date().toISOString(),
      };

      // One record per email per job (upsert)
      setApplications((prev) => {
        const next = [...prev];
        const idx = next.findIndex((a) => a.jobId === selectedJob.id && (a.candidateEmail || "").toLowerCase() === emailKey);
        if (idx >= 0) next[idx] = { ...record, id: next[idx].id };
        else next.unshift(record);
        return next;
      });

      autoSavedRef.current = true;
      setStatus("Application submitted automatically. Thank you!");
    }, [interviewCompleted, interviewSummary, interviews, atsNormalized, selectedJob, candidate.email, candidate.fullName]);

  const rankedForSelectedJob = useMemo(() => {
    if (!selectedJob) return [];
      return applications
        .filter((a) => a.jobId === selectedJob.id)
        .map((a) => {
          const computedInterviewScore = safeInterviewScoreFromAnswers(a.interviews) ?? scoreFromInterview(a.interviews, questionLimitFromJob(selectedJob));
          const computedFinalScore = computeFinalScore(a.resumeScore, computedInterviewScore, selectedJob);
          return {
            ...a,
            computedInterviewScore,
            computedFinalScore: computedFinalScore ?? a.finalScore ?? 0
          };
        })
      .sort((a, b) => (b.computedFinalScore || 0) - (a.computedFinalScore || 0));
  }, [applications, selectedJob]);

  const isApplicationReady = Boolean(
    selectedJob &&
    (candidate.fullName || "").trim() &&
    (candidate.email || "").trim() &&
    resumeFile &&
    ats
  );

  useEffect(() => {
    if (view !== "candidate") return;
    if (candidateStep === "interview" && !isApplicationReady) {
      setCandidateStep("application");
    }
  }, [view, candidateStep, isApplicationReady]);

  async function downloadDocx(appRecord) {
    if (!appRecord || !selectedJob) return;
    setDownloadingDoc(true);
    setErrorStatus("");
    try {
      const response = await fetch(`${API_BASE}/generate_summary_document`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          applicant_name: appRecord.candidateName,
          job_role: selectedJob.title,
          job_description: selectedJob.requirements,
          resume_content: appRecord.resumeExtracted || "",
          ats_evaluation: appRecord.ats,
          interview_questions: appRecord.interviews,
          interview_summary: appRecord.interviewSummary,
          language: candidate.language,
          final_score: appRecord.computedFinalScore ?? appRecord.finalScore,
          resume_score: appRecord.resumeScore,
          interview_score: appRecord.computedInterviewScore ?? appRecord.interviewScore,
          weight_resume: selectedJob.weightResume,
          weight_interview: selectedJob.weightInterview,
          interview_started_at: appRecord.startedAt,
          interview_completed_at: appRecord.completedAt,
        }),
      });

      if (!response.ok) {
        const text = await response.text();
        throw new Error(`HTTP ${response.status} – ${text || response.statusText}`);
      }

      const blob = await response.blob();
      const url = window.URL.createObjectURL(blob);

      const cd = response.headers.get("Content-Disposition");
      let filename = "candidate_report.docx";
      if (cd) {
        const m = cd.match(/filename="(.+)"/);
        if (m && m[1]) filename = m[1];
      }

      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
      setStatus("DOCX report downloaded.");
    } catch (e) {
      setErrorStatus(`Error occurred.: ${e.message}`);
    } finally {
      setDownloadingDoc(false);
    }
  }


    return (
      <div className="App">
        <header className="app-header">
          <div className="app-title">
            <h1>AI Hiring Tool</h1>
            <p className="subtitle">Candidate-first • HR secured • ATS + Timed Interview • Ranked Shortlist</p>
          </div>

          <div className="top-actions">
            {view === "candidate" ? (
              <button className="btn btn-secondary" onClick={openHr}>HR Login</button>
            ) : (
              <>
                <button className="btn btn-secondary" onClick={() => setView("candidate")}>Back to Candidate</button>
                <button className="btn btn-danger" onClick={hrLogout}>Logout</button>
              </>
            )}
          </div>
        </header>

        {(status || errorStatus) && (
          <div className="status-wrap">
            {status && <div className="status-message">{status}</div>}
            {errorStatus && <div className="error-message">{errorStatus}</div>}
          </div>
        )}

        {showHrLogin && (
          <div className="modal-backdrop" onClick={() => setShowHrLogin(false)}>
            <div className="modal" onClick={(e) => e.stopPropagation()}>
              <h2>HR Login</h2>

              <div className="field">
                <label>Username</label>
                <input className="input" value={hrLogin.username} onChange={(e) => setHrLogin((p) => ({ ...p, username: e.target.value }))} />
              </div>

              <div className="field">
                <label>Password</label>
                <input className="input" type="password" value={hrLogin.password} onChange={(e) => setHrLogin((p) => ({ ...p, password: e.target.value }))} />
              </div>

              <div className="row">
                <button className="btn btn-primary" onClick={doHrLogin}>Login</button>
                <button className="btn btn-secondary" onClick={() => setShowHrLogin(false)}>Cancel</button>
              </div>

              <details className="details">
                <summary>Demo credentials</summary>
                <div className="small">Username: <b>{HR_USERNAME}</b></div>
                <div className="small">Password: <b>{HR_PASSWORD}</b></div>
              </details>
            </div>
          </div>
        )}

        <main className="main-content">
          {view === "candidate" && (
            <>
              {candidateStep === "application" && (
                <div className="grid-2">
                  <section className="panel">
                    <div className="panel-header"><h2>Job</h2></div>
                    <div className="row">
                      <div className="field">
                        <label>Selected Job</label>
                        <select className="input" value={selectedJobId} onChange={(e) => setSelectedJobId(e.target.value)}>
                          {jobs.length === 0 && <option value="">No jobs yet (HR must create)</option>}
                          {jobs.map((j) => <option key={j.id} value={j.id}>{j.title}</option>)}
                        </select>
                      </div>

                      {selectedJob && (
                        <div className="mini">
                          <div className="mini-pill">Questions: {selectedJob.questionCount}</div>
                          <div className="mini-pill">Time limit: {selectedJob.timeLimitSec}s</div>
                        </div>
                      )}
                    </div>

                    {selectedJob && (
                      <details className="details">
                        <summary>View job requirements</summary>
                        <pre className="pre">{selectedJob.requirements}</pre>
                      </details>
                    )}
                  </section>

                  <section className="panel">
                    <div className="panel-header"><h2>Application</h2></div>

                    <div className="field">
                      <label>Full Name</label>
                      <input className="input" value={candidate.fullName} onChange={(e) => setCandidate((p) => ({ ...p, fullName: e.target.value }))} />
                    </div>

                    <div className="field">
                      <label>Email</label>
                      <input className="input" value={candidate.email} onChange={(e) => setCandidate((p) => ({ ...p, email: e.target.value }))} />
                    </div>

                    <div className="field">
                      <label>Language</label>
                      <select className="input" value={candidate.language} onChange={(e) => setCandidate((p) => ({ ...p, language: e.target.value }))}>
                        <option value="en-US">English (en-US)</option>
                        <option value="tr-TR">Turkish (tr-TR)</option>
                        <option value="ar-SA">Arabic (ar-SA)</option>
                        <option value="fr-FR">French (fr-FR)</option>
                      </select>
                    </div>

                    <div className="field">
                      <label>Upload Resume (PDF/DOCX/TXT)</label>
                      <input className="input" type="file" accept=".pdf,.docx,.txt" onChange={(e) => setResumeFile(e.target.files?.[0] || null)} />
                    </div>

                    <div className="row">
                      <button className="btn btn-primary" onClick={async () => {
                        try { await uploadResumeForAts(); }
                        catch (e) { setErrorStatus(`Error occurred.: ${e.message}`); }
                      }}>Upload Resume</button>

                      <button className="btn btn-secondary" onClick={() => {
                        setAts(null);
                        extractedResumeTextRef.current = "";
                        setStatus("Cleared resume.");
                      }}>Clear</button>
                    </div>

                    <div className="row">
                      <button className="btn btn-success" disabled={!isApplicationReady} onClick={() => setCandidateStep("interview")}>
                        Continue to Interview
                      </button>
                    </div>

                    <p className="hint">
                      Finish the application and upload your resume to unlock the interview.
                    </p>
                  </section>
                </div>
              )}

              {candidateStep === "interview" && (
                <section className="panel">
                  <div className="panel-header"><h2>Timed Interview (Text)</h2></div>

                  <div className="row">
                    <button className="btn btn-secondary" onClick={() => setCandidateStep("application")}>Back to Application</button>
                    <div className="mini">
                      {selectedJob && <div className="mini-pill">Job: {selectedJob.title}</div>}
                      {candidate.fullName && <div className="mini-pill">Candidate: {candidate.fullName}</div>}
                    </div>
                  </div>

                  <div className="row">
                    <button className="btn btn-success" onClick={startInterview} disabled={!selectedJob || interviewStarted}>
                      {interviewStarted ? "Interview Started" : "Start Interview"}
                    </button>
                  </div>

                  {interviewStarted && (
                    <>
                      <div className="qa">
                        <h3>Questions</h3>
                        {interviews.length === 0 && <div className="muted">Waiting for first question...</div>}

                        {interviews.map((it, idx) => (
                          <div className="qa-item" key={idx}>
                            <div className="q"><b>Q{idx + 1}:</b> {it.question}</div>
                            <div className="a"><b>Your Answer:</b> {it.answer || <span className="muted">—</span>}</div>
                          </div>
                        ))}
                      </div>

                      <div className="field">
                        <label>Your Answer</label>
                        <textarea className="textarea" rows={3} value={currentAnswer} onChange={(e) => setCurrentAnswer(e.target.value)} />
                      </div>

                      <div className="row">
                        <button className="btn btn-primary" onClick={sendTextAnswer} disabled={!currentAnswer.trim()}>Submit Answer</button>
                      </div>

                      {interviewCompleted && (
                        <div className="success-box">
                          <b>Interview finished.</b> Your application has been submitted automatically.
                        </div>
                      )}
                    </>
                  )}
                </section>
              )}
            </>
          )}

          {view === "hr" && hrAuthed && (
            <div className="grid-2">
              <section className="panel">
                <div className="panel-header"><h2>Create Job</h2></div>

                <div className="field">
                  <label>Job Title</label>
                  <input className="input" value={jobForm.title} onChange={(e) => setJobForm((p) => ({ ...p, title: e.target.value }))} />
                </div>

                <div className="field">
                  <label>Requirements / Description</label>
                  <textarea className="textarea" rows={7} value={jobForm.requirements} onChange={(e) => setJobForm((p) => ({ ...p, requirements: e.target.value }))} />
                </div>

                <div className="row">
                  <div className="field">
                    <label>Time Limit (seconds)</label>
                    <input className="input" type="number" value={jobForm.timeLimitSec} onChange={(e) => setJobForm((p) => ({ ...p, timeLimitSec: e.target.value }))} />
                  </div>
                  <div className="field">
                    <label>Question Count</label>
                    <input className="input" type="number" value={jobForm.questionCount} onChange={(e) => setJobForm((p) => ({ ...p, questionCount: e.target.value }))} />
                  </div>
                </div>

                <div className="row">
                  <div className="field">
                    <label>Weight Resume (0..1)</label>
                    <input className="input" type="number" step="0.05" value={jobForm.weightResume} onChange={(e) => setJobForm((p) => ({ ...p, weightResume: e.target.value }))} />
                  </div>
                  <div className="field">
                    <label>Weight Interview (0..1)</label>
                    <input className="input" type="number" step="0.05" value={jobForm.weightInterview} onChange={(e) => setJobForm((p) => ({ ...p, weightInterview: e.target.value }))} />
                  </div>
                </div>

                <div className="row">
                  <button className="btn btn-success" onClick={createJob}>Create Job</button>
                  {selectedJob && <button className="btn btn-danger" onClick={() => deleteJob(selectedJob.id)}>Delete Selected Job</button>}
                </div>
              </section>

              <section className="panel">
                <div className="panel-header"><h2>Ranked Candidates</h2></div>

                <div className="row">
                  <div className="field">
                    <label>Selected Job</label>
                    <select className="input" value={selectedJobId} onChange={(e) => setSelectedJobId(e.target.value)}>
                      {jobs.length === 0 && <option value="">No jobs yet</option>}
                      {jobs.map((j) => <option key={j.id} value={j.id}>{j.title}</option>)}
                    </select>
                  </div>

                  <div className="field">
                    <label>Top N</label>
                    <input className="input" type="number" value={topN} onChange={(e) => setTopN(Number(e.target.value) || 15)} />
                  </div>
                </div>

                <div className="row">
                  <button className="btn btn-secondary" onClick={() => setApplications([])}>Clear All Candidates</button>
                </div>

                {!selectedJob && <div className="muted">Create/select a job first.</div>}
                {selectedJob && rankedForSelectedJob.length === 0 && <div className="muted">No candidates yet for this job.</div>}

                {selectedJob && rankedForSelectedJob.slice(0, topN).map((a, idx) => (
                  <div key={a.id} className="card">
                    <div className="card-row">
                      <div className="badge">#{idx + 1}</div>
                      <div className="card-title">
                        <div className="name">{a.candidateName}</div>
                        <div className="small">{a.candidateEmail || "—"}</div>
                      </div>
                      <div className="scores">
                        <div className="score">Final: <b>{a.computedFinalScore ?? a.finalScore}</b></div>
                        <div className="score">Resume: {a.resumeScore}</div>
                        <div className="score">Interview: {a.computedInterviewScore ?? a.interviewScore}</div>
                      </div>
                    </div>

                    <details className="details">
                      <summary>Open details</summary>

                      <div className="details-grid">
                        <div>
                          <h4>Resume ATS Evaluation</h4>
                          <div className="small"><b>Match:</b> {a.ats?.match_score ?? 0}%</div>
                          <div className="small"><b>Assessment:</b> {a.ats?.qualification_assessment || "—"}</div>
                          <div className="small"><b>Strengths:</b> {ensureArray(a.ats?.strengths).join(" • ") || "—"}</div>
                          <div className="small"><b>Weaknesses:</b> {ensureArray(a.ats?.weaknesses).join(" • ") || "—"}</div>
                        </div>

                        <div>
                          <h4>Overall Interview Summary</h4>
                          <pre className="pre">{a.interviewSummary || "—"}</pre>
                        </div>
                      </div>

                      <details className="details">
                        <summary>Resume Content (Extracted)</summary>
                        <pre className="pre">{a.resumeExtracted || "—"}</pre>
                      </details>

                      <details className="details">
                        <summary>Interview Questions, Answers, and Feedback</summary>
                        {ensureArray(a.interviews).map((it, i) => (
                          <div key={i} className="qa-item">
                            <div className="q"><b>Q{i + 1}:</b> {it.question}</div>
                            <div className="a"><b>A:</b> {it.answer || "—"}</div>
                            <div className="f"><b>Feedback:</b> {it.feedback || "—"}</div>
                          </div>
                        ))}
                      </details>

                      <div className="row">
                        <button className="btn btn-primary" disabled={downloadingDoc} onClick={() => downloadDocx(a)}>
                          {downloadingDoc ? "Generating..." : "Download HR Report (DOCX)"}
                        </button>
                      </div>
                    </details>
                  </div>
                ))}
              </section>
            </div>
          )}
        </main>

        <footer className="footer">
          <div className="small muted">
            Good Luck
          </div>
        </footer>
      </div>
    );
  }
