import { fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router-dom';
import { DashboardContent, timeAgo } from './RecruiterDashboard';
import RecruiterJobs from './RecruiterJobs';
import recruiterService from '../../services/recruiterService';

jest.mock('../../services/recruiterService', () => ({
  __esModule: true,
  default: { dashboard: jest.fn(), recommendations: jest.fn(), listJobs: jest.fn() },
  errorText: (e, f) => e?.response?.data?.error || f
}));
jest.mock('../../components/RecruiterLayout', () => ({
  __esModule: true,
  default: ({ children }) => children,
  OrgBadge: ({ status }) => <span>badge:{status}</span>,
  useRecruiter: () => ({ me: { can_publish_jobs: true } })
}));

const at = new Date(Date.now() - 2 * 3600 * 1000).toISOString();
const org = {
  name: 'Acme Analytics', industry: 'Software', location: 'Bengaluru', website: 'https://www.acme.example.com/',
  description: 'We build data tools.', verification_status: 'verified'
};
const dashboard = (extra = {}) => ({
  user: { name: 'Rita Recruiter' }, organisation: org, jobs_by_status: { active: 3, draft: 2 },
  applications_total: 14, applications_by_stage: { new: 6 }, pipeline_stages: [{ key: 'new', label: 'New applicant' }],
  verification_requests: { open: 5, unread: 0 }, activity: [],
  insights: { shortlisted_candidates: 7, on_shortlists: 4, at_shortlisted_stage: 3, verification_waiting: 4, verification_accepted: 1 },
  ...extra
});
const candidate = {
  candidate_ref: 'opaque-ref', name: 'Asha Rao', headline: '', verified_skills: ['python', 'sql'], job: { id: 9, title: 'Data Engineer' },
  skill_fit_score: 71.6, fit_label: 'Strong match', required_verified: 2, required_total: 3, other_matching_jobs: 1
};
const recommendations = (extra = {}) => ({ candidates: [candidate], total: 1, reason: null, ...extra });

const show = async (data = dashboard(), recs = recommendations()) => {
  recruiterService.dashboard.mockResolvedValue(data);
  recruiterService.recommendations.mockResolvedValue(recs);
  render(<MemoryRouter><DashboardContent /></MemoryRouter>);
  await screen.findByText('Welcome, Rita');
};
const section = (name) => within(screen.getByRole('region', { name }));
const href = (el) => el.closest('a').getAttribute('href');

beforeEach(() => jest.resetAllMocks());

test('company overview shows the saved organisation details', async () => {
  await show();
  const s = section('Company overview');
  for (const text of ['Acme Analytics', 'AA', 'Software', 'Bengaluru', 'We build data tools.', 'badge:verified']) {
    expect(s.getByText(text)).toBeInTheDocument();
  }
  expect(href(s.getByText('acme.example.com'))).toBe('https://www.acme.example.com/');
  expect(href(s.getByText('Edit company profile'))).toBe('/recruiter/organisation');
});

test('an unsafe website address is shown as text, never as a link', async () => {
  await show(dashboard({ organisation: { ...org, website: 'javascript:alert(1)' } }));
  expect(section('Company overview').getByText('javascript:alert(1)').closest('a')).toBeNull();
});

test('missing company details are reported as missing', async () => {
  await show(dashboard({ organisation: { ...org, industry: '', location: '', website: '', description: '' } }));
  const s = section('Company overview');
  expect(s.getAllByText('Not added')).toHaveLength(3);
  expect(s.getByText(/No company description yet/)).toBeInTheDocument();
});

test('hiring insights show the server figures', async () => {
  await show();
  const s = section('Hiring insights');
  for (const [label, value, link] of [['Published jobs', '3', '/recruiter/jobs'], ['Draft jobs', '2', '/recruiter/jobs'],
    ['Total applications', '14', '/recruiter/pipeline'], ['Shortlisted candidates', '7', '/recruiter/shortlists'],
    ['Pending verification requests', '5', '/recruiter/verifications']]) {
    const card = s.getByText(label).closest('a');
    expect(within(card).getByText(value)).toBeInTheDocument();
    expect(card.getAttribute('href')).toBe(link);
  }
});

test('quick actions lead to the existing pages', async () => {
  await show();
  const nav = within(screen.getByRole('navigation', { name: 'Quick actions' }));
  expect(nav.getAllByRole('link').map((a) => [a.textContent.trim(), a.getAttribute('href')])).toEqual([
    ['Create Job Posting', '/recruiter/jobs?new=1'], ['Find Candidates', '/recruiter/candidates'],
    ['View Hiring Pipeline', '/recruiter/pipeline'], ['Manage Organisation', '/recruiter/organisation']]);
});

test('recommended candidates show verified skills, the job, the score and the profile link', async () => {
  await show();
  const s = section('Recommended candidates');
  expect(await s.findByText('Asha Rao')).toBeInTheDocument();
  expect(s.getByText('Python')).toBeInTheDocument();
  expect(s.getByText('72%')).toBeInTheDocument();
  expect(href(s.getByText('Data Engineer'))).toBe('/recruiter/jobs/9');
  expect(href(s.getByText('View profile'))).toBe('/recruiter/candidates/opaque-ref?job_id=9');
});

test.each([['organisation_not_verified', /verified your organisation/], ['no_published_jobs', /Publish a job/], ['no_matches', /No visible candidate/]])(
  'recommendations explain why they are empty: %s', async (reason, text) => {
    await show(dashboard(), recommendations({ candidates: [], total: 0, reason }));
    expect(await section('Recommended candidates').findByText(text)).toBeInTheDocument();
  });

test('activity describes each event, filters by type and hides withdrawn candidates', async () => {
  await show(dashboard({ activity: [
    { type: 'application', action: 'applied', at, candidate_name: 'Asha Rao', candidate_ref: 'opaque-ref', job_id: 9, job_title: 'Data Engineer' },
    { type: 'job', action: 'published', at, job_id: 9, job_title: 'Data Engineer' },
    { type: 'shortlist', action: 'added', at, candidate_name: 'Asha Rao', candidate_ref: 'opaque-ref', shortlist_name: 'Data team' },
    { type: 'verification', action: 'closed', at, candidate_name: null, candidate_ref: null, skill_name: 'sql' }
  ] }), recommendations({ candidates: [], total: 0, reason: 'no_matches' }));
  const s = section('Hiring activity');
  const rows = () => s.queryAllByRole('listitem').map((li) => li.textContent);
  expect(rows()).toEqual(['Asha Rao applied for Data Engineer2 h ago', 'Data Engineer was published2 h ago', 'Asha Rao was added to Data team2 h ago',
    'The request to a candidate who no longer shares their profile to verify SQL was closed2 h ago']);
  expect(s.getAllByRole('link')[0].getAttribute('href')).toBe('/recruiter/candidates/opaque-ref?job_id=9');
  fireEvent.click(s.getByRole('button', { name: 'Jobs' }));
  expect(rows()).toEqual(['Data Engineer was published2 h ago']);
});

test('activity has an empty state for every type', async () => {
  await show();
  const s = section('Hiring activity');
  expect(s.getByText(/Nothing has happened yet/)).toBeInTheDocument();
  for (const [name, text] of [['Applications', /No applications yet/], ['Jobs', /No job activity/], ['Shortlists', /Nobody shortlisted/], ['Verification', /No verification requests/]]) {
    fireEvent.click(s.getByRole('button', { name }));
    expect(s.getByText(text)).toBeInTheDocument();
  }
});

test('loading is shown, and a failed dashboard can be retried', async () => {
  recruiterService.recommendations.mockResolvedValue(recommendations());
  recruiterService.dashboard.mockRejectedValueOnce(new Error('500')).mockResolvedValue(dashboard());
  render(<MemoryRouter><DashboardContent /></MemoryRouter>);
  expect(screen.getByRole('status', { name: 'Loading dashboard' })).toBeInTheDocument();
  expect(await screen.findByText('Could not load the dashboard.')).toBeInTheDocument();
  fireEvent.click(screen.getByText('Try again'));
  expect(await screen.findByText('Welcome, Rita')).toBeInTheDocument();
  expect(await screen.findByText('Asha Rao')).toBeInTheDocument();
});

test('failed recommendations leave the rest of the dashboard usable', async () => {
  recruiterService.dashboard.mockResolvedValue(dashboard());
  recruiterService.recommendations.mockRejectedValueOnce(new Error('500')).mockResolvedValue(recommendations());
  render(<MemoryRouter><DashboardContent /></MemoryRouter>);
  expect(await screen.findByText('Could not load recommendations.')).toBeInTheDocument();
  expect(screen.getByText('Hiring insights')).toBeInTheDocument();
  fireEvent.click(screen.getByText('Try again'));
  expect(await screen.findByText('Asha Rao')).toBeInTheDocument();
});

test('timeAgo', () => {
  const now = Date.parse('2026-12-26T12:00:00Z');
  expect(['2026-12-26T11:59:40Z', '2026-12-26T11:15:00Z', '2026-12-26T02:00:00Z', '2026-12-25T11:00:00Z', '2026-12-23T11:00:00Z']
    .map((t) => timeAgo(t, now))).toEqual(['just now', '45 min ago', '10 h ago', '1 day ago', '3 days ago']);
  expect(timeAgo('2026-11-02T12:00:00Z', now)).toMatch(/2026/);
});

test('the Create Job Posting shortcut opens the editor once; the Jobs page opens normally without it', async () => {
  recruiterService.listJobs.mockResolvedValue({ jobs: [] });
  const Where = () => <i data-testid="where">{useLocation().search}</i>;
  const { unmount } = render(<MemoryRouter initialEntries={['/recruiter/jobs?new=1']}><RecruiterJobs /><Where /></MemoryRouter>);
  expect(await screen.findByText('New job posting')).toBeInTheDocument();
  fireEvent.click(screen.getByText('Cancel'));
  expect(screen.queryByText('New job posting')).toBeNull();
  expect(screen.getByTestId('where').textContent).toBe('');
  unmount();
  render(<MemoryRouter initialEntries={['/recruiter/jobs']}><RecruiterJobs /></MemoryRouter>);
  expect(await screen.findByText('No job postings yet.')).toBeInTheDocument();
  expect(screen.queryByText('New job posting')).toBeNull();
});
