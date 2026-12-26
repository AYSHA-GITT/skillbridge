import React, { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  TbAlertTriangle, TbArrowRight, TbBriefcase, TbBuildingSkyscraper, TbClipboardCheck, TbColumns3, TbFilePencil,
  TbFileText, TbListCheck, TbMapPin, TbPencil, TbPlus, TbRefresh, TbRosetteDiscountCheck, TbUserSearch, TbUsers,
  TbWorld
} from 'react-icons/tb';
import RecruiterLayout, { OrgBadge } from '../../components/RecruiterLayout';
import recruiterService, { errorText } from '../../services/recruiterService';
import { SafeLink, displaySkill, fmtDate, fmtDateTime } from '../../components/PassportBits';

const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;

/** 'just now', '5 min ago', '3 h ago', '2 days ago', then the date */
export function timeAgo(iso, now = Date.now()) {
  const minutes = Math.floor((now - new Date(iso).getTime()) / 60000);
  if (minutes < 1) return 'just now';
  if (minutes < 60) return `${minutes} min ago`;
  if (minutes < 24 * 60) return `${Math.floor(minutes / 60)} h ago`;
  const days = Math.floor(minutes / (24 * 60));
  return days <= 7 ? `${plural(days, 'day')} ago` : fmtDate(iso);
}

// ── Shared pieces ───────────────────────────────────────────────────────────
function Section({ title, subtitle, action, children, className = '' }) {
  return (
    <section aria-label={title} className={`glass p-5 space-y-4 min-w-0 ${className}`}>
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 className="font-heading text-sm font-bold text-white">{title}</h2>
          {subtitle && <p className="text-[11px] text-white/45 mt-0.5">{subtitle}</p>}
        </div>
        {action}
      </div>
      {children}
    </section>
  );
}

function Empty({ icon: Icon, children, to, linkLabel }) {
  return (
    <div className="rounded-xl border border-dashed border-base-700 px-4 py-8 text-center space-y-2">
      <Icon className="w-7 h-7 text-indigo-300/50 mx-auto" />
      <p className="text-xs text-white/50 max-w-xs mx-auto leading-relaxed">{children}</p>
      {to && <Link to={to} className="inline-block text-xs font-semibold text-indigo-300 hover:text-indigo-200">{linkLabel}</Link>}
    </div>
  );
}

function LoadError({ message, onRetry }) {
  return (
    <div role="alert" className="rounded-xl border border-rose-500/30 bg-rose-500/5 p-4 flex items-center justify-between gap-3">
      <p className="text-xs text-rose-200 flex items-center gap-2"><TbAlertTriangle className="w-4 h-4 flex-shrink-0" /> {message}</p>
      <button type="button" onClick={onRetry} className="btn-ghost text-xs flex items-center gap-1.5 whitespace-nowrap">
        <TbRefresh className="w-4 h-4" /> Try again
      </button>
    </div>
  );
}

const Bone = ({ className }) => <div className={`rounded-2xl bg-base-900 border border-base-700 animate-pulse ${className}`} />;

function DashboardSkeleton() {
  return (
    <div role="status" aria-label="Loading dashboard" className="space-y-6">
      <Bone className="h-40" />
      <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-5 gap-3">{[1, 2, 3, 4, 5].map((i) => <Bone key={i} className="h-28" />)}</div>
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-6"><Bone className="h-64" /><Bone className="h-64" /></div>
    </div>
  );
}

// ── Company overview ────────────────────────────────────────────────────────
const initials = (name) => (name || '').split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join('');

function CompanyOverview({ org }) {
  const facts = [
    [TbBuildingSkyscraper, 'Industry', org.industry],
    [TbMapPin, 'Location', org.location],
    [TbWorld, 'Website', org.website && (
      <SafeLink href={org.website} className="text-indigo-300">{org.website.replace(/^https?:\/\/(www\.)?/i, '').replace(/\/$/, '')}</SafeLink>
    )]
  ];
  return (
    <section aria-label="Company overview" className="glass overflow-hidden">
      <div className="h-1 bg-gradient-to-r from-indigo-400 to-violet-600" />
      <div className="p-5 md:p-6 space-y-5">
        <div className="flex flex-col sm:flex-row sm:items-center gap-4">
          <div aria-hidden="true" className="w-14 h-14 rounded-2xl bg-gradient-to-br from-indigo-400 to-violet-600 flex items-center justify-center font-heading text-xl font-bold text-white flex-shrink-0">
            {initials(org.name) || <TbBuildingSkyscraper className="w-7 h-7" />}
          </div>
          <div className="min-w-0 flex-1">
            <h2 className="font-heading text-xl font-bold text-white break-words">{org.name}</h2>
            <OrgBadge status={org.verification_status} className="mt-1" />
          </div>
          <Link to="/recruiter/organisation" className="btn-ghost text-xs flex items-center justify-center gap-1.5 whitespace-nowrap">
            <TbPencil className="w-4 h-4" /> Edit company profile
          </Link>
        </div>
        <p className={`text-sm leading-relaxed line-clamp-3 break-words ${org.description ? 'text-white/70' : 'text-white/40 italic'}`}>
          {org.description || 'No company description yet. Add one so students know who they are applying to.'}
        </p>
        <dl className="grid grid-cols-1 sm:grid-cols-3 gap-4 pt-4 border-t border-base-700/60">
          {facts.map(([Icon, label, value]) => (
            <div key={label} className="flex items-start gap-2.5 min-w-0">
              <Icon className="w-4 h-4 text-indigo-300 mt-0.5 flex-shrink-0" />
              <div className="min-w-0">
                <dt className="text-[10px] uppercase tracking-wider text-white/40">{label}</dt>
                <dd className={`text-xs mt-0.5 break-words ${value ? 'text-white/80' : 'text-white/35'}`}>{value || 'Not added'}</dd>
              </div>
            </div>
          ))}
        </dl>
      </div>
    </section>
  );
}

// ── Quick actions ───────────────────────────────────────────────────────────
const ACTIONS = [
  { to: '/recruiter/jobs?new=1', label: 'Create Job Posting', icon: TbPlus, primary: true },
  { to: '/recruiter/candidates', label: 'Find Candidates', icon: TbUserSearch },
  { to: '/recruiter/pipeline', label: 'View Hiring Pipeline', icon: TbColumns3 },
  { to: '/recruiter/organisation', label: 'Manage Organisation', icon: TbBuildingSkyscraper }
];

function QuickActions() {
  return (
    <nav aria-label="Quick actions" className="grid grid-cols-2 lg:grid-cols-4 gap-3">
      {ACTIONS.map(({ to, label, icon: Icon, primary }) => (
        <Link key={to} to={to} className={`rounded-xl border px-3 py-3 text-xs font-semibold flex items-center justify-center gap-2 text-center transition-colors ${
          primary ? 'bg-indigo-500 border-indigo-400 text-white hover:bg-indigo-400'
            : 'bg-indigo-500/10 border-indigo-400/30 text-indigo-200 hover:bg-indigo-500/20'}`}>
          <Icon className="w-4 h-4 flex-shrink-0" /> {label}
        </Link>
      ))}
    </nav>
  );
}

// ── Hiring insights ─────────────────────────────────────────────────────────
function Kpi({ label, value, hint, icon: Icon, to }) {
  return (
    <Link to={to} className="surface p-4 flex flex-col gap-3 hover:border-indigo-400/40 transition-colors min-w-0 last:col-span-2 md:last:col-span-1">
      <div className="flex items-center justify-between">
        <span className="font-heading text-3xl font-bold text-white leading-none">{value}</span>
        <span className="w-9 h-9 rounded-xl bg-indigo-500/15 text-indigo-300 flex items-center justify-center"><Icon className="w-5 h-5" /></span>
      </div>
      <div>
        <div className="text-xs font-medium text-white/80">{label}</div>
        <div className="text-[11px] text-white/40 mt-0.5">{hint}</div>
      </div>
    </Link>
  );
}

function HiringInsights({ data }) {
  const { jobs_by_status: jobs, insights, applications_by_stage: stages } = data;
  const requests = insights.verification_waiting + insights.verification_accepted;
  return (
    <section aria-label="Hiring insights" className="space-y-3">
      <h2 className="font-heading text-sm font-bold text-white">Hiring insights</h2>
      <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-5 gap-3">
        <Kpi label="Published jobs" value={jobs.active || 0} hint="Open to students now" icon={TbBriefcase} to="/recruiter/jobs" />
        <Kpi label="Draft jobs" value={jobs.draft || 0} hint="Not visible to students" icon={TbFilePencil} to="/recruiter/jobs" />
        <Kpi label="Total applications" value={data.applications_total} hint={`${stages.new || 0} not reviewed yet`} icon={TbUsers} to="/recruiter/pipeline" />
        <Kpi label="Shortlisted candidates" value={insights.shortlisted_candidates}
          hint={`${insights.on_shortlists} on lists · ${insights.at_shortlisted_stage} in pipeline`} icon={TbListCheck} to="/recruiter/shortlists" />
        <Kpi label="Pending verification requests" value={requests}
          hint={`${insights.verification_waiting} unanswered · ${insights.verification_accepted} accepted`} icon={TbClipboardCheck} to="/recruiter/verifications" />
      </div>
    </section>
  );
}

function PipelineStrip({ stages, counts }) {
  return (
    <Section title="Hiring pipeline" action={<Link to="/recruiter/pipeline" className="text-xs text-indigo-300 flex items-center gap-1">Open <TbArrowRight /></Link>}>
      <div className="grid grid-cols-2 sm:grid-cols-4 xl:grid-cols-8 gap-2">
        {stages.map((s) => (
          <div key={s.key} className="surface p-2.5 text-center">
            <div className={`font-heading text-lg font-bold ${counts[s.key] ? 'text-white' : 'text-white/30'}`}>{counts[s.key] || 0}</div>
            <div className="text-[10px] text-white/50 leading-tight">{s.label}</div>
          </div>
        ))}
      </div>
    </Section>
  );
}

// ── Recommended candidates ──────────────────────────────────────────────────
const NO_RECOMMENDATIONS = {
  organisation_not_verified: ['Recommendations start once an administrator has verified your organisation.', '/recruiter/organisation', 'Go to verification'],
  no_published_jobs: ['Publish a job and candidates with matching verified skills will appear here.', '/recruiter/jobs', 'Open job postings'],
  no_matches: ['No visible candidate has a verified skill that your published jobs require yet.', '/recruiter/candidates', 'Search all candidates']
};

function RecommendedCandidates() {
  const [res, setRes] = useState(null);
  const [error, setError] = useState('');

  const load = useCallback(() => {
    setError('');
    setRes(null);
    recruiterService.recommendations().then(setRes)
      .catch((e) => setError(errorText(e, 'Could not load recommendations.')));
  }, []);
  useEffect(() => { load(); }, [load]);

  let body;
  if (error) {
    body = <LoadError message={error} onRetry={load} />;
  } else if (!res) {
    body = <div role="status" aria-label="Loading recommendations" className="space-y-3">{[1, 2, 3].map((i) => <div key={i} className="surface h-24 animate-pulse" />)}</div>;
  } else if (res.candidates.length === 0) {
    const [message, to, linkLabel] = NO_RECOMMENDATIONS[res.reason] || NO_RECOMMENDATIONS.no_matches;
    body = <Empty icon={TbUserSearch} to={to} linkLabel={linkLabel}>{message}</Empty>;
  } else {
    body = (
      <ul className="space-y-3">
        {res.candidates.map((c) => (
          <li key={c.candidate_ref} className="surface p-3.5 space-y-2.5">
            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0">
                <p className="text-sm font-semibold text-white break-words">{c.name}</p>
                {c.headline && <p className="text-[11px] text-indigo-200/80 line-clamp-1">{c.headline}</p>}
                <p className="text-[11px] text-white/50 mt-0.5">
                  For <Link to={`/recruiter/jobs/${c.job.id}`} className="text-white/75 hover:text-indigo-300">{c.job.title}</Link>
                  {c.other_matching_jobs > 0 && ` and ${plural(c.other_matching_jobs, 'other job')}`}
                </p>
              </div>
              <div className="text-right flex-shrink-0" title={`${c.fit_label}. Skill alignment from shared evidence, not a hiring prediction.`}>
                <div className="font-heading text-lg font-bold text-indigo-300 leading-none">{Math.round(c.skill_fit_score)}%</div>
                <div className="text-[10px] text-white/40 mt-1">skill fit</div>
              </div>
            </div>
            <div className="flex items-end justify-between gap-3">
              <div className="flex flex-wrap gap-1.5">
                {c.verified_skills.slice(0, 5).map((s) => (
                  <span key={s} className="inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded-full border bg-emerald-500/15 text-emerald-300 border-emerald-500/40">
                    <TbRosetteDiscountCheck className="w-3 h-3" /> {displaySkill(s)}
                  </span>
                ))}
                {c.verified_skills.length > 5 && <span className="text-[10px] text-white/45 py-0.5">+{c.verified_skills.length - 5} more</span>}
              </div>
              <Link to={`/recruiter/candidates/${c.candidate_ref}?job_id=${c.job.id}`} aria-label={`View profile of ${c.name}`}
                className="text-xs font-semibold text-indigo-300 hover:text-indigo-200 flex items-center gap-1 whitespace-nowrap">
                View profile <TbArrowRight />
              </Link>
            </div>
          </li>
        ))}
      </ul>
    );
  }
  return (
    <Section title="Recommended candidates" subtitle="Verified skills that match your published jobs. Only students who chose to be visible to employers."
      action={res?.total > res?.candidates.length && <span className="text-[11px] text-white/40 whitespace-nowrap">Top {res.candidates.length} of {res.total}</span>}>
      {body}
    </Section>
  );
}

// ── Hiring activity ─────────────────────────────────────────────────────────
const ACTIVITY_TYPES = {
  application: { label: 'Applications', icon: TbFileText, empty: 'No applications yet. They appear here when students apply to a published job.' },
  job: { label: 'Jobs', icon: TbBriefcase, empty: 'No job activity yet. Create your first job posting to get started.' },
  shortlist: { label: 'Shortlists', icon: TbListCheck, empty: 'Nobody shortlisted yet. Add candidates from their profile, or move an applicant to Shortlisted.' },
  verification: { label: 'Verification', icon: TbClipboardCheck, empty: 'No verification requests yet. You can ask a candidate to verify a skill from their profile.' }
};
const JOB_TEXT = {
  created: 'was saved as a draft', published: 'was published', reopened: 'was reopened', updated: 'was edited',
  closed: 'was closed', expired: 'has expired'
};
const VERIFICATION_TEXT = {
  accepted: (who, skill) => <>{who} agreed to verify {skill}</>,
  completed: (who, skill) => <>{who} is now verified in {skill}</>,
  declined: (who, skill) => <>{who} declined to verify {skill}</>,
  cancelled: (who, skill) => <>You withdrew the request to {who} to verify {skill}</>,
  closed: (who, skill) => <>The request to {who} to verify {skill} was closed</>,
  requested: (who, skill) => <>You asked {who} to verify {skill}</>
};

function activityText(a) {
  const strong = (text) => <b className="font-semibold text-white">{text}</b>;
  const who = a.candidate_name ? strong(a.candidate_name) : 'a candidate who no longer shares their profile';
  if (a.type === 'application') return <>{who} applied for {strong(a.job_title)}</>;
  if (a.type === 'job') return <>{strong(a.job_title)} {JOB_TEXT[a.action]}</>;
  if (a.type === 'shortlist') {
    return a.action === 'added' ? <>{who} was added to {strong(a.shortlist_name)}</> : <>{who} was shortlisted for {strong(a.job_title)}</>;
  }
  return (VERIFICATION_TEXT[a.action] || VERIFICATION_TEXT.requested)(who, strong(displaySkill(a.skill_name)));
}

function activityLink(a) {
  if (a.type === 'job') return `/recruiter/jobs/${a.job_id}`;
  if (a.type === 'verification') return '/recruiter/verifications';
  if (a.candidate_ref) return `/recruiter/candidates/${a.candidate_ref}${a.job_id ? `?job_id=${a.job_id}` : ''}`;
  return a.type === 'shortlist' ? '/recruiter/shortlists' : '/recruiter/pipeline';
}

function HiringActivity({ items }) {
  const [type, setType] = useState('all');
  const shown = items.filter((a) => type === 'all' || a.type === type).slice(0, 8);
  return (
    <Section title="Hiring activity" subtitle="Latest applications, job changes, shortlists and verification requests.">
      <div className="flex flex-wrap gap-1.5" role="group" aria-label="Filter activity">
        {[['all', 'All'], ...Object.entries(ACTIVITY_TYPES).map(([k, t]) => [k, t.label])].map(([k, label]) => (
          <button key={k} type="button" onClick={() => setType(k)} aria-pressed={type === k}
            className={`text-[11px] px-2.5 py-1 rounded-lg border transition-colors ${type === k ? 'border-indigo-400/50 text-indigo-200 bg-indigo-500/15' : 'border-base-700 text-white/50 hover:text-white'}`}>
            {label}
          </button>
        ))}
      </div>
      {shown.length === 0 ? (
        <Empty icon={ACTIVITY_TYPES[type]?.icon || TbRefresh}>
          {ACTIVITY_TYPES[type]?.empty || 'Nothing has happened yet. Create a job posting to start hiring.'}
        </Empty>
      ) : (
        <ul className="divide-y divide-base-700/60">
          {shown.map((a, i) => {
            const Icon = ACTIVITY_TYPES[a.type].icon;
            return (
              <li key={`${a.type}-${a.at}-${i}`}>
                <Link to={activityLink(a)} className="flex items-start gap-3 py-3 px-2 rounded-lg hover:bg-white/5">
                  <span className="w-7 h-7 rounded-lg bg-indigo-500/15 text-indigo-300 flex items-center justify-center flex-shrink-0"><Icon className="w-4 h-4" /></span>
                  <span className="min-w-0 flex-1 text-xs text-white/65 leading-relaxed break-words first-letter:uppercase block">{activityText(a)}</span>
                  <time dateTime={a.at} title={fmtDateTime(a.at)} className="text-[11px] text-white/40 whitespace-nowrap mt-0.5">{timeAgo(a.at)}</time>
                </Link>
              </li>
            );
          })}
        </ul>
      )}
    </Section>
  );
}

// ── Page ────────────────────────────────────────────────────────────────────
export function DashboardContent() {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');

  const load = useCallback(() => {
    setError('');
    recruiterService.dashboard().then(setData).catch((e) => setError(errorText(e, 'Could not load the dashboard.')));
  }, []);
  useEffect(() => { load(); }, [load]);

  if (error) return <LoadError message={error} onRetry={load} />;
  if (!data) return <DashboardSkeleton />;
  const org = data.organisation;
  const unread = data.verification_requests?.unread || 0;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="font-heading text-2xl font-bold text-white">Welcome, {data.user.name.split(' ')[0]}</h1>
        <p className="text-sm text-white/50 mt-1">Here is where your hiring stands today.</p>
      </div>

      {org.verification_status !== 'verified' && (
        <div className="rounded-2xl border border-amber-500/30 bg-amber-500/5 p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <p className="text-sm text-amber-200 flex gap-2">
            <TbAlertTriangle className="w-5 h-5 flex-shrink-0" />
            {org.verification_status === 'pending'
              ? 'Your organisation is waiting for administrator verification. You can prepare job drafts meanwhile.'
              : 'Verify your organisation to publish jobs and search candidates. Until then you can prepare job drafts.'}
          </p>
          <Link to="/recruiter/organisation" className="btn-ghost text-xs whitespace-nowrap">Organisation & verification</Link>
        </div>
      )}

      {unread > 0 && (
        <Link to="/recruiter/verifications" className="rounded-2xl border border-indigo-400/40 bg-indigo-500/10 p-4 flex items-center gap-2 text-sm text-indigo-200">
          <TbRosetteDiscountCheck className="w-5 h-5" />
          {plural(unread, 'new answer')} to your skill verification requests
          <TbArrowRight className="ml-auto" />
        </Link>
      )}

      <CompanyOverview org={org} />
      <QuickActions />
      <HiringInsights data={data} />
      <PipelineStrip stages={data.pipeline_stages} counts={data.applications_by_stage} />
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-6 items-start">
        <RecommendedCandidates />
        <HiringActivity items={data.activity} />
      </div>
    </div>
  );
}

export default function RecruiterDashboard() {
  return <RecruiterLayout><DashboardContent /></RecruiterLayout>;
}
