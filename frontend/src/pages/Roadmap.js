import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import api from '../services/api';
import AppLayout from '../components/AppLayout';
import NextSteps from '../components/NextSteps';
import skillService from '../services/skillService';
import {
  TbCloud, TbMessageCircle, TbChartBar, TbDatabase,
  TbCode, TbTable, TbTarget, TbCheck, TbBrandYoutube,
  TbClipboardCheck, TbChartRadar, TbBriefcase, TbFileCertificate, TbRosetteDiscountCheck,
  TbPlayerPlay, TbSparkles
} from 'react-icons/tb';

const CATEGORY_LABELS = { Required: 'Required', 'Nice to have': 'Nice to have', Core: 'Core skill' };
export const categoryLabel = (c) => (c ? CATEGORY_LABELS[c] || c : '');

/** How to turn a studied skill into a verified one, and where it is used. */
export function SkillGroupActions({ group }) {
  const allDone = group.days.length > 0 && group.days.every((d) => d.is_completed);
  return (
    <div className={`rounded-xl px-3 py-2.5 mb-4 text-xs flex flex-wrap items-center gap-x-4 gap-y-1.5 border ${
      allDone && !group.verified ? 'border-accent-400/40 bg-accent-500/10' : 'border-white/10 bg-white/5'}`}>
      {group.verified ? (
        <span className="text-emerald-300 flex items-center gap-1"><TbRosetteDiscountCheck size={14} /> Verified - well done</span>
      ) : group.skill_id ? (
        <>
          {allDone && <span className="text-accent-200 font-semibold">All days done - verify it now:</span>}
          <Link to={`/verify-skill/${group.skill_id}`} className="text-accent-300 hover:text-accent-200 flex items-center gap-1">
            <TbClipboardCheck size={14} /> Take the verification quiz
          </Link>
          <Link to={`/skill-passport?evidence_for=${group.skill_id}`} className="text-accent-300 hover:text-accent-200 flex items-center gap-1">
            <TbFileCertificate size={14} /> Submit project evidence
          </Link>
        </>
      ) : (
        <Link to="/skill-passport" className="text-accent-300 hover:text-accent-200 flex items-center gap-1">
          <TbClipboardCheck size={14} /> Add {group.skill} to your Skill Passport to verify it
        </Link>
      )}
      <Link to={`/jobs?skill=${encodeURIComponent(group.skill)}`} className="text-white/60 hover:text-white flex items-center gap-1 ml-auto">
        <TbBriefcase size={14} /> Jobs that need it
      </Link>
    </div>
  );
}

function iconForSkill(skillName) {
  const s = skillName.toLowerCase();
  if (s.includes('cloud') || s.includes('aws') || s.includes('azure')) return TbCloud;
  if (s.includes('communicat')) return TbMessageCircle;
  if (s.includes('data') || s.includes('visualiz') || s.includes('analysis')) return TbChartBar;
  if (s.includes('sql') || s.includes('database')) return TbDatabase;
  if (s.includes('python') || s.includes('java') || s.includes('code') || s.includes('program')) return TbCode;
  if (s.includes('excel') || s.includes('sheet')) return TbTable;
  return TbTarget;
}

function buildResourceUrl(hint) {
  if (!hint) return null;
  const cleaned = hint.replace(/^(YouTube|Google|Search)\s*:\s*/i, '').trim();
  const query = encodeURIComponent(cleaned || hint);
  return `https://www.youtube.com/results?search_query=${query}`;
}

/** Videos for one roadmap day, fetched only when the student asks. The YouTube search link is always available. */
export function DayVideos({ day }) {
  const [state, setState] = useState('closed'); // closed | loading | open
  const [result, setResult] = useState(null);
  const searchUrl = result?.search_url || buildResourceUrl(day.resource_link || day.topic);
  const label = (day.resource_link || day.topic || '').replace(/^(YouTube|Google|Search)\s*:\s*/i, '');

  const toggle = async () => {
    if (state === 'open') return setState('closed');
    if (result?.videos?.length) return setState('open');
    setState('loading');
    try {
      setResult(await skillService.getRoadmapDayVideos(day.id));
    } catch {
      setResult({ videos: [], status: 'unavailable' });
    }
    setState('open');
  };

  return (
    <div>
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          onClick={toggle}
          disabled={state === 'loading'}
          aria-expanded={state === 'open'}
          className="inline-flex items-center gap-1.5 bg-accent-500/10 border border-accent-400/30 hover:border-accent-400/60 px-2.5 py-1 rounded-full text-xs text-accent-300 transition-all disabled:opacity-60"
        >
          <TbPlayerPlay size={13} />
          {state === 'loading' ? 'Finding videos...' : state === 'open' ? 'Hide videos' : 'Show videos'}
        </button>
        {searchUrl && (
          <a
            href={searchUrl}
            target="_blank"
            rel="noopener noreferrer"
            title="Search YouTube"
            className="inline-flex items-center gap-1.5 bg-white/5 border border-white/10 hover:border-accent-400/50 hover:bg-white/10 px-2.5 py-1 rounded-full text-xs text-accent-400 transition-all"
          >
            <TbBrandYoutube size={13} />
            {label}
          </a>
        )}
      </div>
      {state === 'open' && (result?.videos?.length ? (
        <ul className="grid grid-cols-1 sm:grid-cols-3 gap-3 mt-3">
          {result.videos.map((v) => (
            <li key={v.video_id}>
              <a href={v.url} target="_blank" rel="noopener noreferrer"
                className="block surface overflow-hidden hover:border-accent-400/50 transition-all h-full">
                <div className="relative aspect-video bg-base-700">
                  <img src={v.thumbnail} alt="" loading="lazy" className="w-full h-full object-cover" />
                  <span className="absolute bottom-1 right-1 bg-black/80 text-white text-[10px] px-1 rounded">{v.duration}</span>
                </div>
                <div className="p-2.5">
                  <p className="text-xs font-medium text-white line-clamp-2" title={v.title}>{v.title}</p>
                  <p className="text-[11px] text-white/50 mt-1 truncate">{v.channel}</p>
                </div>
              </a>
            </li>
          ))}
        </ul>
      ) : (
        <p role="status" className="text-xs text-white/50 mt-2">
          {result?.status === 'limited'
            ? 'You have reached today\'s limit for new video lookups. '
            : result?.status === 'empty'
              ? 'No video matched this topic closely enough. '
              : 'Video suggestions are not available right now. '}
          Use the YouTube search link instead.
        </p>
      ))}
    </div>
  );
}

/** Shown when a plan is the built-in one because the AI planner could not be reached. */
export function BasicPlanNotice({ group, onUpgraded }) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  if (group.plan_source !== 'fallback') return null;

  const upgrade = async () => {
    setBusy(true);
    setMessage('');
    try {
      const res = await skillService.upgradeRoadmapSkill(group.skill);
      if (res.upgraded) return onUpgraded(res.roadmap_group);
      const minutes = Math.ceil((res.retry_after_seconds || 0) / 60);
      setMessage(minutes > 0 ? `${res.message} (in about ${minutes} min)` : res.message);
    } catch (err) {
      setMessage(err.response?.data?.error || 'Could not get the full plan. Please try again later.');
    }
    setBusy(false);
  };

  return (
    <div className="rounded-xl px-3 py-2.5 mb-4 text-xs border border-white/10 bg-white/5 flex flex-wrap items-center gap-x-4 gap-y-1.5">
      <span className="text-white/60 flex-1 min-w-[12rem]">
        {message || 'This is a basic plan: the AI planner was unavailable when it was made. Completed days are kept when you upgrade.'}
      </span>
      <button type="button" onClick={upgrade} disabled={busy}
        className="text-accent-300 hover:text-accent-200 flex items-center gap-1 disabled:opacity-60">
        <TbSparkles size={14} /> {busy ? 'Creating the full plan...' : 'Get the full plan'}
      </button>
    </div>
  );
}

export default function Roadmap() {
  const navigate = useNavigate();
  const [stage, setStage] = useState('loading');
  const [roadmap, setRoadmap] = useState([]);
  const [selectedSkill, setSelectedSkill] = useState(null);
  const [error, setError] = useState('');

  const loadExisting = () => {
    api.get('/student/get_roadmap')
      .then((res) => {
        if (!res.data.roadmap || res.data.roadmap.length === 0) {
          setStage('empty');
        } else {
          setRoadmap(res.data.roadmap);
          setSelectedSkill(res.data.roadmap[0].skill);
          setStage('done');
        }
      })
      .catch((err) => {
        setError(err.response?.data?.error || 'Something went wrong');
        setStage('error');
      });
  };

  useEffect(() => {
    loadExisting();
  }, []);

  const handleGenerate = async () => {
    setStage('loading');
    try {
      const res = await api.post('/student/generate_roadmap');
      if (!res.data.roadmap || res.data.roadmap.length === 0) {
        setStage('empty');
      } else {
        setRoadmap(res.data.roadmap);
        setSelectedSkill(res.data.roadmap[0]?.skill || null);
        setStage('done');
      }
    } catch (err) {
      setError(err.response?.data?.error || 'Could not generate roadmap');
      setStage('error');
    }
  };

  const toggleDay = async (day) => {
    const goingToComplete = !day.is_completed;
    setRoadmap((prev) =>
      prev.map((group) => ({
        ...group,
        days: group.days.map((d) =>
          d.id === day.id ? { ...d, is_completed: goingToComplete } : d
        ),
      }))
    );
    if (goingToComplete) {
      try {
        await api.post(`/student/complete_roadmap_day/${day.id}`);
      } catch {
        setRoadmap((prev) =>
          prev.map((group) => ({
            ...group,
            days: group.days.map((d) =>
              d.id === day.id ? { ...d, is_completed: false } : d
            ),
          }))
        );
      }
    }
  };

  const skillProgress = (days) => {
    const done = days.filter((d) => d.is_completed).length;
    return { done, total: days.length, pct: Math.round((done / days.length) * 100) };
  };

  const activeGroup = roadmap.find((g) => g.skill === selectedSkill);

  return (
    <AppLayout>
    <div className="max-w-3xl space-y-6">
      <button onClick={() => navigate('/dashboard')} className="text-white/40 hover:text-white text-sm">
        ← Back to dashboard
      </button>

      <div className="glass p-8">
        <h1 className="font-heading text-2xl font-semibold mb-1">Your learning roadmap</h1>
        <p className="text-white/50 text-sm mb-8">Day-by-day plans for the skills you're missing</p>

        {stage === 'loading' && (
          <div className="text-center py-12">
            <div className="inline-block w-8 h-8 border-2 border-accent-400/30 border-t-accent-400 rounded-full animate-spin mb-4" />
            <p className="text-white/60">Building your roadmap... this can take a moment</p>
          </div>
        )}

        {stage === 'error' && (
          <div className="text-center py-12">
            <p className="text-red-400 mb-2">Something went wrong</p>
            <p className="text-white/40 text-sm">{error}</p>
          </div>
        )}

        {stage === 'empty' && (
          <div className="text-center py-12">
            <p className="text-white/60 mb-6">You don't have a roadmap yet. Generate one based on your skill gaps.</p>
            <button onClick={handleGenerate} className="btn-primary max-w-xs mx-auto">Generate my roadmap</button>
          </div>
        )}

        {stage === 'done' && (
          roadmap.length === 0 ? (
            <div className="text-center py-12">
              <p className="text-white/60 mb-6">No learning tasks generated yet. Click below to generate your personalized learning plan.</p>
              <button onClick={handleGenerate} className="btn-primary max-w-xs mx-auto">Generate my roadmap</button>
            </div>
          ) : (
            <>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 mb-6">
                {roadmap.map((group) => {
                  const { done, total, pct } = skillProgress(group.days);
                  const Icon = iconForSkill(group.skill);
                  const isActive = selectedSkill === group.skill;
                  return (
                    <button
                      key={group.skill}
                      onClick={() => setSelectedSkill(group.skill)}
                      className={`text-left surface p-3.5 transition-all ${isActive ? 'border-accent-400' : 'hover:border-white/20'}`}
                    >
                      <div className={`w-8 h-8 rounded-lg flex items-center justify-center ${isActive ? 'bg-accent-400/15' : 'bg-white/5'}`}>
                        <Icon className={isActive ? 'text-accent-400' : 'text-white/40'} size={16} />
                      </div>
                      <p className="text-sm font-medium mt-2.5 capitalize">{group.skill}</p>
                      <p className="text-xs text-white/40 mt-0.5 mb-1.5">
                        {done} of {total} days
                        {group.category ? ` · ${categoryLabel(group.category)}` : ''}
                      </p>
                      <div className="h-0.5 rounded-full bg-base-700 overflow-hidden">
                        <div className="h-full bg-accent-400 rounded-full" style={{ width: `${pct}%` }} />
                      </div>
                    </button>
                  );
                })}
              </div>

              {activeGroup && (
                <>
                  <p className="text-xs font-medium text-white/40 mb-4 capitalize">
                    {activeGroup.skill} — day by day
                  </p>
                  <SkillGroupActions group={activeGroup} />
                  <BasicPlanNotice
                    key={activeGroup.skill}
                    group={activeGroup}
                    onUpgraded={(next) => setRoadmap((prev) => prev.map((g) => (g.skill === activeGroup.skill ? next : g)))}
                  />
                  {activeGroup.recommendation && !activeGroup.verified && (
                    <p className="text-xs text-amber-300/90 bg-amber-500/10 border border-amber-500/20 rounded-xl px-3 py-2 mb-4">
                      {activeGroup.recommendation}
                    </p>
                  )}

                  <div className="relative pl-1.5">
                    <div className="absolute left-[19px] top-1.5 bottom-1.5 w-0.5 bg-base-700" />
                    <div className="space-y-4">
                      {activeGroup.days.map((day) => {
                        return (
                          <div key={day.id} className="flex gap-3.5 relative">
                            <button
                              onClick={() => toggleDay(day)}
                              className={`w-7 h-7 rounded-full flex items-center justify-center flex-shrink-0 z-10 transition-all hover:scale-110 ${day.is_completed ? 'bg-accent-400' : 'bg-base-900 border-2 border-accent-400/60'
                                }`}
                            >
                              {day.is_completed && <TbCheck className="text-base-950" size={14} />}
                            </button>
                            <div className="flex-1 pb-1">
                              <div className="flex items-start justify-between gap-2">
                                <p className={`text-sm font-medium ${day.is_completed ? 'text-white/40 line-through' : 'text-white'}`}>
                                  Day {day.day_number}: {day.topic}
                                </p>
                                <span className="text-xs text-white/30 whitespace-nowrap">{day.duration_hours}h</span>
                              </div>
                              <p className="text-xs text-white/50 mt-1 mb-2">{day.description}</p>
                              <DayVideos day={day} />
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                </>
              )}

              <button onClick={handleGenerate} className="w-full mt-6 px-4 py-3 rounded-xl border border-white/10 text-white/50 hover:text-white hover:border-white/20 transition-all text-sm">
                Regenerate roadmap
              </button>
            </>
          )
        )}
      </div>

      <NextSteps steps={[
        { to: '/assessment', icon: TbClipboardCheck, label: 'Verify what you have learned', detail: 'Passing a quiz (70%+) marks a skill verified.' },
        { to: '/readiness', icon: TbChartRadar, label: 'Check your readiness score' },
        { to: '/jobs', icon: TbBriefcase, label: 'Find jobs and add their missing skills here', detail: 'Use "Add to roadmap" in a job’s match breakdown.' },
        stage === 'empty' && { to: '/skill-gap', icon: TbTarget, label: 'Run a skill gap analysis first', detail: 'Your roadmap is built from it.' }
      ]} />
    </div>
    </AppLayout>
  );
}