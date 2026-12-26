import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { DayVideos, BasicPlanNotice } from './Roadmap';
import skillService from '../services/skillService';

jest.mock('../services/skillService', () => ({
  __esModule: true,
  default: { getRoadmapDayVideos: jest.fn(), upgradeRoadmapSkill: jest.fn() },
}));
jest.mock('../services/api', () => ({ __esModule: true, default: {} }));
jest.mock('../components/AppLayout', () => ({ children }) => children);

const day = { id: 7, topic: 'Volumes', resource_link: 'YouTube: Docker volumes' };
const video = { video_id: 'abc', title: 'Docker volumes explained', channel: 'Teacher', duration: '9:10',
  thumbnail: 'https://i.ytimg.com/vi/abc/mqdefault.jpg', url: 'https://www.youtube.com/watch?v=abc' };

beforeEach(() => jest.clearAllMocks());

test('videos are fetched only on request, once, and show title, channel, thumbnail and link', async () => {
  skillService.getRoadmapDayVideos.mockResolvedValue({ videos: [video], status: 'ok', search_url: 'https://y/s' });
  const { container } = render(<DayVideos day={day} />);
  expect(skillService.getRoadmapDayVideos).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: /show videos/i }));
  expect((await screen.findByText(video.title)).closest('a')).toHaveAttribute('href', video.url);
  expect(screen.getByText('Teacher')).toBeInTheDocument();
  expect(container.querySelector('img')).toHaveAttribute('src', video.thumbnail);
  fireEvent.click(screen.getByRole('button', { name: /hide videos/i }));
  expect(screen.queryByText(video.title)).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: /show videos/i }));
  expect(screen.getByText(video.title)).toBeInTheDocument();
  expect(skillService.getRoadmapDayVideos).toHaveBeenCalledTimes(1);
});

test('the search link stays when videos cannot be loaded', async () => {
  skillService.getRoadmapDayVideos.mockRejectedValue(new Error('down'));
  render(<DayVideos day={day} />);
  fireEvent.click(screen.getByRole('button', { name: /show videos/i }));
  expect(await screen.findByRole('status')).toHaveTextContent(/not available right now/i);
  expect(screen.getByRole('link', { name: /docker volumes/i }).getAttribute('href')).toContain('search_query=Docker%20volumes');
});

test('basic plans are marked and can be upgraded; AI plans show nothing', async () => {
  const { container, rerender } = render(<BasicPlanNotice group={{ skill: 'x', plan_source: 'ai_cached' }} />);
  expect(container).toBeEmptyDOMElement();
  const next = { skill: 'x', plan_source: 'ai_generated', days: [] };
  const onUpgraded = jest.fn();
  skillService.upgradeRoadmapSkill
    .mockResolvedValueOnce({ upgraded: false, message: 'Not available.', retry_after_seconds: 290 })
    .mockResolvedValueOnce({ upgraded: true, roadmap_group: next });
  rerender(<BasicPlanNotice group={{ skill: 'x', plan_source: 'fallback' }} onUpgraded={onUpgraded} />);
  fireEvent.click(screen.getByRole('button', { name: /get the full plan/i }));
  expect(await screen.findByText(/Not available. \(in about 5 min\)/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: /get the full plan/i }));
  await waitFor(() => expect(onUpgraded).toHaveBeenCalledWith(next));
});
