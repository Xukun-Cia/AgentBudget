/**
 * Parse Cursor usage payloads into the pool figures the readout needs.
 */

const { formatDate, parseResetInstant } = require('./dayWindow');

/**
 * Fallback pool sizes when official spend + percents cannot be inverted.
 *
 * Ultra (2026-08, inverted from planUsage.totalSpend / totalPercentUsed):
 *   Cursor (API pool)  $500
 *   Grok (auto pool)   $3000
 *   Total              $3500
 *
 * Prefer inferPoolLimitsFromSpend() — hardcoded values go stale.
 * plan.limit / includedAmountCents ($400 on Ultra) is the purchased
 * included allowance, not the % bar denominator.
 */
const PLAN_POOL_LIMITS = {
  ultra: { apiLimitCents: 50_000, autoLimitCents: 300_000 },
  // Docs: Other Models included; Auto not published — omit Auto dollars.
  'pro+': { apiLimitCents: 7_000 },
  pro_plus: { apiLimitCents: 7_000 },
  pro: { apiLimitCents: 2_000 },
};

/**
 * Invert % bar denominators from official spend + three percents:
 *   totalLimit = totalSpend / (totalPercent/100)
 *   apiUsed + autoUsed = totalSpend
 *   apiUsed = apiPercent/100 * apiLimit
 *   autoUsed = autoPercent/100 * autoLimit
 *   apiLimit + autoLimit = totalLimit
 */
function inferPoolLimitsFromSpend(summary) {
  if (!summary) return null;
  const totalSpend = summary.totalSpendCents;
  const apiPct = summary.apiUsedPercent;
  const autoPct = summary.autoPercentUsed;
  const totalPct = summary.totalPercentUsed;
  if (!(totalSpend > 0) || !(totalPct > 0)) return null;
  if (apiPct == null || autoPct == null) return null;
  if (!Number.isFinite(totalSpend) || !Number.isFinite(apiPct) || !Number.isFinite(autoPct) || !Number.isFinite(totalPct)) {
    return null;
  }

  const totalLimitCents = totalSpend / (totalPct / 100);
  const a = apiPct / 100;
  const b = autoPct / 100;
  if (!Number.isFinite(totalLimitCents) || totalLimitCents <= 0) return null;
  if (Math.abs(a - b) < 1e-12) return null;

  const apiLimitCents = (totalSpend - b * totalLimitCents) / (a - b);
  const autoLimitCents = totalLimitCents - apiLimitCents;
  if (!(apiLimitCents > 0) || !(autoLimitCents > 0)) return null;
  if (!Number.isFinite(apiLimitCents) || !Number.isFinite(autoLimitCents)) return null;

  return {
    apiLimitCents,
    autoLimitCents,
    totalLimitCents,
  };
}

/** Snap to the nearest $1; if within $5 of a $100 boundary, snap there. */
function snapLimitCents(cents) {
  const dollars = cents / 100;
  const nearestHundred = Math.round(dollars / 100) * 100;
  if (nearestHundred > 0 && Math.abs(dollars - nearestHundred) < 5) {
    return nearestHundred * 100;
  }
  return Math.round(dollars) * 100;
}

function applyPoolLimits(summary, membershipType) {
  if (!summary) return summary;

  const key = (membershipType || summary.membershipType || '').toLowerCase();
  const fallback = PLAN_POOL_LIMITS[key] || {};
  const inferred = inferPoolLimitsFromSpend(summary);

  let apiLimitCents = fallback.apiLimitCents;
  let autoLimitCents = fallback.autoLimitCents;
  let totalLimitCents = null;
  let poolLimitsSource = fallback.apiLimitCents != null ? 'fallback' : null;

  if (inferred) {
    apiLimitCents = snapLimitCents(inferred.apiLimitCents);
    autoLimitCents = snapLimitCents(inferred.autoLimitCents);
    totalLimitCents = apiLimitCents + autoLimitCents;
    poolLimitsSource = 'inferred';
  } else if (apiLimitCents != null && autoLimitCents != null) {
    totalLimitCents = apiLimitCents + autoLimitCents;
  }

  summary.poolLimitsSource = poolLimitsSource;

  if (summary.apiUsedPercent != null && apiLimitCents != null) {
    summary.apiLimitCents = apiLimitCents;
    summary.apiUsedCents = (summary.apiUsedPercent / 100) * apiLimitCents;
    summary.apiRemainingCents = apiLimitCents - summary.apiUsedCents;
  }

  if (summary.autoPercentUsed != null && autoLimitCents != null) {
    summary.autoLimitCents = autoLimitCents;
    summary.autoUsedCents = (summary.autoPercentUsed / 100) * autoLimitCents;
    summary.autoRemainingCents = autoLimitCents - summary.autoUsedCents;
  }

  if (totalLimitCents != null) {
    summary.totalLimitCents = totalLimitCents;
    if (summary.totalPercentUsed != null) {
      summary.totalUsedCents = (summary.totalPercentUsed / 100) * totalLimitCents;
    }
  }

  return summary;
}

function parseUsageSummaryRich(summary) {
  if (!summary || typeof summary !== 'object') return null;

  const individual = summary.individualUsage || {};
  const team = summary.teamUsage || {};
  const plan = individual.plan || team.plan || null;
  const onDemand = individual.onDemand || team.onDemand || null;
  const breakdown = plan && plan.breakdown ? plan.breakdown : {};

  let apiUsedPercent = plan && plan.apiPercentUsed != null ? plan.apiPercentUsed : null;
  if (apiUsedPercent === null && plan && plan.limit > 0 && typeof plan.used === 'number') {
    apiUsedPercent = (plan.used / plan.limit) * 100;
  }

  const billingCycleEnd = summary.billingCycleEnd || null;
  const resetInstant = billingCycleEnd ? parseResetInstant(billingCycleEnd) : null;
  const resetDate = resetInstant ? formatDate(resetInstant) : null;

  const membershipType = summary.membershipType || null;

  const base = {
    apiUsedPercent: apiUsedPercent,
    autoPercentUsed: plan && plan.autoPercentUsed != null ? plan.autoPercentUsed : null,
    totalPercentUsed: plan && plan.totalPercentUsed != null ? plan.totalPercentUsed : null,
    resetDate: resetDate,
    billingCycleStart: summary.billingCycleStart || null,
    billingCycleEnd: billingCycleEnd,
    membershipType: membershipType,
    // Purchased included allowance (Ultra $400); distinct from % pool sizes.
    includedLimitCents: plan && plan.limit != null ? plan.limit : null,
    includedUsedCents: plan && plan.used != null ? plan.used : null,
    includedBonusCents: breakdown.bonus != null ? breakdown.bonus : null,
    // Same accounting as planUsage.totalSpend (included + bonus).
    totalSpendCents: breakdown.total != null ? breakdown.total : null,
    onDemandEnabled: onDemand && onDemand.enabled != null ? onDemand.enabled : false,
    onDemandUsedCents: onDemand && onDemand.used != null ? onDemand.used : null,
    autoMessage: summary.autoModelSelectedDisplayMessage || '',
    apiMessage: summary.namedModelSelectedDisplayMessage || '',
    isUnlimited: summary.isUnlimited != null ? summary.isUnlimited : false,
  };

  return applyPoolLimits(base, membershipType);
}

module.exports = {
  parseUsageSummaryRich,
  applyPoolLimits,
  inferPoolLimitsFromSpend,
  PLAN_POOL_LIMITS,
};
