import { TbAlertTriangle, TbInfoCircle } from 'react-icons/tb';

/**
 * The one place that decides how a salary prediction is worded on screen.
 * `estimate` is the object built by backend/utils/salary_estimate.py.
 */
export const NOT_AVAILABLE = 'Not available';
export const SALARY_DISCLAIMER = 'Illustrative estimate from a small (24-row) reference table of undocumented origin. '
  + 'Not a market salary and not a guarantee. Compare with salaries advertised in real job listings.';

const isNumber = (value) => typeof value === 'number' && Number.isFinite(value);

export const hasEstimate = (estimate) => isNumber(estimate?.estimated_lpa);
export const formatLpa = (value) => (isNumber(value) ? `₹${value} LPA` : NOT_AVAILABLE);
export const formatRange = (estimate) => (isNumber(estimate?.range_min) && isNumber(estimate?.range_max)
  ? `Illustrative range: ₹${estimate.range_min}–₹${estimate.range_max} LPA`
  : null);

/** What the figure is based on, so the same number is understood the same way on every page. */
export function SalaryBasis({ estimate, acrossCareers = false, className = '' }) {
  if (!hasEstimate(estimate) || !isNumber(estimate.skill_count)) return null;
  const n = estimate.skill_count;
  const basis = n === 0
    ? 'You have no verified skills yet, so this is the lowest value the model gives.'
    : `Based on all your verified skills (${n}).`;
  return (
    <p className={`text-[11px] text-white/50 ${className}`}>
      {basis}
      {acrossCareers && ' It is the same for every career, because the model does not use the career itself.'}
    </p>
  );
}

/** Range and, when it applies, the extrapolation warning for one estimate. */
export function SalaryRange({ estimate, className = '' }) {
  if (!hasEstimate(estimate)) return null;
  return (
    <div className={`text-[11px] ${className}`}>
      <p className="text-white/50">{formatRange(estimate)}</p>
      {estimate.extrapolated && (
        <p className="text-amber-300/90 mt-0.5 flex items-start gap-1">
          <TbAlertTriangle className="w-3.5 h-3.5 shrink-0 mt-px" aria-hidden="true" />
          <span>{estimate.extrapolation_warning || 'Outside the range of the reference table, so this estimate is even less reliable.'}</span>
        </p>
      )}
    </div>
  );
}

/** Compact figure with its label, range and warning (cards and tables). */
export function SalaryFigure({ estimate, showLabel = true, className = '' }) {
  return (
    <div className={className}>
      {showLabel && <p className="text-[10px] text-white/50">Illustrative salary estimate</p>}
      <p className={`font-mono text-sm font-semibold ${hasEstimate(estimate) ? 'text-emerald-400' : 'text-white/50'}`}>
        {formatLpa(estimate?.estimated_lpa)}
      </p>
      <SalaryRange estimate={estimate} />
    </div>
  );
}

export function SalaryDisclaimer({ estimate, className = '' }) {
  return (
    <p role="note" className={`text-[11px] text-white/50 leading-relaxed flex items-start gap-1.5 ${className}`}>
      <TbInfoCircle className="w-3.5 h-3.5 shrink-0 mt-px" aria-hidden="true" />
      <span>{estimate?.disclaimer || SALARY_DISCLAIMER}</span>
    </p>
  );
}
