import api from './api';

export const skillService = {
  // Resume & Skills Extraction
  uploadResume: async (formData) => {
    const response = await api.post('/student/upload_resume', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    });
    return response.data;
  },

  parseResume: async (resumeId) => {
    const response = await api.post(`/student/parse_resume/${resumeId}`);
    return response.data;
  },

  extractSkills: async (resumeId) => {
    const response = await api.post(`/student/extract_skills/${resumeId}`);
    return response.data;
  },

  getStudentSkills: async () => {
    const response = await api.get('/student/skills');
    return response.data;
  },

  // Assessments & Verification Quizzes
  getQuiz: async (skillId) => {
    const response = await api.get(`/student/get_quiz/${skillId}`);
    return response.data;
  },

  submitQuiz: async (skillId, answers) => {
    const response = await api.post(`/student/submit_quiz/${skillId}`, { answers });
    return response.data;
  },

  getQuizExplanation: async (skillId, wrongAnswers) => {
    const response = await api.post(`/student/quiz_explanation/${skillId}`, { wrong_answers: wrongAnswers });
    return response.data;
  },

  getAssessments: async () => {
    const response = await api.get('/student/assessments');
    return response.data;
  },

  // Career, Skill Gap & Readiness
  setTargetCareer: async (targetCareer) => {
    const response = await api.post('/student/set_target_career', { target_career: targetCareer });
    return response.data;
  },

  analyzeSkillGap: async () => {
    const response = await api.post('/student/analyze_skill_gap');
    return response.data;
  },

  getReadinessBreakdown: async () => {
    const response = await api.get('/student/readiness_breakdown');
    return response.data;
  },

  // Roadmap & Learning
  generateRoadmap: async () => {
    const response = await api.post('/student/generate_roadmap');
    return response.data;
  },

  // Adds one skill (e.g. a job's missing skill) to the roadmap; duplicates are reported, not added
  addSkillToRoadmap: async (skillName, jobId) => {
    const response = await api.post('/student/roadmap/skills', { skill_name: skillName, job_id: jobId });
    return response.data;
  },

  // Replaces a basic (built-in) plan by the AI plan; completed days are kept
  upgradeRoadmapSkill: async (skillName) => {
    const response = await api.post('/student/roadmap/skills/upgrade', { skill_name: skillName });
    return response.data;
  },

  getRoadmapDayVideos: async (planId) => {
    const response = await api.get(`/student/roadmap/days/${planId}/videos`);
    return response.data;
  },

  getRoadmap: async () => {
    const response = await api.get('/student/get_roadmap');
    return response.data;
  },

  completeRoadmapDay: async (planId) => {
    const response = await api.post(`/student/complete_roadmap_day/${planId}`);
    return response.data;
  },

  // Progress & Badges
  getProgressHistory: async () => {
    const response = await api.get('/student/progress_history');
    return response.data;
  },

  getBadges: async () => {
    const response = await api.get('/student/badges');
    return response.data;
  },

  // Salary Simulation & Career Insights
  simulateSalary: async (additionalSkills = []) => {
    const response = await api.post('/student/simulate_salary', { additional_skills: additionalSkills });
    return response.data;
  },

  getCareerInsights: async () => {
    const response = await api.get('/student/career_insights');
    return response.data;
  },

  getCareerRecommendations: async () => {
    const response = await api.get('/student/career_recommendations');
    return response.data;
  },

  getSingleCareerRecommendation: async (career) => {
    const response = await api.get(`/student/career_recommendation/${encodeURIComponent(career)}`);
    return response.data;
  },

  compareCareers: async (careers) => {
    const response = await api.post('/student/compare_careers', { careers });
    return response.data;
  },

  getVerifiedSkillProfile: async () => {
    const response = await api.get('/student/verified_skill_profile');
    return response.data;
  },

  // Admin & Federated Learning
  getAdminStats: async () => {
    const response = await api.get('/admin/stats');
    return response.data;
  },

  getAdminStudents: async () => {
    const response = await api.get('/admin/students');
    return response.data;
  },

  triggerFLRound: async () => {
    const response = await api.post('/admin/federated/train');
    return response.data;
  },

  getFLRounds: async () => {
    const response = await api.get('/admin/federated/rounds');
    return response.data;
  },

  getFLNodes: async () => {
    const response = await api.get('/admin/federated/nodes');
    return response.data;
  },

  getFLRoundDetails: async (roundId) => {
    const response = await api.get(`/admin/federated/round/${roundId}`);
    return response.data;
  },

  getFederatedStatus: async () => {
    const response = await api.get('/student/federated_status');
    return response.data;
  },

  // Career Assistant with RAG & Provider Selection
  askAssistant: async (question, provider = null) => {
    const payload = { question };
    if (provider) payload.provider = provider;
    const response = await api.post('/student/ask_assistant', payload);
    return response.data;
  },

  // AI Provider Management
  getAIProviders: async () => {
    const response = await api.get('/student/ai_providers');
    return response.data;
  },

  selectAIProvider: async (providerName) => {
    const response = await api.post('/student/ai_providers/select', { provider_name: providerName });
    return response.data;
  },

  // Job & Internship Discovery
  getJobs: async (params = {}) => {
    const response = await api.get('/student/jobs', { params });
    return response.data;
  },

  getJobDetail: async (jobId) => {
    const response = await api.get(`/student/jobs/${jobId}`);
    return response.data;
  },

  syncJobs: async () => {
    const response = await api.post('/student/jobs/sync');
    return response.data;
  },

  getJobQualityMetrics: async () => {
    const response = await api.get('/student/jobs/quality_metrics');
    return response.data;
  },

  // Job preferences & alerts
  getJobPreferences: async () => {
    const response = await api.get('/student/job_preferences');
    return response.data;
  },

  saveJobPreferences: async (prefs) => {
    const response = await api.put('/student/job_preferences', prefs);
    return response.data;
  },

  getJobAlerts: async () => {
    const response = await api.get('/student/job_alerts');
    return response.data;
  },

  createJobAlert: async (alert) => {
    const response = await api.post('/student/job_alerts', alert);
    return response.data;
  },

  updateJobAlert: async (alertId, changes) => {
    const response = await api.put(`/student/job_alerts/${alertId}`, changes);
    return response.data;
  },

  deleteJobAlert: async (alertId) => {
    const response = await api.delete(`/student/job_alerts/${alertId}`);
    return response.data;
  },

  getJobAlertNotifications: async () => {
    const response = await api.get('/student/job_alerts/notifications');
    return response.data;
  },

  markJobAlertNotificationsRead: async (ids = null) => {
    const response = await api.post('/student/job_alerts/notifications/read', ids ? { ids } : {});
    return response.data;
  },

  // Admin job sync monitoring
  getAdminJobsOverview: async () => {
    const response = await api.get('/admin/jobs/overview');
    return response.data;
  },

  adminSyncJobs: async () => {
    const response = await api.post('/admin/jobs/sync');
    return response.data;
  },

  getAdminSystemHealth: async () => {
    const response = await api.get('/admin/system/health');
    return response.data;
  },

  saveJob: async (jobId) => {
    const response = await api.post('/student/jobs/save', { job_id: jobId });
    return response.data;
  },

  unsaveJob: async (jobId) => {
    const response = await api.post('/student/jobs/unsave', { job_id: jobId });
    return response.data;
  },

  getSavedJobs: async () => {
    const response = await api.get('/student/jobs/saved');
    return response.data;
  },

  // Job Applications
  applyForJob: async (jobId, applicationData = {}) => {
    const response = await api.post(`/student/jobs/${jobId}/apply`, applicationData);
    return response.data;
  },

  // Employer-posted jobs: the exact report the employer would see, from what the student chooses to share.
  // Read-only: nothing is sent to the employer.
  employerPreview: async (jobId, { share_visibility, share_readiness }) => {
    const response = await api.post(`/student/jobs/${jobId}/employer_preview`, { share_visibility, share_readiness });
    return response.data;
  },

  getAppliedJobs: async () => {
    const response = await api.get('/student/jobs/applied');
    return response.data;
  },

  withdrawApplication: async (jobId) => {
    const response = await api.post(`/student/jobs/${jobId}/withdraw`);
    return response.data;
  },

  // Explainable Job Matching & Comparison
  getJobMatch: async (jobId) => {
    const response = await api.get(`/student/jobs/${jobId}/match`);
    return response.data;
  },

  compareJobs: async (jobIds) => {
    const response = await api.post('/student/jobs/compare', { job_ids: jobIds });
    return response.data;
  },

  // Job-Specific Interview Simulator
  startInterview: async ({ jobId = null, targetRole = 'Software Engineer', questionCount = 5 } = {}) => {
    const response = await api.post('/student/interview/start', {
      job_id: jobId,
      target_role: targetRole,
      question_count: questionCount,
    });
    return response.data;
  },

  submitInterviewAnswer: async ({ sessionId, session_id, questionId, question_id, questionIndex, question_index, answer, candidate_answer }) => {
    const finalSessionId = sessionId || session_id;
    const finalAnswer = answer || candidate_answer;
    const response = await api.post('/student/interview/answer', {
      session_id: finalSessionId,
      sessionId: finalSessionId,
      question_id: questionId || question_id,
      questionId: questionId || question_id,
      question_index: questionIndex || question_index,
      questionIndex: questionIndex || question_index,
      spoken_or_typed_answer: finalAnswer,
      candidate_answer: finalAnswer,
      answer: finalAnswer,
    });
    return response.data;
  },

  getInterviewHistory: async () => {
    const response = await api.get('/student/interview/history');
    return response.data;
  },

  getInterviewSession: async (sessionId) => {
    const response = await api.get(`/student/interview/session/${sessionId}`);
    return response.data;
  },

  // Multi-Path Career Simulation
  simulateCareerPaths: async (paths) => {
    const response = await api.post('/student/simulate_paths', { paths });
    return response.data;
  },

  // Privacy & Data Sovereignty Controls
  exportAccountData: async () => {
    const response = await api.get('/student/account/export');
    return response.data;
  },

  deleteAccountData: async () => {
    const response = await api.delete('/student/account/delete', {
      data: { confirmation: 'DELETE_MY_ACCOUNT' },
    });
    return response.data;
  },

  // RAG (Retrieval-Augmented Generation) Intelligence
  analyzeResumeRAG: async (resumeId, targetCareer = null) => {
    const response = await api.post(`/student/rag/analyze_resume/${resumeId}`, {
      target_career: targetCareer,
    });
    return response.data;
  },

  matchJobRAG: async (payload) => {
    const response = await api.post('/student/rag/match_job', payload);
    return response.data;
  },

  explainGapRAG: async (career = null) => {
    const response = await api.post('/student/rag/explain_gap', { career });
    return response.data;
  },

  getRAGCatalog: async () => {
    const response = await api.get('/student/rag/catalog');
    return response.data;
  },

  addJobRAG: async (jobData) => {
    const response = await api.post('/student/rag/add_job', jobData);
    return response.data;
  },

  // AI Resume Optimizer
  getOptimizerCareers: async () => {
    const response = await api.get('/student/resume_optimizer/careers');
    return response.data;
  },

  getOptimizerResumes: async () => {
    const response = await api.get('/student/resume_optimizer/my_resumes');
    return response.data;
  },

  analyzeResumeOptimizer: async (formData) => {
    const response = await api.post('/student/resume_optimizer/analyze', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    });
    return response.data;
  },

  exportOptimizerPdf: async (sections, filename = 'Optimized_Resume.pdf') => {
    const response = await api.post(
      '/student/resume_optimizer/export_pdf',
      { sections, filename },
      { responseType: 'blob' }
    );
    return response.data;
  },

  exportOptimizerDocx: async (sections, filename = 'Optimized_Resume.docx') => {
    const response = await api.post(
      '/student/resume_optimizer/export_docx',
      { sections, filename },
      { responseType: 'blob' }
    );
    return response.data;
  }
};

export default skillService;

