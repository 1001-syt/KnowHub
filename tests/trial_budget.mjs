// Amounts in micro-yuan. The existing Budget owns the only writer lock.
export function balance(records, limit = 30000000) {
  let used = 0,
    reserved = 0;
  for (const row of records) {
    const amount = row.charged ?? row.hold;
    if (!Number.isSafeInteger(amount) || amount < 0)
      throw Error("invalid ledger");
    if (row.charged == null) reserved += amount;
    else used += amount;
  }
  return {
    used,
    reserved,
    available: Math.min(limit, 30000000) - used - reserved,
  };
}
export async function reservePair(budget, id, policy, unit, retries, send) {
  if (
    policy?.question !== true ||
    policy.model !== true ||
    !policy.sources?.length ||
    !policy.sources.every((s) => s.id && s.category && s.allowed === true) ||
    !Number.isSafeInteger(unit) ||
    unit <= 0 ||
    !Number.isSafeInteger(retries) ||
    retries < 0
  )
    throw Error("local only");
  return budget.call(id, 2 * (1 + retries) * unit, send);
}
