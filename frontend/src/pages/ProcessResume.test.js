import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { StrictMode } from 'react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import ProcessResume from './ProcessResume';
import api from '../services/api';

jest.mock('../services/api', () => ({ __esModule: true, default: { get: jest.fn(), post: jest.fn() } }));

const skills = [{ id: 1, skill_name: 'python', extraction_confidence: 1 }, { id: 2, skill_name: 'sql', extraction_confidence: 1 }];
const analysis = (extra) => ({
  data: { rag_analysis: {
    target_career: 'data analyst', semantic_match_score: 61.4, cosine_similarity: 0.5, explicit_skills: [], missing_skills: ['tableau'],
    retrieved_sources: [], explanation: 'Grounded text about the student.', explanation_source: 'ai', explanation_model: 'gemini-3.5-flash', ...extra,
  } },
});
const text = () => document.body.textContent;
let ai; // one { resolve, reject } per analysis request

beforeEach(() => {
  jest.resetAllMocks();
  ai = [];
  api.post.mockImplementation((url) => {
    if (url.includes('parse_resume')) return Promise.resolve({ data: {} });
    if (url.includes('extract_skills')) return Promise.resolve({ data: { skills } });
    return new Promise((resolve, reject) => ai.push({ resolve, reject }));
  });
});

const show = () => render(
  <StrictMode><MemoryRouter initialEntries={['/process-resume/7']}>
    <Routes><Route path="/process-resume/:resumeId" element={<ProcessResume />} /></Routes>
  </MemoryRouter></StrictMode>
);
const calls = (part) => api.post.mock.calls.filter(([url]) => url.includes(part)).length;
const openAnalysis = () => fireEvent.click(screen.getByText('RAG Intelligence'));

test('skills are shown while the AI analysis is still running', async () => {
  show();
  expect(await screen.findByText('python')).toBeTruthy();
  expect(text()).toContain('2 skills extracted');
  expect(ai).toHaveLength(1);
  expect(screen.getByRole('status').textContent).toMatch(/AI career analysis is still running/);
  openAnalysis();
  expect(text()).toMatch(/RAG semantic analysis is computing/);
  expect(['parse_resume', 'extract_skills', 'analyze_resume'].map(calls)).toEqual([1, 1, 1]);
});

test('the AI result appears when it is ready', async () => {
  show();
  await screen.findByText('python');
  await act(async () => ai[0].resolve(analysis()));
  expect(text()).toContain('61%');
  expect(screen.queryByRole('status')).toBeNull();
  expect(screen.getByText('python')).toBeTruthy();
  openAnalysis();
  expect(text()).toContain('Grounded text about the student.');
  expect(text()).toContain('Gemini 3.5 Flash + RAG');
  expect(text()).not.toMatch(/built-in/i);
});

test('a Flash Lite answer is not labelled as Flash', async () => {
  show();
  await screen.findByText('python');
  await act(async () => ai[0].resolve(analysis({ explanation_model: 'gemini-3.5-flash-lite' })));
  openAnalysis();
  expect(screen.getByText('Gemini 3.5 Flash Lite + RAG')).toBeTruthy();
});

test('Markdown in the AI answer is formatted', async () => {
  show();
  await screen.findByText('python');
  await act(async () => ai[0].resolve(analysis({ explanation: '### Plan\nStrong in **power bi**.\n* Learn Tableau' })));
  openAnalysis();
  expect(screen.getByText('power bi').tagName).toBe('STRONG');
  expect(screen.getByText('Plan').tagName).toBe('H5');
  expect(screen.getByText('Learn Tableau').tagName).toBe('LI');
  expect(text()).not.toMatch(/\*\*|###/);
});

test('built-in text is not presented as a Gemini answer', async () => {
  show();
  await screen.findByText('python');
  await act(async () => ai[0].resolve(analysis({ explanation_source: 'built_in', explanation_model: null })));
  openAnalysis();
  expect(text()).toContain('Grounded text about the student.');
  expect(text()).toMatch(/Built-in summary/);
  expect(text()).not.toMatch(/Gemini \d/);
});

test('an AI failure keeps the skills and can be retried', async () => {
  jest.spyOn(console, 'warn').mockImplementation(() => {});
  show();
  await screen.findByText('python');
  await act(async () => ai[0].reject(new Error('timeout')));
  expect(screen.getByText('python')).toBeTruthy();
  expect(text()).toMatch(/AI career analysis could not be completed. Your skills are saved/);
  expect(text()).not.toMatch(/Failed to process resume/);
  fireEvent.click(screen.getByText('Try again'));
  await waitFor(() => expect(ai).toHaveLength(2));
  await act(async () => ai[1].resolve(analysis()));
  expect(text()).toContain('61%');
  expect([calls('parse_resume'), calls('extract_skills')]).toEqual([1, 1]);   // only the AI step is repeated
});

test('a failed extraction still shows the error and never starts the AI step', async () => {
  api.post.mockImplementation((url) => (url.includes('parse_resume')
    ? Promise.reject({ response: { data: { error: 'No extractable text found' } } }) : Promise.resolve({ data: {} })));
  show();
  expect(await screen.findByText('No extractable text found')).toBeTruthy();
  expect(screen.getByText('Retry Extraction')).toBeTruthy();
  expect(calls('analyze_resume')).toBe(0);
});
