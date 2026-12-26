import React, { useState, useEffect, useRef } from 'react';
import AppLayout from '../components/AppLayout';
import { SalaryProjectionBar } from '../components/Charts';
import AlertBanner from '../components/AlertBanner';
import skillService from '../services/skillService';
import { NOT_AVAILABLE, SalaryBasis, SalaryDisclaimer, SalaryRange, formatLpa, hasEstimate } from '../components/SalaryEstimate';
import { TbCoin, TbPlus, TbCheck, TbSparkles, TbTrendingUp } from 'react-icons/tb';

const CANDIDATE_ADDITIONAL_SKILLS = [
  'docker', 'aws', 'kubernetes', 'pytorch', 'tensorflow',
  'react', 'flask', 'sql', 'system design', 'machine learning'
];

export default function SalarySim() {
  const [selectedSkills, setSelectedSkills] = useState(['docker', 'aws']);
  const [simResult, setSimResult] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const latestRequest = useRef(0);

  const runSimulation = (skillsToSimulate) => {
    // Skills can be toggled faster than the server answers: only the latest request counts
    const request = ++latestRequest.current;
    const isLatest = () => request === latestRequest.current;
    setLoading(true);
    skillService.simulateSalary(skillsToSimulate)
      .then((data) => {
        if (!isLatest()) return;
        setSimResult(data);
        setError('');
      })
      .catch(() => {
        if (!isLatest()) return;
        setSimResult(null); // never leave a figure that belongs to other skills
        setError('Failed to compute salary simulation.');
      })
      .finally(() => { if (isLatest()) setLoading(false); });
  };

  const current = simResult?.current_estimate;
  const projected = simResult?.projected_estimate;
  const ready = hasEstimate(current) && hasEstimate(projected);

  useEffect(() => {
    runSimulation(selectedSkills);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleToggleSkill = (skill) => {
    const updated = selectedSkills.includes(skill)
      ? selectedSkills.filter((s) => s !== skill)
      : [...selectedSkills, skill];
    setSelectedSkills(updated);
    runSimulation(updated);
  };

  return (
    <AppLayout>
      <div className="space-y-6">
        <div>
          <h1 className="font-heading text-2xl font-bold text-white">
            Interactive Salary Simulator
          </h1>
          <p className="text-white/50 text-sm mt-1">
            See how an illustrative salary estimate changes as you add skills to your verified ones.
          </p>
        </div>

        <div className="glass p-4 rounded-2xl border border-amber-400/30">
          <SalaryDisclaimer estimate={current} />
        </div>

        {error && <AlertBanner type="error" message={error} onClose={() => setError('')} />}

        {/* Projection Cards Grid */}
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <div className="glass p-5 rounded-2xl">
            <span className="text-white/40 text-xs">Illustrative Estimate: Verified Skills</span>
            <p className="font-heading text-3xl font-bold text-white mt-1">
              {formatLpa(current?.estimated_lpa)}
            </p>
            <SalaryBasis estimate={current} className="mt-1" />
            <SalaryRange estimate={current} className="mt-1" />
          </div>

          <div className="glass p-5 rounded-2xl relative overflow-hidden">
            <div className="glow-teal absolute -right-8 -top-8 w-32 h-32 opacity-20" />
            <span className="text-white/40 text-xs">Illustrative Estimate: With Added Skills</span>
            <p className="font-heading text-3xl font-bold text-accent-400 mt-1">
              {formatLpa(projected?.estimated_lpa)}
            </p>
            <p className="text-[11px] text-accent-300/70 mt-1">
              {ready
                ? `With ${simResult.additional_skills_count} selected target skills`
                : loading ? 'Calculating estimate...' : 'Estimate could not be calculated'}
            </p>
            <SalaryRange estimate={projected} className="mt-1" />
          </div>

          <div className="glass p-5 rounded-2xl">
            <span className="text-white/40 text-xs">Illustrative Difference</span>
            <p className="font-heading text-3xl font-bold text-emerald-400 mt-1">
              {ready ? `+₹${simResult.projected_boost} LPA` : NOT_AVAILABLE}
            </p>
            {ready && (
            <span className="inline-block text-[11px] text-emerald-300 bg-emerald-500/10 px-2 py-0.5 rounded mt-1 font-mono font-medium">
              +{simResult.percentage_increase}% in this illustration
            </span>
            )}
          </div>
        </div>

        {/* Chart + Skills Picker */}
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          {/* Visual Chart */}
          <div className="glass p-6 rounded-2xl flex flex-col justify-between">
            <div>
              <div className="flex items-center space-x-2 mb-3">
                <TbCoin className="w-5 h-5 text-accent-400" />
                <h3 className="font-heading font-semibold text-white text-base">
                  Estimate Comparison
                </h3>
              </div>
              <p className="text-xs text-white/50 mb-4">
                Illustrative estimates for your verified skills, and with the selected skills added.
              </p>
            </div>

            <div className="py-2">
              {ready ? (
                <SalaryProjectionBar
                  currentSalary={current.estimated_lpa}
                  projectedSalary={projected.estimated_lpa}
                />
              ) : (
                <p className="h-64 flex items-center justify-center text-sm text-white/40">{NOT_AVAILABLE}</p>
              )}
            </div>

            <p className="text-[11px] text-white/50 text-center">
              Ranges are a fixed band around each estimate, not a measured margin of error.
            </p>
          </div>

          {/* Interactive Skill Selector */}
          <div className="glass p-6 rounded-2xl space-y-4">
            <div className="flex items-center justify-between">
              <div className="flex items-center space-x-2">
                <TbSparkles className="w-5 h-5 text-accent-400" />
                <h3 className="font-heading font-semibold text-white text-base">
                  Toggle Skills to Simulate
                </h3>
              </div>
              <span className="text-xs font-mono text-accent-300">
                {selectedSkills.length} Active
              </span>
            </div>

            <p className="text-xs text-white/50">
              Click skills below to see how the illustrative estimate changes:
            </p>

            <div className="flex flex-wrap gap-2.5 pt-2">
              {CANDIDATE_ADDITIONAL_SKILLS.map((skill) => {
                const isSelected = selectedSkills.includes(skill);
                return (
                  <button
                    key={skill}
                    type="button"
                    onClick={() => handleToggleSkill(skill)}
                    className={`px-3.5 py-2 rounded-xl text-xs font-medium capitalize transition-all flex items-center space-x-2 ${
                      isSelected
                        ? 'bg-accent-500/20 text-white border border-accent-400/50 shadow-glow'
                        : 'bg-base-900 border border-base-700/60 text-white/60 hover:text-white hover:border-white/20'
                    }`}
                  >
                    {isSelected ? (
                      <TbCheck className="w-3.5 h-3.5 text-accent-400" />
                    ) : (
                      <TbPlus className="w-3.5 h-3.5 text-white/40" />
                    )}
                    <span>{skill}</span>
                  </button>
                );
              })}
            </div>

            <div className="surface p-4 rounded-xl border border-base-700/80 mt-6">
              <div className="flex items-center space-x-2 text-white/80 text-xs font-medium">
                <TbTrendingUp className="w-4 h-4 text-emerald-400" />
                <span>How this estimate works:</span>
              </div>
              <p className="text-[11px] text-white/50 mt-1 leading-relaxed">
                The model looks at how many skills you have and whether they include machine learning, cloud, backend or database skills. It assumes no work experience and does not consider location, company or role, so it cannot show which skill pays more in the job market.
              </p>
            </div>
          </div>
        </div>
      </div>
    </AppLayout>
  );
}
