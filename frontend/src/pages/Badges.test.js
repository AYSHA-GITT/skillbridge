import { fireEvent, render, screen } from '@testing-library/react';
import Badges from './Badges';
import skillService from '../services/skillService';

jest.mock('../services/skillService', () => ({ __esModule: true, default: { getBadges: jest.fn() } }));
jest.mock('../components/AppLayout', () => ({ children }) => children);

const badge = (id, extra) => ({
  id, title: `Badge ${id}`, category: 'Test', description: 'd', icon: 'TbAward', unlocked: true, progress: 100, unlocked_at: 'Recently', ...extra,
});
const show = async (badges) => {
  skillService.getBadges.mockResolvedValue({ badges });
  render(<Badges />);
  await screen.findByText(`Badge ${badges[0].id}`);
};
const text = () => document.body.textContent;

beforeEach(() => jest.resetAllMocks());

test('a known date is shown as before', async () => {
  await show([badge('a', { unlocked_at: '2026-03-09' }), badge('b')]);
  expect(text()).toContain('Unlocked: 2026-03-09');
  expect(text()).toContain('Unlocked: Recently');
  expect(text()).not.toMatch(/not available/);
});

test('an earned badge without a date says so, for a null and for a missing field', async () => {
  const { unlocked_at: _, ...missing } = badge('b');
  await show([badge('a', { unlocked_at: null }), missing]);
  expect(screen.getAllByText('Unlocked: Date not available')).toHaveLength(2);
  expect(screen.getAllByText('Earned')).toHaveLength(2);
  expect(text()).not.toMatch(/Invalid Date|null|undefined|1970/);
});

test('locked badges show progress and no date; the count and filters work', async () => {
  await show([badge('a'), badge('b', { unlocked: false, progress: 66, unlocked_at: null })]);
  expect(text()).toContain('1 / 2 Unlocked');
  expect(text()).toContain('66%');
  expect(text()).not.toMatch(/not available/);
  fireEvent.click(screen.getByText('locked'));
  expect(screen.queryByText('Badge a')).toBeNull();
  expect(screen.getByText('Badge b')).toBeTruthy();
});

test('a server failure is still reported', async () => {
  skillService.getBadges.mockRejectedValue(new Error('500'));
  render(<Badges />);
  expect(await screen.findByText('Failed to load badges.')).toBeTruthy();
});
