import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import SalarySim from './SalarySim';
import Dashboard from './Dashboard';
import Company from './Company';
import Landing from './Landing';
import AskAssistantModal from '../components/AskAssistantModal';
import { SALARY_DISCLAIMER } from '../components/SalaryEstimate';
import skillService from '../services/skillService';
import api from '../services/api';

jest.mock('../services/skillService', () => ({
  __esModule: true,
  default: {
    simulateSalary: jest.fn(), getCareerRecommendations: jest.fn(), compareCareers: jest.fn(),
    simulateCareerPaths: jest.fn(), askAssistant: jest.fn(), getAIProviders: jest.fn(), setTargetCareer: jest.fn(),
  },
}));
jest.mock('../services/api', () => ({ __esModule: true, default: { get: jest.fn(), post: jest.fn() } }));
jest.mock('../components/AppLayout', () => ({ children }) => children);
jest.mock('../components/Charts', () => ({
  SalaryProjectionBar: ({ currentSalary, projectedSalary }) => <div data-testid="chart">{`${currentSalary}|${projectedSalary}`}</div>,
}));

const WARNING = 'Outside the range of the reference table (3 to 11 skills), so this estimate is even less reliable.';
const est = (lpa, extrapolated = false) => ({
  estimated_lpa: lpa, range_min: lpa - 1, range_max: lpa + 1, extrapolated, skill_count: 5,
  extrapolation_warning: extrapolated ? WARNING : null, disclaimer: SALARY_DISCLAIMER,
});
const sim = (a, b, count = 2) => ({
  current_estimate: a, projected_estimate: b, projected_boost: 2, percentage_increase: 25, additional_skills_count: count,
});
const career = (name, estimate) => ({
  career: name, career_key: name.toLowerCase(), match_percentage: 50, matched_required: ['sql'], missing_required: [],
  salary_estimate: estimate, estimated_salary_lpa: estimate?.estimated_lpa,
});
const text = () => document.body.textContent;
const show = (ui) => render(<MemoryRouter>{ui}</MemoryRouter>);
const UNSUPPORTED = /placement|startup benchmark|highest immediate|market compensation|financial (roi|upside)|6-12/i;

beforeAll(() => { window.HTMLElement.prototype.scrollIntoView = jest.fn(); });
beforeEach(() => {
  jest.resetAllMocks();
  skillService.getAIProviders.mockResolvedValue({ providers: [] });
  api.get.mockResolvedValue({ data: { student: { name: 'Test Student', readiness_score: 10, target_career: 'data analyst' } } });
});
afterEach(() => expect(text()).not.toMatch(UNSUPPORTED));

describe('Salary Simulator', () => {
  test('while loading, no number is shown', () => {
    skillService.simulateSalary.mockReturnValue(new Promise(() => {}));
    show(<SalarySim />);
    expect(screen.getAllByText('Not available')).toHaveLength(4); // three cards and the chart
    expect(screen.getByText('Calculating estimate...')).toBeInTheDocument();
    expect(screen.getByRole('note')).toHaveTextContent(SALARY_DISCLAIMER);
    expect(text()).not.toMatch(/₹/);
  });

  test('success shows estimates, ranges and disclaimer, without a warning', async () => {
    skillService.simulateSalary.mockResolvedValue(sim(est(6), est(8)));
    show(<SalarySim />);
    expect(await screen.findByText('₹6 LPA')).toBeInTheDocument();
    expect(screen.getByText('₹8 LPA')).toBeInTheDocument();
    expect(screen.getByText('Illustrative range: ₹5–₹7 LPA')).toBeInTheDocument();
    expect(screen.getByText('Illustrative range: ₹7–₹9 LPA')).toBeInTheDocument();
    expect(screen.getByText('With 2 selected target skills')).toBeInTheDocument();
    expect(screen.getByText('Based on all your verified skills (5).')).toBeInTheDocument();
    expect(screen.getByTestId('chart')).toHaveTextContent('6|8');
    expect(screen.queryByText(WARNING)).toBeNull();
  });

  test('extrapolated figures are flagged', async () => {
    skillService.simulateSalary.mockResolvedValue(sim(est(3.5, true), est(22, true)));
    show(<SalarySim />);
    expect(await screen.findAllByText(WARNING)).toHaveLength(2);
  });

  test('a failure clears old figures, and a later success recovers', async () => {
    skillService.simulateSalary
      .mockResolvedValueOnce(sim(est(6), est(8)))
      .mockRejectedValueOnce(new Error('down'))
      .mockResolvedValueOnce(sim(est(6), est(9)));
    show(<SalarySim />);
    await screen.findByText('₹8 LPA');
    fireEvent.click(screen.getByRole('button', { name: /pytorch/i }));
    expect(await screen.findByText('Failed to compute salary simulation.')).toBeInTheDocument();
    expect(screen.getAllByText('Not available')).toHaveLength(4);
    expect(text()).not.toMatch(/₹/);
    fireEvent.click(screen.getByRole('button', { name: /flask/i }));
    expect(await screen.findByText('₹9 LPA')).toBeInTheDocument();
    expect(screen.queryByText('Failed to compute salary simulation.')).toBeNull();
  });

  test('a slow older answer never replaces the latest one', async () => {
    const resolve = [];
    skillService.simulateSalary.mockImplementation(() => new Promise((r) => resolve.push(r)));
    show(<SalarySim />);
    fireEvent.click(screen.getByRole('button', { name: /pytorch/i }));
    await act(async () => { resolve[1](sim(est(6), est(9), 3)); });
    await act(async () => { resolve[0](sim(est(6), est(7), 2)); });
    expect(screen.getByText('₹9 LPA')).toBeInTheDocument();
    expect(screen.queryByText('₹7 LPA')).toBeNull();
  });
});

describe('Dashboard', () => {
  test('labels the figure and shows range, warning and disclaimer', async () => {
    skillService.getCareerRecommendations.mockResolvedValue({ top_recommendation: career('Data Analyst', est(4, true)) });
    show(<Dashboard />);
    expect(await screen.findByText(/Illustrative estimate:\s*₹4 LPA/)).toBeInTheDocument();
    expect(screen.getByText('Illustrative range: ₹3–₹5 LPA')).toBeInTheDocument();
    expect(screen.getByText(/Based on all your verified skills \(5\)\..*same for every career/)).toBeInTheDocument();
    expect(screen.getByText(WARNING)).toBeInTheDocument();
    expect(screen.getByText(SALARY_DISCLAIMER)).toBeInTheDocument();
  });

  test('says Not available when recommendations fail', async () => {
    skillService.getCareerRecommendations.mockRejectedValue(new Error('down'));
    show(<Dashboard />);
    expect(await screen.findByText(/Salary estimate:\s*Not available/)).toBeInTheDocument();
    expect(text()).not.toMatch(/₹/);
  });

  test('shows no salary while loading', () => {
    api.get.mockReturnValue(new Promise(() => {}));
    skillService.getCareerRecommendations.mockReturnValue(new Promise(() => {}));
    show(<Dashboard />);
    expect(text()).not.toMatch(/₹|LPA/);
  });
});

describe('Company page', () => {
  const e = est(6, true);
  const list = [{ ...career('Data Analyst', e), is_top_match: true, estimated_days_to_close: 26 },
    { ...career('Web Developer', e), estimated_days_to_close: 44 }, { ...career('Cloud Engineer', e), estimated_days_to_close: 60 }];
  const compare = async (items) => {
    skillService.getCareerRecommendations.mockResolvedValue({ recommendations: items });
    skillService.compareCareers.mockResolvedValue({ comparison: items });
    skillService.simulateCareerPaths.mockResolvedValue({ simulation: null });
    show(<Company />);
    await screen.findByTestId('salary-panel');
    const buttons = screen.getAllByRole('button', { name: /compare/i });
    fireEvent.click(buttons[0]);
    fireEvent.click(buttons[2]);
    fireEvent.click(screen.getByRole('button', { name: /compare selected/i }));
    return (await screen.findByText('Illustrative Salary Estimate')).closest('table');
  };

  test('one estimate for all careers, with its basis, warning and disclaimer', async () => {
    skillService.getCareerRecommendations.mockResolvedValue({ recommendations: list });
    show(<Company />);
    const panel = await screen.findByTestId('salary-panel');
    for (const line of ['₹6 LPA', WARNING, SALARY_DISCLAIMER, /all your verified skills \(5\)\..*same for every career/]) {
      expect(within(panel).getByText(line)).toBeInTheDocument();
    }
    expect(screen.getAllByText(/₹6 LPA/)).toHaveLength(1);
  });

  test('comparison: every row lines up with the career columns', async () => {
    const table = await compare(list);
    const columns = within(table).getAllByRole('columnheader').length;
    for (const row of within(table).getAllByRole('row')) {
      expect([...row.cells].reduce((n, c) => n + c.colSpan, 0)).toBe(columns);
      // display:flex on a cell makes the browser drop it from its column
      [...row.cells].forEach((c) => expect(c.className).not.toMatch(/(^|\s)(flex|grid|block)(\s|$)/));
    }
    const effort = within(table).getByText('Est. Learning Effort').closest('tr');
    expect([...effort.cells].slice(1).map((c) => c.textContent)).toEqual(['~26 days', '~44 days', '~60 days']);
    const salary = within(table).getByText('Illustrative Salary Estimate').closest('tr');
    expect(salary).toHaveTextContent('₹6 LPA');
    expect(within(salary).getByText(WARNING)).toBeInTheDocument();
    // the notes sit outside the sideways-scrolling table, so a phone never cuts them off
    expect(table.parentElement).not.toHaveTextContent(SALARY_DISCLAIMER);
    expect(table.parentElement.parentElement).toHaveTextContent(SALARY_DISCLAIMER);
    expect(table.parentElement.parentElement).toHaveTextContent(/same for every career/);
  });

  test('a missing estimate says Not available on the page and in the comparison', async () => {
    const table = await compare(list.map((c) => ({ ...c, salary_estimate: undefined })));
    expect(screen.getAllByText('Not available')).toHaveLength(2);
    expect(table).toHaveTextContent('Not available');
    expect(text()).not.toMatch(/₹/);
  });

  test('loading and failure show no figure', async () => {
    skillService.getCareerRecommendations.mockRejectedValue(new Error('down'));
    show(<Company />);
    expect(text()).not.toMatch(/₹/);
    expect(await screen.findByText('Failed to load career recommendations.')).toBeInTheDocument();
    expect(text()).not.toMatch(/₹/);
  });
});

describe('AI Career Assistant', () => {
  const ask = async (question) => {
    fireEvent.change(screen.getByRole('textbox'), { target: { value: question } });
    fireEvent.submit(screen.getByRole('textbox').closest('form'));
    await waitFor(() => expect(skillService.askAssistant).toHaveBeenCalled());
  };

  test('a salary answer always comes with the estimate, warning and disclaimer', async () => {
    skillService.askAssistant.mockResolvedValue({ answer: 'Any AI text', salary_estimate: est(4, true) });
    show(<AskAssistantModal isOpen onClose={() => {}} onOpen={() => {}} />);
    await ask('salary?');
    expect(await screen.findByText('₹4 LPA')).toBeInTheDocument();
    expect(screen.getByText('Illustrative salary estimate')).toBeInTheDocument();
    expect(screen.getByText('Based on all your verified skills (5).')).toBeInTheDocument();
    expect(screen.getByText(WARNING)).toBeInTheDocument();
    expect(screen.getByText(SALARY_DISCLAIMER)).toBeInTheDocument();
  });

  test('a missing estimate says Not available; other answers show nothing about salary', async () => {
    skillService.askAssistant.mockResolvedValueOnce({ answer: 'First', salary_estimate: null });
    show(<AskAssistantModal isOpen onClose={() => {}} onOpen={() => {}} />);
    await ask('salary?');
    expect(await screen.findByText('Not available')).toBeInTheDocument();
    skillService.askAssistant.mockResolvedValueOnce({ answer: 'Learn SQL' });
    await ask('next skill?');
    expect(await screen.findByText('Learn SQL')).toBeInTheDocument();
    expect(screen.getAllByText('Illustrative salary estimate')).toHaveLength(1);
  });

  test('a failed request shows an error and no figure', async () => {
    skillService.askAssistant.mockRejectedValue(new Error('down'));
    show(<AskAssistantModal isOpen onClose={() => {}} onOpen={() => {}} />);
    await ask('salary?');
    expect(await screen.findByText(/could not reach the assistant/i)).toBeInTheDocument();
    expect(text()).not.toMatch(/₹/);
  });
});

test('the landing page describes the simulator as illustrative', () => {
  show(<Landing />);
  expect(screen.getByText(/illustrative salary estimate/i)).toHaveTextContent(/not a market salary or a guarantee/i);
});
